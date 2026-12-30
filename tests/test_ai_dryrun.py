"""AI 進出場判斷的真實資料乾跑（trade/ai_dryrun.py）：離線測試，全部用合成資料。

要測的是「乾跑本身可不可靠」：各項檢查抓得到該抓的錯（有人手動弄壞的帳、決策包、成交紀錄都要被點名）、乾淨的資料不誤報、
不碰真的 state/、不推播、一個步驟壞了不拖垮其他步驟、整條跑完會寫出報告。數字用手算，不拿程式輸出當答案。
"""
from __future__ import annotations

import copy
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from market_intel import notify
from market_intel.trade import ai_dryrun as dr
from market_intel.trade import ai_judge, holidays, paper, real, statement
from market_intel.trade import backtest as bt
from market_intel.utils import TW_TZ

from test_trade_ai import ai_on, post_packet  # noqa: F401  ai_on 是 fixture

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 25, 18, 0, tzinfo=TW_TZ)
SHIPPED_CALENDAR = holidays.PATH                                  # 測試裡換掉 holidays.PATH 時，合成的加權指數還是照真的行事曆休市


# ---------------------------------------------------------------- 合成資料

def series(seed: int, n: int = 320, end: str = "2026-12-24", first: float = 0.0018, second: float = -0.0025) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end=end, periods=n)
    drift = np.where(np.arange(n) < n * 0.55, first, second)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, 0.017)))
    prev = np.concatenate([[close[0]], close[:-1]])
    open_ = prev * (1 + rng.normal(0, 0.004, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.007, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.007, n)))
    vol = rng.integers(800_000, 1_200_000, n).astype(float) * (1 + 2.2 * (rng.random(n) < 0.10))
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)


class FakeSource(dr.Source):
    """前半年大盤多頭、後半年空頭；四分之一的股票後半年繼續漲（空頭裡的逆勢多單）、其他的下跌。"""

    live_builders = False

    def __init__(self, n_codes: int = 36, n: int = 320):
        self.codes = [f"{1101 + i}" for i in range(n_codes)]
        self.n = n
        self.fail: set[str] = set()

    def _maybe_fail(self, what: str) -> None:
        if what in self.fail:
            raise RuntimeError(f"連不上（{what}）")

    def listings(self):
        return {c: {"name": f"股{c}", "market": "tse"} for c in self.codes}

    def futures(self):
        return {c: {"std": f"{c[-2:]}F", "mini": f"{c[-2:]}M"} for c in self.codes}

    def rates(self):
        return {c: 0.135 for c in self.codes}

    def histories(self, codes, listings):
        self._maybe_fail("histories")
        return {c: series(int(c), self.n, second=(0.002 if int(c) % 4 == 0 else -0.0028)) for c in codes}

    def index(self):
        rng = np.random.default_rng(7)
        idx = pd.bdate_range(end="2026-12-24", periods=self.n)
        drift = np.where(np.arange(self.n) < self.n * 0.5, 0.0016, -0.0030)
        close = 15000 * np.exp(np.cumsum(rng.normal(drift, 0.008)))
        df = pd.DataFrame({"open": close, "high": close * 1.004, "low": close * 0.996, "close": close, "volume": 1e9}, index=idx)
        cal = holidays.load(SHIPPED_CALENDAR)                   # 真的加權指數在休市日沒有 K 棒：合成的也不給（行事曆對日 K 的檢查才不會誤報）
        return df[[f"{d:%Y-%m-%d}" not in cal for d in df.index]]

    def alerts(self):
        return {}

    def overnight(self):
        return ("美股昨夜收紅", "green")

    def context(self, today):
        return {"themes_of": {}, "research_of": {}, "events_of": {}, "hurt_of": {}, "events_today": []}

    def quotes(self, codes, listings):
        from market_intel.fetchers.tw_realtime import Quote
        return {c: Quote(code=c, name=c, market="tse", price=100.0, prev_close=99.0, open=99.5, high=101.0, low=99.0, volume_lots=500.0,
                         time="13:00:00", date="20261224") for c in codes}

    def market_open(self, now):
        return None

    def slot_packet(self, slot, now):
        return None


@pytest.fixture
def sim_on(monkeypatch):
    monkeypatch.setattr(paper, "ai_sim_account", lambda: True)       # 線上設定：AI 帳是 50 萬純模擬帳（conftest 預設關）


def run_dry(tmp_path, source=None, days=20):
    d = dr.DryRun(tmp_path / "out", source=source or FakeSource(), days=days, now=NOW)
    d.min_listings, d.min_usable = 10, 10
    return d, d.run()


# ---------------------------------------------------------------- 資料品質

def good_frame(n: int = 120, end: str = "2026-12-24") -> pd.DataFrame:
    return series(3, n, end)


def test_audit_clean_frames_raise_nothing():
    a = dr.audit_history({"1101": good_frame(), "1102": good_frame()}, pd.Timestamp("2026-12-24"))
    assert all(v == [] for v in a.values()), a


