"""AI 進出場判斷（trade/ai_judge.py）與盤中停損／停利提醒（trade/exit_watch.py）。

全部用合成資料（雲端沙盒連不到 Yahoo 與期交所）：驗證的是「程式把關」的部分——決策檔格式、風險規則、發布與重送、
AI 模擬帳成交、停損／停利提醒的去重與確認，不是 Claude 判斷的好壞（那只能靠累積的 AI 模擬帳實績）。
存檔路徑由 conftest 的 autouse fixture 導到暫存資料夾。"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from market_intel import cli, notify
from market_intel.fetchers.tw_realtime import Quote
from market_intel.trade import ai_judge, exit_watch, paper, real, review
from market_intel.trade import backtest as bt

TZ = ZoneInfo("Asia/Taipei")
NOW = datetime(2026, 12, 10, 8, 35, tzinfo=TZ)          # 週四盤前
POST = datetime(2026, 12, 9, 16, 10, tzinfo=TZ)         # 前一天盤後
LAST_BAR = "2026-12-09"
FUT = {"8046": {"std": "LYF", "mini": "QSF"}, "2368": {"std": "CDF", "mini": "QXF"}}
NAMES = {"8046": "南電", "2368": "金像電"}
RATES = {"8046": 0.216, "2368": 0.216}


@pytest.fixture
def ai_on(monkeypatch):
    cfg = {**ai_judge.DEFAULTS, "enabled": True}
    monkeypatch.setattr(ai_judge, "settings", lambda: cfg)
    monkeypatch.setattr(ai_judge, "now_tw", lambda: NOW)
    return cfg


def bars(breakout: bool = True, end: str = LAST_BAR, n: int = 200, base: float = 100.0, up: float = 60.0) -> pd.DataFrame:
    idx = pd.bdate_range(end=end, periods=n)
    close = pd.Series(np.linspace(base, base + up, n), index=idx)
    vol = pd.Series(1e6, index=idx)
    if breakout:
        close.iloc[-1] = close.iloc[-2] * 1.04
        vol.iloc[-1] = 3e6
    return pd.DataFrame({"open": close * 0.995, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": vol})


def index_frame(up: bool = True, end: str = LAST_BAR, n: int = 200) -> pd.DataFrame:
    idx = pd.bdate_range(end=end, periods=n)
    close = pd.Series(np.linspace(15000, 18000, n) if up else np.linspace(18000, 15000, n), index=idx)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1e9})


def add_bar(df: pd.DataFrame, day: str, o: float, h: float, low: float, c: float, v: float = 2e6) -> pd.DataFrame:
    return pd.concat([df, pd.DataFrame({"open": [o], "high": [h], "low": [low], "close": [c], "volume": [v]},
                                       index=[pd.Timestamp(day)])])


def make_inp(codes=("8046",), up: bool = True, real_st=None, ai_st=None, alerts=None, **kw) -> ai_judge.PacketInput:
    prepped = {c: bt.prepare(bars(base=100 + 7 * i), paper.PARAMS) for i, c in enumerate(codes)}
    idx = index_frame(up)
    return ai_judge.PacketInput(prepped=prepped, futures=FUT, names=NAMES, rates=RATES, alerts=alerts or {},
                                real_st=real_st or real.load(), ai_st=ai_st or paper.load(ai_judge.LEDGER),
                                index_df=idx, day=idx.index[-1], **kw)


def dec_of(*items, id: str = f"{LAST_BAR}-post", rev: int = 1, summary: str = "測試") -> dict:
    return ai_judge.parse_decision(json.dumps({"id": id, "rev": rev, "summary": summary, "decisions": list(items)}))


def enter(code: str = "8046", **kw) -> dict:
    return {"code": code, "action": "enter", "reason": "測試進場", **kw}


def post_packet(**kw) -> dict:
    return ai_judge.build_packet("post", POST, make_inp(**kw))


# ---------------------------------------------------------------- 清單類推播：關閉照推、開著改存檔

def test_route_passthrough_when_disabled(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    assert ai_judge.route("領先名單", "內容", codes=["2330"]) is True
    assert sent == [("trade", "內容")]
    assert ai_judge.notes_for(f"{NOW:%Y-%m-%d}") == []


def test_route_archives_when_enabled(ai_on, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    assert ai_judge.route("領先名單", "內容A", codes=["8046", 2368], title="標題", now=NOW) is True
    assert sent == []
    notes = ai_judge.notes_for("2026-12-10")
    assert len(notes) == 1 and notes[0]["kind"] == "領先名單" and notes[0]["codes"] == ["8046", "2368"] and notes[0]["text"] == "內容A"
    ai_judge.route("領先名單", "手動", force=True, now=NOW)                          # 使用者手動指令照推
    ai_judge.route("別的", "選股", channel="picks", now=NOW)                        # 只有進出場機器人的清單才存檔
    assert sent == [("trade", "手動"), ("picks", "選股")]
    ai_on["mute_lists"] = False                                                      # 關掉「清單改存檔」→ 照推
    ai_judge.route("領先名單", "照推", now=NOW)
    assert sent[-1] == ("trade", "照推")


def test_route_send_failure_reported(monkeypatch):
    monkeypatch.setattr(notify, "send", lambda *a, **k: False)
    assert ai_judge.route("x", "y") is False


# ---------------------------------------------------------------- 決策檔格式

def test_parse_decision_ok_and_clamps():
    d = ai_judge.parse_decision(json.dumps({
        "id": "2026-12-10-pre", "rev": "2", "summary": "s" * 900,
        "decisions": [{"code": " 8046 ", "action": "ENTER", "qty": 0, "max_entry": "150.5", "contract": "MINI", "reason": "r" * 500},
                      {"code": "2368", "action": "wait"}]}))
    assert d["id"] == "2026-12-10-pre" and d["date"] == "2026-12-10" and d["slot"] == "pre" and d["rev"] == 2
    assert len(d["summary"]) == 600
    a, b = d["decisions"]
    assert a["code"] == "8046" and a["action"] == "enter" and a["qty"] == 1 and a["max_entry"] == 150.5
    assert a["contract"] == "mini" and len(a["reason"]) == 300
    assert b["contract"] == "auto" and "qty" not in b and "max_entry" not in b


@pytest.mark.parametrize("raw", [
    "[]", "not json", json.dumps({"id": "2026-12-10", "decisions": []}),
    json.dumps({"id": "2026-12-10-noon", "decisions": []}),
    json.dumps({"id": "2026-12-10-pre", "decisions": "x"}),
    json.dumps({"id": "2026-12-10-pre", "decisions": ["x"]}),
    json.dumps({"id": "2026-12-10-pre", "decisions": [{"code": "8046", "action": "buy"}]}),
    json.dumps({"id": "2026-12-10-pre", "decisions": [{"code": "台積電", "action": "enter"}]}),
    json.dumps({"id": "2026-12-10-pre", "decisions": [{"code": "8046", "action": "enter", "max_entry": -3}]}),
    '{"id": "2026-12-10-pre", "decisions": [{"code": "8046", "action": "enter", "max_entry": NaN}]}',
    '{"id": "2026-12-10-pre", "decisions": [{"code": "8046", "action": "enter", "max_entry": Infinity}]}',
])
def test_parse_decision_rejects_bad_files(raw):
    with pytest.raises(ValueError):
        ai_judge.parse_decision(raw)


def test_parse_decision_limits_item_count():
    items = [{"code": "8046", "action": "wait"}] * (ai_judge.MAX_ITEMS + 10)
    assert len(ai_judge.parse_decision(json.dumps({"id": "2026-12-10-pre", "decisions": items}))["decisions"]) == ai_judge.MAX_ITEMS


def test_is_stale():
    assert not ai_judge.is_stale("2026-12-10-pre", datetime(2026, 12, 10, 13, 30, tzinfo=TZ))
    assert ai_judge.is_stale("2026-12-10-pre", datetime(2026, 12, 10, 13, 31, tzinfo=TZ))
    assert ai_judge.is_stale("2026-12-10-mid", datetime(2026, 12, 11, 8, 0, tzinfo=TZ))
    assert not ai_judge.is_stale("2026-12-09-post", datetime(2026, 12, 13, 8, 0, tzinfo=TZ))   # 盤後的決策給下一個交易日，遇連假放寬
    assert ai_judge.is_stale("2026-12-09-post", datetime(2026, 12, 14, 8, 0, tzinfo=TZ))


# ---------------------------------------------------------------- 名額與準備金

def test_exposure_counts_real_first_and_skips_user_skipped():
    rst = real.load()
    real.buy(rst, "8046", "南電", "QSF", 100, 150.0, 1, 3.0, 0.216)
    ast = paper.load(ai_judge.LEDGER)
    ast["positions"] = [
        {"code": "8046", "name": "南電", "contract": "QSF", "mult": 100, "qty": 1, "entry": 150.0, "stop": 145.0, "r0": 5.0},   # 同一檔：實單優先
        {"code": "2368", "name": "金像電", "contract": "QXF", "mult": 100, "qty": 2, "entry": 200.0, "stop": 190.0, "r0": 10.0, "user_skipped": True},
        {"code": "2330", "name": "台積電", "contract": "CDF", "mult": 100, "qty": 1, "entry": 1000.0, "stop": 950.0, "r0": 50.0, "counter": True},
    ]
    ast["plan"] = [{"code": "3017", "name": "奇鋐", "mult": 100, "qty": 1, "ref": 500.0, "counter": False},
                   {"code": "2454", "name": "聯發科", "mult": 100, "qty": 1, "ref": 1200.0, "user_skipped": True}]
    exp = ai_judge.exposure(rst, ast, {}, paper.PARAMS)
    assert set(exp["held"]) == {"8046", "2330"} and exp["held"]["8046"]["src"] == "real"
    assert set(exp["pending"]) == {"3017"} and exp["n"] == 3 and exp["counter"] == 1
    assert exp["reserved"] == pytest.approx(sum(v["reserve"] for v in [*exp["held"].values(), *exp["pending"].values()]))


# ---------------------------------------------------------------- 決策包

def test_build_packet_candidate_sizing_and_rules():
    pk = post_packet()
    assert pk["id"] == f"{LAST_BAR}-post" and pk["applies"] == "下個交易日開盤" and pk["bar_date"] == LAST_BAR
    assert pk["market"]["ok"] is True and pk["account"]["slots_free"] == 3
    assert pk["rules"]["risk_pct"] == 0.02 and pk["rules"]["max_pos"] == 3 and pk["rules"]["atr_mult"] == 1.5
    c = pk["candidates"][0]
    assert c["code"] == "8046" and c["setup"] == "突破" and c["doable"] and "日線突破" in c["sources"]
    assert c["stop"] == pytest.approx(c["ref"] - 1.5 * c["atr"], abs=0.02)
    assert c["target"] == pytest.approx(c["ref"] + 2 * (c["ref"] - c["stop"]), abs=0.05)
    contract, mult, qty = bt.size(pk["account"]["equity"], c["ref"], c["ref"] - 1.5 * c["atr"], FUT["8046"], paper.PARAMS, 0.216, 0)
    assert c["sizing"]["contract"] == contract == "QSF" and c["sizing"]["qty"] == qty >= 1
    assert c["sizing"]["risk"] <= pk["account"]["risk_cap"]
    assert pk["decision"]["path"] == f"state/trade/ai_pending/{LAST_BAR}-post.json"


def test_build_packet_excludes_held_and_lists_positions():
    rst = real.load()
    real.buy(rst, "8046", "南電", "QSF", 100, 150.0, 1, 3.0, 0.216)
    pk = post_packet(real_st=rst)
    assert pk["candidates"] == [] and pk["account"]["slots_free"] == 2
    assert pk["positions"][0]["code"] == "8046" and pk["positions"][0]["source"] == "real" and pk["positions"][0]["stop"] == rst["positions"][0]["stop"]


def test_build_packet_unsizable_goes_to_blocked_list():
    rst = real.load()
    rst["equity"] = 20_000                       # 風險上限 400：一口停損虧損遠超過 → 算不出口數
    pk = post_packet(real_st=rst)
    assert pk["candidates"] == [] and pk["blocked"][0]["code"] == "8046" and "超過每筆上限" in pk["blocked"][0]["why"]


def test_build_packet_market_closed_has_no_candidates():
    pk = ai_judge.build_packet("mid", NOW, make_inp(market_open=False))
    assert pk["candidates"] == [] and pk["market_open_today"] is False


def test_build_packet_regime_and_pre_pool_sources():
    inp = make_inp(up=False, pool={"8046": ["昨晚候選池"]}, quality={"8046": 3},
                   notes=[{"kind": "領先名單", "title": "盤前領先名單", "codes": ["8046"]}],
                   overnight=("🌙 夜盤 +1%", "green"))
    pk = ai_judge.build_packet("pre", NOW, inp)
    assert pk["id"] == "2026-12-10-pre" and pk["applies"] == "今天開盤" and pk["market"]["ok"] is False
    assert pk["market"]["overnight"] == "🌙 夜盤 +1%" and pk["deadline"] == ai_judge.DEFAULTS["pre_deadline"]
    c = pk["candidates"][0]
    assert c["quality"] == 3 and "昨晚候選池" in c["sources"] and any("領先名單" in s for s in c["sources"])


def test_build_packet_mid_adds_live_breakout():
    class Q:                       # 只要 intraday.check／pace 用到的欄位
        def __init__(self, price):
            self.price, self.change_pct, self.volume_lots, self.open, self.high = price, 4.0, 50000.0, price * 0.99, price
            self.low, self.prev_close, self.time, self.code, self.name = price * 0.98, price / 1.04, "13:05:00", "2368", "金像電"
    lv = {"2368": {"hh20": 200.0, "ma60": 170.0, "atr": 4.0, "avg_lots": 10000.0, "ret20": 0.1}}
    inp = make_inp(codes=(), quotes={"2368": Q(210.0)}, levels=lv, frac=0.9, market_open=True)
    pk = ai_judge.build_packet("mid", datetime(2026, 12, 10, 13, 5, tzinfo=TZ), inp)
    c = {x["code"]: x for x in pk["candidates"]}["2368"]
    assert c["setup"] == "盤中突破" and c["live"] is True and c["ref"] == 210.0 and "盤中突破" in c["sources"]
    assert pk["applies"] == "收盤前（現價附近）" and pk["deadline"] == "13:20"


def test_pool_roundtrip_and_split(ai_on):
    pk = post_packet()
    ai_judge.save_pool(pk)
    pool = ai_judge.load_pool()
    assert "8046" in pool and "昨晚候選池" in pool["8046"]["sources"]
    src, quality = ai_judge.split_pool(pool)
    assert src["8046"][-1] == "昨晚候選池" and quality["8046"] == pool["8046"]["quality"]
    ai_judge.save_levels({"8046": {"hh20": 1.0}}, "2026-12-09")
    assert ai_judge.load_levels() == {"8046": {"hh20": 1.0}}
    ai_judge.save_levels({"8046": {"hh20": 1.0}}, "2026-11-01")                      # 太舊的關卡不用
    assert ai_judge.load_levels() == {}


# ---------------------------------------------------------------- 驗證：程式把關

def _candidate_qty(pk: dict, code: str = "8046") -> int:
    return {c["code"]: c for c in pk["candidates"]}[code]["sizing"]["qty"]


def test_validate_accepts_and_clamps_quantity(ai_on):
    pk = post_packet()
    qty = _candidate_qty(pk)
    res = ai_judge.validate(dec_of(enter(qty=99)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert len(res.accepted) == 1 and res.accepted[0]["qty"] == qty and any("調成" in n for n in res.notes)
    x = res.accepted[0]
    assert x["fill"] == "open" and x["decision"] == f"{LAST_BAR}-post" and x["counter"] is False and x["plan_date"] == LAST_BAR
    assert x["stop_est"] < x["ref"] < x["target_est"] and x["risk_est"] <= pk["account"]["risk_cap"] + 1e-6
    res = ai_judge.validate(dec_of(enter(qty=1)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert res.accepted[0]["qty"] == 1                                               # Claude 想少做就照它的


def test_validate_rejects_outside_candidates_and_bad_levels(ai_on):
    pk = post_packet()
    ref = pk["candidates"][0]["ref"]
    res = ai_judge.validate(dec_of(enter("2330"), enter(max_entry=ref - 1), enter(contract="std")), pk, real.load(),
                            paper.load(ai_judge.LEDGER), ai_on)
    assert res.accepted == [] and len(res.rejected) == 3
    why = [r["why"] for r in res.rejected]
    assert "候選" in why[0]                                                           # 不在決策包裡：只能從候選挑
    assert "不追高價" in why[1]                                                       # 不追高價低於參考價
    assert "算不出 1 口" in why[2]                                                    # 指定一般契約：一口停損虧損超過 2%
    ok = ai_judge.validate(dec_of(enter(max_entry=ref)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert len(ok.accepted) == 1 and ok.accepted[0]["max_entry"] == ref


def test_validate_rejects_held_disposition_and_full_slots(ai_on):
    pk = post_packet()
    rst = real.load()
    real.buy(rst, "8046", "南電", "QSF", 100, 150.0, 1, 3.0, 0.216)                  # 決策包之後才成交的實單
    res = ai_judge.validate(dec_of(enter()), pk, rst, paper.load(ai_judge.LEDGER), ai_on)
    assert not res.accepted and "已持有" in res.rejected[0]["why"]
    pk_d = post_packet(alerts={"8046": ["處置股：分盤交易"]})
    res = ai_judge.validate(dec_of(enter()), pk_d, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert not res.accepted and "處置" in res.rejected[0]["why"]
    ast = paper.load(ai_judge.LEDGER)
    ast["plan"] = [{"code": c, "name": c, "mult": 100, "qty": 1, "ref": 100.0} for c in ("1101", "1102", "1216")]
    res = ai_judge.validate(dec_of(enter()), pk, real.load(), ast, ai_on)
    assert not res.accepted and "已滿" in res.rejected[0]["why"]


def test_validate_counter_regime_limit(ai_on):
    pk = post_packet(codes=("8046", "2368"), up=False)
    assert pk["market"]["ok"] is False and len(pk["candidates"]) == 2
    res = ai_judge.validate(dec_of(enter("8046"), enter("2368")), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert [x["code"] for x in res.accepted] == ["8046"] and res.accepted[0]["counter"] is True
    assert "逆大盤名額已用完" in res.rejected[0]["why"] and res.rejected[0]["code"] == "2368"
    assert "逆大盤" in ai_judge.format_message(pk, dec_of(enter("8046")), ai_judge.validate(
        dec_of(enter("8046")), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on), ai_on)
    ai_on["counter_regime_max"] = 2
    res = ai_judge.validate(dec_of(enter("8046"), enter("2368")), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert len(res.accepted) == 2


def test_validate_replace_cancel_wait_skip(ai_on):
    pk = post_packet()
    ast = paper.load(ai_judge.LEDGER)
    res = ai_judge.validate(dec_of(enter(qty=1)), pk, real.load(), ast, ai_on)
    ai_judge.apply(ast, res, pk, dec_of(enter(qty=1)), POST)
    assert [x["code"] for x in ast["plan"]] == ["8046"] and ast["plan"][0]["qty"] == 1
    # 同一檔再次進場＝更新計劃，不占第二個名額
    res2 = ai_judge.validate(dec_of(enter(qty=2)), pk, real.load(), ast, ai_on)
    ai_judge.apply(ast, res2, pk, dec_of(enter(qty=2)), POST)
    assert len(ast["plan"]) == 1 and ast["plan"][0]["qty"] == min(2, _candidate_qty(pk))
    # 取消：沒有計劃可取消會說明
    d = dec_of({"code": "8046", "action": "cancel", "reason": "盤前跳空"}, {"code": "2368", "action": "cancel"},
               {"code": "3017", "action": "wait", "reason": "等回測"}, {"code": "2330", "action": "skip"})
    res3 = ai_judge.validate(d, pk, real.load(), ast, ai_on)
    ai_judge.apply(ast, res3, pk, d, POST)
    assert ast["plan"] == [] and [r["code"] for r in res3.cancels] == ["8046"] and any("沒有等開盤的計劃" in n for n in res3.notes)
    assert [r["code"] for r in res3.waits] == ["3017"] and [r["code"] for r in res3.skips] == ["2330"]
    assert {x["action"] for x in ast["decisions"]} >= {"enter", "cancel", "wait", "skip"}


def test_mark_late_voids_open_entries_after_deadline(ai_on):
    pre = ai_judge.build_packet("pre", NOW, make_inp())
    res = ai_judge.validate(dec_of(enter(), id="2026-12-10-pre"), pre, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert res.accepted
    ai_judge.mark_late(res, dec_of(enter(), id="2026-12-10-pre"), datetime(2026, 12, 10, 8, 50, tzinfo=TZ), ai_on)
    assert res.accepted and not res.late                                              # 期限內不動
    ai_judge.mark_late(res, dec_of(enter(), id="2026-12-10-pre"), datetime(2026, 12, 10, 9, 30, tzinfo=TZ), ai_on)
    assert not res.accepted and "09:30" in res.late and res.rejected[0]["why"].startswith("盤前判斷太晚")
    text = ai_judge.format_message(pre, dec_of(enter(), id="2026-12-10-pre"), res, ai_on)
    assert "結論：09:30 才收到" in text and "今天進" not in text
    res2 = ai_judge.Result(accepted=[{"code": "8046", "name": "南電", "reason": ""}])  # 收盤前的決策、別天的決策不受影響
    ai_judge.mark_late(res2, dec_of(id="2026-12-10-mid"), datetime(2026, 12, 10, 13, 10, tzinfo=TZ), ai_on)
    ai_judge.mark_late(res2, dec_of(id="2026-12-09-pre"), datetime(2026, 12, 10, 9, 40, tzinfo=TZ), ai_on)
    assert res2.accepted and not res2.late


# ---------------------------------------------------------------- 推播文字

def test_format_message_pre_always_pushes_and_others_only_with_entries(ai_on):
    pre = ai_judge.build_packet("pre", NOW, make_inp(overnight=("🌙 開盤前環境\n夜盤 +0.5%", "green")))
    d = dec_of(id="2026-12-10-pre", summary="大盤偏多但沒有好位置")
    text = ai_judge.format_message(pre, d, ai_judge.Result(), ai_on)
    assert "盤前" in text and "結論：今天不進場" in text and "大盤偏多但沒有好位置" in text and "持倉：無" in text
    mid = ai_judge.build_packet("mid", NOW, make_inp(market_open=True))
    assert ai_judge.format_message(mid, dec_of(id="2026-12-10-mid"), ai_judge.Result(), ai_on) is None
    post = post_packet()
    res = ai_judge.validate(dec_of(enter(reason="突破帶量、題材撐腰")), post, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    text = ai_judge.format_message(post, dec_of(enter()), res, ai_on)
    assert "🟢 進場｜小型南電（8046）QSF" in text and "明天開盤的計劃" in text and "沒進 名稱" in text
    assert "理由：突破帶量、題材撐腰" in text and "停損約" in text and "最大虧損約" in text


# ---------------------------------------------------------------- 讀 AI 分支（只讀 git 物件）

CP = subprocess.CompletedProcess


def fake_git(files: dict | None = None, shallow: str = "true", fetch_rc: int = 0):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[1] == "rev-parse":
            return CP(cmd, 0, shallow + "\n", "")
        if cmd[1] == "fetch":
            return CP(cmd, fetch_rc, "", "fatal: couldn't find remote ref" if fetch_rc else "")
        if cmd[1] == "ls-tree":
            return CP(cmd, 0, "\n".join(files or {}) + "\n", "")
        if cmd[1] == "show":
            return CP(cmd, 0, (files or {})[cmd[2].split(":", 1)[1]], "")
        raise AssertionError(cmd)
    return run, calls


def test_fetch_pending_reads_only_recent_decision_files():
    d = "state/trade/ai_pending"
    files = {f"{d}/2026-12-10-pre.json": "A", f"{d}/2026-12-09-post.json": "B", f"{d}/2026-11-20-pre.json": "OLD",
             f"{d}/README.md": "x", f"{d}/2026-12-10-noon.json": "y"}
    run, calls = fake_git(files)
    out = ai_judge.fetch_pending("claude/trade-ai-decisions", d, runner=run, now=NOW)
    assert out == {f"{d}/2026-12-10-pre.json": "A", f"{d}/2026-12-09-post.json": "B"}
    fetch = next(c for c in calls if c[1] == "fetch")
    assert fetch[-2:] == ["origin", "claude/trade-ai-decisions"] and "--depth=1" in fetch       # 淺 clone 只抓最新一個提交
    assert not any(c[1] in ("checkout", "merge", "pull", "reset") for c in calls)             # 不動工作樹
    run, calls = fake_git(files, shallow="false")
    ai_judge.fetch_pending("b", d, runner=run, now=NOW)
    assert "--depth=1" not in next(c for c in calls if c[1] == "fetch")


def test_fetch_pending_branch_missing_or_git_broken_returns_empty():
    run, _ = fake_git(fetch_rc=128)
    assert ai_judge.fetch_pending("b", "d", runner=run, now=NOW) == {}

    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    assert ai_judge.fetch_pending("b", "d", runner=boom, now=NOW) == {}


# ---------------------------------------------------------------- 發布：驗證 → 推播 → 記進 AI 帳

def _publish(files, now=NOW, send=None):
    sent = []
    out = ai_judge.publish_files(files, now, send=send or (lambda t: sent.append(t) or True), cfg=ai_judge.settings())
    return out, sent


def _decision_file(*items, id=f"{LAST_BAR}-post", rev=1, summary="測試") -> dict:
    return {f"state/trade/ai_pending/{id}.json": json.dumps({"id": id, "rev": rev, "summary": summary, "decisions": list(items)})}


def test_publish_files_records_plan_once_and_honours_rev(ai_on):
    ai_judge.save_packet(post_packet())
    out, sent = _publish(_decision_file(enter(qty=1)))
    assert len(sent) == 1 and "進場" in sent[0] and out == sent
    ast = paper.load(ai_judge.LEDGER)
    assert [x["code"] for x in ast["plan"]] == ["8046"] and ast["plan"][0]["fill"] == "open"
    out, sent = _publish(_decision_file(enter(qty=1)))                                 # 同一版不重複處理
    assert out == [] and sent == []
    out, sent = _publish(_decision_file(enter(qty=1), rev=2))                           # 修訂版重新處理（同一檔＝更新計劃）
    assert len(sent) == 1 and len(paper.load(ai_judge.LEDGER)["plan"]) == 1
    out, sent = _publish(_decision_file({"code": "8046", "action": "cancel", "reason": "改變主意"}, rev=3))
    assert len(sent) == 1 and "取消先前的計劃" in sent[0] and paper.load(ai_judge.LEDGER)["plan"] == []


def test_publish_files_retries_when_send_fails(ai_on):
    ai_judge.save_packet(post_packet())
    calls = []

    def flaky(text):
        calls.append(text)
        return len(calls) > 1                 # 第一次送失敗

    out, _ = _publish(_decision_file(enter(qty=1)), send=flaky)
    assert out == [] and paper.load(ai_judge.LEDGER)["plan"] == []                     # 沒送到＝沒記帳、沒標已處理
    out, _ = _publish(_decision_file(enter(qty=1)), send=flaky)
    assert len(out) == 1 and len(paper.load(ai_judge.LEDGER)["plan"]) == 1 and len(calls) == 2


def test_publish_files_skips_stale_missing_packet_and_bad_files(ai_on):
    out, sent = _publish(_decision_file(enter()))                                       # 找不到決策包
    assert out == [] and sent == []
    ai_judge.save_packet(post_packet())
    old = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)
    out, sent = _publish(_decision_file(enter(), rev=5), now=old)                       # 過時
    assert sent == [] and paper.load(ai_judge.LEDGER)["plan"] == []
    bad = {"state/trade/ai_pending/2026-12-09-post.json": "{壞掉"}
    out, sent = _publish(bad)
    assert out == [] and sent == []
    processed = json.loads(ai_judge.PROCESSED_PATH.read_text(encoding="utf-8"))
    assert any(k.startswith("bad:") for k in processed)                                 # 壞檔記一筆，不會每輪都警告


def test_publish_files_late_pre_decision_is_voided(ai_on):
    ai_judge.save_packet(ai_judge.build_packet("pre", NOW, make_inp()))
    out, sent = _publish(_decision_file(enter(), id="2026-12-10-pre"), now=datetime(2026, 12, 10, 9, 40, tzinfo=TZ))
    assert len(sent) == 1 and "09:40 才收到" in sent[0] and "作廢" in sent[0]
    assert paper.load(ai_judge.LEDGER)["plan"] == []


def test_run_publish_disabled_does_nothing(monkeypatch):
    called = []
    assert ai_judge.run_publish(NOW, fetch=lambda *a: called.append(a) or {}) == [] and called == []


def test_run_publish_enabled_uses_branch_and_dir(ai_on):
    ai_judge.save_packet(post_packet())
    seen = []
    out = ai_judge.run_publish(NOW, send=lambda t: True,
                               fetch=lambda b, d: seen.append((b, d)) or _decision_file(enter(qty=1)))
    assert seen == [("claude/trade-ai-decisions", "state/trade/ai_pending")] and len(out) == 1


# ---------------------------------------------------------------- 盤前結論逾時提醒

def test_deadline_notice(ai_on):
    sent = []
    send = lambda t: sent.append(t) or True
    assert ai_judge.deadline_notice(datetime(2026, 12, 10, 9, 0, tzinfo=TZ), send) is None          # 還沒到期限
    assert ai_judge.deadline_notice(datetime(2026, 12, 12, 9, 30, tzinfo=TZ), send) is None         # 週六
    assert ai_judge.deadline_notice(datetime(2026, 12, 10, 9, 30, tzinfo=TZ), send, is_open=lambda: False) is None   # 休市不提醒
    assert ai_judge.deadline_notice(datetime(2026, 12, 10, 9, 40, tzinfo=TZ), send) is None         # 休市記下來了，今天不再問
    sent.clear()
    day2 = datetime(2026, 12, 11, 9, 30, tzinfo=TZ)
    txt = ai_judge.deadline_notice(day2, send, is_open=lambda: True)
    assert txt and "還沒有結論" in txt and "今天先不要依 AI 進場" in txt and len(sent) == 1
    assert ai_judge.deadline_notice(day2, send) is None and len(sent) == 1                          # 一天一次
    ai_on["enabled"] = False
    assert ai_judge.deadline_notice(datetime(2026, 12, 14, 9, 30, tzinfo=TZ), send) is None


def test_deadline_notice_skipped_when_conclusion_arrived(ai_on):
    ai_judge.save_packet(ai_judge.build_packet("pre", NOW, make_inp()))
    _publish(_decision_file(id="2026-12-10-pre", summary="今天不進場"), now=datetime(2026, 12, 10, 8, 50, tzinfo=TZ))
    assert ai_judge.deadline_notice(datetime(2026, 12, 10, 9, 30, tzinfo=TZ), lambda t: True) is None


def test_deadline_notice_send_failure_retries(ai_on):
    calls = []
    send = lambda t: calls.append(t) or len(calls) > 1
    now = datetime(2026, 12, 10, 9, 30, tzinfo=TZ)
    assert ai_judge.deadline_notice(now, send) is None
    assert ai_judge.deadline_notice(now, send) is not None and len(calls) == 2


# ---------------------------------------------------------------- AI 模擬帳

def _plan_from_packet(qty: int | None = None, **item_kw) -> dict:
    pk = post_packet()
    d = dec_of(enter(**({"qty": qty} if qty else {}), **item_kw))
    ast = paper.load(ai_judge.LEDGER)
    res = ai_judge.validate(d, pk, real.load(), ast, ai_judge.settings())
    ai_judge.apply(ast, res, pk, d, POST)
    paper.save(ast, ai_judge.LEDGER)
    return ast["plan"][0]


def test_ledger_fills_at_open_with_ai_quantity(ai_on):
    plan = _plan_from_packet(qty=1)
    d1 = add_bar(bars(), "2026-12-10", o=170.0, h=173.0, low=169.0, c=172.0)
    events = ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    st = paper.load(ai_judge.LEDGER)
    pos = st["positions"][0]
    assert pos["qty"] == 1 and pos["entry"] == 170.0 and pos["src"] == "AI" and pos["contract"] == plan["contract"]
    assert pos["stop"] == pytest.approx(170.0 - 1.5 * plan["atr"]) and pos["r0"] == pytest.approx(1.5 * plan["atr"])
    assert st["plan"] == [] and st["last_date"] == "2026-12-10" and any("AI 帳進場" in e for e in events)
    assert ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10") == []   # 同一天不重算


def test_ledger_skips_when_open_above_max_entry_or_expired(ai_on):
    plan = _plan_from_packet(qty=1, max_entry=None)
    st = paper.load(ai_judge.LEDGER)
    st["plan"][0]["max_entry"] = plan["ref"] + 1.0
    paper.save(st, ai_judge.LEDGER)
    d1 = add_bar(bars(), "2026-12-10", o=plan["ref"] + 5, h=plan["ref"] + 8, low=plan["ref"] + 3, c=plan["ref"] + 6)
    events = ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    assert paper.load(ai_judge.LEDGER)["positions"] == [] and any("不追高價" in e for e in events)
    # 計劃放太久沒成交就丟掉
    st = paper.load(ai_judge.LEDGER)
    st["last_date"] = None
    st["plan"] = [{**plan, "plan_date": "2026-12-01"}]
    paper.save(st, ai_judge.LEDGER)
    events = ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    assert any("超過" in e for e in events) and paper.load(ai_judge.LEDGER)["positions"] == []


def test_ledger_close_fill_only_on_plan_day(ai_on):
    plan = _plan_from_packet(qty=1)
    base = {**plan, "fill": "close", "plan_date": "2026-12-10"}
    st = paper.load(ai_judge.LEDGER)
    st["plan"] = [base]
    paper.save(st, ai_judge.LEDGER)
    d1 = add_bar(bars(), "2026-12-10", o=170.0, h=175.0, low=168.0, c=174.0)
    ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    pos = paper.load(ai_judge.LEDGER)["positions"][0]
    assert pos["entry"] == 174.0 and pos["days"] == 0                                   # 用當天收盤價成交，隔天起才算停損與出場
    # 隔天才結算到的收盤前計劃已過期
    st = paper.load(ai_judge.LEDGER)
    st.update(positions=[], plan=[base], last_date=None)
    paper.save(st, ai_judge.LEDGER)
    d2 = add_bar(d1, "2026-12-11", o=175.0, h=176.0, low=174.0, c=175.0)
    events = ai_judge.settle_ledger(pd.Timestamp("2026-12-11"), {"8046": bt.prepare(d2, paper.PARAMS)}, RATES, "2026-12-11")
    assert paper.load(ai_judge.LEDGER)["positions"] == [] and any("已過期" in e for e in events)


def test_ledger_exits_follow_strategy_b_and_skip_flag_is_kept(ai_on):
    plan = _plan_from_packet(qty=1)
    st = paper.load(ai_judge.LEDGER)
    st["plan"][0]["user_skipped"] = True
    paper.save(st, ai_judge.LEDGER)
    d1 = add_bar(bars(), "2026-12-10", o=170.0, h=171.0, low=169.0, c=170.5)
    ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    pos = paper.load(ai_judge.LEDGER)["positions"][0]
    assert pos["user_skipped"] is True                                                  # 你說沒進：AI 帳照記，但不再提醒
    stop = pos["stop"]
    d2 = add_bar(d1, "2026-12-11", o=stop + 1, h=stop + 2, low=stop - 1, c=stop - 0.5)
    events = ai_judge.settle_ledger(pd.Timestamp("2026-12-11"), {"8046": bt.prepare(d2, paper.PARAMS)}, RATES, "2026-12-11")
    st = paper.load(ai_judge.LEDGER)
    assert st["positions"] == [] and st["closed"][0]["reason"] == "停損" and st["closed"][0]["pnl"] < 0
    assert any("模擬出場" in e for e in events) and plan["code"] == st["closed"][0]["code"]
    section = ai_judge.ledger_section(events, pd.Timestamp("2026-12-11"), {"8046": bt.prepare(d2, paper.PARAMS)})
    assert section.startswith("🤖 AI 模擬帳（試行，和 B 對照）") and "已平倉 1" in section


def test_skip_marks_ledger_and_frees_slot(ai_on):
    _plan_from_packet(qty=1)
    st = paper.load(ai_judge.LEDGER)
    assert ai_judge.exposure(real.load(), st, RATES)["n"] == 1
    assert ai_judge.skip(st, "8046") == 1 and ai_judge.skip(st, "8046") == 0 and ai_judge.skip(st, "9999") == 0
    assert ai_judge.exposure(real.load(), st, RATES)["n"] == 0


# ---------------------------------------------------------------- 盤中停損／停利提醒

def quote(code: str, price: float, open_: float | None = None) -> Quote:
    return Quote(code=code, name=code, market="tse", price=price, prev_close=price, open=open_, high=price, low=price,
                 volume_lots=1000.0, time="10:00:00", date="20261210")


def pos(code="8046", name="南電", qty=1, entry=100.0, stop=94.0, mult=100, contract="QSF", **kw) -> dict:
    return {"code": code, "name": name, "contract": contract, "mult": mult, "qty": qty, "entry": entry, "stop": stop,
            "r0": entry - stop, "half_done": False, **kw}


def at(s: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-10T{s}").replace(tzinfo=TZ)


def test_exit_rows_priority_and_filters():
    rst = {"positions": [pos(), pos("2368", "金像電", qty=0)]}
    ast = {"positions": [pos(entry=99.0, stop=90.0),                                       # 同一檔：實單優先
                         pos("2330", "台積電", contract="CDF", mult=2000, entry=1000.0, stop=950.0),
                         pos("3017", "奇鋐", user_skipped=True)],
           "plan": [{"code": "1101", "name": "台泥", "contract": "QCF", "mult": 100, "qty": 1, "atr": 2.0, "max_entry": 40.0, "fill": "open"},
                    {"code": "1102", "name": "亞泥", "contract": "QDF", "mult": 100, "qty": 1, "atr": 2.0, "max_entry": 30.0, "fill": "open"},
                    {"code": "1216", "name": "統一", "contract": "QUF", "mult": 100, "qty": 1, "atr": 2.0, "fill": "close"},
                    {"code": "2002", "name": "中鋼", "contract": "QSF", "mult": 100, "qty": 1, "atr": 2.0, "user_skipped": True}]}
    quotes = {"1101": quote("1101", 38.0, open_=37.0), "1102": quote("1102", 38.0, open_=36.0), "1216": quote("1216", 60.0, open_=60.0),
              "2002": quote("2002", 20.0, open_=20.0)}
    rows = {r["code"]: r for r in exit_watch.rows(rst, ast, quotes)}
    assert set(rows) == {"8046", "2330", "1101"}
    assert rows["8046"]["src"] == "real" and rows["8046"]["entry"] == 100.0
    assert rows["2330"]["src"] == "ai"
    plan = rows["1101"]
    assert plan["src"] == "plan" and plan["entry"] == 37.0 and plan["stop"] == pytest.approx(37.0 - 1.5 * 2.0) and plan["r0"] == pytest.approx(3.0)
    assert set(exit_watch.tracked_codes(rst, ast)) == {"8046", "2330", "1101", "1102"}      # 要抓報價的代號（計劃開盤前也先抓）


def test_exit_stop_needs_two_rounds_and_is_deduped(tmp_path):
    w = exit_watch.ExitWatch("2026-12-10", path=tmp_path / "x.json")
    rs = exit_watch.rows({"positions": [pos()]}, {}, {})
    sent = []
    assert w.run(rs, {"8046": quote("8046", 93.5)}, at("09:30:00"), lambda t: sent.append(t) or True) == 0     # 第一次看到：先等
    assert w.run(rs, {"8046": quote("8046", 95.0)}, at("09:30:10"), lambda t: sent.append(t) or True) == 0     # 怪報價消失：重新計時
    assert w.run(rs, {"8046": quote("8046", 93.0)}, at("09:30:20"), lambda t: sent.append(t) or True) == 0
    assert w.run(rs, {"8046": quote("8046", 92.8)}, at("09:30:40"), lambda t: sent.append(t) or True) == 1
    assert len(sent) == 1 and sent[0].startswith("🔴 停損 09:30")
    assert "南電" in sent[0] and "94.00" in sent[0] and "賣 南電 價位 1口" in sent[0] and "AI" not in sent[0]      # 實單：不加「AI 進場」註記
    for hhmmss in ("09:31:30", "09:32:00", "09:40:00"):                                                        # 同一天同一關卡只推一次（確認時間過了也不再推）
        assert w.run(rs, {"8046": quote("8046", 90.0)}, at(hhmmss), lambda t: sent.append(t) or True) == 0
    assert len(sent) == 1
    again = exit_watch.ExitWatch.load("2026-12-10")
    assert again.path is None and json.loads((tmp_path / "x.json").read_text())["sent"] == w.sent


def test_exit_state_persists_and_resets_per_day():
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    rs = exit_watch.rows({"positions": [pos()]}, {}, {})
    assert w.run(rs, {"8046": quote("8046", 90.0)}, at("10:00:00"), lambda t: True) == 1
    again = exit_watch.ExitWatch.load("2026-12-10")
    assert "2026-12-10:8046:stop" in again.sent                                                  # 重啟後不重推
    again.confirm_sec = 0
    assert again.run(rs, {"8046": quote("8046", 80.0)}, at("10:05:00"), lambda t: True) == 0
    assert exit_watch.ExitWatch.load("2026-12-11").sent == {}                                  # 隔天重新開始


def test_exit_send_failure_is_retried_after_a_minute():
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0, retry_sec=60)
    rs = exit_watch.rows({"positions": [pos()]}, {}, {})
    results = iter([False, True])
    sent = []
    send = lambda t: sent.append(t) or next(results)
    q = {"8046": quote("8046", 90.0)}
    assert w.run(rs, q, at("10:00:00"), send) == 0 and w.sent == {}                           # 送失敗不算推過
    assert w.run(rs, q, at("10:00:30"), send) == 0 and len(sent) == 1                         # 重試間隔內不連發
    assert w.run(rs, q, at("10:01:05"), send) == 1 and len(sent) == 2 and w.sent


def test_exit_target_alert_half_and_one_lot_breakeven():
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    sent = []
    send = lambda t: sent.append(t) or True
    two = exit_watch.rows({"positions": [pos(qty=2)]}, {}, {})
    assert w.run(two, {"8046": quote("8046", 112.0)}, at("10:00:00"), send) == 1             # +2R ＝ 100 + 2×6 = 112
    assert "🎯 停利" in sent[0] and "建議先出 1 口" in sent[0] and "停損移到成本 100.00" in sent[0] and w.be == {}
    sent.clear()
    w2 = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    one = exit_watch.rows({"positions": [pos(qty=1)]}, {}, {})
    assert w2.run(one, {"8046": quote("8046", 113.0)}, at("10:00:00"), send) == 1
    assert "只有 1 口不分批" in sent[0] and w2.be                                                # 1 口：記下停損已移到成本
    sent.clear()
    later = exit_watch.ExitWatch.load("2026-12-11")                                            # 隔天：停損變成成本價，跌回成本要提醒保本出場
    later.confirm_sec = 0
    rs = exit_watch.rows({"positions": [pos(qty=1)]}, {}, {}, be=later.be)
    assert rs[0]["half_done"] is True and rs[0]["stop"] == 100.0
    w3 = exit_watch.ExitWatch("2026-12-11", be=later.be, confirm_sec=0)
    assert w3.run(rs, {"8046": quote("8046", 99.9)}, datetime(2026, 12, 11, 10, 0, tzinfo=TZ), send) == 1
    assert sent[0].startswith("🔴 保本出場") and "+2R 已到過" in sent[0]
    assert w3.run(rs, {"8046": quote("8046", 120.0)}, datetime(2026, 12, 11, 10, 5, tzinfo=TZ), send) == 0   # 已出一半／移停損後不再喊 +2R


def test_exit_be_entries_expire():
    w = exit_watch.ExitWatch("2026-12-10", be={"QSF|100.0000": "2026-12-10"}, confirm_sec=0)
    w.save()
    assert exit_watch.ExitWatch.load("2026-12-12").be == {"QSF|100.0000": "2026-12-10"}
    assert exit_watch.ExitWatch.load("2027-03-01").be == {}


def test_exit_ai_position_and_plan_text_tags():
    ast = {"positions": [pos(entry=100.0, stop=94.0)],
           "plan": [{"code": "1101", "name": "台泥", "contract": "QCF", "mult": 100, "qty": 1, "atr": 2.0, "fill": "open"}]}
    rs = exit_watch.rows({"positions": []}, ast, {"1101": quote("1101", 37.0, open_=40.0)})
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    due = w.check(rs, {"8046": quote("8046", 90.0), "1101": quote("1101", 36.9, open_=40.0)}, at("10:00:00"))
    texts = {a["key"].split(":")[1]: a["text"] for a in due}
    assert set(texts) == {"8046", "1101"}
    assert "沒進 南電" in texts["8046"] and "AI 進場追蹤" in texts["8046"]
    assert "沒進 台泥" in texts["1101"] and "今天開盤價 40.00" in texts["1101"] and "停損" in texts["1101"]


def test_exit_refresh_reads_git_objects_only():
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        if cmd[1] == "fetch":
            return CP(cmd, 0, "", "")
        path = cmd[2].split(":", 1)[1]
        if path.endswith("real.json"):
            return CP(cmd, 0, json.dumps({"positions": [pos()]}), "")
        return CP(cmd, 0, "{壞掉", "")
    out = exit_watch.refresh(runner=run, ref="main")
    assert list(out) == ["state/trade/real.json"] and out["state/trade/real.json"]["positions"][0]["code"] == "8046"
    assert seen[0][:4] == ["git", "fetch", "-q", "origin"] and seen[0][-1] == "main"
    assert all(c[1] in ("fetch", "show") for c in seen)                                        # 不 checkout、不 merge
    assert exit_watch.refresh(runner=lambda c, **k: CP(c, 1, "", "err"), ref="main") is None

    def boom(cmd, **kw):
        raise OSError("no git")
    assert exit_watch.refresh(runner=boom, ref="main") is None


# ---------------------------------------------------------------- 「沒進」指令與 cli 接線

def test_parse_skip_command_does_not_hijack_fills():
    assert real.parse("沒進 亞泥") == {"cmd": "skip", "query": "亞泥"}
    assert real.parse("沒買 聚陽") == {"cmd": "skip", "query": "聚陽"}
    assert real.parse("沒有進：金像電") == {"cmd": "skip", "query": "金像電"}
    assert real.parse("亞泥 35.7 1口")["cmd"] == "fill" and real.parse("買 DYF 35.7 2口")["side"] == "buy"
    assert real.parse("沒進") is None


def _listings():
    return {"8046": {"name": "南電", "market": "tse"}, "2368": {"name": "金像電", "market": "tse"}}


def test_cli_trade_skip(ai_on):
    rst = real.load()
    assert "找不到" in cli._trade_skip("不存在", rst, _listings(), FUT)
    ai_on["enabled"] = False
    assert "沒有開啟" in cli._trade_skip("南電", rst, _listings(), FUT)
    ai_on["enabled"] = True
    assert "AI 帳上沒有" in cli._trade_skip("南電", rst, _listings(), FUT)
    _plan_from_packet(qty=1)
    msg = cli._trade_skip("南電", rst, _listings(), FUT)
    assert "你沒進場" in msg and paper.load(ai_judge.LEDGER)["plan"][0]["user_skipped"] is True
    assert "AI 帳上沒有" in cli._trade_skip("南電", rst, _listings(), FUT)                    # 重複回覆不會再算一次
    real.buy(rst, "2368", "金像電", "QXF", 100, 200.0, 1, 4.0, 0.216)
    assert "取消 金像電" in cli._trade_skip("金像電", rst, _listings(), FUT)                  # 實單要用「取消」刪


def test_cli_ai_cycle_does_nothing_when_disabled(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    monkeypatch.setattr(ai_judge, "run_publish", lambda *a, **k: pytest.fail("功能關閉時不該讀 AI 分支"))
    monkeypatch.setattr(cli, "_ai_slot_packet", lambda *a, **k: pytest.fail("功能關閉時不該產生決策包"))
    cli._trade_ai_cycle(at("08:30:00"), {}, lambda k: None)


def test_cli_ai_cycle_windows(ai_on, monkeypatch):
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    events = []
    monkeypatch.setattr(ai_judge, "run_publish", lambda now, **k: events.append("publish") or [])
    monkeypatch.setattr(ai_judge, "deadline_notice", lambda now, **k: events.append("notice"))
    monkeypatch.setattr(cli, "_ai_slot_packet", lambda slot, now: events.append(slot) or {})
    marks = []

    def mark(k):
        marks.append(k)
    done: dict = {}
    cli._trade_ai_cycle(at("08:10:00"), done, mark)                                             # 還沒到 pre_at
    assert events == ["publish", "notice"] and marks == []
    events.clear()
    cli._trade_ai_cycle(at("08:35:00"), done, mark)
    assert events == ["publish", "pre", "notice"] and marks == ["ai_pre"]
    events.clear(), marks.clear()
    cli._trade_ai_cycle(at("08:40:00"), {"ai_pre": "2026-12-10"}, mark)                         # 今天做過了
    assert events == ["publish", "notice"]
    events.clear()
    cli._trade_ai_cycle(at("09:20:00"), {}, mark)                                               # 過了 pre_deadline：不再產生盤前決策包
    assert events == ["publish", "notice"]
    events.clear()
    cli._trade_ai_cycle(at("13:10:00"), {}, mark)
    assert events == ["publish", "mid", "notice"] and marks == ["ai_mid"]
    events.clear(), marks.clear()
    cli._trade_ai_cycle(at("08:35:00"), {}, mark, force="mid")                                  # 手動指定：照做、不記「今天做過了」
    assert events == ["publish", "mid"] and marks == []
    events.clear()
    cli._trade_ai_cycle(datetime(2026, 12, 12, 8, 35, tzinfo=TZ), {}, mark)                     # 週六：只讀決策，不產生決策包也不提醒
    assert events == ["publish"]


def test_cli_ai_cycle_failures_do_not_propagate(ai_on, monkeypatch):
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    for name in ("run_publish", "deadline_notice"):
        monkeypatch.setattr(ai_judge, name, lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(cli, "_ai_slot_packet", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    marks = []
    cli._trade_ai_cycle(at("08:35:00"), {}, marks.append)
    assert marks == []                                                                          # 失敗不記「做過了」，下一輪再試


def test_cli_ai_context_uses_config_without_network():
    ctx = cli._ai_context("2026-12-10")
    assert set(ctx) == {"themes_of", "research_of", "events_of", "hurt_of", "events_today"}
    assert ctx["themes_of"] and all(isinstance(v, list) for v in ctx["themes_of"].values())


def test_cli_exit_watch_setup_and_check(ai_on, monkeypatch):
    monkeypatch.delenv("TELEGRAM_TRADE_BOT_TOKEN", raising=False)
    assert cli._exit_watch_setup() is None                                                      # 沒有進出場機器人
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    ai_on["exit_alerts"] = False
    assert cli._exit_watch_setup() is None
    ai_on["exit_alerts"] = True
    rst = real.load()
    real.buy(rst, "8046", "南電", "QSF", 100, 100.0, 1, 4.0, 0.216)
    real.save(rst)
    ew = cli._exit_watch_setup()
    assert ew and exit_watch.tracked_codes(ew["real"], ew["ai"]) == ["8046"]
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    monkeypatch.setattr(exit_watch, "refresh", lambda *a, **k: {
        "state/trade/real.json": {"positions": [pos(), pos("2368", "金像電", contract="QXF", entry=200.0, stop=190.0)]}})
    ew["last"] = -1e9                                                                           # 立刻重讀最新持倉
    ew["watch"].confirm_sec = 0
    codes: list[str] = ["8046"]
    cli._exit_watch_check(ew, {"8046": quote("8046", 90.0)}, codes, at("10:00:00"))
    assert codes == ["8046", "2368"]                                                            # 新出現的持倉加進要抓報價的清單
    assert len(sent) == 1 and sent[0][0] == "trade" and "停損" in sent[0][1]


# ---------------------------------------------------------------- cli 接線：決策包的資料從哪來（網路函式換成合成資料）

def _wire_network(monkeypatch, with_today_bar: bool = False):
    codes = ["8046", "2368"]

    def hist(want, listings, range_="3mo"):
        out = {}
        for c in want:
            df = bars(base=100 + 7 * codes.index(c))
            out[c] = add_bar(df, "2026-12-10", 190.0, 195.0, 189.0, 194.0) if with_today_bar else df
        return out
    idx = index_frame()
    monkeypatch.setattr(cli, "now_tw", lambda: NOW)
    monkeypatch.setattr(cli, "_listings", _listings)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: FUT)
    monkeypatch.setattr(cli, "_yahoo_histories", hist)
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y": (add_bar(idx, "2026-12-10", 18000, 18100, 17900, 18050)
                                                                           if with_today_bar else idx, None))
    monkeypatch.setattr(cli, "_margin_rates", lambda: RATES)
    monkeypatch.setattr(cli.overnight, "build", lambda *a, **k: ("🌙 開盤前環境：夜盤 +0.5%", "green"))


def test_cli_pre_packet_uses_pool_notes_and_trims_today_bar(ai_on, monkeypatch):
    _wire_network(monkeypatch, with_today_bar=True)                       # Yahoo 回傳含今天（還沒收盤）的 K 棒：決策包不能用
    ai_judge.save_pool(post_packet(codes=("2368",)))                      # 昨晚候選池：金像電
    ai_judge.note("領先名單", "盤前領先名單", ["8046"], "文字", NOW)         # 今天被改成存檔的清單推播點名南電
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["id"] == "2026-12-10-pre" and pk["bar_date"] == LAST_BAR
    got = {c["code"]: c for c in pk["candidates"]}
    assert set(got) == {"8046", "2368"}
    assert "昨晚候選池" in got["2368"]["sources"] and any("領先名單" in x for x in got["8046"]["sources"])
    assert got["8046"]["close"] == pytest.approx(bars()["close"].iloc[-1], abs=0.01)               # 用昨天收盤，不是今天的 194
    assert pk["market"]["overnight"].startswith("🌙 開盤前環境") and pk["market"]["overnight_light"] == "green"
    assert json.loads((ai_judge.PACKET_DIR / "2026-12-10-pre.json").read_text(encoding="utf-8"))["id"] == "2026-12-10-pre"


def test_cli_pre_packet_excludes_codes_without_futures_and_held(ai_on, monkeypatch):
    _wire_network(monkeypatch)
    ai_judge.note("可卡位標的", "AI 題材", ["8046", "2330", "00878"], "文字", NOW)                  # 2330 沒股期、00878 是 ETF
    rst = real.load()
    real.buy(rst, "2368", "金像電", "QXF", 100, 200.0, 1, 4.0, 0.216)
    real.save(rst)
    pk = cli._ai_slot_packet("pre", NOW)
    assert [c["code"] for c in pk["candidates"]] == ["8046"]
    assert [p["code"] for p in pk["positions"]] == ["2368"] and pk["positions"][0]["last"] is not None   # 持倉的最新收盤也有


def test_cli_mid_packet_adds_live_breakout_from_stored_levels(ai_on, monkeypatch):
    _wire_network(monkeypatch)
    now = datetime(2026, 12, 10, 13, 5, tzinfo=TZ)
    monkeypatch.setattr(cli.sector_flow, "expected_fraction", lambda n: 0.9)
    ai_judge.save_levels({"2368": {"hh20": 150.0, "ma60": 120.0, "atr": 4.0, "avg_lots": 10000.0, "ret20": 0.1}}, LAST_BAR)
    asked = []

    def fake_quotes(codes, listings):
        asked.append(list(codes))
        return {"2368": Quote(code="2368", name="金像電", market="tse", price=165.0, prev_close=158.0, open=160.0, high=166.0,
                              low=159.0, volume_lots=50000.0, time="13:04:50", date="20261210")}
    monkeypatch.setattr(cli.tw_realtime, "fetch_quotes", fake_quotes)
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {"加權指數": Quote(
        code="t00", name="加權指數", market="tse", price=18050.0, prev_close=18000.0, open=18000.0, high=18100.0, low=17900.0,
        volume_lots=1.0, time="13:04:50", date="20261210")})
    pk = cli._ai_slot_packet("mid", now)
    assert pk["id"] == "2026-12-10-mid" and pk["market_open_today"] is True and "2368" in asked[0]
    c = {x["code"]: x for x in pk["candidates"]}["2368"]
    assert c["setup"] == "盤中突破" and c["live"] is True and c["ref"] == 165.0


def test_cli_market_open_today(monkeypatch):
    mk = lambda date: {"加權指數": Quote(code="t00", name="加權指數", market="tse", price=1.0, prev_close=1.0, open=1.0, high=1.0,
                                         low=1.0, volume_lots=1.0, time="09:10:00", date=date)}
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: mk("20261210"))
    assert cli._market_open_today(NOW) is True
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: mk("20261209"))                 # 日期還是前一個交易日＝今天休市
    assert cli._market_open_today(NOW) is False
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {})
    assert cli._market_open_today(NOW) is None
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: (_ for _ in ()).throw(RuntimeError("連線失敗")))
    assert cli._market_open_today(NOW) is None


def test_cli_post_settles_ledger_builds_next_packet_and_saves_pool_and_levels(ai_on):
    seed = {"code": "8046", "name": "南電", "setup": "突破", "atr": 3.0, "info": FUT["8046"], "qty": 1, "contract": "QSF", "mult": 100,
            "ref": 160.0, "fill": "open", "plan_date": "2026-12-08", "decision": "2026-12-08-post", "reason": "測試", "rate": 0.216}
    st = paper.load(ai_judge.LEDGER)
    st["plan"] = [seed]
    paper.save(st, ai_judge.LEDGER)
    data = {"8046": bars(), "2368": bars(base=107)}
    text = cli._trade_ai_post(POST, LAST_BAR, data, index_frame(), FUT, _listings(), RATES)
    assert text.startswith("🤖 AI 模擬帳（試行，和 B 對照）") and "AI 帳進場 8046" in text
    st = paper.load(ai_judge.LEDGER)
    assert st["positions"][0]["code"] == "8046" and st["positions"][0]["qty"] == 1 and st["last_date"] == LAST_BAR
    pk = ai_judge.load_packet(f"{LAST_BAR}-post")
    assert pk and [c["code"] for c in pk["candidates"]] == ["2368"]                       # 剛成交的 8046 是持倉，不再列候選
    assert pk["positions"][0]["source"] == "ai" and pk["positions"][0]["code"] == "8046"
    assert set(ai_judge.load_pool()) == {"2368"}                                          # 候選池給明天盤前、收盤前接著看
    assert set(ai_judge.load_levels()) == {"8046", "2368"}                                # 關卡給明天收盤前找盤中突破


def test_cli_post_is_noop_when_disabled():
    assert cli._trade_ai_post(POST, LAST_BAR, {"8046": bars()}, index_frame(), FUT, _listings(), RATES) == ""
    assert not ai_judge.PACKET_DIR.exists() and not ai_judge.LEVELS_PATH.exists()


def _trade_args(**kw):
    import argparse
    base = dict(auto=True, commands=False, ai_packet=None, ai_publish=False, explain=None, pre=False, post=False, lead=False,
                overnight=False)
    return argparse.Namespace(**{**base, **kw})


def test_cmd_trade_auto_premarket_archives_plan_builds_packet_then_publishes(ai_on, monkeypatch, tmp_path):
    """從 cmd_trade --auto 進去：B 的盤前計劃改存檔（不推）、產生盤前決策包並記下今天做過；下一輪讀到決策才推進場訊息。"""
    from market_intel import research
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    monkeypatch.setattr(research, "ROOT", tmp_path)                                  # slots.json 寫到暫存
    _wire_network(monkeypatch)
    monkeypatch.setattr(cli, "push_lead_list", lambda *a, **k: None)                  # 領先名單要連美股，這裡不測
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    ai_judge.save_pool(post_packet())                                                 # 昨晚的候選池：南電
    cli.cmd_trade(_trade_args())
    assert [t for c, t in sent] == [] and [n["kind"] for n in ai_judge.notes_for("2026-12-10")] == ["盤前計劃"]
    assert ai_judge.load_packet("2026-12-10-pre")["candidates"][0]["code"] == "8046"
    assert json.loads((tmp_path / "state" / "trade" / "slots.json").read_text())["ai_pre"] == "2026-12-10"
    assert json.loads((tmp_path / "state" / "trade" / "slots.json").read_text())["pre"] == "2026-12-10"
    # Claude 的決策檔出現在 AI 分支 → 下一輪（還在盤前期限內）驗證並推播
    files = _decision_file(enter(qty=1, reason="帶量突破"), id="2026-12-10-pre", summary="只做南電")
    monkeypatch.setattr(ai_judge, "fetch_pending", lambda *a, **k: files)
    monkeypatch.setattr(cli, "now_tw", lambda: datetime(2026, 12, 10, 8, 50, tzinfo=TZ))
    cli.cmd_trade(_trade_args())
    assert len(sent) == 1 and sent[0][0] == "trade" and "盤前" in sent[0][1] and "小型南電（8046）QSF 1 口" in sent[0][1]
    assert paper.load(ai_judge.LEDGER)["plan"][0]["code"] == "8046"
    cli.cmd_trade(_trade_args())                                                      # 再來一輪：不重複推、不重複產生決策包
    assert len(sent) == 1


def test_cmd_trade_auto_disabled_behaves_like_before(monkeypatch, tmp_path):
    """功能關閉（預設）：盤前計劃照推、不產生決策包、不讀 AI 分支。"""
    from market_intel import research
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    monkeypatch.setattr(research, "ROOT", tmp_path)
    _wire_network(monkeypatch)
    monkeypatch.setattr(cli, "push_lead_list", lambda *a, **k: None)
    monkeypatch.setattr(ai_judge, "fetch_pending", lambda *a, **k: pytest.fail("功能關閉時不該讀 AI 分支"))
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    cli.cmd_trade(_trade_args())
    assert len(sent) == 1 and sent[0][0] == "trade" and "進出場（模擬）盤前" in sent[0][1]
    assert not ai_judge.PACKET_DIR.exists() and not ai_judge.LISTS_DIR.exists()
    assert json.loads((tmp_path / "state" / "trade" / "slots.json").read_text()) == {"pre": "2026-12-10"}


# ---------------------------------------------------------------- 整個流程（合成資料）：決策包 → 決策檔 → 發布 → AI 帳成交 → 盤中停損提醒

def test_end_to_end_decision_to_exit_alert(ai_on):
    # 1. 盤後決策包
    pk = post_packet()
    ai_judge.save_packet(pk)
    assert json.loads((ai_judge.PACKET_DIR / "latest.json").read_text(encoding="utf-8"))["id"] == f"{LAST_BAR}-post"
    # 2. Claude 寫的決策檔（只決定要不要做、做幾口、不追高價）→ 程式驗證後發布
    ref = pk["candidates"][0]["ref"]
    files = _decision_file(enter(qty=1, max_entry=round(ref * 1.03, 2), reason="突破帶量、站上 60 日線"), summary="只做一檔")
    out, sent = _publish(files)
    assert len(sent) == 1 and "南電" in sent[0] and "只做一檔" in sent[0]
    # 3. 隔天盤後結算：開盤成交（AI 帳）
    d1 = add_bar(bars(), "2026-12-10", o=round(ref * 1.005, 2), h=ref * 1.02, low=ref * 0.995, c=ref * 1.01)
    ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    held = paper.load(ai_judge.LEDGER)["positions"][0]
    assert held["qty"] == 1 and held["entry"] == pytest.approx(ref * 1.005, abs=0.01)
    # 4. 隔天盤中：即時報價碰到停損 → 推「🔴 停損」，同一天不重複
    w = exit_watch.ExitWatch("2026-12-11", confirm_sec=0)
    rs = exit_watch.rows(real.load(), paper.load(ai_judge.LEDGER), {})
    msgs = []
    assert w.run(rs, {"8046": quote("8046", held["stop"] - 0.1)}, datetime(2026, 12, 11, 9, 20, tzinfo=TZ), lambda t: msgs.append(t) or True) == 1
    assert "🔴 停損" in msgs[0] and "AI 進場追蹤" in msgs[0] and f"{held['stop']:,.2f}" in msgs[0]
    # 5. 你回報「沒進」之後就不再提醒
    ast = paper.load(ai_judge.LEDGER)
    ai_judge.skip(ast, "8046")
    assert exit_watch.rows(real.load(), ast, {}) == []


# ---------------------------------------------------------------- 每天賺賠檢討：Claude 盤後寫 → 存起來 → 隔天盤前結論開頭附上

def _post_review_file(text="今天賠在追高", lessons=("不追跳空",), rev=1, id=f"{LAST_BAR}-post") -> dict:
    return {f"state/trade/ai_pending/{id}.json": json.dumps(
        {"id": id, "rev": rev, "summary": "", "decisions": [], "review": text, "lessons": list(lessons)})}


def test_parse_decision_review_and_lessons_only_for_post():
    raw = {"id": f"{LAST_BAR}-post", "decisions": [], "review": "  賠在追高。 " + "字" * 1000,
           "lessons": [" 別追高 ", "", "x" * 300, "第四條不收", "第五條不收"]}
    d = ai_judge.parse_decision(json.dumps(raw))
    assert d["review"].startswith("賠在追高。") and len(d["review"]) == ai_judge.REVIEW_MAX_CHARS
    assert d["lessons"] == ["別追高", "x" * ai_judge.LESSON_CHARS]                               # 只收前 3 條、空的丟掉、太長截斷
    for slot in ("pre", "mid"):                                                                    # 其他時段寫了也不收
        other = ai_judge.parse_decision(json.dumps({**raw, "id": f"2026-12-10-{slot}"}))
        assert other["review"] == "" and other["lessons"] == []
    weird = ai_judge.parse_decision(json.dumps({"id": f"{LAST_BAR}-post", "review": None, "lessons": "不是清單"}))
    assert weird["review"] == "" and weird["lessons"] == []
    assert ai_judge.parse_decision(json.dumps({"id": f"{LAST_BAR}-post"}))["review"] == ""         # 舊格式的決策檔照常能讀


def test_review_store_roundtrip_pending_and_shown(ai_on, monkeypatch):
    mk = lambda date, text, rev=1, lessons=(), slot="post": {"slot": slot, "date": date, "review": text, "lessons": list(lessons), "rev": rev}  # noqa: E731
    assert ai_judge.save_review(mk("2026-12-07", "週一檢討", lessons=["不追高"]), POST)
    assert ai_judge.save_review(mk("2026-12-08", "週二檢討"), POST)
    assert not ai_judge.save_review(mk("2026-12-09", ""), POST)                                   # 沒有內容不存
    assert not ai_judge.save_review(mk("2026-12-10", "x", slot="pre"), POST)                      # 不是盤後不存
    assert ai_judge.save_review(mk("2026-12-08", "週二檢討 v2", rev=2), POST)
    assert not ai_judge.save_review(mk("2026-12-08", "舊版", rev=1), POST)                         # 舊版不蓋新版
    assert [r["text"] for r in ai_judge.recent_reviews(5)] == ["週一檢討", "週二檢討 v2"]
    assert [r["date"] for r in ai_judge.recent_reviews(1)] == ["2026-12-08"]
    assert [r["date"] for r in ai_judge.recent_reviews(5, before="2026-12-08")] == ["2026-12-07"]
    assert ai_judge.recent_reviews(5)[0]["lessons"] == ["不追高"]
    pr = ai_judge.pending_review("2026-12-09")
    assert pr["date"] == "2026-12-08" and pr["text"] == "週二檢討 v2"                               # 今天之前、沒附過的最新一份
    assert ai_judge.pending_review("2026-12-08")["date"] == "2026-12-07"                          # 當天的還沒發生，不附
    assert ai_judge.pending_review("2026-12-30") is None                                          # 超過 7 天太舊，不附
    ai_judge.mark_review_shown("2026-12-08", "2026-12-09-pre")
    assert ai_judge.pending_review("2026-12-10") is None                                          # 更舊那份一併標成已附，不補發
    assert ai_judge.save_review(mk("2026-12-08", "週二檢討 v3", rev=3), POST)
    assert ai_judge.pending_review("2026-12-10") is None                                          # 已附過的，改版不會再附一次
    monkeypatch.setattr(ai_judge, "REVIEW_KEEP", 2)
    assert ai_judge.save_review(mk("2026-12-09", "週三檢討"), POST)
    assert [r["date"] for r in ai_judge.recent_reviews(9)] == ["2026-12-08", "2026-12-09"]        # 只留最近幾天


def test_format_message_pre_puts_review_right_after_the_head(ai_on):
    pre = ai_judge.build_packet("pre", NOW, make_inp(overnight=("🌙 開盤前環境\n夜盤 +0.5%", "green")))
    rv = {"date": "2026-12-09", "text": "聚陽停損是追高買在跳空之後，下次等拉回。", "lessons": ["不追跳空", "量不足不做"]}
    lines = ai_judge.format_message(pre, dec_of(id="2026-12-10-pre"), ai_judge.Result(), ai_on, rv).splitlines()
    assert lines[0].startswith("🌅 AI 進出場判斷（試行）盤前") and lines[1].startswith("📝 12/09 賺賠檢討") and "聚陽停損" in lines[1]
    assert lines[2] == "教訓：不追跳空；量不足不做" and lines[3] == "🌙 開盤前環境"                  # 檢討在開頭，隔夜環境與結論在後面
    assert any(x.startswith("結論：今天不進場") for x in lines[4:])
    only_lessons = ai_judge.format_message(pre, dec_of(id="2026-12-10-pre"), ai_judge.Result(), ai_on,
                                           {"date": "2026-12-09", "text": "", "lessons": ["不追跳空"]})
    assert "📝 12/09 賺賠檢討：\n教訓：不追跳空" in only_lessons
    post = post_packet()
    res = ai_judge.validate(dec_of(enter()), post, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert "賺賠檢討" not in ai_judge.format_message(post, dec_of(enter()), res, ai_on, rv)         # 只附在盤前結論，不附在其他訊息


def test_publish_post_review_only_is_saved_without_a_message(ai_on):
    ai_judge.save_packet(post_packet())
    out, sent = _publish(_post_review_file())
    assert out == [] and sent == []                                                                 # 沒有進場或取消：盤後本來就不推，檢討也不另外多推一則
    assert ai_judge.recent_reviews() == [{"date": LAST_BAR, "text": "今天賠在追高", "lessons": ["不追跳空"]}]
    assert paper.load(ai_judge.LEDGER)["plan"] == []
    assert _publish(_post_review_file())[1] == []                                                   # 同一版不重複處理
    out, sent = _publish(_post_review_file(text="改寫後的檢討", rev=2))                                # 改版：以新版為準
    assert sent == [] and ai_judge.recent_reviews()[0]["text"] == "改寫後的檢討"


def test_publish_pre_attaches_yesterdays_review_once(ai_on):
    ai_judge.save_packet(post_packet())
    _publish(_post_review_file())
    ai_judge.save_packet(ai_judge.build_packet("pre", NOW, make_inp()))
    out, sent = _publish(_decision_file(id="2026-12-10-pre", summary="先觀望"))
    assert len(sent) == 1 and "📝 12/09 賺賠檢討" in sent[0] and "今天賠在追高" in sent[0] and "教訓：不追跳空" in sent[0]
    assert sent[0].index("📝") < sent[0].index("結論：")                                              # 檢討在結論前面（開頭）
    out, sent = _publish(_decision_file(id="2026-12-10-pre", summary="先觀望", rev=2))                # 同一天改版：結論再推一次，但檢討不重複附
    assert len(sent) == 1 and "賺賠檢討" not in sent[0]
    assert ai_judge.pending_review("2026-12-11") is None


def test_publish_pre_send_failure_keeps_the_review_pending(ai_on):
    ai_judge.save_packet(post_packet())
    _publish(_post_review_file())
    ai_judge.save_packet(ai_judge.build_packet("pre", NOW, make_inp()))
    out, _ = _publish(_decision_file(id="2026-12-10-pre"), send=lambda t: False)
    assert out == [] and ai_judge.pending_review("2026-12-10")["date"] == LAST_BAR                  # 沒送到：不算附過
    out, sent = _publish(_decision_file(id="2026-12-10-pre"))
    assert len(sent) == 1 and "賺賠檢討" in sent[0] and ai_judge.pending_review("2026-12-10") is None


def test_publish_pre_skips_same_day_and_stale_reviews(ai_on):
    ai_judge.save_review({"slot": "post", "date": "2026-12-10", "review": "今天的", "lessons": [], "rev": 1}, NOW)
    ai_judge.save_review({"slot": "post", "date": "2026-11-20", "review": "太舊了", "lessons": [], "rev": 1}, NOW)
    ai_judge.save_packet(ai_judge.build_packet("pre", NOW, make_inp()))
    out, sent = _publish(_decision_file(id="2026-12-10-pre"))
    assert len(sent) == 1 and "賺賠檢討" not in sent[0]


def test_build_packet_carries_recent_reviews_and_the_post_review(ai_on):
    recent = [{"date": "2026-12-08", "text": "檢討", "lessons": ["不追高"]}]
    rv = {"date": LAST_BAR, "accounts": {"real": {"day_pnl": 300}}}
    post = ai_judge.build_packet("post", POST, make_inp(reviews=recent, review=rv))
    assert post["recent_reviews"] == recent and post["review"] == rv
    pre = ai_judge.build_packet("pre", NOW, make_inp(reviews=recent, review=rv))
    assert pre["recent_reviews"] == recent and "review" not in pre                                  # 檢討資料只在盤後那份
    assert ai_judge.build_packet("mid", NOW, make_inp(market_open=True))["recent_reviews"] == []
    assert "review" not in post_packet() and post_packet()["recent_reviews"] == []


def test_ledger_keeps_the_entry_reason_after_the_exit_overwrites_reason(ai_on):
    _plan_from_packet(qty=1, reason="帶量突破、題材有研究")
    d1 = add_bar(bars(), "2026-12-10", o=170.0, h=171.0, low=169.0, c=170.5)
    ai_judge.settle_ledger(pd.Timestamp("2026-12-10"), {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    stop = paper.load(ai_judge.LEDGER)["positions"][0]["stop"]
    d2 = add_bar(d1, "2026-12-11", o=stop + 1, h=stop + 2, low=stop - 1, c=stop - 0.5)
    ai_judge.settle_ledger(pd.Timestamp("2026-12-11"), {"8046": bt.prepare(d2, paper.PARAMS)}, RATES, "2026-12-11")
    c = paper.load(ai_judge.LEDGER)["closed"][0]
    assert c["reason"] == "停損" and c["entry_reason"] == "帶量突破、題材有研究"                        # reason 變成出場原因，進場理由另外留著
    rv = review.build(pd.Timestamp("2026-12-11"), real.load(), paper.load(ai_judge.LEDGER), {"8046": d2})
    row = rv["accounts"]["ai"]["closed_new"][0]
    assert row["entry_reason"] == "帶量突破、題材有研究" and row["reason"] == "停損" and row["r"] < 0
    assert "當初進場理由：帶量突破、題材有研究" in review.text(rv)


# ---------------------------------------------------------------- 盤後報告的接線

def test_cli_trade_review_respects_the_switch_and_swallows_errors(monkeypatch):
    day, data = pd.Timestamp(LAST_BAR), {"8046": bars()}
    monkeypatch.setattr(review, "settings", lambda: {"enabled": False, "max_rows": 6})
    assert cli._trade_review(day, real.load(), data) is None and not review.LOG_PATH.exists()      # 關閉：什麼都不算、不寫快照
    monkeypatch.setattr(review, "settings", lambda: {"enabled": True, "max_rows": 6})
    rv = cli._trade_review(day, real.load(), data)
    assert set(rv["accounts"]) == {"real"} and review.LOG_PATH.exists()                             # AI 判斷沒開：沒有 AI 那一段
    monkeypatch.setattr(review, "build", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("壞了")))
    assert cli._trade_review(day, real.load(), data) is None                                       # 失敗不影響盤後報告其他部分


def test_cli_trade_review_adds_the_ai_account_when_enabled(ai_on):
    st = paper.load(ai_judge.LEDGER)
    st["decisions"] = [{"id": "x"}]
    paper.save(st, ai_judge.LEDGER)
    assert set(cli._trade_review(pd.Timestamp(LAST_BAR), real.load(), {})["accounts"]) == {"real", "ai"}


def test_cli_post_packet_carries_the_review_and_pre_packet_the_recent_reviews(ai_on, monkeypatch):
    rv = {"date": LAST_BAR, "accounts": {"real": {"day_pnl": 300}}}
    data = {"8046": bars(), "2368": bars(base=107)}
    cli._trade_ai_post(POST, LAST_BAR, data, index_frame(), FUT, _listings(), RATES, review_fn=lambda: rv)
    assert ai_judge.load_packet(f"{LAST_BAR}-post")["review"] == rv
    _publish(_post_review_file())                                                                   # Claude 看完寫的檢討
    _wire_network(monkeypatch)
    pk = cli._ai_slot_packet("pre", NOW)                                                            # 隔天的決策包帶著昨天的檢討，判斷前先讀
    assert pk["recent_reviews"] == [{"date": LAST_BAR, "text": "今天賠在追高", "lessons": ["不追跳空"]}]


def _post_args():
    return _trade_args(auto=False, post=True)


def _wire_post(monkeypatch, tmp_path):
    from market_intel import net, research
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(net, "get_json", lambda *a, **k: [])                                       # 期交所保證金比例：不連網
    _wire_network(monkeypatch)
    monkeypatch.setattr(cli, "_market_stress_section", lambda *a, **k: "")
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    rst = real.load()
    rst["closed"].append({"code": "8046", "name": "南電", "contract": "QSF", "mult": 100, "qty": 0, "qty0": 1, "entry": 150.0, "stop": 146.0,
                          "r0": 4.0, "entry_date": "2026-12-04", "exit_date": LAST_BAR, "exit": 158.0, "pnl": 780, "half_done": False,
                          "days": 3, "realized": 780.0})
    rst["equity"] += 780
    real.save(rst)
    return sent


def test_cmd_trade_post_puts_the_review_before_the_sim_accounts_and_feeds_the_ai_packet(ai_on, monkeypatch, tmp_path):
    sent = _wire_post(monkeypatch, tmp_path)
    calls, real_build = [], review.build
    monkeypatch.setattr(review, "build", lambda *a, **k: calls.append(1) or real_build(*a, **k))
    cli.cmd_trade(_post_args())
    assert calls == [1]                                                                             # 盤後報告與 AI 決策包共用同一份，只算一次
    text = "\n".join(t for c, t in sent if c == "trade")
    assert "📊 今日賺賠檢討 12/09" in text and "【實單】" in text and "✅ 平倉 小型南電（8046）QSF 1 口" in text and "損益 +780" in text
    assert text.index("📊 今日賺賠檢討") < text.index("以下為模擬帳戶")                                 # 在實單持倉之後、模擬帳戶之前
    assert "【AI 模擬帳（試行）】" not in text                                                       # AI 帳還沒有任何記錄：不列
    pk = ai_judge.load_packet(f"{LAST_BAR}-post")
    assert pk["review"]["accounts"]["real"]["closed_new"][0]["code"] == "8046"                      # 同一份資料給 Claude 寫文字檢討
    assert list(json.loads(review.LOG_PATH.read_text(encoding="utf-8"))["real"]) == [LAST_BAR]      # 只算一次、快照只寫一次


def test_cmd_trade_post_with_review_off_matches_the_old_report(monkeypatch, tmp_path):
    sent = _wire_post(monkeypatch, tmp_path)
    monkeypatch.setattr(review, "settings", lambda: {"enabled": False, "max_rows": 6})
    cli.cmd_trade(_post_args())
    text = "\n".join(t for c, t in sent if c == "trade")
    assert "以下為模擬帳戶" in text and "今日賺賠檢討" not in text and not review.LOG_PATH.exists()
