"""AI 進出場判斷的放空（2026-12-24 使用者：像交易員可以自己進行交易、多空都做，選股組、研究組都有支援）。

大盤空頭（加權收盤 < 60 日線、20 日線 < 60 日線）時，決策包多列放空候選；Claude 對放空候選說 enter ＝ 放空。
驗證、成交、出場、即時停損停利提醒、每日檢討都要認方向。全部用合成資料；數字用獨立算法（bt.size、bt.cost、價差）手算對照，
不是拿程式輸出當答案。只做多的行為另有 tests/test_trade_ai.py 守住（放空關掉時決策包和以前一模一樣）。
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from market_intel import cli, notify
from market_intel.trade import ai_judge, exit_watch, intraday, paper, real, review, statement
from market_intel.trade import backtest as bt

from test_trade_ai import (FUT, LAST_BAR, NAMES, NOW, POST, RATES, TZ, add_bar, ai_on, at, bars, dec_of,  # noqa: F401
                           enter, index_frame, make_inp, pos, quote)

D2 = pd.Timestamp("2026-12-10")
D3 = pd.Timestamp("2026-12-11")


def down_bars(breakdown: bool = True, end: str = LAST_BAR, n: int = 200, base: float = 100.0, drop: float = 60.0) -> pd.DataFrame:
    """一路下跌的股票；breakdown＝最後一天放量跌破（−4%、量 3 倍），日線 sig_a_s 成立。"""
    idx = pd.bdate_range(end=end, periods=n)
    close = pd.Series(np.linspace(base + drop, base, n), index=idx)
    vol = pd.Series(1e6, index=idx)
    if breakdown:
        close.iloc[-1] = close.iloc[-2] * 0.96
        vol.iloc[-1] = 3e6
    return pd.DataFrame({"open": close * 1.005, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": vol})


def chop_index(end: str = LAST_BAR, n: int = 200) -> pd.DataFrame:
    """先漲後急跌：收盤跌破 60 日線、但 20 日線還在 60 日線上 → 既不是多頭、也不是空頭（盤整）。"""
    idx = pd.bdate_range(end=end, periods=n)
    close = pd.Series(np.concatenate([np.linspace(15000, 18000, n - 8), np.linspace(17900, 16600, 8)]), index=idx)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1e9})


def make_short_inp(codes=("8046",), index: pd.DataFrame | None = None, up: bool = False, **kw) -> ai_judge.PacketInput:
    prepped = {c: bt.prepare(down_bars(base=100 + 7 * i), paper.PARAMS) for i, c in enumerate(codes)}
    idx = index if index is not None else index_frame(up)
    return ai_judge.PacketInput(prepped=prepped, futures=FUT, names=NAMES, rates=RATES, alerts=kw.pop("alerts", None) or {},
                                real_st=kw.pop("real_st", None) or real.load(), ai_st=kw.pop("ai_st", None) or paper.load(ai_judge.LEDGER),
                                index_df=idx, day=idx.index[-1], **kw)


def short_packet(slot: str = "post", now=POST, **kw) -> dict:
    return ai_judge.build_packet(slot, now, make_short_inp(**kw))


def sell(code: str = "8046", **kw) -> dict:
    return {"code": code, "action": "enter", "reason": "測試放空", **kw}


def _ledger_plan(qty: int = 1, **item_kw) -> dict:
    """空頭市場的決策包 → 驗證 → 記進 AI 帳的計劃（等明天開盤成交）。"""
    pk = short_packet()
    d = dec_of(sell(qty=qty, **item_kw))
    ast = paper.load(ai_judge.LEDGER)
    res = ai_judge.validate(d, pk, real.load(), ast, ai_judge.settings())
    assert res.accepted, res.rejected
    ai_judge.apply(ast, res, pk, d, POST)
    paper.save(ast, ai_judge.LEDGER)
    return ast["plan"][0]


# ---------------------------------------------------------------- 大盤：多頭／空頭／盤整

def test_market_has_three_regimes_when_shorts_are_on():
    up, dn, chop = index_frame(True), index_frame(False), chop_index()
    assert not bool(bt.market_ok(chop).iloc[-1]) and not bool(bt.market_ok_short(chop).iloc[-1])      # 先確認合成資料真的是盤整
    m = ai_judge._market(up, True)
    assert m["ok"] is True and m["ok_short"] is False and m["regime"] == "多頭"
    m = ai_judge._market(dn, True)
    assert m["ok"] is False and m["ok_short"] is True and m["regime"] == "空頭" and "20 日線 < 60 日線" in m["rule"]
    m = ai_judge._market(chop, True)
    assert m["ok"] is False and m["ok_short"] is False and m["regime"] == "盤整"
    for bad in (None, dn.iloc[:30]):                                                                  # 資料不足：當盤整，不做多也不放空
        m = ai_judge._market(bad, True)
        assert m["ok"] is False and m["ok_short"] is False and m["regime"] == "盤整"


def test_market_with_shorts_off_is_the_old_two_state_output():
    old = ai_judge._market(index_frame(False))
    assert set(old) == {"ok", "regime", "index_close", "ma20", "ma60", "rule"} and old["regime"] == "空頭／盤整"
    assert ai_judge._market(index_frame(True))["regime"] == "多頭"
    assert ai_judge._market(None) == {"ok": False, "regime": "空頭／盤整", "note": "加權指數資料不足，一律當作空頭／盤整"}


# ---------------------------------------------------------------- 決策包：放空候選

def test_short_candidate_numbers_are_the_mirror_of_long(ai_on):
    pk = short_packet()
    assert pk["market"]["regime"] == "空頭" and pk["market"]["ok_short"] is True and pk["rules"]["shorts"] is True
    assert "min_entry" in pk["rules"]["short_note"] and "side＝-1" in pk["rules"]["short_note"]
    c = pk["candidates"][0]
    row = bt.prepare(down_bars(), paper.PARAMS).iloc[-1]
    ref, atr = float(row["close"]), float(row["atr"])
    stop = ref + 1.5 * atr
    assert c["code"] == "8046" and c["side"] == -1 and c["direction"] == "放空" and c["setup"] == "跌破" and "日線跌破" in c["sources"]
    assert c["ref"] == pytest.approx(ref, abs=0.01) and c["atr"] == pytest.approx(atr, abs=0.001)
    assert c["stop"] == pytest.approx(stop, abs=0.01) and c["stop"] > c["ref"]                         # 停損在上方
    assert c["target"] == pytest.approx(ref - 3 * atr, abs=0.02) and c["target"] < c["ref"]            # +2R ＝ 下方 2 × 1.5ATR
    equity = pk["account"]["equity"]
    contract, mult, qty = bt.size(equity, ref, stop, FUT["8046"], paper.PARAMS, RATES["8046"], 0, -1)
    assert (c["sizing"]["contract"], c["sizing"]["mult"], c["sizing"]["qty"]) == (contract, mult, qty) and qty >= 1
    assert c["sizing"]["risk"] == pytest.approx((stop - ref) * mult * qty, abs=1) and c["sizing"]["risk"] <= pk["account"]["risk_cap"]
    assert c["one_lot_loss"] == pytest.approx((stop - ref) * mult, abs=1)
    assert bt.size(equity, ref, stop, FUT["8046"], paper.PARAMS, RATES["8046"], 0, 1) == ("", 0, 0)    # 方向沒帶進去＝停損在進場價上方，算不出口數


def test_no_short_candidates_unless_bear_market_and_shorts_enabled(ai_on):
    assert short_packet(up=True)["candidates"] == [] and short_packet(up=True)["market"]["regime"] == "多頭"
    chop = short_packet(index=chop_index())
    assert chop["candidates"] == [] and chop["market"]["regime"] == "盤整"                              # 盤整：不開新倉
    ai_on["shorts"] = False
    off = short_packet()
    assert off["candidates"] == [] and "ok_short" not in off["market"] and off["market"]["regime"] == "空頭／盤整"
    assert "shorts" not in off["rules"] and "short_note" not in off["rules"]


def test_long_candidates_keep_their_format_and_coexist_with_shorts(ai_on):
    inp = make_short_inp(codes=("2368",))
    inp.prepped["8046"] = bt.prepare(bars(), paper.PARAMS)                                             # 8046 放量突破（做多，逆大盤）
    pk = ai_judge.build_packet("post", POST, inp)
    got = {c["code"]: c for c in pk["candidates"]}
    assert set(got) == {"8046", "2368"}
    assert "side" not in got["8046"] and "direction" not in got["8046"] and got["8046"]["stop"] < got["8046"]["ref"]   # 做多候選沒有新欄位
    assert got["2368"]["side"] == -1 and got["2368"]["stop"] > got["2368"]["ref"]


def test_short_sources_from_pool_and_lists_and_research(ai_on):
    inp = make_short_inp(codes=("8046", "2368"), pool_s={"8046": ["昨晚候選池"]},
                         notes=[{"kind": "盤後強勢標的", "title": "弱勢標的", "codes": ["8046"], "side": -1},
                                {"kind": "領先名單", "title": "盤前領先名單", "codes": ["8046"]}],        # 同一檔也在做多名單裡
                         hurt_of={"8046": [{"topic": "傳統PCB", "date": "2026-12-08", "file": "research/x.md"}]})
    inp.prepped["8046"] = bt.prepare(down_bars(breakdown=False), paper.PARAMS)                          # 8046 沒有跌破訊號，只靠名單進來
    pk = ai_judge.build_packet("post", POST, inp)
    got = {c["code"]: c for c in pk["candidates"]}
    c = got["8046"]
    assert c["side"] == -1 and c["setup"] in ("", "接近跌破") and "昨晚候選池" in c["sources"]
    assert "放空名單·盤後強勢標的：弱勢標的" in c["sources"]
    assert not any("領先名單" in s for s in c["sources"])                                                # 做多名單的來源不混進放空候選
    assert c["research"] == [{"topic": "傳統PCB", "date": "2026-12-08", "file": "research/x.md"}]        # 放空的研究背景＝判定受傷的題材
    assert got["2368"]["research"] == [] and "日線跌破" in got["2368"]["sources"]
    assert pk["candidates"][0]["code"] == "2368"                                                       # 有跌破訊號的排前面（有名單依據但沒訊號的在後）


def test_short_ranking_needs_bearish_backing_not_long_themes(ai_on):
    """做多的依據（題材、事件）不算放空的依據：有研究判定受傷／放空名單點名的排前面，只有做多題材的不算。"""
    hurt = {"8046": [{"topic": "傳統PCB", "date": "2026-12-08", "file": "x.md"}]}
    inp = make_short_inp(codes=("2368", "8046"), themes_of={"2368": ["PCB供需"]}, hurt_of=hurt)          # 2368 先放：同分時原本會排前面
    assert [c["code"] for c in ai_judge.build_packet("post", POST, inp).get("candidates")] == ["8046", "2368"]
    inp = make_short_inp(codes=("2368", "8046"), events_of={"2368": ["事件"]},
                         notes=[{"kind": "盤後強勢標的", "title": "弱勢標的", "codes": ["8046"], "side": -1}])
    assert [c["code"] for c in ai_judge.build_packet("post", POST, inp)["candidates"]] == ["8046", "2368"]


def test_short_notes_are_ignored_when_not_in_a_bear_market(ai_on):
    inp = make_short_inp(up=True, notes=[{"kind": "x", "title": "弱勢標的", "codes": ["8046"], "side": -1}], pool_s={"8046": ["昨晚候選池"]})
    assert ai_judge.build_packet("post", POST, inp)["candidates"] == []                                 # 多頭／盤整時放空名單不產生任何候選


def test_pool_roundtrip_keeps_the_short_side(ai_on):
    inp = make_short_inp(codes=("8046", "2368"))
    inp.prepped["2368"] = bt.prepare(bars(base=107), paper.PARAMS)
    pk = ai_judge.build_packet("post", POST, inp)
    ai_judge.save_pool(pk)
    pool = ai_judge.load_pool()
    assert pool["8046"]["side"] == -1 and "side" not in pool["2368"]
    src, quality = ai_judge.split_pool(pool)
    assert set(src) == {"2368"} and set(quality) == {"2368"}                                            # 放空的不混進做多的候選池
    assert ai_judge.split_pool_short(pool) == {"8046": pool["8046"]["sources"]} and "昨晚候選池" in pool["8046"]["sources"]


def test_live_short_breakdown_and_recompute_in_mid_slot(ai_on):
    class Q:                       # 只要 intraday.check_short／pace 用到的欄位
        def __init__(self, code, price, vol=50000.0):
            self.code, self.name, self.price, self.change_pct, self.volume_lots = code, NAMES.get(code, code), price, -4.0, vol
            self.open, self.high, self.low, self.prev_close, self.time = price * 1.01, price * 1.02, price * 0.99, price / 0.96, "13:05:00"
    lv = {"2368": {"hh20": 250.0, "ll20": 200.0, "ma60": 230.0, "atr": 4.0, "avg_lots": 10000.0, "ret20": -0.1}}
    inp = make_short_inp(codes=("8046",), quotes={"2368": Q("2368", 195.0), "8046": Q("8046", 95.0)}, levels=lv, frac=0.9, market_open=True)
    pk = ai_judge.build_packet("mid", NOW.replace(hour=13, minute=5), inp)
    got = {c["code"]: c for c in pk["candidates"]}
    c = got["2368"]
    assert c["setup"] == "盤中跌破" and c["side"] == -1 and c["live"] is True and c["ref"] == 195.0 and c["sources"] == ["盤中跌破"]
    assert c["stop"] == pytest.approx(195.0 + 1.5 * 4.0) and c["target"] == pytest.approx(195.0 - 2 * 6.0)
    d8 = got["8046"]                                                                                   # 日線跌破的候選：改用即時價重算，方向不變
    assert d8["side"] == -1 and d8["live"] is True and d8["ref"] == 95.0 and d8["stop"] == pytest.approx(95.0 + 1.5 * d8["atr"], abs=0.01)
    # 站在 20 日低之上、或量能步調不足 → 不是盤中跌破
    inp2 = make_short_inp(codes=(), quotes={"2368": Q("2368", 205.0)}, levels=lv, frac=0.9, market_open=True)
    assert ai_judge.build_packet("mid", NOW, inp2)["candidates"] == []
    inp3 = make_short_inp(codes=(), quotes={"2368": Q("2368", 195.0, vol=1000.0)}, levels=lv, frac=0.9, market_open=True)
    assert ai_judge.build_packet("mid", NOW, inp3)["candidates"] == []
    inp4 = make_short_inp(up=True, codes=(), quotes={"2368": Q("2368", 195.0)}, levels=lv, frac=0.9, market_open=True)      # 多頭：不找盤中跌破
    assert ai_judge.build_packet("mid", NOW, inp4)["candidates"] == []


def test_intraday_levels_have_ll20_and_check_short_mirrors_check():
    idx = pd.date_range("2025-01-01", periods=120, freq="B", tz="UTC")
    close = pd.Series(np.linspace(44, 30, 120), index=idx)
    df = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 2_000_000.0})
    lv = intraday.levels({"2367": df})
    assert lv["2367"]["ll20"] == pytest.approx(float(df["low"].tail(20).min())) and lv["2367"]["hh20"] == pytest.approx(float(df["high"].tail(20).max()))
    from market_intel.fetchers.tw_realtime import Quote
    ll, ma60 = lv["2367"]["ll20"], lv["2367"]["ma60"]
    q = Quote("2367", "燿華", "tse", ll - 0.5, 30.0, 30.0, 30.0, ll - 0.6, 1500, "10:00")
    sigs = intraday.check_short({"2367": q}, lv, 0.5)                                                  # 半天 1500 張 vs 正常 1000 張 → 步調 1.5
    assert sigs and sigs[0]["code"] == "2367" and abs(sigs[0]["pace"] - 1.5) < 0.01 and ll - 0.5 < ma60
    assert intraday.check({"2367": q}, lv, 0.5) == []                                                  # 做多的 check 不會把跌破當突破
    q.price = ll + 0.1
    assert intraday.check_short({"2367": q}, lv, 0.5) == []                                            # 沒跌破 20 日低
    q.price = ll - 0.5
    assert intraday.check_short({"2367": q}, {"2367": {k: v for k, v in lv["2367"].items() if k != "ll20"}}, 0.5) == []   # 舊的關卡檔沒有 ll20：略過


# ---------------------------------------------------------------- 決策檔與驗證

def test_parse_decision_min_entry():
    d = ai_judge.parse_decision(json.dumps({"id": "2026-12-10-pre", "decisions": [
        {"code": "8046", "action": "enter", "min_entry": "90.5", "reason": "r"}, {"code": "2368", "action": "enter", "max_entry": 150}]}))
    a, b = d["decisions"]
    assert a["min_entry"] == 90.5 and "max_entry" not in a and b["max_entry"] == 150.0 and "min_entry" not in b
    for bad in ("-3", "0", "NaN", "Infinity"):
        with pytest.raises(ValueError):
            ai_judge.parse_decision('{"id": "2026-12-10-pre", "decisions": [{"code": "8046", "action": "enter", "min_entry": %s}]}' % bad)


def test_validate_short_accepts_with_mirrored_levels(ai_on):
    pk = short_packet()
    c = pk["candidates"][0]
    res = ai_judge.validate(dec_of(sell(qty=99)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert len(res.accepted) == 1 and res.accepted[0]["qty"] == c["sizing"]["qty"] and any("調成" in n for n in res.notes)
    x = res.accepted[0]
    assert x["side"] == -1 and x["counter"] is False and x["fill"] == "open"                           # 空頭放空＝順大盤
    assert x["target_est"] < x["ref"] < x["stop_est"] and x["stop_est"] == pytest.approx(c["ref"] + 1.5 * c["atr"], abs=0.01)
    assert x["risk_est"] == pytest.approx((x["stop_est"] - x["ref"]) * x["mult"] * x["qty"]) and 0 < x["risk_est"] <= pk["account"]["risk_cap"] + 1e-6
    assert x["margin_est"] == pytest.approx(x["ref"] * x["mult"] * x["qty"] * RATES["8046"])


def test_validate_short_uses_min_entry_not_max_entry(ai_on):
    pk = short_packet()
    ref = pk["candidates"][0]["ref"]
    res = ai_judge.validate(dec_of(sell(min_entry=ref + 1)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert res.accepted == [] and "不追低價" in res.rejected[0]["why"]                                    # 不追低價高於參考價：照規則拒絕
    ok = ai_judge.validate(dec_of(sell(min_entry=ref)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert len(ok.accepted) == 1 and ok.accepted[0]["min_entry"] == ref
    odd = ai_judge.validate(dec_of(sell(max_entry=ref - 5)), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert len(odd.accepted) == 1 and "min_entry" in odd.accepted[0]                                    # 放空不看 max_entry（那是做多的）


def test_validate_counter_regime_is_per_side(ai_on):
    inp = make_short_inp(codes=("2368",))
    inp.prepped["8046"] = bt.prepare(bars(), paper.PARAMS)                                             # 8046 做多突破（空頭時逆大盤）
    pk = ai_judge.build_packet("post", POST, inp)
    res = ai_judge.validate(dec_of(enter("8046"), sell("2368")), pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    by = {x["code"]: x for x in res.accepted}
    assert by["8046"]["counter"] is True and by["2368"]["counter"] is False and res.rejected == []     # 順大盤的放空不占逆大盤名額
    # 同樣的決策包若大盤不再是空頭（手動改欄位模擬）：放空變成逆大盤，名額 1 用完後第二檔被擋
    pk2 = {**pk, "market": {**pk["market"], "ok_short": False}}
    res2 = ai_judge.validate(dec_of(enter("8046"), sell("2368")), pk2, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert [x["code"] for x in res2.accepted] == ["8046"] and res2.rejected[0]["code"] == "2368"
    assert "大盤不是空頭，放空算逆大盤，名額已用完（最多 1 檔）" in res2.rejected[0]["why"]
    res3 = ai_judge.validate(dec_of(sell("2368"), enter("8046")), pk2, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    assert [x["code"] for x in res3.accepted] == ["2368"] and res3.accepted[0]["counter"] is True
    assert "大盤空頭／盤整，逆大盤名額已用完（最多 1 檔）" in res3.rejected[0]["why"]


def test_validate_short_respects_slots_and_held(ai_on):
    pk = short_packet()
    ast = paper.load(ai_judge.LEDGER)
    ast["positions"] = [{"code": "8046", "name": "南電", "contract": "QSF", "mult": 100, "qty": 1, "entry": 100.0, "stop": 106.0, "r0": 6.0,
                         "side": -1}]
    res = ai_judge.validate(dec_of(sell()), pk, real.load(), ast, ai_on)
    assert not res.accepted and "已持有" in res.rejected[0]["why"]
    ast["positions"] = []
    ast["plan"] = [{"code": c, "name": c, "mult": 100, "qty": 1, "ref": 100.0, "side": -1} for c in ("1101", "1102", "1216")]
    res = ai_judge.validate(dec_of(sell()), pk, real.load(), ast, ai_on)
    assert not res.accepted and "已滿" in res.rejected[0]["why"]                                         # 放空和做多共用 3 檔名額


def test_short_messages(ai_on):
    pk = short_packet()
    ref = pk["candidates"][0]["ref"]
    dec = dec_of(sell(min_entry=ref - 1, qty=1) | {"min_entry": ref}, summary="空頭放空")
    res = ai_judge.validate(dec, pk, real.load(), paper.load(ai_judge.LEDGER), ai_on)
    msg = ai_judge.format_message(pk, dec, res, ai_on)
    assert "🟣 放空｜小型南電（8046）QSF 1 口｜跌破" in msg and f"不追低過 {ref:,.2f}" in msg
    assert "放空是 AI 模擬帳的單" in msg and "成交後回報" not in msg and "沒進 名稱" in msg                     # 空單不用回報成交
    assert "＋1.5ATR，在進場價上方" in msg and "先補一半" in msg and "🔴 空頭（可放空）" in msg and "🟢 進場" not in msg
    assert ai_judge._regime_label({"ok": True}) == "🟢 多頭" and ai_judge._regime_label({"ok": False}) == "🔴 空頭／盤整"
    assert ai_judge._regime_label({"ok": False, "ok_short": False}) == "🟡 盤整（不開新倉）"
    long_msg = ai_judge._entry_text({"name": "南電", "mult": 100, "code": "8046", "contract": "QSF", "qty": 1, "setup": "突破",
                                     "applies": "今天開盤", "ref": 100.0, "max_entry": 101.0, "stop_est": 94.0, "target_est": 112.0,
                                     "risk_est": 600.0, "margin_est": 2160.0, "counter": True, "reason": "測試"}, 1)
    assert long_msg.startswith("🟢 進場｜") and "不追高過 101.00" in long_msg and "⚠️ 逆大盤單：大盤空頭／盤整，逆大盤最多同時 1 檔" in long_msg   # 做多的文字和以前一模一樣


# ---------------------------------------------------------------- AI 模擬帳：成交、出場、帳面

def test_ledger_short_fill_stop_and_costs(ai_on):
    plan = _ledger_plan(qty=1)
    assert plan["side"] == -1 and plan["min_entry"] is None
    d1 = add_bar(down_bars(), "2026-12-10", o=95.0, h=96.0, low=93.5, c=94.0)
    prepped = {"8046": bt.prepare(d1, paper.PARAMS)}
    events = ai_judge.settle_ledger(D2, prepped, RATES, "2026-12-10")
    st = paper.load(ai_judge.LEDGER)
    pos_ = st["positions"][0]
    stop = 95.0 + 1.5 * plan["atr"]
    assert pos_["side"] == -1 and pos_["qty"] == 1 and pos_["entry"] == 95.0 and pos_["contract"] == plan["contract"]
    assert pos_["stop"] == pytest.approx(stop) and pos_["r0"] == pytest.approx(1.5 * plan["atr"]) and pos_["r0"] > 0
    assert pos_["fills"][0]["k"] == "in" and pos_["fills"][0]["px"] == 95.0 and st["plan"] == []
    assert events and events[0].startswith("🟣 AI 帳放空 8046 南電") and "停損" in events[0] and "進場價上方" in events[0]
    assert pos_["realized"] == pytest.approx(-bt.cost(95.0, 100, 1))                                   # 進場成本先記成已實現的負數
    # 隔天碰到停損：以停損價（開盤沒跳空）回補，虧損 ＝ 價差 × 每口股數 ＋ 進出場成本
    d2 = add_bar(d1, "2026-12-11", o=96.0, h=stop + 1.0, low=95.5, c=stop + 0.5)
    events = ai_judge.settle_ledger(D3, {"8046": bt.prepare(d2, paper.PARAMS)}, RATES, "2026-12-11")
    st = paper.load(ai_judge.LEDGER)
    c = st["closed"][0]
    pnl = -(stop - 95.0) * 100 - bt.cost(95.0, 100, 1) - bt.cost(stop, 100, 1)
    assert st["positions"] == [] and c["side"] == -1 and c["reason"] == "停損" and c["exit"] == pytest.approx(stop)
    assert c["pnl"] == round(pnl) and c["pnl"] < 0 and c["r"] == pytest.approx(pnl / (1.5 * plan["atr"] * 100), abs=0.01)
    assert any("模擬回補 8046" in e for e in events) and "出場" not in " ".join(e for e in events if "8046" in e)
    assert st["equity"] == pytest.approx(st["capital"] + c["pnl"], abs=1)                                # 權益只在整筆平倉時結算
    # 成交明細檔：放空／回補的字眼、方向都對（conftest 把檔案導到暫存資料夾）
    text = statement.reply("AI", paper.load, True)
    assert f"放空：1 筆 {c['pnl']:+,}" in text and "做多：0 筆" in text and "回補" in text and "放空" in text.split("【已平倉")[1]


def test_ledger_short_skips_when_open_below_min_entry_or_locked_down(ai_on):
    plan = _ledger_plan(qty=1)
    st = paper.load(ai_judge.LEDGER)
    st["plan"][0]["min_entry"] = plan["ref"] - 1.0
    paper.save(st, ai_judge.LEDGER)
    d1 = add_bar(down_bars(), "2026-12-10", o=plan["ref"] - 5, h=plan["ref"] - 3, low=plan["ref"] - 8, c=plan["ref"] - 6)
    events = ai_judge.settle_ledger(D2, {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    assert paper.load(ai_judge.LEDGER)["positions"] == [] and any("不追低價" in e for e in events)
    # 開盤跌停鎖死（開＝高＝低、跌幅 ≥ 9.4%）：放不到空
    st = paper.load(ai_judge.LEDGER)
    st.update(plan=[{**plan, "min_entry": None}], last_date=None)
    paper.save(st, ai_judge.LEDGER)
    last = float(down_bars()["close"].iloc[-1])
    lock = round(last * 0.9, 2)
    d1 = add_bar(down_bars(), "2026-12-10", o=lock, h=lock, low=lock, c=lock)
    events = ai_judge.settle_ledger(D2, {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    assert paper.load(ai_judge.LEDGER)["positions"] == [] and any("跌停鎖死" in e for e in events)


def test_ledger_short_close_slot_fills_at_close_and_respects_lock(ai_on):
    plan = _ledger_plan(qty=1)
    base = {**plan, "fill": "close", "plan_date": "2026-12-10"}
    st = paper.load(ai_judge.LEDGER)
    st["plan"] = [base]
    paper.save(st, ai_judge.LEDGER)
    d1 = add_bar(down_bars(), "2026-12-10", o=96.0, h=96.5, low=93.0, c=93.5)
    ai_judge.settle_ledger(D2, {"8046": bt.prepare(d1, paper.PARAMS)}, RATES, "2026-12-10")
    p1 = paper.load(ai_judge.LEDGER)["positions"][0]
    assert p1["side"] == -1 and p1["entry"] == 93.5 and p1["days"] == 0 and p1["stop"] == pytest.approx(93.5 + 1.5 * plan["atr"])


def test_ledger_section_marks_shorts_to_market_with_the_right_sign(ai_on):
    _ledger_plan(qty=1)
    d1 = add_bar(down_bars(), "2026-12-10", o=95.0, h=96.0, low=92.0, c=93.0)                          # 收 93：放空 95 的浮盈
    prepped = {"8046": bt.prepare(d1, paper.PARAMS)}
    events = ai_judge.settle_ledger(D2, prepped, RATES, "2026-12-10")
    st = paper.load(ai_judge.LEDGER)
    section = ai_judge.ledger_section(events, D2, prepped)
    x = st["positions"][0]
    mtm = (95.0 - 93.0) * 100 + x["realized"]
    assert f"權益 {st['equity'] + mtm:,.0f}" in section and "持倉 1" in section
    st["plan"] = [{"code": "2368", "name": "金像電", "qty": 2, "side": -1}, {"code": "1101", "name": "台泥", "qty": 1}]
    paper.save(st, ai_judge.LEDGER)
    assert "2368 金像電 放空 2口" in ai_judge.ledger_section([], D2, prepped) and "1101 台泥 1口" in ai_judge.ledger_section([], D2, prepped)


def test_packet_lists_short_positions_and_plans_with_direction(ai_on):
    ast = paper.load(ai_judge.LEDGER)
    ast["positions"] = [{"code": "2368", "name": "金像電", "contract": "QXF", "mult": 100, "qty": 2, "entry": 100.0, "stop": 106.0, "r0": 6.0,
                         "side": -1, "half_done": False, "days": 1, "realized": 0.0}]
    ast["plan"] = [{"code": "8046", "name": "南電", "contract": "QSF", "qty": 1, "ref": 95.0, "side": -1, "mult": 100, "applies": "今天開盤"}]
    inp = make_short_inp(codes=("2368",), ai_st=ast)
    inp.prepped["2368"] = bt.prepare(down_bars(breakdown=False, base=87.0), paper.PARAMS)
    pk = ai_judge.build_packet("pre", NOW, inp)
    p = pk["positions"][0]
    last = float(inp.prepped["2368"]["close"].iloc[-1])
    assert p["side"] == -1 and p["direction"] == "放空" and p["target"] == pytest.approx(100.0 - 2 * 6.0)
    assert p["unrealized"] == pytest.approx(round((100.0 - last) * 100 * 2), abs=1)                     # 放空：價格下跌＝浮盈
    assert pk["pending"][0]["side"] == -1


# ---------------------------------------------------------------- 盤中停損／停利提醒

def spos(**kw) -> dict:
    return pos(entry=100.0, stop=106.0, r0=6.0, side=-1, **kw)                                         # 放空 100、停損 106（上方）、+2R ＝ 88


def test_exit_short_rows_and_stop_alert():
    ast = {"positions": [spos(qty=2), pos("2368", "金像電", contract="QXF")]}
    rows = {r["code"]: r for r in exit_watch.rows({"positions": []}, ast, {})}
    assert rows["8046"]["side"] == -1 and rows["8046"]["stop"] == 106.0 and rows["8046"]["r0"] == 6.0 and "side" not in rows["2368"]
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    rs = list(rows.values())
    assert w.check(rs, {"8046": quote("8046", 105.9)}, at("10:00:00")) == []                           # 還沒到停損
    due = w.check(rs, {"8046": quote("8046", 106.0)}, at("10:00:10"))
    assert len(due) == 1 and due[0]["key"] == "2026-12-10:8046:stop"
    t = due[0]["text"]
    assert t.startswith("🔴 停損回補 10:00") and "（空單）" in t and "停損 106.00" in t and "放空價 100.00" in t
    assert "請回補 2 口" in t and "賣 南電" not in t and "沒進 南電" in t                                # 空單不用回報成交（real 帳只記做多）；「沒進」仍可取消追蹤
    # 方向不能弄反：價格飆很高，做多的是 +2R 停利、不是停損；價格跌很深，放空的是 +2R 停利、不是停損
    w2 = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    assert {a["key"].split(":")[-1] for a in w2.check([rows["2368"]], {"2368": quote("2368", 500.0)}, at("10:00:20"))} == {"target"}
    assert {a["key"].split(":")[-1] for a in w2.check([rows["8046"]], {"8046": quote("8046", 50.0)}, at("10:00:20"))} == {"target"}
    assert w2.check([rows["2368"]], {"2368": quote("2368", 99.0)}, at("10:00:30")) == []                  # 做多：高於停損 94、未到 +2R
    assert [a["key"] for a in w2.check([rows["2368"]], {"2368": quote("2368", 94.0)}, at("10:00:40"))] == ["2026-12-10:2368:stop"]


def test_exit_short_target_alert_and_one_lot_breakeven():
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    two = exit_watch.rows({"positions": []}, {"positions": [spos(qty=2)]}, {})
    assert w.check(two, {"8046": quote("8046", 88.1)}, at("10:00:00")) == []                           # +2R ＝ 100 − 2×6 ＝ 88，還差一點
    due = w.check(two, {"8046": quote("8046", 88.0)}, at("10:00:10"))
    t = due[0]["text"]
    assert t.startswith("🎯 停利回補 10:00") and "到 +2R 88.00" in t and "建議先回補 1 口（共 2 口）" in t and "停損移到成本 100.00" in t and due[0]["bkey"] is None
    one = exit_watch.rows({"positions": []}, {"positions": [spos(qty=1)]}, {})
    due = w.check(one, {"8046": quote("8046", 87.0)}, at("10:01:00"))
    assert "只有 1 口不分批" in due[0]["text"] and due[0]["bkey"]                                      # 1 口：記下停損已移到成本
    be = {due[0]["bkey"]: "2026-12-10"}
    later = exit_watch.rows({"positions": []}, {"positions": [spos(qty=1)]}, {}, be=be)
    assert later[0]["half_done"] is True and later[0]["stop"] == 100.0                                  # 放空：停損往下移到成本（不是往上）
    w2 = exit_watch.ExitWatch("2026-12-11", be=be, confirm_sec=0)
    assert w2.check(later, {"8046": quote("8046", 99.9)}, at("10:00:00")) == []
    due = w2.check(later, {"8046": quote("8046", 100.0)}, at("10:00:10"))
    assert due[0]["text"].startswith("🔴 保本回補") and "+2R 已到過" in due[0]["text"]
    assert [a for a in w2.check(later, {"8046": quote("8046", 70.0)}, at("10:00:30")) if a["key"].endswith(":target")] == []   # 移停損後不再喊 +2R


def test_exit_short_plan_rows_use_open_and_min_entry():
    plan = {"code": "1101", "name": "台泥", "contract": "QCF", "mult": 100, "qty": 1, "atr": 2.0, "min_entry": 36.0, "fill": "open", "side": -1}
    ast = {"positions": [], "plan": [plan]}
    r = exit_watch.rows({"positions": []}, ast, {"1101": quote("1101", 37.0, open_=37.0)})[0]
    assert r["src"] == "plan" and r["side"] == -1 and r["entry"] == 37.0 and r["stop"] == pytest.approx(40.0) and r["r0"] == pytest.approx(3.0)
    assert exit_watch.rows({"positions": []}, ast, {"1101": quote("1101", 35.0, open_=35.0)}) == []      # 開盤低過不追低價：AI 帳也會放棄
    w = exit_watch.ExitWatch("2026-12-10", confirm_sec=0)
    t = w.check([r], {"1101": quote("1101", 40.0, open_=37.0)}, at("10:00:00"))[0]["text"]
    assert "停損回補" in t and "AI 放空，依今天開盤價 37.00 計" in t and "沒進 台泥" in t
    assert exit_watch.tracked_codes({"positions": []}, ast) == ["1101"]


# ---------------------------------------------------------------- 每日檢討

def _short_closed(**kw) -> dict:
    return {"code": "8046", "name": "南電", "contract": "QSF", "mult": 100, "qty0": 2, "entry_date": "2026-12-10", "entry": 100.0,
            "r0": 4.0, "side": -1, "exit_date": "2026-12-14", "exit": 104.0, "pnl": -800, "r": -1.0, "reason": "停損", "half_done": False,
            "days": 3, **kw}


def _seg(highs, lows) -> pd.DataFrame:
    idx = pd.bdate_range("2026-12-10", periods=len(highs))
    return pd.DataFrame({"open": 100.0, "high": highs, "low": lows, "close": 100.0, "volume": 1e6}, index=idx)


def test_review_closed_row_for_shorts():
    p = paper.PARAMS
    r = review.closed_row(_short_closed(), _seg([101.0, 105.0, 104.0], [98.0, 96.0, 99.0]), p, "ai")
    assert r["side"] == -1 and r["stop0"] == 104.0 and r["target"] == 92.0                              # 停損在上方、+2R 在下方
    assert r["mfe_r"] == pytest.approx((100 - 96) / 4) and r["mae_r"] == pytest.approx((100 - 105) / 4)  # 放空：最有利＝最低價、最不利＝最高價
    assert r["flags"] == []                                                                            # 剛好出在停損價：沒有滑價提醒
    slip = review.closed_row(_short_closed(exit=105.0), _seg([101.0, 105.0, 104.0], [98.0, 96.0, 99.0]), p, "ai")
    assert any("比停損價 104.00 差 -0.2R" in f for f in slip["flags"])                                   # 出在比停損價高 1 元＝多虧 0.25R
    win = review.closed_row(_short_closed(exit=92.0, pnl=1600, r=2.0, reason="停利"), _seg([101.0, 99.0, 95.0], [98.0, 94.0, 90.0]), p, "ai")
    assert win["mfe_r"] == pytest.approx(2.5) and win["capture"] == pytest.approx(0.8)                  # 每口賺 8 ÷ 最低點跌幅 10
    long_ = review.closed_row({k: v for k, v in _short_closed().items() if k != "side"} | {"entry": 100.0, "r0": 4.0, "exit": 96.0, "pnl": -800},
                              _seg([101.0, 105.0, 104.0], [98.0, 96.0, 99.0]), p, "real")
    assert "side" not in long_ and long_["stop0"] == 96.0 and long_["mfe_r"] == pytest.approx(1.25)       # 做多的算法不變


def test_review_open_row_and_account_total_for_shorts():
    p = paper.PARAMS
    d = _seg([101.0, 100.0], [98.0, 94.0]).assign(close=[97.0, 95.0])
    x = {"code": "8046", "name": "南電", "contract": "QSF", "mult": 100, "qty": 1, "entry_date": "2026-12-09", "entry": 100.0, "stop": 104.0,
         "r0": 4.0, "side": -1, "half_done": False, "days": 2, "realized": 30.0}
    r = review.open_row(x, d, pd.Timestamp("2026-12-11"), p, "ai")
    assert r["side"] == -1 and r["target"] == 92.0 and r["close"] == 95.0
    assert r["today_pnl"] == 200 and r["unreal"] == 500 and r["r_now"] == pytest.approx(1.25)           # 97 → 95：放空賺 2 × 100；成本 100 → 95：賺 500
    assert r["to_stop_r"] == pytest.approx(2.25) and r["to_target_r"] == pytest.approx(0.75)
    eq, floating, total = review.account_total("ai", {"equity": 500000, "positions": [x]}, {"8046": 95.0})
    assert floating == pytest.approx(500 + 30) and total == pytest.approx(500530)
    txt = "\n".join(review.account_text({"label": "AI 帳", "date": "2026-12-11", "day_pnl": 200, "prev_date": "2026-12-10", "total": 500530,
                                        "cum": 530, "cum_pct": 0.001, "positions": [r], "stats": {}, "drawdown": {},
                                        "closed_new": [review.closed_row(_short_closed(), d, p, "ai")]}, 6))
    assert "回補（放空單）" in txt and "（空單）" in txt and "放空價 100.00" in txt


# ---------------------------------------------------------------- 清單：做多／放空分開存檔給 AI

def test_route_notes_long_and_short_codes_separately(ai_on, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    assert ai_judge.route("可卡位標的", "文字", codes=["2330"], short_codes=["8046"], title="T", now=NOW) is True
    assert sent == []                                                                                  # mute_lists（預設）：只存檔
    notes = ai_judge.notes_for("2026-12-10")
    assert [(n["codes"], n.get("side")) for n in notes] == [(["2330"], None), (["8046"], -1)]
    ai_on["mute_lists"] = False                                                                        # 沒靜音：照推，同時也存檔讓 AI 看得到
    assert ai_judge.route("領先名單", "照推", codes=["1101"], now=NOW) is True
    assert sent == [("trade", "照推")] and ai_judge.notes_for("2026-12-10")[-1]["codes"] == ["1101"]


def test_route_when_disabled_never_notes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    assert ai_judge.route("可卡位標的", "文字", codes=["2330"], short_codes=["8046"]) is True
    assert sent == [("trade", "文字")] and ai_judge.notes_for("2026-12-10") == []


def test_note_picks_only_when_enabled(ai_on, monkeypatch):
    ai_judge.note_picks("盤後強勢標的", "選股組強勢標的", ["2330", "2454"], "文字", NOW)
    ai_judge.note_picks("盤後弱勢標的", "選股組弱勢標的", ["8046"], "文字", NOW, side=-1)
    ai_judge.note_picks("盤後弱勢標的", "空的", [], "文字", NOW, side=-1)                                # 沒有代號不記
    notes = ai_judge.notes_for("2026-12-10")
    assert [(n["kind"], n["codes"], n.get("side")) for n in notes] == [("盤後強勢標的", ["2330", "2454"], None), ("盤後弱勢標的", ["8046"], -1)]
    ai_on["enabled"] = False
    ai_judge.note_picks("盤後強勢標的", "x", ["1101"], "文字", NOW)
    assert len(ai_judge.notes_for("2026-12-10")) == 2


# ---------------------------------------------------------------- cli 接線

def test_cli_pre_packet_reads_short_pool_and_notes(ai_on, monkeypatch):
    from test_trade_ai import _wire_network
    _wire_network(monkeypatch)
    inp = make_short_inp(codes=("2368",))
    ai_judge.save_pool(ai_judge.build_packet("post", POST, inp))                                       # 昨晚：空頭、2368 放空候選
    assert ai_judge.load_pool()["2368"]["side"] == -1
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y": (index_frame(False), None))   # 大盤仍是空頭
    monkeypatch.setattr(cli, "_yahoo_histories", lambda want, listings, range_="1y": {c: down_bars(breakdown=False) for c in want})
    ai_judge.note("盤後強勢標的", "選股組弱勢標的", ["8046"], "文字", NOW, side=-1)                       # 今天被存檔的放空名單
    pk = cli._ai_slot_packet("pre", NOW)
    got = {c["code"]: c for c in pk["candidates"]}
    assert set(got) == {"8046", "2368"} and all(c["side"] == -1 for c in got.values())
    assert "昨晚候選池" in got["2368"]["sources"] and any(s.startswith("放空名單") for s in got["8046"]["sources"])


def test_cli_ai_context_exposes_hurt_topics(monkeypatch):
    from market_intel import research
    monkeypatch.setattr(research, "load_index", lambda: {"AI伺服器": {"date": "2026-12-08", "file": "a.md", "codes": ["2330", "3037"],
                                                                      "hurt_codes": ["3037"]},
                                                        "舊索引": {"date": "2026-11-01", "file": "b.md", "codes": ["2368"]}})
    ctx = cli._ai_context("2026-12-10")
    assert set(ctx["research_of"]) == {"2330", "3037", "2368"}                                         # 做多的研究背景照舊（含受傷股的既有行為）
    assert ctx["hurt_of"] == {"3037": [{"topic": "AI伺服器", "date": "2026-12-08", "file": "a.md"}]}   # 舊索引沒有 hurt_codes＝沒有放空背景