def test_audit_flags_each_kind_of_bad_data():
    last = pd.Timestamp("2026-12-24")
    short, stale, nan, zero, bad_bar, jump, dup = (good_frame() for _ in range(7))
    short = short.tail(50)
    stale = stale.iloc[:-3]
    nan.iloc[-5, nan.columns.get_loc("close")] = np.nan
    zero.iloc[-3, zero.columns.get_loc("volume")] = 0
    bad_bar.iloc[-4, bad_bar.columns.get_loc("high")] = bad_bar["low"].iloc[-4] * 0.9           # 高 < 低
    jump.loc[jump.index[-9]:, ["open", "high", "low", "close"]] *= 1.25                           # 倒數第 9 根起整段墊高 25% ＝ 單日 +25%（K 棒本身是合理的）
    dup = pd.concat([dup, dup.tail(1)])
    unsorted_ = good_frame().iloc[::-1]
    a = dr.audit_history({"s": short, "t": stale, "n": nan, "z": zero, "b": bad_bar, "j": jump, "d": dup, "u": unsorted_, "ok": good_frame()}, last)
    assert a["short"] == ["s"]
    assert [x.split("（")[0] for x in a["stale"]] == ["t", "u"] or [x.split("（")[0] for x in a["stale"]] == ["t"]
    assert a["nan"] == ["n"] and a["zero_vol"] == ["z"] and a["bad_bar"] == ["b"]
    assert [x.split("（")[0] for x in a["jump"]] == ["j"] and a["jump"][0].startswith("j（2026-12-14 2")     # 倒數第 9 根、約 +25～28%
    assert a["dup"] == ["d"] and a["unsorted"] == ["u"]
    assert "ok" not in str(a)


def test_causal_check_accepts_the_real_indicators_and_catches_a_leak(monkeypatch):
    data = {"1101": series(11), "1102": series(12)}
    assert dr.causal_problems(data, paper.PARAMS, ["1101", "1102"]) == []
    real_prepare = bt.prepare

    def leaky(df, p):          # 偷看未來：20 日線用「置中」的視窗（包含之後的 10 天）
        d = real_prepare(df, p)
        d["ma20"] = df["close"].rolling(20, center=True, min_periods=1).mean()
        return d
    monkeypatch.setattr(bt, "prepare", leaky)
    bad = dr.causal_problems(data, paper.PARAMS, ["1101"])
    assert bad and all("ma20" in b and "未來" in b for b in bad)


# ---------------------------------------------------------------- 決策包

def test_a_good_packet_has_no_problems_and_corruptions_are_named():
    packet = post_packet()
    cfg = ai_judge.settings()
    bad, size = dr.check_packet(packet, paper.PARAMS, cfg)
    assert bad == [] and size > 500
    assert packet["candidates"], "測試前提：合成資料要有候選"

    def corrupt(fn):
        pk = copy.deepcopy(packet)
        fn(pk)
        return dr.check_packet(pk, paper.PARAMS, cfg)[0]

    assert any("嚴格 JSON" in b for b in corrupt(lambda pk: pk["candidates"][0].update(atr=float("nan"))))
    assert any("順序不對" in b for b in corrupt(lambda pk: pk["candidates"][0].update(stop=pk["candidates"][0]["ref"] + 5)))
    assert any("停損" in b and "對不上" in b for b in corrupt(lambda pk: pk["candidates"][0].update(stop=pk["candidates"][0]["stop"] - 1)))
    assert any("超過每筆上限" in b for b in corrupt(lambda pk: pk["candidates"][0]["sizing"].update(risk=pk["account"]["risk_cap"] * 3)))
    assert any("保證金比例" in b for b in corrupt(lambda pk: pk["candidates"][0].update(rate=1.7)))
    assert any("保證金" in b and "對不上" in b for b in corrupt(lambda pk: pk["candidates"][0]["sizing"].update(margin=1.0)))
    assert any("重複" in b for b in corrupt(lambda pk: pk["candidates"].append(copy.deepcopy(pk["candidates"][0]))))
    assert any("名額" in b for b in corrupt(lambda pk: pk["account"].update(slots_free=9)))
    assert any("缺欄位" in b for b in corrupt(lambda pk: pk.pop("rules")))


def test_short_candidates_are_checked_with_the_mirrored_order(ai_on):
    from test_trade_ai_short import short_packet
    packet = short_packet()
    shorts = [c for c in packet["candidates"] if c.get("side", 1) < 0]
    assert shorts, "測試前提：空頭日的合成資料要有放空候選"
    cfg = ai_judge.settings()
    assert dr.check_packet(packet, paper.PARAMS, cfg)[0] == []
    pk = copy.deepcopy(packet)
    c = next(c for c in pk["candidates"] if c.get("side", 1) < 0)
    c["stop"], c["target"] = c["target"], c["stop"]                       # 把空單的停損、目標對調 = 方向錯
    assert any("放空但" in b for b in dr.check_packet(pk, paper.PARAMS, cfg)[0])


