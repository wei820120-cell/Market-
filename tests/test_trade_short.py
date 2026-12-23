"""多空都做的回測（trade/backtest.py 的空方、trade/ls_backtest.py 的報表、cli 的 backtest --longshort）。

使用者 2026-12-17 要求「改成多空都做、保證金提高到 50 萬」，上線前先回測。這裡守三件事：
1. 只做多的結果跟加空方之前一模一樣（固定種子的合成資料，逐筆比對）——模擬帳、回測數字都靠這個引擎。
2. 空方真的是多方的鏡像：把價格整個反過來（K − 價），多方的每一筆交易要變成同一天進出、同口數、損益相同的空單。
3. 空方的各個出場分支（停損、跳空、+2R、站回均線、時間停損、漲停鎖死）和部位名額，逐一驗證。
合成資料只能驗證程式有做對事；空方在真實行情的成績要看雲端回測（GitHub Actions 的 longshort-backtest）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from market_intel import cli, research
from market_intel.trade import backtest as bt
from market_intel.trade import ls_backtest as ls
from market_intel.trade import paper

ROOT = Path(__file__).resolve().parent.parent


def make_data(n_stocks=10, n=450, seed=7):
    """固定種子的合成資料：10 檔、450 個交易日，大盤 多頭 140 天 → 空頭 150 天 → 多頭。"""
    rng = np.random.RandomState(seed)
    idx = pd.date_range("2025-01-01", periods=n, freq="B", tz="UTC")
    seg = [(140, 0.0018), (150, -0.0022), (n - 290, 0.0018)]
    drift = np.concatenate([np.full(k, m) for k, m in seg])
    iret = drift + rng.normal(0, 0.008, n)
    index_close = 100 * np.cumprod(1 + iret)
    index_df = pd.DataFrame({"close": index_close}, index=idx)
    data, fut = {}, {}
    for i in range(n_stocks):
        code = f"{1100 + i * 111}"
        beta = 0.8 + 0.15 * (i % 5)
        ret = beta * iret + rng.normal(0, 0.016, n)
        close = (20 + 9 * i) * np.cumprod(1 + ret)
        gap = rng.normal(0, 0.004, n)
        open_ = np.r_[close[0], close[:-1]] * (1 + gap)
        hi = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.006, n)))
        lo = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.006, n)))
        vol = 1e6 * np.exp(rng.normal(0, 0.25, n)) * (1 + 14 * np.abs(ret))
        data[code] = pd.DataFrame({"open": open_, "high": hi, "low": lo, "close": close, "volume": vol}, index=idx)
        fut[code] = {"std": f"S{i}F", "mini": f"M{i}F"}
    return data, fut, index_df


def mirror(data, index_df, k=1000.0):
    """價格整個反過來（K − 價；最高最低互換、量不變）：多頭變空頭、突破變跌破。"""
    m = {c: pd.DataFrame({"open": k - d["open"], "high": k - d["low"], "low": k - d["high"], "close": k - d["close"],
                          "volume": d["volume"]}, index=d.index) for c, d in data.items()}
    return m, pd.DataFrame({"close": k - index_df["close"]}, index=index_df.index)


# ---------------------------------------------------------------- 1. 只做多的結果不變

# 改引擎之前（只有多方）在 make_data() 上的結果：{名稱: (參數, 筆數, 總損益, 期末權益, 逐筆(代號,型態,進場日,出場日,原因)的雜湊)}
GOLDEN = {
    "default": ({}, 51, -38182.25, 61818, "027bfbdb38f3"),
    "ma20": ({"exit_ma": "ma20"}, 36, -25169.81, 74767, "f02884865ba2"),
    "tier": ({"exit_ma": "ma20", "tier_risk": (0.02, 0.02, 0.02, 0.03, 0.03)}, 36, -26163.27, 73774, "f02884865ba2"),
    "intraday": ({"exit_ma": "ma20", "intraday": True}, 50, -35815.71, 61608, "292983db5e49"),
    "pyramid": ({"exit_ma": "ma20", "pyramid": True}, 40, -10083.84, 89878, "5ce3807bd175"),
    "cap500k": ({"exit_ma": "ma20", "capital": 500_000}, 36, -125850.7, 373784, "f02884865ba2"),
    "max5": ({"exit_ma": "ma20", "max_pos": 5, "capital": 500_000}, 42, -113154.32, 386468, "9dbddc98d3d1"),
}


def extra_signals(data, index_df):
    """額外訊號（領先、補漲…）：每 4 個交易日放 1～3 檔，固定種子。"""
    codes, rng, days = sorted(data), np.random.RandomState(8), list(index_df.index)
    extra = {}
    for i in range(0, len(days), 4):
        extra[days[i]] = [(float(rng.uniform(0, 3)), str(rng.choice(codes)), str(rng.choice(["領先", "補漲"]))) for _ in range(rng.randint(1, 4))]
    return extra


# 同一份資料加上額外訊號、專用名額（模擬帳 L 版用的那條路）：改引擎之前的結果
GOLDEN_EXTRA = {
    "extra_slots1": ({"exit_ma": "ma20", "extra_slots": 1}, 54, -40270.69, 59679, "4e8e782b5f56"),
    "extra_first": ({"exit_ma": "ma20", "extra_first": True}, 62, -52694.19, 47268, "0b0024335f3e"),
    "extra_slots2_first": ({"exit_ma": "ma20", "extra_slots": 2, "extra_first": True}, 65, -49756.31, 50193, "9383ddd50b51"),
}


def check_golden(res, n, pnl, equity, digest):
    rows = [(t["code"], t["setup"], t["entry_date"], t["exit_date"], t["reason"]) for t in res["trades"]]
    assert len(rows) == n
    assert hashlib.md5(json.dumps(rows).encode()).hexdigest()[:12] == digest
    assert sum(t["pnl"] for t in res["trades"]) == pytest.approx(pnl, abs=1.0)
    assert res["期末權益"] == pytest.approx(equity, abs=1.0)
    assert {t["side"] for t in res["trades"]} == {1}
    assert "大盤空頭天數比例%" not in res          # 沒開空方，結果裡也不多出空方的欄位


@pytest.mark.parametrize("name", list(GOLDEN))
def test_long_only_results_are_unchanged_by_the_short_side(name):
    kw, *expect = GOLDEN[name]
    data, fut, index_df = make_data()
    check_golden(bt.run(data, fut, index_df, bt.Params(**kw), None), *expect)


@pytest.mark.parametrize("name", list(GOLDEN_EXTRA))
def test_long_only_with_extra_signals_and_extra_slots_is_unchanged_too(name):
    kw, *expect = GOLDEN_EXTRA[name]
    data, fut, index_df = make_data()
    res = bt.run(data, fut, index_df, bt.Params(**kw), None, extra_signals(data, index_df))
    check_golden(res, *expect)
    assert {t["setup"] for t in res["trades"]} >= {"領先", "補漲"}          # 額外訊號那條路有真的走到


def test_short_side_is_off_by_default_everywhere_it_is_used_live():
    p = bt.Params()
    assert (p.shorts, p.longs, p.short_slots, p.short_lock) == (False, True, 0, True)
    for q in [paper.PARAMS] + [v[1] for v in paper.VARIANTS.values()]:
        assert q.shorts is False and q.longs is True and q.short_slots == 0   # 引擎的空方開關在模擬帳用的參數上維持關閉
    # B 帳放空走 make_plan(short_ok) / settle 的 side 欄位這條路（config trade_paper.shorts，測試在 test_trade_paper_short.py），不是靠 Params.shorts
    assert bt.SHORT_SETUPS == ("跌破", "反彈")


def test_shorts_cannot_be_combined_with_pyramid_or_intraday():
    data, fut, index_df = make_data(n_stocks=2, n=300)
    for kw in ({"pyramid": True}, {"intraday": True}):
        with pytest.raises(ValueError, match="做空目前只支援"):
            bt.run(data, fut, index_df, bt.Params(shorts=True, **kw), None)


# ---------------------------------------------------------------- 2. 空方是多方的鏡像

def test_bear_filter_is_the_mirror_of_the_bull_filter_and_never_both():
    _, _, index_df = make_data()
    up, dn = bt.market_ok(index_df), bt.market_ok_short(index_df)
    assert up.sum() > 50 and dn.sum() > 50
    assert not (up & dn).any()                               # 多頭濾網和空頭濾網不可能同一天都成立
    mir = pd.DataFrame({"close": 1000 - index_df["close"]}, index=index_df.index)
    assert bt.market_ok_short(mir).equals(up) and bt.market_ok(mir).equals(dn)


def test_breakdown_signal_mirrors_the_breakout_and_rebound_signal_obeys_its_conditions():
    data, _, _ = make_data()
    p = bt.Params()
    total_a = total_b = 0
    for d in data.values():
        a = bt.prepare(d, p)
        m = bt.prepare(pd.DataFrame({"open": 1000 - d["open"], "high": 1000 - d["low"], "low": 1000 - d["high"],
                                     "close": 1000 - d["close"], "volume": d["volume"]}, index=d.index), p)
        assert (m["sig_a_s"] == a["sig_a"]).all()            # 跌破＝突破的鏡像（價格反過來看同一天）
        assert (m["ll"] == 1000 - a["hh"]).sum() >= len(a) - p.breakout_n - 1
        total_a += int(a["sig_a"].sum())
        hit = a[a["sig_b_s"]]
        total_b += len(hit)
        assert (hit["ma20"] < hit["ma60"]).all() and (hit["close"] < hit["ma20"]).all()
        assert (hit["high"] >= hit["ma20"] * 0.99).all()
        assert not (a["sig_b_s"] & (a["close"] < a["ll"])).any()   # 反彈訊號那天不能同時是新低（那是跌破）
    assert total_a > 5 and total_b > 3                       # 有實際測到，不是空轉


def test_size_for_a_short_measures_risk_above_the_entry():
    p = bt.Params(capital=500_000)
    # 進場 100、停損 105：每股風險 5，小型 100 股 → 每口 500；風險 2% × 50 萬 = 1 萬 → 20 口；準備金每口 100×100×0.2025×3 = 6,075，夠
    assert bt.size(500_000, 100.0, 105.0, {"mini": "M"}, p, side=-1) == ("M", 100, 20)
    assert bt.size(500_000, 100.0, 95.0, {"mini": "M"}, p, side=-1) == ("", 0, 0)    # 空單的停損在下面＝算不出風險，不做
    assert bt.size(500_000, 100.0, 105.0, {"mini": "M"}, p, side=1) == ("", 0, 0)    # 多單的停損在上面也不做
    assert bt.size(500_000, 100.0, 95.0, {"mini": "M"}, p, side=1) == ("M", 100, 20)
    # 已經有部位占用準備金：只剩 5 萬 → 5 萬 // 6,075 = 8 口
    assert bt.size(500_000, 100.0, 105.0, {"mini": "M"}, p, reserved=450_000, side=-1) == ("M", 100, 8)
    # 10 萬本金：風險 2,000 → 4 口
    assert bt.size(100_000, 100.0, 105.0, {"mini": "M"}, bt.Params(), side=-1) == ("M", 100, 4)


def test_short_side_is_the_exact_mirror_of_the_long_side(monkeypatch):
    """把價格反過來（K − 價）、大盤也反過來：多方在原本資料上的每一筆交易，空方要在反過來的資料上做出同一天進出、同口數、同損益的空單。
    成本與準備金依價格算，不是鏡像對稱，所以這個測試把它們關掉；只做突破／跌破（拉回／反彈的 ±1% 門檻是乘法，不是鏡像）。"""
    for name in ("FEE", "TAX", "SLIP"):
        monkeypatch.setattr(bt, name, 0.0)
    data, fut, index_df = make_data()
    mdata, mindex = mirror(data, index_df)
    kw = dict(setups=("突破",), exit_ma="ma20", margin_mult=1e-6, capital=5_000_000)
    lg = bt.run(data, fut, index_df, bt.Params(**kw), None)
    sh = bt.run(mdata, fut, mindex, bt.Params(**kw, longs=False, shorts=True, short_lock=False), None)
    a = sorted(lg["trades"], key=lambda t: (t["entry_date"], t["code"]))
    b = sorted(sh["trades"], key=lambda t: (t["entry_date"], t["code"]))
    assert len(a) == len(b) >= 10
    assert {t["side"] for t in a} == {1} and {t["side"] for t in b} == {-1}
    assert {t["setup"] for t in a} == {"突破"} and {t["setup"] for t in b} == {"跌破"}
    mirrored_reason = {"跌破均線": "站回均線"}
    for x, y in zip(a, b):
        assert (x["code"], x["entry_date"], x["exit_date"], x["qty0"]) == (y["code"], y["entry_date"], y["exit_date"], y["qty0"])
        assert y["reason"] == mirrored_reason.get(x["reason"], x["reason"])
        assert y["pnl"] == pytest.approx(x["pnl"], rel=1e-6, abs=1e-3)
        assert y["r"] == pytest.approx(x["r"], rel=1e-6, abs=1e-6)
    assert {t["reason"] for t in a} >= {"停損", "跌破均線", "時間停損"}     # 各條出場路徑都有走到，不是只測到一種
    assert any(t["half_done"] for t in a)                                  # +2R 先出一半那條也有
    assert sh["期末權益"] == pytest.approx(lg["期末權益"], rel=1e-6)
    assert sh["大盤空頭天數比例%"] == lg["大盤多頭天數比例%"]


# ---------------------------------------------------------------- 3. 空方各出場分支（單日判斷）

def short_trade(**kw) -> bt.Trade:
    base = dict(code="1111", setup="跌破", contract="M", mult=100, qty=10, entry_date="2026-01-02", entry=100.0, stop=110.0,
                r0=10.0, qty0=10, side=-1, days=3)
    base.update(kw)
    return bt.Trade(**base)


def bar(o, h, l, c, ma20=95.0):
    return {"open": o, "high": h, "low": l, "close": c, "ma20": ma20, "ma10": ma20}


P = bt.Params(shorts=True, exit_ma="ma20")


def test_short_stop_fills_at_the_stop_or_the_gap_open():
    t = short_trade()
    assert bt._short_day(t, bar(104, 111, 103, 109), P, 104.0) == (110.0, "停損")      # 盤中碰到停損價
    t = short_trade()
    assert bt._short_day(t, bar(113, 114, 112, 113), P, 104.0) == (113.0, "停損")      # 跳空漲過停損價：用開盤價（比停損價更差）
    t = short_trade(half_done=True, stop=100.0)
    assert bt._short_day(t, bar(99, 101, 98, 99), P, 99.0) == (100.0, "保本出場")      # 已經回補一半、停損在成本
    t = short_trade()
    assert bt._short_day(t, bar(104, 109.9, 103, 104), P, 104.0) == (None, "")          # 沒碰到停損價


def test_short_takes_half_at_2r_and_moves_the_stop_to_cost():
    t = short_trade()
    assert bt._short_day(t, bar(95, 96, 79, 82), P, 95.0) == (None, "")                 # 低點 79 ≤ 目標 80（進場 100 − 2×10）
    assert t.half_done and t.qty == 5 and t.stop == 100.0
    assert t.realized == pytest.approx((100.0 - 80.0) * 100 * 5 - bt.cost(80.0, 100, 5))
    t = short_trade()                                                                     # 跳空開在目標下面：用開盤價回補
    bt._short_day(t, bar(70, 72, 68, 71), P, 90.0)
    assert t.realized == pytest.approx((100.0 - 70.0) * 100 * 5 - bt.cost(70.0, 100, 5))
    t = short_trade(qty=1, qty0=1)                                                        # 只有 1 口：沒辦法分一半，照樣移停損
    bt._short_day(t, bar(95, 96, 79, 82), P, 95.0)
    assert t.half_done and t.qty == 1 and t.realized == 0.0 and t.stop == 100.0


def test_short_exit_next_runs_at_the_open_before_anything_else():
    t = short_trade(exit_next="站回均線")
    assert bt._short_day(t, bar(97, 120, 90, 100), P, 96.0) == (97.0, "站回均線")        # 即使當天還碰到停損，也是開盤就補


def test_short_covers_next_open_when_the_close_is_back_above_the_ma_or_time_runs_out():
    t = short_trade(days=2)
    assert bt._short_day(t, bar(98, 100, 96, 101, ma20=100.0), P, 97.0) == (None, "")
    assert t.exit_next == "站回均線"
    t = short_trade(days=1)                                                               # 進場當天不檢查均線
    assert bt._short_day(t, bar(98, 100, 96, 101, ma20=100.0), P, 97.0) == (None, "")
    assert t.exit_next == ""
    t = short_trade(days=10)                                                              # 10 天沒到 +1R（收盤沒低於 90）
    assert bt._short_day(t, bar(96, 98, 94, 95, ma20=100.0), P, 96.0) == (None, "")
    assert t.exit_next == "時間停損"
    t = short_trade(days=10)                                                              # 收盤已經到 +1R 以下：不算時間停損
    bt._short_day(t, bar(92, 93, 88, 89, ma20=100.0), P, 92.0)
    assert t.exit_next == ""
    t = short_trade(days=10, half_done=True, stop=100.0)                                  # 已經回補一半：不算時間停損
    bt._short_day(t, bar(96, 98, 94, 95, ma20=100.0), P, 96.0)
    assert t.exit_next == ""


def test_locked_limit_up_and_down_bars_are_flat_bars_at_the_limit():
    flat_up = bar(110, 110, 110, 110)
    assert bt.locked_up(flat_up, 100.0) and not bt.locked_down(flat_up, 100.0)
    assert bt.locked_down(bar(90, 90, 90, 90), 100.0) and not bt.locked_up(bar(90, 90, 90, 90), 100.0)
    assert not bt.locked_up(bar(110, 110, 109.5, 110), 100.0)         # 有成交空間（開板過）不算鎖死
    assert not bt.locked_up(bar(109, 109, 109, 109), 100.0)           # 一字但只漲 9%：沒到漲停
    assert bt.locked_up(bar(109.5, 109.5, 109.5, 109.5), 100.0)       # 漲 9.5% 的一字棒算
    for pc in (float("nan"), 0, None):
        assert not bt.locked_up(flat_up, pc)                          # 沒有前收就不判斷


def test_locked_limit_up_bar_blocks_covering_and_defers_the_stop_to_the_next_open():
    t = short_trade()
    assert bt._short_day(t, bar(110, 110, 110, 110), P, 100.0) == (None, "")           # 漲停鎖死、鎖死價碰到停損價 110：這天補不到
    assert t.locked_days == 1 and t.exit_next == "停損"                                  # 停損單排著，下一個能成交的開盤補
    assert bt._short_day(t, bar(121, 121, 121, 121), P, 110.0) == (None, "")           # 隔天又是一字漲停：還是補不到
    assert t.locked_days == 2
    assert bt._short_day(t, bar(118, 119, 115, 116), P, 121.0) == (118.0, "停損")       # 第一個能成交的開盤：用開盤價補（比停損價差很多）
    t = short_trade(half_done=True, stop=100.0)
    bt._short_day(t, bar(110, 110, 110, 110), P, 100.0)
    assert t.exit_next == "保本出場"
    t = short_trade(stop=125.0, exit_next="站回均線")                                    # 鎖死價沒碰到停損，但前一天已經排好的出場也要順延
    assert bt._short_day(t, bar(110, 110, 110, 110), P, 100.0) == (None, "")
    assert t.exit_next == "站回均線" and t.locked_days == 1
    t = short_trade(stop=125.0, days=2)                                                   # 收盤站回均線：排隊，下一個能成交的開盤補
    bt._short_day(t, bar(110, 110, 110, 110, ma20=100.0), P, 100.0)
    assert t.exit_next == "站回均線"


def test_without_the_lock_rule_the_same_bar_covers_at_the_gap_open():
    free = bt.Params(shorts=True, exit_ma="ma20", short_lock=False)
    t = short_trade()
    assert bt._short_day(t, bar(110, 110, 110, 110), free, 100.0) == (110.0, "停損")    # 樂觀對照：假設補得到
    assert t.locked_days == 0


# ---------------------------------------------------------------- 4. 整個引擎（手工做的下跌股）

D = 100            # 訊號日的位置
SIGNAL_VOLUME = 3e6


def bear_stock(n, path_after, volume_at_signal=SIGNAL_VOLUME, flat=(), start=100.0, drop=0.005):
    """一檔穩定下跌的股票（每天 −0.5%、開盤＝前收），第 D 天爆量收新低＝跌破訊號；D 之後的收盤價照 path_after（每天相對前收的倍數）走。
    flat：這些位置的 K 棒是一字棒（開＝高＝低＝收）。回傳（DataFrame, 大盤 DataFrame）。"""
    idx = pd.bdate_range("2026-01-01", periods=n)
    close = np.empty(n)
    close[0] = start
    for i in range(1, n):
        j = i - D - 1                                                      # D 之後的第幾天；path_after 用完就橫盤
        close[i] = close[i - 1] * ((1 - drop) if i <= D else (path_after[j] if j < len(path_after) else 1.0))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * 1.001
    low = np.minimum(open_, close) * 0.999
    for i in flat:
        high[i] = low[i] = open_[i] = close[i]
    vol = np.full(n, 1e6)
    vol[D] = volume_at_signal
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)
    index_df = pd.DataFrame({"close": 100 * 0.997 ** np.arange(n)}, index=idx)
    return df, index_df


FUT = {"2330": {"mini": "QSF"}}
BEAR = bt.Params(shorts=True, exit_ma="ma20", capital=500_000)


def test_a_bear_market_breakdown_is_shorted_and_covered_when_price_climbs_back_above_the_ma():
    # D+1 起每天 −0.5% 跌 20 天，之後大反彈站回 20 日線
    path = [0.995] * 20 + [1.08] + [1.0] * 10
    df, index_df = bear_stock(135, path)
    res = bt.run({"2330": df}, FUT, index_df, BEAR, None)
    (t,) = res["trades"]
    assert t["side"] == -1 and t["setup"] == "跌破" and t["contract"] == "QSF" and t["mult"] == 100
    assert t["entry_date"] == str(df.index[D + 1].date())                  # 訊號日收盤判斷、隔天開盤進場
    assert t["entry"] == pytest.approx(df["open"].iloc[D + 1])
    assert t["r0"] > 0 and t["stop"] == pytest.approx(t["entry"])            # 每股風險在進場價上方；+2R 先回補一半後停損移到成本
    assert t["half_done"] and t["reason"] == "站回均線"
    assert t["pnl"] > 0 and t["r"] > 0
    assert t["exit"] == pytest.approx(df["open"].iloc[df.index.get_loc(pd.Timestamp(t["exit_date"]))])   # 隔天開盤回補
    assert res["大盤空頭天數比例%"] > 50 and res["大盤多頭天數比例%"] == 0
    assert res["各型態"]["跌破"]["筆數"] == 1
    curve = dict(res["curve"])
    assert curve[str(df.index[D + 10].date())] > 500_000          # 價格下跌、空單還抱著：帳面是賺的
    assert curve[str(df.index[D].date())] == 500_000              # 進場之前權益沒動
    # 只做多（預設）：大盤是空頭，一筆都不做
    assert bt.run({"2330": df}, FUT, index_df, bt.Params(exit_ma="ma20"), None)["trades"] == []
    # 只做空時結果相同；longs 關掉不影響這個情境
    solo = bt.run({"2330": df}, FUT, index_df, bt.Params(shorts=True, longs=False, exit_ma="ma20", capital=500_000), None)
    assert [x["pnl"] for x in solo["trades"]] == [t["pnl"]]


def test_a_stock_that_opens_locked_limit_down_cannot_be_shorted_at_the_open():
    path = [0.90] + [1.0] * 14                                              # D+1 一字跌停，之後橫盤
    df, index_df = bear_stock(125, path, flat=(D + 1,))
    assert bt.run({"2330": df}, FUT, index_df, BEAR, None)["trades"] == []   # 放不到空：整個訊號作廢
    free = bt.Params(shorts=True, exit_ma="ma20", capital=500_000, short_lock=False)
    (t,) = bt.run({"2330": df}, FUT, index_df, free, None)["trades"]        # 樂觀對照：假設開盤就放得到
    assert t["side"] == -1 and t["entry"] == pytest.approx(df["open"].iloc[D + 1])
    assert t["reason"] == "時間停損"


def test_a_short_stuck_in_a_limit_up_lock_covers_at_the_first_open_that_trades():
    # 進場後兩天小跌，連兩天一字漲停鎖死，第三天開盤才有成交
    path = [0.995, 0.995, 1.10, 1.10, 0.98, 1.0, 1.0, 1.0]
    df, index_df = bear_stock(115, path, flat=(D + 3, D + 4))
    locked = bt.run({"2330": df}, FUT, index_df, BEAR, None)
    (t,) = locked["trades"]
    assert t["locked_days"] == 2 and t["reason"] == "停損"
    assert t["exit_date"] == str(df.index[D + 5].date())                    # 第 3 天（第一個沒鎖死的）開盤補
    assert t["exit"] == pytest.approx(df["open"].iloc[D + 5])
    free = bt.run({"2330": df}, FUT, index_df, bt.Params(shorts=True, exit_ma="ma20", capital=500_000, short_lock=False), None)
    (u,) = free["trades"]
    assert u["locked_days"] == 0 and u["exit_date"] == str(df.index[D + 3].date())   # 樂觀版：第一天漲停開盤就補到了
    assert t["pnl"] < u["pnl"]                                               # 被鎖死的結果比較差（補在更高的價位）


def multi_bear(spikes, n=125):
    data, fut = {}, {}
    index_df = None
    for i, (code, vol) in enumerate(spikes.items()):
        df, index_df = bear_stock(n, [1.0] * 30, volume_at_signal=vol, start=100.0 + i)
        data[code] = df
        fut[code] = {"mini": f"M{i}"}
    return data, fut, index_df


def test_short_positions_share_the_slots_unless_the_shorts_have_their_own():
    spikes = {"1101": 3e6, "1102": 4e6, "1103": 5e6, "1104": 6e6}
    data, fut, index_df = multi_bear(spikes)

    def entered(**kw):
        p = bt.Params(shorts=True, exit_ma="ma20", capital=5_000_000, margin_mult=0.01, **kw)
        return sorted(t["code"] for t in bt.run(data, fut, index_df, p, None)["trades"])
    assert entered() == ["1102", "1103", "1104"]                  # 共用名額（max_pos 3）：量比最大的三檔
    assert entered(max_pos=2) == ["1103", "1104"]
    assert entered(short_slots=2) == ["1103", "1104"]             # 空方專用名額 2
    assert entered(short_slots=4) == ["1101", "1102", "1103", "1104"]   # 專用名額不受 max_pos 限制


def held(setup, side=1):
    return bt.Trade("1111", setup, "M", 100, 1, "2026-01-02", 100.0, 95.0, side=side)


def test_slots_full_shares_max_pos_unless_the_shorts_or_the_extras_have_their_own():
    p = bt.Params(max_pos=3)
    longs = [held("突破"), held("拉回"), held("突破")]
    assert bt.slots_full(longs, "突破", p) and bt.slots_full(longs, "跌破", p)            # 共用名額滿了：多空都進不去
    assert not bt.slots_full(longs[:2], "突破", p) and not bt.slots_full(longs[:2], "反彈", p)
    assert bt.slots_full(longs[:2] + [held("跌破", -1)], "突破", p)                       # 空單也占共用的位
    ps = bt.Params(max_pos=3, short_slots=1)                                               # 空方專用 1 檔
    assert not bt.slots_full(longs, "跌破", ps)                                            # 多單滿了，空單還進得去
    mix = longs[:2] + [held("跌破", -1)]
    assert bt.slots_full(mix, "反彈", ps)                                                  # 專用位被占了
    assert not bt.slots_full(mix, "突破", ps)                                              # 多方只算多單 2 檔，還有位
    assert bt.slots_full(longs + [held("跌破", -1)], "突破", ps)                           # 多單滿 3 檔
    pe = bt.Params(max_pos=3, extra_slots=1)                                               # 額外訊號（領先…）專用 1 檔
    assert not bt.slots_full(longs, "領先", pe)
    assert bt.slots_full(longs + [held("領先")], "領先", pe)
    assert bt.slots_full(longs + [held("領先")], "突破", pe) and not bt.slots_full(longs[:2] + [held("領先")], "突破", pe)
    assert not bt.slots_full(longs[:2] + [held("跌破", -1)], "領先", pe)                   # 空單占的是共用位，不算額外訊號的名額


def test_extra_signals_are_only_taken_in_a_bull_market_even_when_shorts_are_on():
    data, fut, index_df = make_data()
    extra = {d: [(1.0, c, "領先") for c in sorted(data)[:3]] for d in index_df.index}
    res = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", shorts=True, capital=500_000), None, extra)
    up, days = bt.market_ok(index_df), list(index_df.index)
    lead = [t for t in res["trades"] if t["setup"] == "領先"]
    assert lead and {t["side"] for t in res["trades"]} == {1, -1}
    for t in lead:
        assert up[days[days.index(pd.Timestamp(t["entry_date"], tz="UTC")) - 1]]       # 領先／補漲這類多方訊號只在大盤多頭時進


def max_open(trades, side=None):
    """同一天最多同時持有幾筆（進場日、出場日都算持有：進場在開盤、出場在之後）。"""
    days = sorted({d for t in trades for d in (t["entry_date"], t["exit_date"])})
    return max((sum(1 for t in trades if (side is None or t["side"] == side) and t["entry_date"] <= d <= t["exit_date"])
                for d in days), default=0)


def test_both_sides_in_one_run_follow_the_market_filter_and_the_slot_limits():
    data, fut, index_df = make_data()
    both = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", shorts=True, capital=500_000), None)
    trades = both["trades"]
    up, dn = bt.market_ok(index_df), bt.market_ok_short(index_df)
    days = list(index_df.index)
    sides = {t["side"] for t in trades}
    assert sides == {1, -1}
    for t in trades:
        signal_day = days[days.index(pd.Timestamp(t["entry_date"], tz="UTC")) - 1]
        assert (up if t["side"] == 1 else dn)[signal_day]            # 多單在多頭、空單在空頭的訊號日之後才開
        assert t["setup"] == ("突破" if t["side"] == 1 else "跌破") or t["setup"] in ("拉回", "反彈")
        assert (t["setup"] in bt.SHORT_SETUPS) == (t["side"] == -1)
    assert max_open(trades) <= 3                                      # 共用 3 檔
    sep = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", shorts=True, capital=500_000, short_slots=1), None)["trades"]
    assert max_open(sep, -1) <= 1 and max_open(sep, 1) <= 3           # 空方專用 1 檔，不佔多方的位
    only_short = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", shorts=True, longs=False, capital=500_000), None)["trades"]
    assert only_short and {t["side"] for t in only_short} == {-1}
    only_long = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", capital=500_000), None)["trades"]
    assert {t["side"] for t in only_long} == {1}


def test_capital_scales_position_size_but_not_the_risk_per_trade():
    data, fut, index_df = make_data()
    small = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", shorts=True, capital=100_000), None)["trades"]
    big = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20", shorts=True, capital=500_000), None)["trades"]
    for trades, cap in ((small, 100_000), (big, 500_000)):
        for t in trades:
            assert t["r0"] > 0
            assert t["r0"] * t["mult"] * t["qty0"] <= cap * 2 * 0.02 + 1   # 每筆風險不超過本金 2%（權益會漲跌，放寬一倍）
    assert sum(t["qty0"] for t in big) > sum(t["qty0"] for t in small)


# ---------------------------------------------------------------- 5. 報表（ls_backtest）與 CLI

def sample_trades():
    def t(code, side, entry, exit_, pnl, r, reason="停損", days=5, locked=0, setup=None):
        return {"code": code, "side": side, "entry_date": entry, "exit_date": exit_, "pnl": pnl, "r": r, "reason": reason,
                "days": days, "locked_days": locked, "setup": setup or ("突破" if side == 1 else "跌破")}
    return [t("1101", 1, "2026-01-05", "2026-01-12", 3000.0, 1.5, "跌破均線"),
            t("1102", 1, "2026-01-06", "2026-01-08", -2000.0, -1.0),
            t("1103", -1, "2026-02-02", "2026-02-10", 4000.0, 2.0, "站回均線", days=6),
            t("1104", -1, "2026-04-02", "2026-04-06", -9000.0, -3.2, "停損", days=3, locked=2),
            t("1105", -1, "2026-04-07", "2026-04-09", -1000.0, -0.5, "時間停損", days=2),
            t("1106", -1, "2026-07-01", "2026-07-05", 500.0, 0.2, "站回均線", days=4)]


def test_side_stats_counts_each_direction_separately():
    s = ls.side_stats(sample_trades(), -1)
    assert s["筆數"] == 4 and s["勝率%"] == 50.0 and s["總損益"] == -5500
    assert s["平均R"] == round((2.0 - 3.2 - 0.5 + 0.2) / 4, 2)
    assert s["平均R標準誤"] == round(float(np.std([2.0, -3.2, -0.5, 0.2], ddof=1) / 2), 2) == 1.08   # 樣本標準差 ÷ √筆數
    assert s["平均賺R"] == 1.1 and s["平均賠R"] == -1.85
    assert s["最差一筆R"] == -3.2 and "1104" in s["最差一筆"] and "-9,000" in s["最差一筆"]
    assert s["最大連虧"] == 2 and s["漲停鎖死延後"] == 1 and s["平均持有天數"] == 3.8
    longs = ls.side_stats(sample_trades(), 1)
    assert longs["筆數"] == 2 and longs["勝率%"] == 50.0 and longs["最大連虧"] == 1
    assert ls.side_stats([], -1) is None and ls.side_stats(sample_trades()[:2], -1) is None
    trades = sample_trades()
    assert ls.side_stats([trades[i] for i in (4, 2, 5, 3, 0, 1)], -1)["最大連虧"] == 2   # 順序亂的也依出場日排好再算連虧


def test_one_trade_has_no_standard_error():
    only = [t for t in sample_trades() if t["code"] == "1104"]
    assert ls.side_stats(only, -1)["平均R標準誤"] is None


def test_breakdown_groups_each_side_by_setup_or_exit_reason():
    b = ls.breakdown(sample_trades(), "reason", "出場原因")
    short = b[b["方向"] == "空單"].set_index("出場原因")
    assert list(short.index) == ["站回均線", "停損", "時間停損"]            # 筆數多的排前面，同筆數依名稱
    assert short.loc["站回均線", "筆數"] == 2 and short.loc["站回均線", "勝率%"] == 100.0
    assert short.loc["站回均線", "平均R"] == 1.1 and short.loc["站回均線", "總損益"] == 4500
    assert short.loc["停損", "總損益"] == -9000 and short.loc["時間停損", "平均R"] == -0.5
    assert list(b["方向"]) == ["空單"] * 3 + ["多單"] * 2 and b[b["方向"] == "多單"]["筆數"].sum() == 2
    s = ls.breakdown(sample_trades(), "setup", "型態")
    assert set(s["型態"]) == {"突破", "跌破"} and s[s["型態"] == "跌破"]["筆數"].iloc[0] == 4
    assert ls.breakdown([], "setup", "型態").empty


def test_quarterly_and_worst_shorts_tables():
    q = ls.quarterly(sample_trades())
    assert list(q["季度"]) == ["2026Q1", "2026Q2", "2026Q3"]
    assert list(q["多單損益"]) == [1000, 0, 0] and list(q["空單損益"]) == [4000, -10000, 500]
    assert list(q["合計"]) == [5000, -10000, 500]
    assert list(q["空單筆數"]) == [1, 2, 1]
    w = ls.worst_shorts(sample_trades(), n=2)
    assert list(w["代號"]) == ["1104", "1105"] and list(w["鎖死延後天數"]) == [2, 0]
    assert ls.quarterly([]).empty and ls.worst_shorts([]).empty


def test_windows_cut_one_equity_curve_into_halves_and_the_last_60_days():
    curve = [(str(d.date()), 100_000 + 100 * i) for i, d in enumerate(pd.bdate_range("2026-01-01", periods=200))]
    w = ls.windows(curve)
    assert w["前半段%"] == round((curve[100][1] / curve[0][1] - 1) * 100, 1)
    assert w["後半段%"] == round((curve[-1][1] / curve[100][1] - 1) * 100, 1)
    assert w["近60日%"] == round((curve[-1][1] / curve[-61][1] - 1) * 100, 1)
    assert ls.windows(curve[:2]) == {"前半段%": None, "後半段%": None, "近60日%": None}
    assert ls.windows(curve[:30])["近60日%"] is None


def test_the_scenarios_answer_the_questions_asked():
    """使用者要的是「多空都做、本金 50 萬」：要和現行（只做多 10 萬）比，也要拆開看只多／只空／專用名額／持倉數／鎖死的影響。"""
    s = ls.SCENARIOS
    assert list(s.values()) == [
        {"capital": 100_000},                                                    # A 現行
        {"capital": 500_000},                                                    # B 只換本金
        {"capital": 500_000, "longs": False, "shorts": True},                    # C 只做空
        {"capital": 500_000, "shorts": True},                                    # D 多空共用 3 檔
        {"capital": 500_000, "shorts": True, "short_slots": 3},                  # E 多空各 3 檔
        {"capital": 500_000, "shorts": True, "max_pos": 5},                      # F 多空共用 5 檔
        {"capital": 100_000, "shorts": True},                                    # G 10 萬也做空
        {"capital": 500_000, "shorts": True, "short_lock": False},               # H 不處理漲停鎖死
    ]
    assert (ls.SMALL, ls.BIG) == (100_000, 500_000) and ls.MAIN in s


def test_scenarios_compare_the_same_data_and_the_baseline_row_is_the_plain_long_only_run():
    data, fut, index_df = make_data()
    res = ls.run_scenarios(data, fut, index_df, None)
    table = pd.DataFrame(res["table"])
    assert list(table["策略"]) == list(ls.SCENARIOS)
    assert len(table) == 8 and ls.MAIN in set(table["策略"])
    plain = bt.run(data, fut, index_df, bt.Params(exit_ma="ma20"), None)
    base = table.iloc[0]
    assert (base["報酬%"], base["筆數"], base["空單"]) == (plain["報酬率%"], plain["交易筆數"], 0)
    assert list(table["起始資金"]) == [100_000, 500_000, 500_000, 500_000, 500_000, 500_000, 100_000, 500_000]
    by = table.set_index("策略")
    assert by.loc[ls.MAIN, "多單"] + by.loc[ls.MAIN, "空單"] == by.loc[ls.MAIN, "筆數"] > by.iloc[0]["筆數"]
    assert by.iloc[2]["多單"] == 0 and by.iloc[2]["空單"] > 0             # C 只做空
    assert by.iloc[1]["空單"] == 0                                        # B 只做多
    assert res["regime"]["空頭%"] > 0 and abs(res["regime"]["多頭%"] + res["regime"]["空頭%"] + res["regime"]["其他（盤整）%"] - 100) < 0.2
    assert set(res["sides"][ls.MAIN]) == {1, -1} and res["sides"][ls.MAIN][-1]["筆數"] == by.loc[ls.MAIN, "空單"]
    assert set(res["trades"]) == set(ls.SCENARIOS)
    json.loads(json.dumps(ls.jsonable(res), ensure_ascii=False))          # 存得成 JSON


def test_markdown_report_has_every_section_and_survives_a_scenario_without_trades():
    data, fut, index_df = make_data()
    res = ls.run_scenarios(data, fut, index_df, None)
    md = ls.markdown(res, "5y", "2026-12-17 09:00", cli._md_table)
    for needle in ("# 多空都做回測（2026-12-17 09:00，資料範圍 5y）", "規則與限制", "## 情境比較", "## 多單、空單各自的成績",
                   f"## 依季度損益：{ls.MAIN}", f"## 最差的 5 筆空單：{ls.MAIN}", f"## 依型態：{ls.SHORT_ONLY}", f"## 依出場原因：{ls.SHORT_ONLY}",
                   f"## 依型態：{ls.MAIN}", f"## 依出場原因：{ls.MAIN}", "『平均R』和它的標準誤", "大盤空頭", "存活者偏差", "漲停鎖死", "沒有接進任何實際流程"):
        assert needle in md
    for name in ls.SCENARIOS:
        assert name in md
    empty = {"table": [{"策略": "x", "報酬%": 0.0, "前半段%": None}], "sides": {"x": {1: None, -1: None}}, "trades": {"x": []}, "regime": {}}
    out = ls.markdown(empty, "2y", "t", cli._md_table)
    assert "沒有交易。" in out and "## 依季度損益" not in out


def test_backtest_longshort_command_writes_one_report_per_range(tmp_path, monkeypatch):
    data, fut, index_df = make_data(n_stocks=6, n=400)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    cli._backtest_longshort(data, fut, index_df, {}, "5y")
    cli._backtest_longshort(data, fut, index_df, {}, "2y")
    for tag in ("5y", "2y"):
        md = (tmp_path / "research" / f"longshort_backtest_{tag}.md").read_text(encoding="utf-8")
        assert f"資料範圍 {tag}" in md
        saved = json.loads((tmp_path / "research" / "backtest" / f"longshort_{tag}.json").read_text(encoding="utf-8"))
        assert len(saved["table"]) == 8 and saved["regime"]["空頭%"] > 0 and ls.MAIN in saved["sides"]
        assert set(saved["sides"][ls.MAIN]) == {"1", "-1"} and saved["sides"][ls.MAIN]["-1"]["筆數"] > 0
    # 資料範圍的字串只留英數字當檔名
    cli._backtest_longshort(data, fut, index_df, {}, "../x y")
    assert (tmp_path / "research" / "longshort_backtest_xy.md").exists()
    # backtest --longshort 會接到這個函式；其他回測旗標沒開
    got = []
    monkeypatch.setattr(cli, "_backtest_longshort", lambda d, f, i, r, rng: got.append(rng))
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="3mo": {})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: (pd.DataFrame(), None))
    monkeypatch.setattr(cli.net, "get_json", lambda *a, **k: [])
    cli.main(["backtest", "--longshort", "--range", "1y"])
    assert got == ["1y"]


def test_longshort_workflow_runs_only_the_backtest_and_only_commits_its_reports():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "longshort-backtest.yml").read_text(encoding="utf-8"))
    trig = wf.get("on") or wf.get(True)
    assert trig["push"]["branches"] == ["claude/trade-long-short"]
    assert trig["push"]["paths"] == [".github/workflows/longshort-backtest.yml"]      # 只有改這個檔才會自動跑
    assert "workflow_dispatch" in trig and wf["permissions"] == {"contents": "write"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    steps = wf["jobs"]["run"]["steps"]
    run = next(s for s in steps if "回測" in (s.get("name") or ""))
    assert "--longshort" in run["run"] and "set -o pipefail" in run["run"]
    assert run["env"]["RANGES"] == "${{ inputs.ranges || '5y 2y' }}"                 # 輸入走環境變數，不直接塞進指令
    assert "${{" not in run["run"]
    save = next(s for s in steps if "存檔" in (s.get("name") or ""))["run"]
    assert "git add research/longshort_backtest_*.md research/backtest/longshort_*.json" in save
    assert "git add -A" not in save and "git add ." not in save
    text = (ROOT / ".github" / "workflows" / "longshort-backtest.yml").read_text(encoding="utf-8")
    assert "secrets." not in text                                                      # 不需要任何機密
