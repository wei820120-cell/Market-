"""讓獲利奔跑回測（trade/winners.py、backtest.py 的 take_frac／addback）的測試。

全部用手工排好的價格路徑（合成資料）逐日驗證——只驗『規則照寫的做』，不代表真實行情的結果（真實資料只能在 GitHub Actions 上跑）。
基本設定：前 110 天平盤（開收 100、最高 101、最低 99 → ATR 恆為 2，停損距離 1.5×2＝3），隔天開盤 100 進場，
停損 97、+2R＝106、+3R＝109；50 萬本金 → 風險 10,000 ÷（3×100）＝ 33 口（小型契約每口 100 股）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from market_intel.trade import backtest as bt

CODE = "1111"
FUT = {CODE: {"mini": "QSF"}}
E, STOP = 100.0, 97.0  # 進場價、初始停損
QTY, HALF = 33, 16     # 50 萬本金的口數、出一半的口數（33 // 2）
DAYS = pd.date_range("2025-01-01", periods=140, freq="B")  # 第 110 根（索引 109）是給訊號的平盤日，索引 110 起是路徑


def c(price: float, qty: int) -> float:
    """一次成交的成本（小型契約，每口 100 股，回測預設的手續費／期交稅／滑價）。"""
    return bt.cost(price, 100, qty)


def base_bars(n: int = 110, spike: tuple | None = None) -> list[tuple]:
    rows = [(100.0, 101.0, 99.0, 100.0)] * n
    if spike:  # (第幾根, 最高價)：那一根的最高價拉高，之後 20 天內它是「20 日高」
        i, hi = spike
        rows[i] = (100.0, hi, 99.0, 100.0)
    return rows


def frame(tail, spike=None, vols: dict | None = None) -> pd.DataFrame:
    rows = base_bars(spike=spike) + list(tail)
    idx = pd.date_range("2025-01-01", periods=len(rows), freq="B")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)
    df["volume"] = 1e6
    for i, v in (vols or {}).items():
        df.iloc[i, df.columns.get_loc("volume")] = v
    return df


def run(tail, *, capital=500_000, spike=None, rates=None, signal=True, vols=None, **kw) -> dict:
    """最後一根平盤日收盤給訊號（extra），隔天（tail[0]）開盤進場；signal=False 時不給訊號（改用突破／拉回訊號）。"""
    df = frame(tail, spike=spike, vols=vols)
    idx = df.index
    index_df = pd.DataFrame({"close": np.linspace(100, 140, len(idx))}, index=idx)
    p = bt.Params(capital=capital, setups=() if signal else ("突破", "拉回"), exit_ma="ma20", **kw)
    extra = {idx[109]: [(1.0, CODE, "領先")]} if signal else None
    return bt.run({CODE: df}, FUT, index_df, p, rates or {}, extra=extra)


def only(res: dict) -> dict:
    assert len(res["trades"]) == 1, res["trades"]
    return res["trades"][0]


ENTRY_DAY = (100.0, 100.5, 99.5, 100.2)
FLAT = (100.5, 101.0, 100.0, 100.5)

# 路徑 1：+2R 到手、小幅整理，然後跌回成本被保本停損出場
PATH_BE = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (106.0, 107.0, 105.0, 106.5), (106.0, 106.5, 99.5, 100.5), FLAT, FLAT]
# 路徑 2：+2R 之後連漲，再回檔、收盤跌破 20 日線 → 隔天開盤出
PATH_TREND = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (106.0, 110.0, 105.5, 109.5), (109.5, 114.0, 109.0, 113.5),
              (113.5, 118.0, 113.0, 117.5), (117.5, 121.0, 117.0, 120.5), (120.5, 121.5, 101.5, 102.5),
              (102.0, 103.0, 101.5, 102.5), FLAT]
# 路徑 3：碰到 107（超過 +2R 但沒到 +3R）、回到 99（成本以下、停損以上）、再跌破 97
PATH_MID = [ENTRY_DAY, (100.0, 107.0, 99.8, 106.5), (106.0, 106.5, 105.0, 105.5), (105.5, 106.0, 99.0, 100.8),
            (100.8, 101.0, 96.0, 96.5), FLAT, FLAT]
# 路徑 4：+2R 當天收盤創 20 日新高 → 隔天開盤 110 加回；再隔天跌回成本出場
PATH_ADD = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (110.0, 111.0, 109.0, 110.5), (105.0, 105.5, 99.0, 99.5), FLAT, FLAT]


# ───────────────────────── 預設值：不變 ─────────────────────────
def test_new_switches_are_off_by_default_and_live_params_untouched():
    p = bt.Params()
    assert (p.take_frac, p.addback, p.addback_lock) == (0.5, False, True)
    from market_intel.trade import paper
    assert paper.PARAMS.take_frac == 0.5 and paper.PARAMS.addback is False  # 進出場機器人（模擬帳、實單）不受影響


def test_explicit_defaults_equal_implicit_defaults():
    assert run(PATH_BE) == run(PATH_BE, take_frac=0.5, addback=False, addback_lock=True)
    assert run(PATH_ADD) == run(PATH_ADD, take_frac=0.5, addback=False)


def test_baseline_sells_half_at_2r_and_stops_at_cost():
    t = only(run(PATH_BE))
    assert (t["qty0"], t["sold"], t["qty"]) == (QTY, HALF, QTY - HALF)
    assert t["half_done"] and t["reason"] == "保本出場" and t["exit"] == E
    assert t["entry_date"] == str(DAYS[110].date()) and t["exit_date"] == str(DAYS[113].date())  # 隔天開盤進場、第 4 根跌回成本出場
    expect = -c(E, QTY) + 6 * 100 * HALF - c(106.0, HALF) + 0 - c(E, QTY - HALF)
    assert t["pnl"] == pytest.approx(expect)
    assert t["adds"] == 0


# ───────────────────────── A：+2R 不賣 ─────────────────────────
def test_a_does_not_sell_at_2r_but_moves_stop_to_cost():
    t = only(run(PATH_BE, take_frac=0.0))
    assert (t["sold"], t["qty"]) == (0, QTY) and t["half_done"]  # 沒賣，但「已到 +2R」→ 停損已移到成本、時間停損不再適用
    assert t["reason"] == "保本出場" and t["exit"] == E
    assert t["pnl"] == pytest.approx(-c(E, QTY) - c(E, QTY))  # 全部在成本出場，只剩兩次成本


def test_a_holds_everything_until_the_ma20_exit():
    a, base = only(run(PATH_TREND, take_frac=0.0)), only(run(PATH_TREND))
    for t in (a, base):
        assert t["reason"] == "跌破均線" and t["exit"] == 102.0  # 回檔日收 102.5 < 20 日線 → 隔天開盤 102 出
    assert a["pnl"] == pytest.approx(-c(E, QTY) + 2 * 100 * QTY - c(102.0, QTY))
    assert base["pnl"] == pytest.approx(-c(E, QTY) + 6 * 100 * HALF - c(106.0, HALF) + 2 * 100 * (QTY - HALF) - c(102.0, QTY - HALF))


def test_a_equals_baseline_for_a_single_lot():
    """只有 1 口本來就不分批（出一半 ＝ 0 口），A 和現行完全相同。"""
    one = run(PATH_BE, capital=15_000)
    assert only(one)["qty0"] == 1 and only(one)["sold"] == 0
    assert run(PATH_BE, capital=15_000, take_frac=0.0) == one


def test_take_frac_sells_that_share_of_the_lots():
    t = only(run(PATH_BE, take_frac=0.25))
    assert (t["sold"], t["qty"]) == (int(QTY * 0.25), QTY - int(QTY * 0.25)) == (8, 25)


# ───────────────────────── B：+3R 才賣一半 ─────────────────────────
def test_b_waits_for_3r_and_keeps_the_original_stop_until_then():
    base, b = only(run(PATH_MID)), only(run(PATH_MID, take_r=3.0))
    # 現行：107 ≥ +2R(106) → 賣一半、停損到成本 → 回到 99 就保本出場
    assert base["reason"] == "保本出場" and base["exit"] == E and base["sold"] == HALF
    # B：107 < +3R(109)，沒賣、停損還在 97；回到 99 仍持有，後來跌破 97 才停損出場
    assert b["reason"] == "停損" and b["exit"] == STOP and b["sold"] == 0 and not b["half_done"]
    assert b["pnl"] == pytest.approx(-c(E, QTY) - 3 * 100 * QTY - c(STOP, QTY))


def test_b_sells_half_when_3r_is_reached():
    path = [ENTRY_DAY, (100.0, 110.0, 99.8, 109.5), (109.5, 110.0, 109.0, 109.5), (109.5, 110.0, 99.5, 100.5), FLAT, FLAT]
    t = only(run(path, take_r=3.0))
    assert t["sold"] == HALF and t["reason"] == "保本出場" and t["exit"] == E
    assert t["pnl"] == pytest.approx(-c(E, QTY) + 9 * 100 * HALF - c(109.0, HALF) - c(E, QTY - HALF))


# ───────────────────────── C：賣一半後新高加回 ─────────────────────────
def expected_add(fill: float, sold=HALF, qty=QTY, sell_px=106.0):
    realized = -c(E, qty) + (sell_px - E) * 100 * sold - c(sell_px, sold)
    budget = realized - c(E, qty - sold)
    per_lot = (fill - E) * 100 + c(fill, 1) + c(E, 1)
    return int(budget // per_lot), per_lot, budget


def test_c_adds_back_the_largest_size_whose_worst_case_is_not_a_loss():
    k, per_lot, budget = expected_add(110.0)
    assert 0 < k < HALF and (k + 1) * per_lot > budget  # 有加、且是最大的整數口數
    t = only(run(PATH_ADD, addback=True))
    assert t["adds"] == 1 and t["qty"] == QTY - HALF + k and t["sold"] == HALF
    assert t["reason"] == "保本出場" and t["exit"] == E
    # 最壞情況（整筆在成本出場）：賣一半鎖定的獲利剛好付得起加回部位的虧損，這筆單沒有變虧損，也沒有多留超過一口的空間
    expect = -c(E, QTY) + 6 * 100 * HALF - c(106.0, HALF) - c(110.0, k) - 10 * 100 * k - c(E, QTY - HALF + k)
    assert t["pnl"] == pytest.approx(expect) and 0 <= t["pnl"] < per_lot


def test_c_without_the_lock_buys_back_all_the_sold_lots_and_can_end_negative():
    t = only(run(PATH_ADD, addback=True, addback_lock=False))
    assert t["adds"] == 1 and t["qty"] == QTY  # 17 + 16 口
    expect = -c(E, QTY) + 6 * 100 * HALF - c(106.0, HALF) - c(110.0, HALF) - 10 * 100 * HALF - c(E, QTY)
    assert t["pnl"] == pytest.approx(expect) and t["pnl"] < 0  # 鎖定的獲利付不起：這就是 C 加上限的原因


def test_c_with_the_lock_is_the_largest_size_that_never_ends_below_zero_at_cost():
    """不變式：整筆在停損價（成本）出場（沒跳空）時，有加回的單損益 ≥ 0，而且再多加一口就會變負（口數是最大的）。
    掃過很多新高價位（成交價）——口數的整數邊界、成本的計法（進場、出場、加回部位）只要有一處算錯，總會有某個價位掉到 0 以下或少加一口。"""
    seen_adds = set()
    for hi in np.arange(106.5, 175.0, 0.37):
        path = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (hi, hi + 1, hi - 1, hi + 0.5), (hi, hi + 0.5, 99.0, 99.5), FLAT]
        t = only(run(path, addback=True))
        k = t["qty"] - (t["qty0"] - t["sold"])
        assert t["exit"] == E and t["pnl"] >= -1e-9, (hi, t["pnl"], k)
        if k < t["sold"]:  # 沒被「已賣口數」限制 → 一定是被獲利上限擋住：再多一口就會虧
            per_lot = (hi - E) * 100 + c(hi, 1) + c(E, 1)
            assert t["pnl"] < per_lot, (hi, t["pnl"], per_lot, k)
        seen_adds.add(k)
    assert {0, 1, 7} <= seen_adds and len(seen_adds) >= 6  # 掃描範圍涵蓋「加不了」（價位太高、鎖定獲利付不起）到「加很多」
    for cap in (60_000, 150_000, 500_000, 2_000_000):  # 不同本金（口數、保證金空間都不同）
        t = only(run(PATH_ADD, addback=True, capital=cap))
        assert t["exit"] == E and t["pnl"] >= -1e-9, (cap, t["pnl"], t["adds"])


def test_c_adds_only_once_per_trade():
    path = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (110.0, 111.0, 109.0, 110.5), (110.5, 120.0, 110.0, 119.5),
            (119.5, 125.0, 119.0, 124.5), (101.0, 101.5, 99.0, 99.5), FLAT]
    t = only(run(path, addback=True))
    assert t["adds"] == 1 and t["qty"] == QTY - HALF + expected_add(110.0)[0]  # 後面再創新高也不再加


def test_c_needs_a_new_20_day_high_not_just_the_half_exit():
    """基底裡有一根 130 的高點（在 20 天內）→ 收盤沒超過 130 都不算新高，不加回；收盤超過才加。"""
    a = bt.prepare(frame([], spike=(100, 130.0)), bt.Params())["atr"].iloc[-1]
    r = 1.5 * a
    hi2 = 100 + 2 * r
    no_high = [ENTRY_DAY, (100.0, hi2 + 0.5, 99.8, hi2), (hi2, hi2 + 1, hi2 - 1, hi2 + 0.5), (hi2, hi2 + 0.5, 99.0, 100.5), FLAT]
    t = only(run(no_high, spike=(100, 130.0), addback=True, addback_lock=False))
    assert t["sold"] > 0 and t["adds"] == 0 and t["qty"] == t["qty0"] - t["sold"]
    new_high = [ENTRY_DAY, (100.0, hi2 + 0.5, 99.8, hi2), (hi2, 132.0, hi2 - 1, 131.0), (131.5, 132.0, 131.0, 131.5),
                (120.0, 120.5, 99.0, 99.5), FLAT]
    t2 = only(run(new_high, spike=(100, 130.0), addback=True, addback_lock=False))
    assert t2["adds"] == 1 and t2["qty"] > t2["qty0"] - t2["sold"]
    # 盤中碰到 131 但收盤 129（沒收在 20 日高之上）→ 不算「收盤再創新高」，不加回
    intraday_only = [ENTRY_DAY, (100.0, hi2 + 0.5, 99.8, hi2), (hi2, 131.0, hi2 - 1, 129.0), (120.0, 121.0, 120.0, 120.5),
                     (120.0, 120.5, 99.0, 99.5), FLAT]
    t3 = only(run(intraday_only, spike=(100, 130.0), addback=True, addback_lock=False))
    assert t3["adds"] == 0 and t3["qty"] == t3["qty0"] - t3["sold"]


def test_c_signal_is_used_up_by_a_failed_attempt():
    """新高當天算出來不到 1 口（價位太高、鎖定獲利付不起）→ 當作沒發生；之後沒有新的新高訊號，就算開盤價變便宜也不補加。"""
    path = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (175.0, 176.0, 105.0, 106.0), (107.0, 107.5, 106.0, 106.5),
            (106.5, 107.0, 99.0, 99.5), FLAT]  # 第 3 根：開 175（算不出 1 口）、收回 106（不是新高）→ 第 4 根開 107 不補加
    t = only(run(path, addback=True))
    assert t["adds"] == 0 and t["qty"] == QTY - HALF and t["reason"] == "保本出場" and t["exit"] == E


@pytest.mark.parametrize("lock", [True, False])
def test_c_skips_the_add_when_the_open_gaps_below_the_stop(lock):
    path = [ENTRY_DAY, (100.0, 106.5, 99.8, 106.0), (95.0, 96.0, 94.0, 95.5), FLAT, FLAT]
    t = only(run(path, addback=True, addback_lock=lock))
    assert t["adds"] == 0 and t["qty"] == QTY - HALF and t["reason"] == "保本出場" and t["exit"] == 95.0  # 跳空跌破：照樣出，不追加
    assert t["pnl"] == pytest.approx(-c(E, QTY) + 6 * 100 * HALF - c(106.0, HALF) - 5 * 100 * (QTY - HALF) - c(95.0, QTY - HALF))


def test_c_is_capped_by_the_lots_that_were_sold():
    """本金小、只有 3 口 → 賣 1 口；不設獲利上限時，最多也只加回 1 口。"""
    t = only(run(PATH_ADD, capital=45_000, addback=True, addback_lock=False))
    assert (t["qty0"], t["sold"], t["adds"], t["qty"]) == (3, 1, 1, 3)


def test_c_is_capped_by_margin_room():
    """保證金比例 100%（極端）：進場 16 口、賣 8 口；加回時權益 − 持倉準備金只夠 7 口。"""
    t = only(run(PATH_ADD, addback=True, addback_lock=False, rates={CODE: 1.0}))
    assert (t["qty0"], t["sold"]) == (16, 8)
    room = 500_000 - 100 * 100 * 8 * 1.0 * 3.0
    assert t["adds"] == 1 and t["qty"] == 8 + int(room // (110 * 100 * 1.0 * 3.0)) == 15


def test_addback_does_nothing_when_nothing_was_sold():
    """A（不賣）或只有 1 口：沒賣就沒有可加回的口數。"""
    assert only(run(PATH_ADD, addback=True, take_frac=0.0))["adds"] == 0
    assert only(run(PATH_ADD, addback=True, capital=15_000))["adds"] == 0


def test_addback_is_ignored_in_pyramid_mode():
    a = run(PATH_ADD, pyramid=True)
    b = run(PATH_ADD, pyramid=True, addback=True)
    assert a == b


def test_added_lots_are_marked_to_market_with_the_average_cost():
    """權益曲線：加回後的未實現損益用平均成本算（加回前後的帳面價值不會跳）。"""
    res = run(PATH_ADD, addback=True)
    t = only(res)
    k = t["qty"] - (QTY - HALF)
    curve = dict(res["curve"])
    d2 = str(DAYS[112].date())  # 加回當天（PATH_ADD 的第 3 根）收盤
    realized = -c(E, QTY) + 6 * 100 * HALF - c(106.0, HALF) - c(110.0, k)
    expect = 500_000 + realized + (110.5 - E) * 100 * (QTY - HALF) + (110.5 - 110.0) * 100 * k
    assert curve[d2] == pytest.approx(expect, abs=1)  # curve 取整數


# ───────────────────────── 比較表與報表 ─────────────────────────
def canned_result():
    trades = [
        {"entry_date": "2024-02-01", "pnl": -1500.0, "r": -1.0, "half_done": False, "adds": 0},   # 前一個曲線日 100,000 → −1.5%
        {"entry_date": "2024-07-01", "pnl": 4000.0, "r": 2.5, "half_done": True, "adds": 1},
        {"entry_date": "2024-09-02", "pnl": -2500.0, "r": -0.8, "half_done": False, "adds": 0},   # 前一個曲線日 98,000 → −2.55%
        {"entry_date": "2025-03-31", "pnl": -3500.0, "r": -1.2, "half_done": False, "adds": 0},   # 進場日剛好是曲線日：要用前一個（104,000）→ −3.37%
        {"entry_date": "2025-04-01", "pnl": 900.0, "r": 0.4, "half_done": True, "adds": 0},
    ]
    curve = [("2024-01-02", 100_000), ("2024-06-28", 98_000), ("2024-12-31", 104_000), ("2025-03-31", 100_000), ("2025-06-30", 110_000)]
    return {"trades": trades, "curve": curve, "起始資金": 100_000, "報酬率%": 10.0, "年化%": 6.5, "最大回撤%": -5.0,
            "交易筆數": 5, "勝率%": 40.0, "平均R": 0.18, "出場原因": {"保本出場": 2, "停損": 3}, "期間": "2024-01-02 ~ 2025-06-30"}


def test_stats_numbers_from_a_canned_result():
    from market_intel.trade import winners
    s = winners.stats(canned_result())
    assert s["前半段%"] == pytest.approx((104_000 / 100_000 - 1) * 100, abs=0.1)   # 曲線對半切：中間點是第 3 個
    assert s["後半段%"] == pytest.approx((110_000 / 104_000 - 1) * 100, abs=0.1)
    assert s["逐年%"] == {"2024": 4.0, "2025": round((110_000 / 104_000 - 1) * 100, 1)}
    assert s["到達停利點筆數"] == 2 and s["加回筆數"] == 1 and s["保本出場筆數"] == 2
    # 單筆虧損占進場前一天權益：3/31 進場那筆 −3,500 ÷ 104,000（進場當天的 100,000 不能用：那天已經有這筆單的損益在裡面）
    assert s["最差單筆%"] == pytest.approx(-3500 / 104_000 * 100, abs=0.01)
    assert s["虧損超過2%筆數"] == 2 and s["虧損超過3%筆數"] == 1  # −2.55%、−3.37% 超過 2%；只有 −3.37% 超過 3%；−1.5% 都不算
    import statistics
    assert s["年化÷回撤"] == 1.3  # 6.5 ÷ 5.0
    assert s["平均R標準誤"] == pytest.approx(statistics.stdev([-1.0, 2.5, -0.8, -1.2, 0.4]) / 5 ** 0.5, abs=0.005)


def breakout_tail():
    """自然的突破訊號（不用 extra）：突破日量 3 倍、收 103 > 前 20 日高 101 → 隔天開盤進場，之後 +2R、新高、跌回成本。"""
    return [(100.5, 103.5, 100.0, 103.0), (103.0, 103.5, 102.5, 103.0), (103.0, 110.0, 102.8, 109.5),
            (112.0, 113.0, 111.0, 112.5), (104.0, 104.5, 99.0, 99.5), FLAT]


def test_each_variant_changes_only_the_take_profit_behaviour(monkeypatch):
    """每一組和現行的差別只能是「漲到停利點之後」的那幾個開關，其他參數（本金、20 日線出場…）一樣。"""
    from market_intel.trade import winners
    seen = []

    def fake_run(data, futures, index_df, p=None, rates=None, extra=None):
        seen.append(p)
        return canned_result()
    monkeypatch.setattr(winners.bt, "run", fake_run)
    rows = winners.compare({}, {}, None, {}, 500_000)
    base = bt.Params(capital=500_000, exit_ma="ma20")
    diffs = [{k: v for k, v in p.__dict__.items() if v != base.__dict__[k]} for p in seen]
    assert diffs == [{}, {"take_frac": 0.0}, {"take_r": 3.0}, {"addback": True}, {"addback": True, "addback_lock": False}]
    assert all(p.capital == 500_000 and p.exit_ma == "ma20" and p.risk_pct == 0.02 and p.max_pos == 3 for p in seen)
    assert [r["策略"] for r in rows] == list(winners.VARIANTS)


def test_compare_runs_every_variant_end_to_end():
    from market_intel.trade import winners
    df = frame(breakout_tail(), vols={110: 3e6})
    index_df = pd.DataFrame({"close": np.linspace(100, 140, len(df))}, index=df.index)
    rows = winners.compare({CODE: df}, FUT, index_df, {}, 500_000)
    assert [r["策略"] for r in rows] == list(winners.VARIANTS)
    by = {r["策略"][:2].strip(): r for r in rows}
    assert all(r["筆數"] == 1 for r in rows)
    assert by["現行"]["加回筆數"] == 0 and by["A"]["加回筆數"] == 0 and by["B"]["加回筆數"] == 0
    assert by["C"]["加回筆數"] == 1 and by["C2"]["加回筆數"] == 1
    assert by["A"]["報酬%"] != by["現行"]["報酬%"] and by["C"]["報酬%"] != by["現行"]["報酬%"]


def test_cli_winners_writes_report_files(tmp_path, monkeypatch, capsys):
    import json
    from market_intel import cli, research
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path)
    df = frame(breakout_tail(), vols={110: 3e6})
    index_df = pd.DataFrame({"close": np.linspace(100, 140, len(df))}, index=df.index)
    cli._backtest_winners({CODE: df}, FUT, index_df, {}, 500_000, "3y")
    out = capsys.readouterr().out
    assert "讓獲利奔跑回測（範圍 3y，本金 500,000）" in out and "| 策略 |" in out and "逐年報酬" in out
    md = (tmp_path / "winners_backtest_3y_50w.md").read_text(encoding="utf-8")
    assert md.strip() == out.strip()
    data = json.loads((tmp_path / "backtest" / "winners_3y_50w.json").read_text(encoding="utf-8"))
    assert data["meta"] == {"範圍": "3y", "本金": 500000.0, "標的數": 1} and len(data["rows"]) == 5


def test_backtest_command_dispatches_the_winners_flag(monkeypatch):
    from market_intel import cli, net
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="3mo": {})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: (pd.DataFrame(), None))
    monkeypatch.setattr(net, "get_json", lambda *a, **k: [])
    got = []
    monkeypatch.setattr(cli, "_backtest_winners", lambda *a: got.append(a))
    cli.main(["backtest", "--winners", "--range", "5y", "--capital", "500000"])
    assert len(got) == 1 and got[0][-2:] == (500000.0, "5y")


# ───────────────────────── 雲端 workflow：只回測，不動既有排程 ─────────────────────────
def test_workflow_only_triggers_on_its_own_file_and_has_no_schedule():
    from pathlib import Path
    import yaml
    path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "winners-backtest.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    on = wf.get("on", wf.get(True))
    assert set(on) == {"workflow_dispatch", "push"}                      # 沒有 schedule、沒有 pull_request
    assert on["push"]["paths"] == [".github/workflows/winners-backtest.yml"]
    assert on["push"]["branches"] == ["claude/trade-winners-backtest"]   # 不在預設分支上自動跑
    text = path.read_text(encoding="utf-8")
    assert "backtest --winners" in text and "cron" not in text and "notify" not in text
    steps = wf["jobs"]["run"]["steps"]
    assert any("research/winners_backtest_*.md" in str(s.get("run", "")) for s in steps)  # 只存回測結果檔