# ---------------------------------------------------------------- 平倉紀錄與帳本

def closed_long(pnl=None, qty=2, **over) -> dict:
    """進場 100、停損 94（r0＝6）、2 口、每口 100 股（小型）；94 出場。成本照 trade_paper 預設：手續費 20／口／邊、
    期交稅十萬分之二、滑價千分之一。進場 20,000 → 40＋0.4＋20；出場 18,800 → 40＋0.376＋18.8；合計 119.576。
    損益 ＝ (94−100)×100×2 − 119.576 ＝ −1,319.576 → −1,320；R ＝ −1,320 ÷ (6×100×2) ＝ −1.1。"""
    st = {"sim": True}
    day_in, day_out = pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-03")
    fills = [paper.fill_rec("in", day_in, 100.0, qty, 100, st), paper.fill_rec("out", day_out, 94.0, qty, 100, st)]
    x = {"code": "8046", "name": "南電", "contract": "QSF", "mult": 100, "qty": qty, "qty0": qty, "entry_date": "2026-12-01", "entry": 100.0,
         "stop": 94.0, "r0": 6.0, "half_done": False, "fills": fills, "exit_date": "2026-12-03", "exit": 94.0,
         "pnl": -1320 if pnl is None else pnl, "r": -1.1, "reason": "停損"}
    x.update(over)
    return x


def test_closed_trade_identity_accepts_the_hand_computed_numbers():
    assert dr.closed_problems(closed_long(), 20.0) == []


def test_closed_trade_identity_catches_each_kind_of_wrong_number():
    assert any("損益" in b for b in dr.closed_problems(closed_long(pnl=-1270), 20.0))                    # 少算了成本
    assert any("R" in b for b in dr.closed_problems(closed_long(r=-0.5), 20.0))
    bad_q = closed_long()
    bad_q["fills"][1]["q"] = 1
    assert any("口數" in b for b in dr.closed_problems(bad_q, 20.0))
    bad_fee = closed_long()
    bad_fee["fills"][0]["fee"] = 30.0
    assert any("手續費" in b for b in dr.closed_problems(bad_fee, 20.0))
    two_out = closed_long()
    two_out["fills"].append(dict(two_out["fills"][1]))
    assert any("各應該 1 筆" in b for b in dr.closed_problems(two_out, 20.0))
    assert dr.closed_problems({**closed_long(), "fills": []}, 20.0) == []                                  # 舊格式沒有成本明細：不查


def test_closed_short_trade_identity():
    """放空 100、停損 106、2 口；94 回補：價差 ＝ (100−94)×100×2 ＝ +1,200，成本 119.576 → 損益 +1,080、R ＝ 1,080 ÷ 1,200 ＝ 0.9。"""
    x = closed_long(pnl=1080, side=-1, stop=106.0, exit=94.0, r=0.9, reason="站回20日線")
    assert dr.closed_problems(x, 20.0) == []
    assert any("損益" in b for b in dr.closed_problems({**x, "pnl": -1320}, 20.0))                        # 方向弄反了


def fresh_ledger() -> dict:
    return paper.new_ledger(ai_judge.LEDGER)


def pos_of(code="8046", side=1, **kw) -> dict:
    x = {"code": code, "name": "南電", "setup": "突破", "contract": "QSF", "mult": 100, "qty": 2, "qty0": 2, "entry_date": "2026-12-01",
         "entry": 100.0, "stop": 94.0, "r0": 6.0, "realized": -50.0, "half_done": False, "days": 1, "exit_next": "",
         "fills": [paper.fill_rec("in", pd.Timestamp("2026-12-01"), 100.0, 2, 100, {"sim": True})]}
    if side < 0:
        x.update(side=-1, stop=106.0)
    x.update(kw)
    return x


def test_ledger_checks(sim_on):
    cfg, p = ai_judge.settings(), paper.PARAMS
    st = fresh_ledger()
    bad, info = dr.check_ledger(st, p, cfg, {})
    assert bad == [] and info["n_pos"] == 0
    st["positions"] = [pos_of("8046"), pos_of("2368", side=-1)]
    assert dr.check_ledger(st, p, cfg, {"8046": 0.135, "2368": 0.135})[0] == []

    def issues(fn):
        s = copy.deepcopy(st)
        fn(s)
        return dr.check_ledger(s, p, cfg, {"8046": 0.135, "2368": 0.135})[0]

    assert any("權益" in b for b in issues(lambda s: s.update(equity=s["equity"] + 5000)))
    assert any("重複" in b for b in issues(lambda s: s["positions"].append(copy.deepcopy(s["positions"][0]))))
    assert any("方向不對" in b for b in issues(lambda s: s["positions"][1].update(stop=90.0)))             # 空單的停損跑到下方
    assert any("方向不對" in b for b in issues(lambda s: s["positions"][0].update(stop=101.0)))            # 多單的停損跑到成本上方（還沒先出一半）
    assert any("原始" in b for b in issues(lambda s: s["positions"][0].update(qty=5)))                    # 剩餘口數比原始還多
    assert any("r0" in b for b in issues(lambda s: s["positions"][0].update(r0=0.0)))
    assert any("進場成交明細" in b for b in issues(lambda s: s["positions"][0].update(fills=[])))
    assert any("準備金" in b for b in issues(lambda s: s.update(equity=1000.0, capital=1000.0)))
    assert any("逆大盤" in b for b in issues(lambda s: [x.update(counter=True) for x in s["positions"]]))


