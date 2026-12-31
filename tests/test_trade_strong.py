"""流動性濾網、大盤不是多頭時的領漲股、強勢股模式（分批進場、不賣一半、移動停損）與研究回測。

使用者 2026-12-31 看到模擬帳 B 放空了成交量很小的股票，要求避開低流動性、大盤下跌時找比大盤強的股票、再開一個強勢股交易員帳（有加碼、風險可以放大）。
這裡守的事：
1. 新選項預設全關，關閉時引擎的結果和加之前逐筆相同（舊的黃金測試在 test_trade_short.py）；強勢股模式在「不分批、賣一半、不移動停損」時和一般模式逐筆相同。
2. 流動性濾網（min_value）、容量上限（cap_value_pct）、一字漲停買不到（long_lock）、大盤不是多頭時的領漲股（bear_long／rs_all）各自真的有擋。
3. 強勢股模式每個出場／補碼分支（停損、跳空、突破加碼、拉回加碼、不賣一半、移動停損、時間停損）單日判斷。
4. 研究回測（strong_backtest）的情境表、統計、報表、指令與雲端工作流程。
合成資料只能驗證程式有做對事；真實行情的成績要看雲端回測（GitHub Actions 的 strong-backtest）。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from market_intel import cli, research
from market_intel.trade import backtest as bt
from market_intel.trade import strong_backtest as sb

from test_trade_short import make_data

ROOT = Path(__file__).resolve().parent.parent

# 事件研究的參數：不受名額、準備金限制，每筆風險固定（trade/strong_backtest.py 的 EV）
EV = dict(sb.EV)


def sig(res):
    return [(t["code"], t["setup"], t["entry_date"], t["exit_date"], t["reason"], round(t["pnl"], 2)) for t in res["trades"]]


def scaled(data, factors):
    """各檔成交量乘上不同倍數（價格不動，訊號不變，只改成交值）。"""
    out = {}
    for c, f in zip(sorted(data), factors):
        d = data[c].copy()
        d["volume"] = d["volume"] * f
        out[c] = d
    return out


# ---------------------------------------------------------------- 1. 預設全關、結果不變

def test_new_options_are_off_by_default():
    p = bt.Params()
    assert (p.min_value, p.cap_value_pct, p.long_lock, p.bear_long, p.rs_all, p.ctx, p.strong) == (0.0, 0.0, False, False, False, False, False)
    assert (p.half_out, p.trail_atr, p.scale, p.rank_by) == (True, 0.0, "", "vr")


@pytest.mark.parametrize("kw", [{}, {"exit_ma": "ma20"}, {"exit_ma": "ma20", "capital": 500_000},
                                {"exit_ma": "ma20", "max_pos": 5, "capital": 500_000}])
def test_strong_mode_without_its_options_is_the_plain_long_run(kw):
    data, fut, index_df = make_data()
    a = bt.run(data, fut, index_df, bt.Params(**kw))
    b = bt.run(data, fut, index_df, bt.Params(strong=True, **kw))
    assert sig(a) == sig(b) and a["期末權益"] == b["期末權益"] and len(a["trades"]) > 20


def test_recording_the_context_changes_nothing_else():
    data, fut, index_df = make_data()
    a = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", capital=500_000))
    b = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", capital=500_000, ctx=True))
    assert sig(a) == sig(b)
    assert all(t["ctx"] == {} for t in a["trades"])
    keys = {"regime", "val20", "rs", "ret20", "rel20", "vr", "ext20", "gap", "atr_pct", "trend", "locked"}
    assert all(set(t["ctx"]) == keys and t["ctx"]["regime"] in sb.REGIMES for t in b["trades"])


def test_strong_mode_cannot_be_combined_with_pyramid_intraday_or_shorts():
    data, fut, index_df = make_data(n_stocks=2, n=300)
    for kw in ({"pyramid": True}, {"intraday": True}, {"shorts": True}):
        with pytest.raises(ValueError, match="強勢股模式只做多"):
            bt.run(data, fut, index_df, bt.Params(strong=True, **kw))


# ---------------------------------------------------------------- 2. 流動性、容量、漲停買不到、領漲股

def test_size_respects_the_notional_cap():
    p = bt.Params(capital=500_000)
    info = {"mini": "M", "std": "S"}
    assert bt.size(500_000, 100.0, 90.0, info, p) == ("M", 100, 10)                      # 風險 1 萬 ÷ (10 × 100) ＝ 10 口
    assert bt.size(500_000, 100.0, 90.0, info, p, max_notional=50_000) == ("M", 100, 5)   # 名目金額 ≤ 5 萬 ＝ 5 口
    assert bt.size(500_000, 100.0, 90.0, info, p, max_notional=5_000) == ("", 0, 0)       # 連 1 口都放不下就不做（一口名目 1 萬）
    assert bt.size(500_000, 100.0, 90.0, info, p, max_notional=0) == ("M", 100, 10)       # 0＝不限


def test_min_value_keeps_the_cold_stocks_out_and_the_liquid_ones_in():
    data, fut, index_df = make_data(n_stocks=6, n=450)
    codes = sorted(data)
    data = scaled(data, [0.01, 0.01, 0.01, 1, 1, 1])                                      # 前三檔成交值小了 100 倍（約 0.01 億）
    base = bt.run(data, fut, index_df, bt.Params(**EV))
    assert {t["code"] for t in base["trades"]} & set(codes[:3])                           # 不擋的時候冷門股也有單
    res = bt.run(data, fut, index_df, bt.Params(**EV, min_value=0.5e8))
    assert res["trades"] and {t["code"] for t in res["trades"]} <= set(codes[3:])
    assert all(t["ctx"]["val20"] * 1e8 >= 0.5e8 for t in res["trades"])
    none = bt.run(data, fut, index_df, bt.Params(**EV, min_value=1e12))
    assert none["trades"] == []                                                           # 沒有一檔過門檻：不做


def test_min_value_is_also_applied_to_the_short_side_and_to_extra_signals():
    data, fut, index_df = make_data(n_stocks=6, n=450)
    data = scaled(data, [0.01] * 3 + [1] * 3)
    res = bt.run(data, fut, index_df, bt.Params(**EV, shorts=True, min_value=0.5e8))
    assert {t["side"] for t in res["trades"]} == {1, -1}
    assert all(t["ctx"]["val20"] * 1e8 >= 0.5e8 for t in res["trades"])
    cold = sorted(data)[0]
    extra = {d: [(1.0, cold, "領先")] for d in list(index_df.index)[100:400:3]}
    res = bt.run(data, fut, index_df, bt.Params(**EV, min_value=0.5e8), None, extra)
    assert all(t["code"] != cold for t in res["trades"])
    res = bt.run(data, fut, index_df, bt.Params(**EV), None, extra)
    assert any(t["code"] == cold and t["setup"] == "領先" for t in res["trades"])          # 沒開濾網就收得進去


def test_a_stock_without_a_20_day_turnover_is_not_traded_when_the_filter_is_on():
    data, fut, index_df = make_data(n_stocks=3, n=300)
    c = sorted(data)[0]
    data[c] = data[c].assign(volume=np.nan)                                               # 沒有成交量資料：算不出成交值
    res = bt.run(data, fut, index_df, bt.Params(**EV, min_value=1.0))
    assert all(t["code"] != c for t in res["trades"])


def test_cap_value_pct_limits_the_position_to_a_share_of_the_daily_turnover():
    data, fut, index_df = make_data(n_stocks=6, n=450)
    p = dict(capital=500_000, exit_ma="ma20", ctx=True)
    free = bt.run(data, fut, index_df, bt.Params(**p))
    capped = bt.run(data, fut, index_df, bt.Params(**p, cap_value_pct=0.0002))
    assert capped["trades"] and sum(t["qty0"] * t["mult"] for t in capped["trades"]) < sum(t["qty0"] * t["mult"] for t in free["trades"])
    for t in capped["trades"]:
        assert t["qty0"] * t["mult"] * t["entry"] <= 0.0002 * t["ctx"]["val20"] * 1e8 * (1 + 1e-9)


def test_a_flat_limit_up_open_cannot_be_bought_when_long_lock_is_on():
    data, fut, index_df = make_data(n_stocks=6, n=450)
    kw = dict(capital=500_000, exit_ma="ma20", ctx=True)
    base = bt.run(data, fut, index_df, bt.Params(**kw))
    t = base["trades"][3]
    d = data[t["code"]].copy()
    day = pd.Timestamp(t["entry_date"]).tz_localize("UTC") if d.index.tz is not None and pd.Timestamp(t["entry_date"]).tzinfo is None else pd.Timestamp(t["entry_date"])
    i = d.index.get_loc(day)
    px = float(d["close"].iloc[i - 1]) * 1.095
    d.iloc[i, [d.columns.get_loc(c) for c in ("open", "high", "low", "close")]] = px      # 一字漲停：開＝高＝低＝收
    data2 = {**data, t["code"]: d}
    on = bt.run(data2, fut, index_df, bt.Params(**kw, long_lock=True))
    off = bt.run(data2, fut, index_df, bt.Params(**kw))
    key = lambda r: {(x["code"], x["entry_date"]) for x in r["trades"]}                    # noqa: E731
    assert (t["code"], t["entry_date"]) in key(off) and (t["code"], t["entry_date"]) not in key(on)
    locked = [x for x in off["trades"] if x["code"] == t["code"] and x["entry_date"] == t["entry_date"]]
    assert locked and locked[0]["ctx"]["locked"] is True and locked[0]["ctx"]["gap"] > 0.09


def test_non_bull_longs_only_come_through_when_bear_long_is_on_and_only_the_leaders():
    data, fut, index_df = make_data(n_stocks=10, n=450)
    closed = bt.run(data, fut, index_df, bt.Params(**EV))
    assert {t["ctx"]["regime"] for t in closed["trades"]} == {"多頭"}                      # 現行：大盤不是多頭就不開多單
    wide = bt.run(data, fut, index_df, bt.Params(**EV, bear_long=True, rs_min=0.0, rel_min=-9.0, rs_trend=False))
    assert {t["ctx"]["regime"] for t in wide["trades"]} >= {"多頭", "空頭"}
    assert len(wide["trades"]) > len(closed["trades"])
    tight = bt.run(data, fut, index_df, bt.Params(**EV, bear_long=True, rs_min=0.8, rel_min=0.0))
    off_bull = [t for t in tight["trades"] if t["ctx"]["regime"] != "多頭"]
    assert off_bull
    assert all(t["ctx"]["rs"] >= 0.8 and t["ctx"]["rel20"] >= 0 and t["ctx"]["trend"] for t in off_bull)
    assert len(off_bull) < len([t for t in wide["trades"] if t["ctx"]["regime"] != "多頭"])
    nolong = bt.run(data, fut, index_df, bt.Params(**EV, bear_long=True, rs_min=0.0, rel_min=-9.0, longs=False))
    assert nolong["trades"] == []                                                         # 不做多就是不做多


def test_rs_all_also_asks_the_bull_market_trades_to_be_leaders():
    data, fut, index_df = make_data(n_stocks=10, n=450)
    res = bt.run(data, fut, index_df, bt.Params(**EV, bear_long=True, rs_all=True, rs_min=0.8, rel_min=0.0))
    assert res["trades"] and {t["ctx"]["regime"] for t in res["trades"]} >= {"多頭"}
    assert all(t["ctx"]["rs"] >= 0.8 and t["ctx"]["rel20"] >= 0 and t["ctx"]["trend"] for t in res["trades"])
    plain = bt.run(data, fut, index_df, bt.Params(**EV))
    assert len([t for t in res["trades"] if t["ctx"]["regime"] == "多頭"]) < len(plain["trades"])


def test_rank_by_rs_puts_the_leaders_first_when_slots_run_out():
    data, fut, index_df = make_data(n_stocks=10, n=450)
    a = bt.run(data, fut, index_df, bt.Params(capital=500_000, exit_ma="ma20", max_pos=1, ctx=True))
    b = bt.run(data, fut, index_df, bt.Params(capital=500_000, exit_ma="ma20", max_pos=1, ctx=True, rank_by="rs"))
    assert a["trades"] and b["trades"] and sig(a) != sig(b)                                # 名額不夠時，選的標的不一樣
    assert np.nanmean([t["ctx"]["rs"] for t in b["trades"]]) >= np.nanmean([t["ctx"]["rs"] for t in a["trades"]])


# ---------------------------------------------------------------- 3. 強勢股模式的單日判斷

def strong_trade(**kw) -> bt.Trade:
    base = dict(code="1111", setup="突破", contract="M", mult=100, qty=5, entry_date="2026-01-02", entry=100.0, stop=90.0,
                r0=10.0, qty0=10, unit=5, base=100.0, bought=5, peak=100.0, days=3)
    base.update(kw)
    return bt.Trade(**base)


def bar(o, h, l, c, ma10=95.0, ma20=95.0, atr=4.0):
    return {"open": o, "high": h, "low": l, "close": c, "ma10": ma10, "ma20": ma20, "atr": atr}


def day(t, row, p, equity=500_000.0):
    return bt._strong_day(t, row, p, {}, [t], equity)


P = bt.Params(strong=True, exit_ma="ma20", half_out=False)
PB = bt.Params(strong=True, exit_ma="ma20", half_out=False, scale="breakout", add_r=1.0)
PP = bt.Params(strong=True, exit_ma="ma20", half_out=False, scale="pullback", pb_ma="ma10", pb_min_r=1.0)


def test_strong_stop_fills_at_the_stop_or_the_gap_open_and_names_the_reason():
    t = strong_trade()
    assert day(t, bar(100, 101, 89, 95), P) == (90.0, "停損")
    t = strong_trade()
    assert day(t, bar(85, 88, 84, 86), P) == (85.0, "停損")                                # 跳空跌破：用開盤價
    t = strong_trade(stop=105.0)                                                          # 停損已經拉到成本之上：不叫停損
    assert day(t, bar(104, 106, 103, 105), P) == (104.0, "移動停損")
    t = strong_trade(stop=100.0, half_done=True)
    assert day(t, bar(101, 102, 99, 100), P) == (100.0, "保本出場")
    t = strong_trade()
    assert day(t, bar(100, 105, 95, 102), P) == (None, "")


def test_exit_next_runs_at_the_open_before_anything_else():
    t = strong_trade(exit_next="跌破均線")
    assert day(t, bar(97, 130, 80, 100), P) == (97.0, "跌破均線") and t.adds == 0


def test_without_half_out_the_2r_target_is_ignored_and_with_it_half_is_sold():
    t = strong_trade(qty=10, unit=10, bought=10)
    assert day(t, bar(100, 121, 99, 118), P) == (None, "") and not t.half_done and t.qty == 10 and t.stop == 90.0
    t = strong_trade(qty=10, unit=10, bought=10)
    assert day(t, bar(100, 121, 99, 118), bt.Params(strong=True, exit_ma="ma20")) == (None, "")
    assert t.half_done and t.qty == 5 and t.stop == 100.0
    assert t.realized == pytest.approx((120.0 - 100.0) * 100 * 5 - bt.cost(120.0, 100, 5))
    t = strong_trade(qty=10, unit=10, bought=10)                                          # 跳空開在目標上：用開盤價
    day(t, bar(130, 132, 128, 131), bt.Params(strong=True, exit_ma="ma20"))
    assert t.realized == pytest.approx((130.0 - 100.0) * 100 * 5 - bt.cost(130.0, 100, 5))


def test_breakout_add_buys_the_second_half_at_the_trigger_price_and_lifts_the_stop():
    t = strong_trade()
    assert day(t, bar(105, 111, 104, 110), PB) == (None, "")
    assert (t.qty, t.bought, t.adds) == (10, 10, 1)
    assert t.entry == pytest.approx((100.0 * 5 + 110.0 * 5) / 10)                         # 均價
    assert t.realized == pytest.approx(-bt.cost(110.0, 100, 5))
    assert t.stop == 100.0 and t.qty0 == 10                                                # 停損拉到試單價（add_stops 第一個）；R 的分母（滿額）不變
    day(t, bar(111, 130, 110, 128), PB)                                                    # 已經補滿，不會再補
    assert (t.qty, t.adds) == (10, 1)


def test_breakout_add_fills_at_the_gap_open_when_the_price_jumps_over_the_trigger():
    t = strong_trade()
    day(t, bar(115, 118, 114, 117), PB)
    assert t.realized == pytest.approx(-bt.cost(115.0, 100, 5)) and t.entry == pytest.approx((100.0 * 5 + 115.0 * 5) / 10)


def test_the_stop_is_checked_before_the_add_when_both_happen_the_same_day():
    t = strong_trade()
    assert day(t, bar(100, 111, 89, 105), PB) == (90.0, "停損") and t.adds == 0


def test_two_adds_in_one_day_and_the_cap_at_the_planned_size():
    p = bt.Params(strong=True, exit_ma="ma20", half_out=False, scale="breakout", add_r=1.0, max_adds=2, add_stops=(0.0, 1.0))
    t = strong_trade(qty=4, unit=3, bought=4, qty0=10)                                    # 試單 4 口，每批 3 口，滿額 10 口
    day(t, bar(100, 125, 99, 122), p)                                                      # 一天跳過 +1R、+2R：補兩次，第二次只剩 3 口
    assert (t.qty, t.bought, t.adds) == (10, 10, 2) and t.stop == 110.0
    t = strong_trade(qty=4, unit=3, bought=4, qty0=6)                                     # 滿額 6 口：只能補 2 口
    day(t, bar(100, 125, 99, 122), p)
    assert (t.qty, t.bought, t.adds) == (6, 6, 1)


def test_add_is_skipped_when_the_margin_reserve_has_no_room():
    t = strong_trade()
    assert bt._strong_add(t, 110.0, PB, {}, [t], 20_000.0) is False                       # 準備金已經超過權益
    assert (t.qty, t.adds, t.realized) == (5, 0, 0.0)
    t = strong_trade(qty0=5, bought=5)                                                    # 已經是滿額
    assert bt._strong_add(t, 110.0, PB, {}, [t], 500_000.0) is False


def test_trailing_stop_follows_the_high_and_never_moves_down():
    p = bt.Params(strong=True, exit_ma="ma20", half_out=False, trail_atr=3.0)
    t = strong_trade()
    assert day(t, bar(100, 130, 99, 128), p) == (None, "") and t.stop == 118.0 and t.peak == 130.0    # 130 − 3 × 4
    day(t, bar(127, 128, 120, 124), p)
    assert t.stop == 118.0                                                                 # 最高價沒創高，停損不動
    assert day(t, bar(122, 123, 117, 119), p) == (118.0, "移動停損")
    t = strong_trade()                                                                    # 沒開 trail_atr：停損不動
    day(t, bar(100, 130, 99, 128), P)
    assert t.stop == 90.0 and t.peak == 130.0


def test_pullback_add_is_confirmed_at_the_close_and_bought_at_the_next_open():
    t = strong_trade(peak=112.0)                                                          # 漲過 +1R
    assert day(t, bar(104, 106, 100, 105, ma10=100.0, ma20=95.0), PP) == (None, "") and t.add_next
    assert day(t, bar(106, 108, 104, 107, ma10=101.0, ma20=96.0), PP) == (None, "")
    assert not t.add_next and (t.qty, t.bought, t.adds) == (10, 10, 1)
    assert t.realized == pytest.approx(-bt.cost(106.0, 100, 5)) and t.stop == 100.0
    t = strong_trade(peak=105.0)                                                          # 還沒漲過 +1R：只是普通的回檔，不補
    day(t, bar(104, 106, 100, 105, ma10=100.0, ma20=95.0), PP)
    assert not t.add_next
    t = strong_trade(peak=112.0)                                                          # 沒碰到 10 日線 / 收在線下：不補
    day(t, bar(110, 112, 108, 111, ma10=100.0, ma20=95.0), PP)
    assert not t.add_next
    day(t, bar(104, 105, 98, 99, ma10=100.0, ma20=95.0), PP)
    assert not t.add_next
    t = strong_trade(peak=112.0)                                                          # 收盤同時跌破 20 日線：出場優先，不補
    day(t, bar(104, 106, 99, 100.5, ma10=100.0, ma20=101.0), PP)
    assert t.exit_next == "跌破均線" and not t.add_next


def test_pullback_add_is_dropped_when_the_open_is_already_through_the_stop_or_below_the_new_stop():
    t = strong_trade(peak=112.0, add_next=True)
    assert day(t, bar(88, 90, 87, 89), PP) == (88.0, "停損")                               # 跳空跌破停損：不補，用開盤價出
    assert (t.adds, t.bought, t.realized) == (0, 5, 0.0) and not t.add_next
    t = strong_trade(peak=112.0, add_next=True)                                           # 開在試單價以下：補了新停損（試單價）會在成交價之上，等於攤平，不補
    assert day(t, bar(99, 101, 96, 100), PP) == (None, "")
    assert (t.adds, t.bought) == (0, 5) and t.stop == 90.0


def test_no_add_after_half_is_sold():
    t = strong_trade(peak=112.0, half_done=True, stop=100.0)
    day(t, bar(104, 106, 100, 105, ma10=100.0, ma20=95.0), PP)
    assert not t.add_next
    t = strong_trade(half_done=True, stop=100.0)
    day(t, bar(105, 111, 104, 110), PB)
    assert t.adds == 0


def test_time_stop_and_the_ma_exit_in_strong_mode():
    t = strong_trade(days=10)
    day(t, bar(100, 105, 98, 104, ma20=95.0), P)
    assert t.exit_next == "時間停損"                                                       # 10 天收盤沒到 +1R（110）
    t = strong_trade(days=10, adds=1)
    day(t, bar(100, 105, 98, 104, ma20=95.0), P)
    assert t.exit_next == ""                                                               # 已經補過碼＝走得動，不算時間停損
    t = strong_trade(days=2)
    day(t, bar(100, 105, 98, 94, ma20=95.0), P)
    assert t.exit_next == "跌破均線"
    t = strong_trade(days=1)                                                               # 進場當天不檢查均線
    day(t, bar(100, 105, 98, 94, ma20=95.0), P)
    assert t.exit_next == ""


# ---------------------------------------------------------------- 3b. 整段回測裡的分批進場

def test_scaled_entries_start_with_part_of_the_planned_size_and_never_exceed_it():
    data, fut, index_df = make_data(n_stocks=10, n=450)
    kw = dict(EV, strong=True, half_out=False, scale="breakout", add_r=0.5, rs_all=False)
    res = bt.run(data, fut, index_df, bt.Params(**kw))
    assert res["trades"] and any(t["adds"] for t in res["trades"])
    for t in res["trades"]:
        assert 1 <= t["bought"] <= t["qty0"] and t["adds"] <= 1
        if t["qty0"] >= 2:
            first = max(1, int(t["qty0"] * 0.5))
            assert t["bought"] == first + (min(t["unit"], t["qty0"] - first) if t["adds"] else 0)
    one = [t for t in res["trades"] if t["qty0"] == 1]
    assert all(t["adds"] == 0 and t["bought"] == 1 for t in one)                           # 只有 1 口：沒辦法分批
    flat = bt.run(data, fut, index_df, bt.Params(**{**kw, "scale": ""}))
    assert all(t["bought"] == t["qty0"] and t["adds"] == 0 for t in flat["trades"])


def test_pullback_scaling_runs_end_to_end_and_adds_only_after_the_trade_worked():
    data, fut, index_df = make_data(n_stocks=10, n=450)
    kw = dict(EV, strong=True, half_out=False, scale="pullback", pb_ma="ma10", pb_min_r=0.5, rs_all=False)
    res = bt.run(data, fut, index_df, bt.Params(**kw))
    assert any(t["adds"] for t in res["trades"])
    assert all(t["bought"] <= t["qty0"] for t in res["trades"])


# ---------------------------------------------------------------- 4. 研究回測

def test_every_scenario_builds_valid_params_and_the_two_kinds_are_told_apart():
    assert len(sb.SCENARIOS) == len(set(sb.SCENARIOS)) > 40
    for key, (label, kw) in sb.SCENARIOS.items():
        p = sb.params_of(kw)
        assert label and p.ctx is True
        if sb.is_event(key):
            assert p.capital == 1e9 and p.max_pos == 10_000
        else:
            assert p.capital == 500_000
        if key.startswith(("X", "S")):
            assert p.strong and p.long_lock and p.min_value == 1e8 and p.rs_min == 0.8
    assert sb.SCENARIOS["A0"][1]["min_value"] == 0 and [sb.SCENARIOS[f"A{i}"][1]["min_value"] for i in range(6)] == list(sb.LIQ_STEPS)
    assert sb.SCENARIOS["S0"][1]["half_out"] and sb.SCENARIOS["S0"][1]["atr_mult"] == 1.5       # 對照組：現行出場
    assert not sb.SCENARIOS["S1"][1]["half_out"] and sb.SCENARIOS["S1"][1]["atr_mult"] == 2.5
    assert sb.SCENARIOS["S5"][1]["risk_pct"] == 0.03 and sb.SCENARIOS["S8"][1]["margin_mult"] == 2.0
    assert [k for k in sb.SCENARIOS if k.startswith("F")] == [f"F{i}" for i in range(13)]
    assert [k for k in sb.SCENARIOS if k.startswith("Z")] == ["Z1", "Z2", "Zc", "ZP"]
    assert all(sb.is_event(k) for k in ("Z1", "Z2", "Zc")) and not sb.is_event("ZP") and not sb.is_event("F0")
    for k in ("Z1", "Z2", "Zc", "ZP"):                               # 逆勢訊號：只收額外訊號、任何大盤階段都收，用模擬帳成本
        p = sb.params_of(sb.SCENARIOS[k][1])
        assert not p.longs and p.extra_any and p.strong and p.long_lock and (p.fee, p.tax, p.slip) == (20.0, 0.00002, 0.001), k
        assert sb.SCENARIOS[k][1]["_extra"] == ("Z1" if k == "ZP" else k)
    assert sb.params_of({"capital": 1, "_extra": "x"}).capital == 1     # 底線開頭的鍵不進 Params


def test_the_f0_scenario_is_exactly_the_account_s_shipped_defaults():
    """F0 是 S 帳上線的預設值；之後有人改 DEFAULTS 卻沒重跑回測，這裡會擋下來。"""
    from market_intel.trade import strong
    acct = strong.params({**strong.DEFAULTS, "enabled": True})
    f0 = sb.params_of(sb.SCENARIOS["F0"][1])
    for f in ("capital", "risk_pct", "max_pos", "atr_mult", "margin_mult", "exit_ma", "time_stop", "strong", "half_out", "trail_atr", "scale",
              "init_frac", "add_frac", "max_adds", "add_r", "pb_ma", "pb_min_r", "bear_long", "bear_block", "rs_all", "rs_min", "rel_min",
              "rs_trend", "rank_by", "min_value", "cap_value_pct", "long_lock", "fee", "tax", "slip", "breakout_n", "vol_ratio", "longs", "shorts",
              "setups", "take_r"):
        assert getattr(f0, f) == getattr(acct, f), f
    assert f0.min_value == 2e8 and f0.atr_mult == 3.0 and f0.risk_pct == 0.03 and f0.scale == "breakout" and f0.bear_block
    assert sb.params_of(sb.SCENARIOS["F12"][1]).shorts and sb.params_of(sb.SCENARIOS["F12"][1]).atr_mult == bt.Params().atr_mult   # 對照組是現行 B 的規則


def test_stats_bucket_and_the_standard_error():
    ts = [{"r": r, "days": d} for r, d in ((1.0, 4), (-1.0, 2), (3.0, 6), (-0.5, 4))]
    s = sb.stats(ts)
    assert s["筆數"] == 4 and s["勝率%"] == 50.0 and s["平均R"] == 0.62 and s["中位R"] == 0.25 and s["平均天數"] == 4.0
    assert s["標準誤"] == round(float(np.std([1.0, -1.0, 3.0, -0.5], ddof=1) / 2), 2)
    assert sb.stats([{"r": 1.0, "days": 3}])["標準誤"] is None and sb.stats([])["筆數"] == 0
    assert sb.bucket(0.3, *sb.LIQ) == "<0.5億" and sb.bucket(0.7, *sb.LIQ) == "0.5～1億"
    assert sb.bucket(1.0, *sb.LIQ) == "1～2億" and sb.bucket(99, *sb.LIQ) == "≥5億" and sb.bucket(float("nan"), *sb.LIQ) is None
    assert sb.bucket(-0.1, *sb.REL) == "輸大盤" and sb.bucket(0.2, *sb.REL) == "贏≥10 個百分點"


def mk(r, days=5, side=1, **ctx):
    return {"r": r, "days": days, "side": side, "setup": "突破", "reason": "停損" if r < 0 else "跌破均線", "pnl": r * 1000,
            "entry_date": "2025-03-03", "adds": 0, "ctx": {"regime": "多頭", "val20": 3.0, "rs": 0.85, "rel20": 0.02, "trend": True,
                                                         "gap": 0.01, "ext20": 0.03, "locked": False, **ctx}}


def test_the_breakdown_tables_group_by_the_context_and_flag_small_samples():
    ts = [mk(1.0, val20=0.3), mk(-1.0, val20=0.3), mk(2.0, val20=3.0, side=-1)] + [mk(0.5, val20=3.0) for _ in range(40)]
    t = sb.liquidity_table(ts)
    row = lambda side, lab: t[(t["方向"] == side) & (t["20日均成交值"] == lab)].iloc[0]       # noqa: E731
    assert row("多單", "<0.5億")["筆數"] == 2 and row("多單", "<0.5億")["備註"] == "樣本少"
    assert row("多單", "2～5億")["筆數"] == 40 and row("多單", "2～5億")["備註"] == ""
    assert row("空單", "2～5億")["筆數"] == 1 and row("空單", "<0.5億")["筆數"] == 0
    r = sb.regime_rs_table([mk(1.0, regime="空頭", rs=0.95), mk(-1.0, regime="空頭", rs=0.3), mk(0.5, regime="盤整", rel20=-0.01)])
    pick = lambda reg, lab: r[(r["大盤階段"] == reg) & (r["分層"] == lab)].iloc[0]           # noqa: E731
    assert pick("空頭", "全部")["筆數"] == 2 and pick("空頭", "RS≥90%")["筆數"] == 1 and pick("空頭", "RS<50%")["筆數"] == 1
    assert pick("空頭", "領漲股（RS≥80%＋贏大盤＋多頭排列）")["筆數"] == 1 and pick("盤整", "領漲股（RS≥80%＋贏大盤＋多頭排列）")["筆數"] == 0
    g = sb.gap_table([mk(1.0, gap=0.01), mk(2.0, gap=0.10, locked=True), mk(-1.0, gap=-0.02)])
    assert g.iloc[-1]["筆數"] == 1 and "一字漲停" in g.iloc[-1]["隔天開盤跳空"] and g[g["隔天開盤跳空"] == "開低"].iloc[0]["筆數"] == 1
    assert sb.locked_share([mk(1.0, locked=True), mk(1.0), mk(1.0, side=-1, locked=True)]) == (1, 2)


def small_run(workers=1, keys=("A0", "A2", "E1", "E2", "E3", "R0", "R1", "XA1.5", "XB2.5", "XD2.5", "XS0", "XS1", "XS3", "S0", "S1", "S3", "S4")):
    data, fut, index_df = make_data(n_stocks=8, n=450)
    data = scaled(data, [30] * 8)                                                          # 成交值拉到 1 億以上，領漲股、門檻才有單
    sc = {k: sb.SCENARIOS[k] for k in keys}
    return sb.run_all(data, fut, index_df, {}, workers=workers, scenarios=sc), sc


def test_run_all_returns_one_slim_result_per_scenario_and_workers_do_not_change_it():
    one, sc = small_run(workers=1)
    two, _ = small_run(workers=2)
    assert list(one) == list(sc) == list(two)
    for k in one:
        assert set(one[k]) == {"summary", "trades"} and one[k]["summary"]["期間"]
        assert all(set(t) == set(sb.KEEP) for t in one[k]["trades"])
        assert [(t["code"], t["entry_date"], t["r"]) for t in one[k]["trades"]] == [(t["code"], t["entry_date"], t["r"]) for t in two[k]["trades"]]
    assert any(one[k]["trades"] for k in one)


def test_markdown_has_every_section_and_survives_missing_scenarios():
    out, _ = small_run()
    md = sb.markdown(out, "5y", "2026-12-31 20:00", cli._md_table)
    for head in ("A1 流動性分層", "A2 流動性門檻", "B1 大盤階段", "B2 大盤不是多頭時", "B3 大盤不是多頭時要不要收領漲股", "B4 同上", "C1 隔天開盤跳空",
                 "C2 訊號日離 20 日線", "C3 停損寬度", "C4 分批進場", "C5 強勢股交易員候選", "C6 候選依進場時的大盤階段", "C7 候選依進場年度",
                 "D1 S 帳上線預設與敏感度", "D2 依進場時的大盤階段拆開", "D3 依進場年度", "E1 逆勢強勢訊號", "E2 逆勢強勢訊號各年度", "E3 逆勢強勢訊號"):
        assert f"## {head}" in md
    assert "資料範圍 5y" in md and "沒有接進任何實際流程" in md
    assert sb.markdown({}, "5y", "x", cli._md_table).count("（沒有資料）") >= 10             # 什麼都沒跑也不會當掉
    saved = sb.jsonable(out)
    assert set(saved) == set(out) and saved["S1"]["說明"] == sb.SCENARIOS["S1"][0] and "trades" not in saved["S1"]
    json.dumps(saved, default=str)


def test_grid_and_scale_tables_follow_the_scenarios_that_ran():
    out, _ = small_run()
    g = sb.grid_table(out)
    assert set(g["停損"]) == {"1.5 ATR", "2.5 ATR"} and len(g) == 3                         # 只跑了 XA1.5、XB2.5、XD2.5
    assert {"3天內停損%", "賺≥3R%", "平均R", "標準誤"} <= set(g.columns)
    s = sb.scale_table(out)
    assert len(s) == 3 and s["有補碼的比例%"].max() > 0
    p = sb.portfolio_table(out, ["A0", "A2", "S1", "ZZ"])
    assert list(p["代號"]) == ["A0", "A2", "S1"] and {"報酬%", "最大回撤%", "前半段%", "後半段%"} <= set(p.columns)
    y = sb.year_table(out, ["R0", "S1"])
    assert y.iloc[0]["年度"] >= "2025" and "R" in " ".join(y["S1"])


def test_backtest_strong_command_writes_one_report_per_range(tmp_path, monkeypatch):
    data, fut, index_df = make_data(n_stocks=4, n=330)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    cli._backtest_strong(data, fut, index_df, {}, "5y")
    cli._backtest_strong(data, fut, index_df, {}, "10y")
    for tag in ("5y", "10y"):
        md = (tmp_path / "research" / f"strong_backtest_{tag}.md").read_text(encoding="utf-8")
        assert f"資料範圍 {tag}" in md and "## C5 強勢股交易員候選" in md
        saved = json.loads((tmp_path / "research" / "backtest" / f"strong_{tag}.json").read_text(encoding="utf-8"))
        assert set(saved) == set(sb.SCENARIOS)
    cli._backtest_strong(data, fut, index_df, {}, "../x y")
    assert (tmp_path / "research" / "strong_backtest_xy.md").exists()
    got = []
    monkeypatch.setattr(cli, "_backtest_strong", lambda d, f, i, r, rng, only="": got.append((rng, only)))
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="3mo": {})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: (pd.DataFrame(), None))
    monkeypatch.setattr(cli.net, "get_json", lambda *a, **k: [])
    cli.main(["backtest", "--strong", "--range", "10y"])
    cli.main(["backtest", "--strong", "--range", "5y", "--strong-only", "F Z"])
    assert got == [("10y", ""), ("5y", "F Z")]


def test_strong_workflow_runs_only_the_backtest_and_only_commits_its_reports():
    path = ROOT / ".github" / "workflows" / "strong-backtest.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    trig = wf.get("on") or wf.get(True)
    assert trig["push"]["branches"] == ["claude/trade-liquidity-strong"]
    assert set(trig["push"]["paths"]) == {".github/workflows/strong-backtest.yml", "market_intel/trade/strong_backtest.py",
                                          "market_intel/trade/backtest.py"}
    assert "workflow_dispatch" in trig and wf["permissions"] == {"contents": "write"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    steps = wf["jobs"]["run"]["steps"]
    run = next(s for s in steps if "回測" in (s.get("name") or ""))
    assert "--strong" in run["run"] and "set -o pipefail" in run["run"]
    assert run["env"]["RANGES"] == "${{ inputs.ranges || '5y 10y' }}" and "${{" not in run["run"]
    save = next(s for s in steps if "存檔" in (s.get("name") or ""))
    assert save["if"] == "always()"                                                        # 10y 失敗也要把 5y 的結果存回去
    assert "git add research/strong_backtest_*.md research/backtest/strong_*.json" in save["run"]
    assert "git add -A" not in save["run"] and "git add ." not in save["run"]
    assert "secrets." not in path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 5. 第二輪：最終設定（F）、逆勢強勢訊號（Z）、只跑一部分

def test_select_keeps_only_the_scenarios_starting_with_the_given_letters():
    assert list(sb.select(None)) == list(sb.SCENARIOS) and list(sb.select([])) == list(sb.SCENARIOS)
    assert list(sb.select(["F"])) == [f"F{i}" for i in range(13)]
    assert list(sb.select(["F", "Z"])) == [f"F{i}" for i in range(13)] + ["Z1", "Z2", "Zc", "ZP"]
    assert list(sb.select(["XS"])) == [f"XS{i}" for i in range(6)] and not any(k.startswith("XS") for k in sb.select(["S"]))
    assert sb.select(["Q"]) == {} and list(sb.select(["A0"])) == ["A0"]


LOOSE = {"idx_max": -0.002, "stock_min": 0.01, "rel_min": 0.005}          # 合成行情裡才有訊號的寬鬆條件


def prepped_of(data):
    return {c: bt.prepare(df, bt.Params()) for c, df in data.items() if len(df) > 80}


def test_counter_signals_need_every_condition_and_the_control_group_is_the_complement():
    data, fut, index_df = make_data(n_stocks=8, n=450)
    pre = prepped_of(scaled(data, [30] * 8))
    ir = index_df["close"].pct_change()
    sigs = sb.counter_signals(pre, index_df, LOOSE, floor=0.0)
    flat = [(d, c, s) for d, rows in sigs.items() for _, c, s in rows]
    assert len(flat) >= 5 and {s for _, _, s in flat} == {"逆勢強勢"}
    for day, rows in sigs.items():
        for score, code, _ in rows:
            d = pre[code]
            r1 = float(d["close"].pct_change()[day])
            assert ir[day] <= -0.002 and r1 >= 0.01 and r1 - ir[day] >= 0.005 and d["close"][day] > d["ma20"][day] and d["vr"][day] >= 1.5
            assert score == pytest.approx(r1 - ir[day])
    ctrl = sb.counter_signals(pre, index_df, {"idx_min": -0.002, "stock_min": 0.01, "rel_min": 0.005}, floor=0.0)
    assert ctrl and all(ir[d] > -0.002 for d in ctrl)
    for day, rows in ctrl.items():                                                                  # 對照組也要「比大盤多漲」：大盤跟著漲的日子，只比大盤強一點點的不算
        for score, code, _ in rows:
            assert float(pre[code]["close"].pct_change()[day]) - ir[day] >= 0.005
    no_rel = sb.counter_signals(pre, index_df, {"idx_min": -0.002, "stock_min": 0.01, "rel_min": -9.0}, floor=0.0)
    assert sum(len(r) for r in no_rel.values()) > sum(len(r) for r in ctrl.values())               # 這份合成資料裡確實有被「比大盤強」擋掉的
    assert not ({(d, c) for d, rows in sigs.items() for _, c, _ in rows} & {(d, c) for d, rows in ctrl.items() for _, c, _ in rows})
    both = {(d, c) for d, rows in sigs.items() for _, c, _ in rows} | {(d, c) for d, rows in ctrl.items() for _, c, _ in rows}
    free = sb.counter_signals(pre, index_df, {"stock_min": 0.01, "rel_min": 0.005}, floor=0.0)     # 不看大盤：兩邊合起來剛好是全部
    assert {(d, c) for d, rows in free.items() for _, c, _ in rows} == both
    assert sb.counter_signals(pre, index_df, LOOSE, floor=1e18) == {}                              # 成交值下限擋得掉
    stricter = sb.counter_signals(pre, index_df, {**LOOSE, "stock_min": 0.03}, floor=0.0)
    assert {(d, c) for d, r in stricter.items() for _, c, _ in r} < {(d, c) for d, r in sigs.items() for _, c, _ in r}


def test_extra_any_lets_the_extra_signals_in_outside_the_bull_regime_and_nothing_else_changes():
    data, fut, index_df = make_data(n_stocks=8, n=450)
    pre = prepped_of(scaled(data, [30] * 8))
    sigs = sb.counter_signals(pre, index_df, LOOSE, floor=0.0)
    base = dict(EV, strong=True, half_out=False, atr_mult=3.0, setups=())                         # setups 空＝只吃額外訊號
    only_bull = bt.run(data, fut, index_df, bt.Params(**base), None, extra=sigs)
    anywhere = bt.run(data, fut, index_df, bt.Params(**base, extra_any=True), None, extra=sigs)
    assert only_bull["trades"] and anywhere["trades"]
    assert {t["ctx"]["regime"] for t in only_bull["trades"]} == {"多頭"}                           # 預設：額外訊號只有大盤多頭才收
    assert {t["ctx"]["regime"] for t in anywhere["trades"]} >= {"多頭", "空頭"} and len(anywhere["trades"]) > len(only_bull["trades"])
    assert {t["setup"] for t in anywhere["trades"]} == {"逆勢強勢"}
    bull_part = [x for x in anywhere["trades"] if x["ctx"]["regime"] == "多頭"]
    no_pnl = lambda r: [x[:5] for x in sig(r)]                                                    # noqa: E731  口數跟著權益走，其他筆的損益會讓口數差一點，所以不比損益
    assert no_pnl({"trades": bull_part}) == no_pnl(only_bull)                                     # 多頭那一段：進出場日與原因逐筆一樣
    nolong = bt.run(data, fut, index_df, bt.Params(**base, longs=False), None, extra=sigs)
    assert nolong["trades"] == []                                                                 # longs=False 又沒開 extra_any：什麼都不做
    only_extra = bt.run(data, fut, index_df, bt.Params(**{**base, "longs": False}, extra_any=True), None, extra=sigs)
    assert sig(only_extra) == sig(anywhere)                                                       # longs=False＋extra_any＝只靠額外訊號（Z 組的設定），和 longs=True 時一模一樣
    none = bt.run(data, fut, index_df, bt.Params(**base, extra_any=True), None, extra={})
    assert none["trades"] == []


def test_bear_block_in_the_engine_skips_only_the_bear_regime_leaders():
    data, fut, index_df = make_data(n_stocks=10, n=450)
    kw = dict(EV, bear_long=True, rs_min=0.0, rel_min=-9.0, rs_trend=False)
    allow = bt.run(data, fut, index_df, bt.Params(**kw))
    block = bt.run(data, fut, index_df, bt.Params(**kw, bear_block=True))
    reg = lambda r: [t["ctx"]["regime"] for t in r["trades"]]                                      # noqa: E731
    assert "空頭" in reg(allow) and "盤整" in reg(allow)
    assert "空頭" not in reg(block) and "盤整" in reg(block) and "多頭" in reg(block)
    off = bt.run(data, fut, index_df, bt.Params(**dict(EV, bear_block=True)))
    assert sig(off) == sig(bt.run(data, fut, index_df, bt.Params(**EV)))                           # bear_long 關著時 bear_block 沒有作用


def fz_run(workers=1, keys=("F0", "F1", "F2", "F12", "Z1", "Z2", "Zc", "ZP")):
    data, fut, index_df = make_data(n_stocks=8, n=450)
    data = scaled(data, [30] * 8)
    sc = {k: sb.SCENARIOS[k] for k in keys}
    return sb.run_all(data, fut, index_df, {}, workers=workers, scenarios=sc), sc


def test_the_counter_trend_scenarios_run_end_to_end_and_the_report_has_the_new_sections(monkeypatch):
    monkeypatch.setitem(sb.EXTRA_SPECS, "Z1", LOOSE)
    monkeypatch.setitem(sb.EXTRA_SPECS, "Z2", {**LOOSE, "stock_min": 0.02})
    monkeypatch.setitem(sb.EXTRA_SPECS, "Zc", {"idx_min": -0.002, "stock_min": 0.01, "rel_min": 0.005})
    monkeypatch.setitem(sb.SCENARIOS, "Z1", (sb.SCENARIOS["Z1"][0], {**sb.SCENARIOS["Z1"][1], "min_value": 0.0}))
    monkeypatch.setitem(sb.SCENARIOS, "Z2", (sb.SCENARIOS["Z2"][0], {**sb.SCENARIOS["Z2"][1], "min_value": 0.0}))
    monkeypatch.setitem(sb.SCENARIOS, "Zc", (sb.SCENARIOS["Zc"][0], {**sb.SCENARIOS["Zc"][1], "min_value": 0.0}))
    monkeypatch.setitem(sb.SCENARIOS, "ZP", (sb.SCENARIOS["ZP"][0], {**sb.SCENARIOS["ZP"][1], "min_value": 0.0}))
    out, sc = fz_run(keys=("F0", "F1", "F12", "Z1", "Z2", "Zc", "ZP"))
    for k in ("Z1", "Z2", "Zc", "ZP"):
        assert out[k]["trades"], k
        assert {t["setup"] for t in out[k]["trades"]} == {"逆勢強勢"}
    assert len(out["Z2"]["trades"]) <= len(out["Z1"]["trades"])                                    # 條件更嚴，訊號不會變多
    ct = sb.counter_table(out)
    assert list(ct["訊號"].unique()) == list(sb.COUNTER_LABELS.values()) and set(ct["大盤階段"]) == {"全部", "多頭", "盤整", "空頭"}
    z1_all = ct[(ct["訊號"] == sb.COUNTER_LABELS["Z1"]) & (ct["大盤階段"] == "全部")].iloc[0]
    assert z1_all["筆數"] == len(out["Z1"]["trades"])
    per = sum(int(ct[(ct["訊號"] == sb.COUNTER_LABELS["Z1"]) & (ct["大盤階段"] == r)].iloc[0]["筆數"]) for r in ("多頭", "盤整", "空頭"))
    assert per == z1_all["筆數"]                                                                    # 三個階段加起來＝全部
    md = sb.markdown(out, "5y", "x", cli._md_table, skip_empty=True)
    for head in ("D1 S 帳上線預設與敏感度", "D2 依進場時的大盤階段拆開", "D3 依進場年度", "E1 逆勢強勢訊號", "E2 逆勢強勢訊號各年度", "E3 逆勢強勢訊號"):
        assert f"## {head}" in md
    assert "## A1" not in md and "## C3" not in md and "（沒有資料）" not in md                       # 只跑一部分：沒資料的段落不列
    assert "F12" in md and "逆勢強勢（大盤跌≥0.8%）" in md
    y = sb.year_table(out, ["Z1", "Zc"], with_pnl=False)
    assert all("R" in v and "," not in v for v in y["Z1"] if v != "—")                              # 事件研究不列假的損益金額


def test_f_scenarios_differ_from_f0_only_in_the_one_condition_they_name():
    f0 = sb.SCENARIOS["F0"][1]
    changed = {"F1": {"bear_block"}, "F2": {"bear_long", "bear_block"}, "F3": {"scale", "pb_ma", "pb_min_r"}, "F4": {"scale"}, "F5": {"atr_mult"},
               "F6": {"risk_pct"}, "F7": {"risk_pct"}, "F8": {"min_value"}, "F9": {"min_value"}, "F10": {"max_pos"}, "F11": {"trail_atr"}}
    for k, keys in changed.items():
        kw = sb.SCENARIOS[k][1]
        diff = {x for x in set(kw) | set(f0) if kw.get(x) != f0.get(x)}
        assert diff == keys, (k, diff)


def test_backtest_strong_command_with_only_writes_a_separate_file_and_skips_empty_sections(tmp_path, monkeypatch):
    data, fut, index_df = make_data(n_stocks=4, n=330)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    cli._backtest_strong(data, fut, index_df, {}, "5y")
    full = (tmp_path / "research" / "strong_backtest_5y.md").read_text(encoding="utf-8")
    cli._backtest_strong(data, fut, index_df, {}, "5y", "F, Z")
    part = tmp_path / "research" / "strong_backtest_5y_FZ.md"
    assert part.exists() and (tmp_path / "research" / "backtest" / "strong_5y_FZ.json").exists()
    assert (tmp_path / "research" / "strong_backtest_5y.md").read_text(encoding="utf-8") == full           # 完整那份沒被蓋掉
    md = part.read_text(encoding="utf-8")
    assert "## D1 S 帳上線預設與敏感度" in md and "## E1 逆勢強勢訊號" in md and "## G 帳本對照（真實資料）" in md
    assert "## A1" not in md and "## C5" not in md
    saved = json.loads((tmp_path / "research" / "backtest" / "strong_5y_FZ.json").read_text(encoding="utf-8"))
    assert set(saved) == set(sb.select(["F", "Z"]))
    cli._backtest_strong(data, fut, index_df, {}, "5y", "XS")
    assert (tmp_path / "research" / "strong_backtest_5y_XS.md").exists()


def test_strong_workflow_push_runs_only_f_and_z_and_the_manual_run_can_pick(monkeypatch):
    path = ROOT / ".github" / "workflows" / "strong-backtest.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    trig = wf.get("on") or wf.get(True)
    assert trig["workflow_dispatch"]["inputs"]["only"]["default"] == ""
    run = next(s for s in wf["jobs"]["run"]["steps"] if "回測" in (s.get("name") or ""))
    assert "github.event_name == 'push' && 'F Z' || inputs.only" in run["env"]["ONLY"]
    assert '${ONLY:+--strong-only "$ONLY"}' in run["run"] and "${{" not in run["run"]                  # 輸入只經過環境變數，不直接展開進指令