def test_a_half_closed_position_must_have_its_stop_at_cost(sim_on):
    cfg, p = ai_judge.settings(), paper.PARAMS
    st = fresh_ledger()
    st["positions"] = [pos_of("8046", half_done=True, qty=1, stop=100.0)]
    assert dr.check_ledger(st, p, cfg, {})[0] == []
    st["positions"][0]["stop"] = 94.0
    assert any("停損應該在成本" in b for b in dr.check_ledger(st, p, cfg, {})[0])


# ---------------------------------------------------------------- 機械式決策與合成報價

def test_mechanical_decision_parses_and_respects_free_slots(sim_on):
    packet = post_packet(codes=("8046", "2368"))
    for i in range(1, 7):
        dec = dr.mech_decision(packet, i)
        parsed = ai_judge.parse_decision(json.dumps(dec, ensure_ascii=False))
        enters = [d for d in parsed["decisions"] if d["action"] == "enter"]
        assert len(enters) <= min(packet["account"]["slots_free"], 2)
        assert parsed["id"] == packet["id"] and parsed["review"] and parsed["lessons"]          # 盤後的決策檔才有檢討
        if enters and i % 5 == 0:
            assert enters[0]["qty"] == packet["candidates"][0]["sizing"]["qty"] + 1             # 故意超過上限
        if enters and i % 3 == 0:
            assert enters[0].get("max_entry") == pytest.approx(round(packet["candidates"][0]["ref"] * 1.01, 2))


def test_mechanical_decision_in_mid_only_takes_live_candidates(sim_on):
    packet = copy.deepcopy(post_packet(codes=("8046", "2368")))
    packet["slot"], packet["id"] = "mid", packet["id"].replace("post", "mid")
    for c in packet["candidates"]:
        c["live"] = False
    assert [d for d in dr.mech_decision(packet, 1)["decisions"] if d["action"] == "enter"] == []
    packet["candidates"][0]["live"] = True
    assert [d["code"] for d in dr.mech_decision(packet, 1)["decisions"] if d["action"] == "enter"] == [packet["candidates"][0]["code"]]


def test_synthetic_quotes_follow_the_daily_bar():
    d = bt.prepare(series(5), paper.PARAMS)
    day = d.index[-1]
    q = dr.synth_quotes({"1101": d}, day, 0.9)["1101"]
    assert q.price == pytest.approx(float(d["close"].iloc[-1]))
    assert q.volume_lots == pytest.approx(float(d["volume"].iloc[-1]) / 1000 * 0.9)
    assert q.prev_close == pytest.approx(float(d["close"].iloc[-2])) and q.date == f"{day:%Y%m%d}"
    assert dr.synth_quotes({"1101": d}, pd.Timestamp("2030-01-01"), 0.9) == {}                    # 那天沒有 K 棒就沒有報價


# ---------------------------------------------------------------- 隔離與報告

def test_isolation_redirects_state_captures_notifications_and_restores(tmp_path, sim_on):
    before = (paper.STATE, real.STATE, ai_judge.PACKET_DIR, statement.DIR)
    box: list[str] = []
    clock = {"now": datetime(2026, 11, 2, 9, 0, tzinfo=TW_TZ)}
    with dr.isolated(tmp_path / "iso", box, clock) as t:
        assert t == tmp_path / "iso" / "trade"
        for path in (paper.STATE, real.STATE, ai_judge.PACKET_DIR, ai_judge.POOL_PATH, ai_judge.LEVELS_PATH, ai_judge.PROCESSED_PATH,
                     ai_judge.REVIEW_PATH, statement.DIR):
            assert tmp_path / "iso" in path.parents
        assert notify.send("哈囉", channel="trade") is True and box == ["哈囉"]
        assert ai_judge.settings()["enabled"] is True
        assert paper.new_ledger(ai_judge.LEDGER)["start"] == "2026-11-02"                      # 重播的「現在」跟著 clock 走
        paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
        assert (t / "paper_AI.json").exists()
    assert (paper.STATE, real.STATE, ai_judge.PACKET_DIR, statement.DIR) == before
    assert not (before[0].with_name("paper_AI.json")).exists()                                   # 沒有寫到原本的位置


def test_a_failing_step_is_recorded_and_the_next_ones_still_run():
    rep = dr.Report()
    with rep.step("① 壞掉的一步") as s:
        s.fact("先記了一行")
        raise ValueError("炸了")
    with rep.step("② 正常的一步") as s:
        s.problem("有個問題")
    assert [x.ok for x in rep.steps] == [False, True]
    assert rep.steps[0].error == "ValueError: 炸了" and "Traceback" in rep.steps[0].facts[-1]
    md = rep.markdown()
    assert "❌ ① 壞掉的一步" in md and "⚠️ ② 有個問題" in md and "1 個步驟出錯、1 項需要看一下" in md
    assert rep.ok is False and rep.as_json()["problems"] == ["② 有個問題"]


# ---------------------------------------------------------------- 整條跑一遍

def test_dryrun_end_to_end_on_synthetic_data(tmp_path, sim_on):
    outside = (paper.STATE, real.STATE, ai_judge.PACKET_DIR)
    d, rep = run_dry(tmp_path)
    assert rep.ok, [(s.name, s.error) for s in rep.steps if not s.ok]
    assert rep.problems == [], rep.problems
    names = [s.name.split(" ")[0] for s in rep.steps]
    assert names == ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩"]
    out = tmp_path / "out"
    for f in ("report.md", "report.json", "post_packet_sample.json", "publish_message_sample.txt", "replay_AI.json", "replay_statement_AI.md"):
        assert (out / f).exists(), f
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["ok"] is True and len(report["steps"]) == 10
    replay = next(s for s in report["steps"] if s["name"].startswith("⑦"))
    assert len(replay["data"]["rows"]) == 20
    assert any("成交" in f or "進場" in f for f in replay["facts"])
    st = json.loads((out / "replay_AI.json").read_text(encoding="utf-8"))
    assert st["sim"] is True and st["capital"] == 500000 and st["closed"], "合成資料要能走到進場與出場"
    assert dr.check_ledger(st, paper.PARAMS, ai_judge.settings(), {c: 0.135 for c in FakeSource().codes}, 20.0)[0] == []
    assert d.outbox, "推播文字應該記在記憶體"
    assert (paper.STATE, real.STATE, ai_judge.PACKET_DIR) == outside
    assert not paper.STATE.exists() and not ai_judge.PACKET_DIR.exists()                       # 真正的存檔位置一個檔也沒寫
    assert not d.tmp.exists()                                                                   # 暫存資料夾用完刪掉


def test_dryrun_does_not_depend_on_the_real_date(tmp_path, sim_on, monkeypatch):
    """乾跑只看自己的 now（這裡固定在 2026-12-25），不看真實日期：真實時鐘往後走多遠，結果都要一樣。
    之前 ④ 讀回候選池、⑤ 存決策包的清理都用真實時鐘算新鮮度（候選池 5 天、決策包 10 天）：測試固定在 12/25，
    真實日期走到 12/30 起候選池讀回 0 檔、日報的測試步驟變紅，約 1/4 起 ⑤ 也會壞。
    這裡把所有模組讀到的真實時間都拉到 2027-03-01（比 NOW 晚兩個多月），整條乾跑還是要乾乾淨淨。"""
    import sys
    far = datetime(2027, 3, 1, 12, 0, tzinfo=TW_TZ)
    patched = []
    for name, mod in list(sys.modules.items()):
        if name.startswith("market_intel") and hasattr(mod, "now_tw"):
            monkeypatch.setattr(mod, "now_tw", lambda: far)
            patched.append(name)
    assert {"market_intel.utils", "market_intel.trade.ai_judge", "market_intel.trade.paper", "market_intel.trade.ai_dryrun"} <= set(patched)
    d, rep = run_dry(tmp_path)
    assert rep.ok, [(s.name, s.error) for s in rep.steps if not s.ok]
    assert rep.problems == [], rep.problems
    pool_fact = next(f for s in rep.steps if s.name.startswith("④") for f in s.facts if f.startswith("候選池存檔"))
    assert "候選池存檔 0 檔" not in pool_fact, pool_fact


def test_dryrun_reports_a_failing_source_and_keeps_going(tmp_path, sim_on):
    src = FakeSource()
    src.fail.add("histories")
    d, rep = run_dry(tmp_path, src)
    assert rep.ok is False
    by = {s.name.split(" ")[0]: s for s in rep.steps}
    assert len(by) == 10 and by["①"].ok and not by["②"].ok and "連不上" in by["②"].error
    assert not by["③"].ok and "前面的步驟失敗" in by["③"].error and not by["⑦"].ok and "前面的步驟失敗" in by["⑦"].error   # 說清楚是前面壞了，不是 KeyError
    assert (tmp_path / "out" / "report.md").exists() and "❌" in (tmp_path / "out" / "report.md").read_text(encoding="utf-8")


def test_dryrun_catches_a_settlement_that_breaks_the_books(tmp_path, sim_on, monkeypatch):
    real_settle = ai_judge.settle_ledger

    def broken(day, prepped, rates, today, p=None):         # 結算完把權益多加 1,000：帳對不上
        ev = real_settle(day, prepped, rates, today, p) if p else real_settle(day, prepped, rates, today)
        st = paper.load(ai_judge.LEDGER)
        st["equity"] += 1000
        paper.save(st, ai_judge.LEDGER)
        return ev
    monkeypatch.setattr(ai_judge, "settle_ledger", broken)
    d, rep = run_dry(tmp_path)
    assert any("權益" in p and "≠ 本金" in p for p in rep.problems), rep.problems[:5]


def test_dryrun_catches_a_decision_that_never_reaches_the_ledger(tmp_path, sim_on, monkeypatch):
    monkeypatch.setattr(ai_judge, "publish_files", lambda files, now, send=None, cfg=None: [])   # 發布什麼都沒做
    d, rep = run_dry(tmp_path, days=8)
    assert any("帳上沒有任何紀錄" in p for p in rep.problems), rep.problems[:5]                  # 這一項要自己被點名
    assert any("盤前每天一定要有一則結論" in p for p in rep.problems), rep.problems[:5]            # 另一項檢查也各自抓得到


def test_a_capped_decision_log_is_not_mistaken_for_decisions_that_never_arrived(tmp_path, sim_on, monkeypatch):
    """AI 帳的決策紀錄有筆數上限（線上是 400 筆）。重播到後面，紀錄滿了、每多一筆就丟一筆最舊的，
    「發布前後筆數相減」會永遠是 0 → 誤報「決策沒進帳」（真資料乾跑 2026-12-25 的 8 項警告就是這樣來的）。改用決策編號對。"""
    monkeypatch.setattr(ai_judge, "KEEP_DECISIONS", 5)
    d, rep = run_dry(tmp_path, days=8)
    assert not any("帳上沒有任何紀錄" in p for p in rep.problems), rep.problems[:5]
    st = json.loads((tmp_path / "out" / "replay_AI.json").read_text(encoding="utf-8"))
    assert len(st["decisions"]) == 5                                    # 上限真的有碰到（這個測試才有意義）
    step = next(s for s in rep.steps if s.name.startswith("⑦"))
    assert any("進場決策" in f for f in step.facts)


def test_replay_decision_counts_come_from_the_ledger_records_of_each_decision_id(tmp_path, sim_on):
    """報告裡的「進場決策／被擋下／取消」要和重播結束時帳上同一批紀錄的筆數一樣（沒有被筆數上限丟掉任何一筆時）。"""
    d, rep = run_dry(tmp_path, days=8)
    st = json.loads((tmp_path / "out" / "replay_AI.json").read_text(encoding="utf-8"))
    by = {a: sum(1 for r in st["decisions"] if r["action"] == a) for a in ("enter", "rejected", "cancel")}
    step = next(s for s in rep.steps if s.name.startswith("⑦"))
    fact = next(f for f in step.facts if "進場決策" in f)
    got = tuple(int(x) for x in re.search(r"進場決策 (\d+)、被擋下 (\d+)、取消 (\d+)", fact).groups())
    assert got == (by["enter"], by["rejected"], by["cancel"]) and sum(got) > 0


def test_dryrun_flags_thin_data(tmp_path, sim_on):
    src = FakeSource(n_codes=12)
    d = dr.DryRun(tmp_path / "out", source=src, days=8, now=NOW)                  # 沒調低門檻：只有 12 檔 → 提醒資料太少
    rep = d.run()
    assert any("上市櫃清單只有 12 檔" in p for p in rep.problems)
    assert any("可做股票期貨的標的只有 12 檔" in p for p in rep.problems)


def test_dryrun_live_builder_step_checks_what_the_source_returns(tmp_path, sim_on):
    class Live(FakeSource):
        def slot_packet(self, slot, now):
            return post_packet()
    d, rep = run_dry(tmp_path, Live(), days=6)
    step = next(s for s in rep.steps if s.name.startswith("⑨"))
    assert step.ok and len(step.facts) == 2 and step.problems == []
    assert (tmp_path / "out" / "pre_packet_sample.json").exists()


# ---------------------------------------------------------------- workflow

def test_workflow_is_safe_to_run_on_the_dev_branch():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ai-dryrun.yml").read_text(encoding="utf-8"))
    on = wf[True]
    assert "workflow_dispatch" in on and on["push"]["branches"] == ["claude/trade-ai-complete"]
    assert ".github/workflows/ai-dryrun.yml" in on["push"]["paths"]
    assert wf["permissions"] == {"contents": "write"}
    text = (ROOT / ".github" / "workflows" / "ai-dryrun.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "TELEGRAM" not in text                                    # 不帶任何金鑰：想推播也推不出去
    steps = next(iter(wf["jobs"].values()))["steps"]
    assert any("market_intel.trade.ai_dryrun" in s.get("run", "") for s in steps)
    save = next(s for s in steps if "存檔" in (s.get("name") or ""))
    assert save["if"] == "always()"                                                              # 乾跑失敗時報告也要存起來
    assert "git add research/ai_dryrun" in save["run"] and "state/" not in save["run"]          # 只存報告，不碰 state/
    for s in steps:
        if "run" in s:
            script = re.sub(r"\$\{\{.*?\}\}", "X", s["run"])
            assert subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True).returncode == 0


# ---------------------------------------------------------------- 真資料乾跑第一輪抓到的誤報：要修的是檢查程式，不是產品

def test_packet_risk_check_survives_price_rounding_on_cheap_stocks():
    """農林 8.94 元、17 口：決策包的價格只留 2 位小數，用顯示的停損價乘上 34,000 股會差 1%（真資料乾跑踩過）。風險要用 ATR 算。"""
    from test_trade_ai_short import short_packet
    packet = short_packet()
    c = next(x for x in packet["candidates"] if x.get("side", 1) < 0)
    c.update(ref=8.94, close=8.94, atr=0.195, stop=9.23, target=8.35, rate=0.135)
    c["sizing"] = {"contract": "IHF", "mult": 2000, "qty": 17, "risk": 9960.0, "margin": 41035.0, "reserve": 123104.0}
    packet["account"]["equity"] = 500_000.0
    cfg = ai_judge.settings()
    assert dr.check_packet(packet, paper.PARAMS, cfg)[0] == []                          # 用顯示價算是 9,860：差 1%，不能報
    c["sizing"]["risk"] = 9000.0                                                          # 真的算錯（少了 10%）還是要抓到
    assert any("風險" in b and "1.5ATR" in b for b in dr.check_packet(packet, paper.PARAMS, cfg)[0])
    c["sizing"]["risk"] = 10_700.0
    assert any("風險" in b for b in dr.check_packet(packet, paper.PARAMS, cfg)[0])


def test_the_exit_alert_check_does_not_expect_a_target_alert_from_a_half_closed_position(tmp_path, sim_on):
    """已經在 +2R 出了一半的部位，停損已經移到成本，沒有「到 +2R」可以提醒（真資料乾跑第一輪的誤報）。"""
    d = dr.DryRun(tmp_path / "out", source=FakeSource(), days=5, now=NOW)
    frame = bt.prepare(series(1101), paper.PARAMS)
    st = fresh_ledger()
    half = {**pos_of("1102", side=1), "half_done": True, "stop": 100.0}
    st["positions"] = [pos_of("1101", side=-1), half]
    d.ctx.update(replay_state=st, last_day=pd.Timestamp("2026-12-24"), prepped={"1101": frame, "1102": frame})
    d.step_tail()
    step = d.rep.steps[-1]
    assert step.ok and step.problems == [], step.problems
    assert any("2 個部位各測停損、停利" in f for f in step.facts)


def test_a_few_new_listings_or_jumpy_stocks_are_not_problems_but_many_are(tmp_path, sim_on):
    class Thin(FakeSource):
        short_codes: set = set()

        def histories(self, codes, listings):
            data = super().histories(codes, listings)
            return {c: (df.tail(60) if c in self.short_codes else df) for c, df in data.items()}
    few = Thin()
    few.short_codes = set(few.codes[:2])
    d, rep = run_dry(tmp_path / "a", few, days=5)
    step = next(s for s in rep.steps if s.name.startswith("②"))
    assert step.problems == [] and any("新上市" in f and "少數，不算問題" in f for f in step.facts)
    many = Thin()
    many.short_codes = set(many.codes[:6])
    d, rep = run_dry(tmp_path / "b", many, days=5)
    assert any("日 K 不足 81 根" in p for p in rep.problems)


# ---------------------------------------------------------------- 休市日行事曆對真實日 K、盤前自我修復（步驟 ⑩）

def test_calendar_is_checked_against_the_index_bars():
    days = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2026-12-14", "2026-12-24") if f"{d:%Y-%m-%d}" != "2026-12-16"]
    r = dr.calendar_problems(days, {"2026-12-18": "寫錯的", "2026-12-25": "行憲紀念日", "2026-12-16": "颱風假（有列）"})
    assert r["phantom"] == ["2026-12-18"]                               # 列了休市，可是那天有 K 棒
    assert r["unlisted"] == []                                           # 12/16 沒有 K 棒、行事曆有列：不是漏列
    assert r["listed"] == 1 and r["first"] == "2026-12-14" and r["last"] == "2026-12-24" and r["bars"] == len(days)
    r = dr.calendar_problems(days, {})
    assert r["unlisted"] == ["2026-12-16"] and r["phantom"] == []        # 沒有 K 棒又沒列：颱風假或漏列
    assert dr.calendar_problems([], {"2026-12-25": "x"})["bars"] == 0


def test_the_calendar_is_only_judged_over_the_years_it_covers():
    """行事曆從最早那一年的 1/1 起才算有負責：更早的平日沒有 K 棒不判漏列（真資料的視窗從 2025-12 起，行事曆從 2026 起）。"""
    days = [f"{d:%Y-%m-%d}" for d in pd.bdate_range("2025-12-22", "2026-01-09") if f"{d:%Y-%m-%d}" not in ("2025-12-25", "2026-01-01", "2026-01-06")]
    r = dr.calendar_problems(days, {"2026-01-01": "開國紀念日"})
    assert r["start"] == "2026-01-01" and r["unlisted"] == ["2026-01-06"]       # 2025-12-25 在行事曆之前不判；2026-01-06 沒列
    assert r["listed"] == 1 and r["phantom"] == []
    r = dr.calendar_problems(days, {})
    assert r["start"] == "2025-12-22" and r["unlisted"] == ["2025-12-25", "2026-01-01", "2026-01-06"]   # 沒有行事曆：全部都要點名
    assert dr.calendar_problems([], {})["start"] is None


def test_next_open_day_skips_weekends_and_listed_closures():
    cal = {"2026-12-25": "行憲紀念日"}
    assert dr.next_open_day("2026-12-24", cal) == "2026-12-28"          # 週五休市、週末不算
    assert dr.next_open_day("2026-12-28", cal) == "2026-12-29"
    assert dr.next_open_day("2026-12-24", {}) == "2026-12-25"


def test_the_shipped_calendar_agrees_with_the_synthetic_index_and_step_10_reports_it(tmp_path, sim_on):
    d, rep = run_dry(tmp_path, days=5)
    step = next(s for s in rep.steps if s.name.startswith("⑩"))
    assert step.ok and step.problems == [], step.problems
    assert any("行事曆" in f and "天休市" in f for f in step.facts)
    assert any("下一個交易日 2026-12-28" in f and "前一個交易日是 2026-12-24" in f for f in step.facts)
    assert any("此來源不提供" in f for f in step.facts)                  # 假來源沒有線上的決策包建構


def test_a_wrong_calendar_is_called_out(tmp_path, sim_on, monkeypatch):
    cal = tmp_path / "cal.yaml"
    cal.write_text("2026-12-22: 寫錯的休市日\n2027-01-04: 之後的休市日\n", encoding="utf-8")       # 12/22 那天加權指數有 K 棒
    monkeypatch.setattr(holidays, "PATH", cal)
    d, rep = run_dry(tmp_path, days=5)
    assert any("行事曆把 2026-12-22（寫錯的休市日）列成休市" in p for p in rep.problems), rep.problems
    monkeypatch.setattr(holidays, "PATH", tmp_path / "missing.yaml")
    d, rep = run_dry(tmp_path / "b", days=5)
    assert any("行事曆" in p and "讀不到或是空的" in p for p in rep.problems)


def test_step_10_runs_the_real_heal_and_the_closed_day_packet(tmp_path, sim_on, monkeypatch):
    """線上用的決策包建構接在假資料上（網路函式換掉）：冷啟動重建、同一個早上不重建、隔天不重建、休市日標休市。"""
    from market_intel import cli
    src = FakeSource()
    monkeypatch.setattr(cli, "_listings", src.listings)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", src.futures)
    monkeypatch.setattr(cli, "_yahoo_histories", lambda want, listings, range_="1y": src.histories(want, listings))
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y": (src.index(), None))
    monkeypatch.setattr(cli, "_margin_rates", src.rates)
    monkeypatch.setattr(cli.overnight, "build", lambda *a, **k: src.overnight())
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {})                       # 步驟 ⑨ 會建收盤前的決策包：報價也不連網
    monkeypatch.setattr(cli.tw_realtime, "fetch_quotes", src.quotes)
    monkeypatch.setattr(cli.sector_flow, "expected_fraction", lambda n: 1.0)

    class Wired(FakeSource):
        live_builders = True

        def slot_packet(self, slot, now):
            return cli._ai_slot_packet(slot, now)
    d, rep = run_dry(tmp_path, Wired(), days=5)
    step = next(s for s in rep.steps if s.name.startswith("⑩"))
    assert step.ok and step.problems == [], step.problems
    text = "\n".join(step.facts)
    assert "冷啟動（沒有候選池與關卡）" in text and "已用 36 檔全市場日 K（到 2026-12-24）當場重建" in text
    assert "同一個早上再建一次" in text and "heal 說明相同" in text
    assert "沒有 heal 欄（正確）" in text and "休市日 2027-01-01（開國紀念日）" in text
    assert "今天有開盤=False" in text and "候選 0 檔" in text
