"""流動性濾網（2026-12-31 使用者：B 帳放空了成交量很小的股票〔南紡、潤泰全〕，要避免）的測試。

守四件事：
1. 設定：trade_liquidity.min_value_yi（億）→ 元；沒設定、壞值、負數都是 0＝不限（舊行為）；測試預設不限（conftest）。
2. 判斷：成交值低於下限或算不出來＝不做；剛好等於下限算夠；下限 0 一律放行。
3. 模擬帳 B：make_plan 在 20 日均成交值不夠時不排進計劃，記在 st["thin"]，盤後報告列出來；夠的照舊；沒開濾網時結果和以前完全一樣。
4. AI 決策包：候選帶 liq_yi（億）；不夠的 doable＝False、blocked 寫「流動性不足」；已經持有的部位不受影響。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from market_intel.trade import backtest as bt
from market_intel.trade import liquidity, paper
from test_trade_paper_short import D, FUT, bear_state    # 同資料夾的測試共用手工做的下跌股

REAL_MIN_VALUE = liquidity.min_value        # conftest 會把 liquidity.min_value 換成「不限」；這裡留一份真的（模組載入時還沒換）


# ---------------------------------------------------------------- 1. 設定

@pytest.mark.parametrize("value,expected", [
    (None, 0.0), ("", 0.0), ("abc", 0.0), (0, 0.0), (-1, 0.0), (float("nan"), 0.0), (float("inf"), 0.0), ([], 0.0),
    (1, 1e8), (1.5, 1.5e8), ("2", 2e8), (0.5, 5e7),
])
def test_min_value_reads_the_config_in_yi_and_bad_values_mean_no_floor(monkeypatch, value, expected):
    monkeypatch.setattr(liquidity.config, "settings", lambda: {"trade_liquidity": {"min_value_yi": value}})
    assert REAL_MIN_VALUE() == expected


def test_min_value_without_the_section_is_no_floor(monkeypatch):
    for cfg in ({}, {"trade_liquidity": None}, {"trade_liquidity": {}}):
        monkeypatch.setattr(liquidity.config, "settings", lambda cfg=cfg: cfg)
        assert REAL_MIN_VALUE() == 0.0


def test_tests_run_without_a_floor_by_default():
    assert liquidity.min_value() == 0.0           # conftest：真的設定檔有下限，測試預設不限，其他測試的合成資料才不會被擋


# ---------------------------------------------------------------- 2. 判斷

def test_thin_compares_with_the_floor_and_treats_unknown_as_not_enough():
    assert liquidity.thin(0.9e8, 1e8) is True
    assert liquidity.thin(1e8, 1e8) is False                 # 剛好等於下限算夠
    assert liquidity.thin(2e8, 1e8) is False
    assert liquidity.thin(None, 1e8) is True                 # 算不出來＝不夠
    assert liquidity.thin(float("nan"), 1e8) is True         # NaN 比較都是 False：一樣不夠
    for v in (None, 0.0, 5.0, 1e12):
        assert liquidity.thin(v, 0.0) is False               # 下限 0＝不限
    assert liquidity.thin(None, None) is False               # 沒給下限就讀設定（測試預設不限）


def test_value_of_reads_the_last_or_the_given_day_and_survives_missing_data():
    idx = pd.date_range("2026-01-05", periods=3, freq="B")
    d = pd.DataFrame({"val20": [1e8, np.nan, 3e8]}, index=idx)
    assert liquidity.value_of(d) == 3e8
    assert liquidity.value_of(d, idx[0]) == 1e8
    assert liquidity.value_of(d, idx[1]) is None             # NaN
    assert liquidity.value_of(d, pd.Timestamp("2030-01-01")) is None     # 那天沒有資料
    assert liquidity.value_of(None) is None
    assert liquidity.value_of(pd.DataFrame({"close": [1.0]})) is None    # 沒有 val20 欄（沒經過 prepare）
    assert liquidity.value_of(d.iloc[:0]) is None


def test_prepare_computes_the_twenty_day_average_value_in_dollars():
    n = 30
    idx = pd.bdate_range("2026-01-01", periods=n)
    close = np.linspace(100, 130, n)
    df = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
                       "volume": np.full(n, 2_000_000.0)}, index=idx)
    d = bt.prepare(df, paper.PARAMS)
    assert liquidity.value_of(d) == pytest.approx((close[-20:] * 2_000_000).mean())
    assert liquidity.value_of(d, idx[18]) is None            # 前 19 天不滿 20 日：算不出來
    assert liquidity.value_of(d, idx[19]) == pytest.approx((close[:20] * 2_000_000).mean())


def test_from_levels_uses_average_lots_times_price():
    assert liquidity.from_levels({"avg_lots": 763}, 10.0) == pytest.approx(763 * 1000 * 10.0)     # 南紡：約 0.08 億
    assert liquidity.from_levels({"avg_lots": 763}, None) is None
    assert liquidity.from_levels({"avg_lots": 0}, 10.0) is None
    assert liquidity.from_levels({}, 10.0) is None and liquidity.from_levels(None, 10.0) is None


def test_texts_show_yi_and_the_floor():
    assert liquidity.yi(0.08e8) == "0.08 億" and liquidity.yi(None) == "不明"
    t = liquidity.why(0.08e8, 1e8)
    assert "流動性不足" in t and "0.08 億" in t and "1 億" in t
    assert "算不出來" in liquidity.why(None, 1e8)


# ---------------------------------------------------------------- 3. 模擬帳 B：make_plan

def thin_state(volume_scale: float):
    """手工做的下跌股（第 D 天放量跌破）；成交量乘上 volume_scale 好調整 20 日均成交值。"""
    st, prepped, day, fut, names, df = bear_state()
    d = df.copy()
    d["volume"] = d["volume"] * volume_scale
    prepped = {"2330": bt.prepare(d, paper.PARAMS)}
    return st, prepped, day, fut, names


def plan(st, prepped, day, fut, names):
    return paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)


def test_without_a_floor_the_plan_is_exactly_what_it_was(monkeypatch):
    st, prepped, day, fut, names = thin_state(1.0)
    assert liquidity.min_value() == 0.0
    base = plan(st, prepped, day, fut, names)
    assert [c["code"] for c in base] == ["2330"] and st["thin"] == []
    st2, prepped2, day2, fut2, names2 = thin_state(0.001)       # 成交量小到不行，沒開濾網一樣做
    assert [c["code"] for c in plan(st2, prepped2, day2, fut2, names2)] == ["2330"] and st2["thin"] == []


def test_a_thin_stock_is_left_out_of_the_plan_and_listed_in_the_thin_list(monkeypatch):
    st, prepped, day, fut, names = thin_state(1.0)
    val = liquidity.value_of(prepped["2330"], day)
    assert val and val > 0
    monkeypatch.setattr(liquidity, "min_value", lambda: val * 2)      # 下限比這檔的 20 日均成交值高
    assert plan(st, prepped, day, fut, names) == []
    (row,) = st["thin"]
    assert row["code"] == "2330" and row["name"] == "台積" and row["setup"] == "跌破" and row["side"] == -1
    assert row["val"] == round(val)
    assert st["blocked"] == []                                         # 流動性不足不混進「口數做不了」那一欄


def test_a_liquid_stock_passes_and_the_boundary_counts_as_enough(monkeypatch):
    st, prepped, day, fut, names = thin_state(1.0)
    val = liquidity.value_of(prepped["2330"], day)
    monkeypatch.setattr(liquidity, "min_value", lambda: val)          # 剛好等於
    assert [c["code"] for c in plan(st, prepped, day, fut, names)] == ["2330"] and st["thin"] == []
    monkeypatch.setattr(liquidity, "min_value", lambda: val * 0.5)
    assert [c["code"] for c in plan(st, prepped, day, fut, names)] == ["2330"] and st["thin"] == []


def test_a_plan_without_any_volume_history_is_treated_as_thin_when_there_is_a_floor(monkeypatch):
    day = pd.Timestamp("2026-12-22")
    prepped = {"1101": pd.DataFrame({"sig_a": [False], "sig_b": [False], "sig_a_s": [True], "sig_b_s": [False],
                                     "atr": [2.0], "close": [100.0], "vr": [2.0]}, index=[day])}     # 沒有 val20 欄
    fut, names = {"1101": {"mini": "QSF"}}, {"1101": "水泥"}
    st = paper.new_ledger("AI")
    assert [c["code"] for c in paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)] == ["1101"]
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e8)
    st = paper.new_ledger("AI")
    assert paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True) == []
    assert st["thin"][0]["val"] is None


def test_the_thin_list_is_rebuilt_every_day_and_the_slot_goes_to_the_next_liquid_stock(monkeypatch):
    """冷門的那檔不佔名額：同一天兩檔有訊號，成交值夠的那檔照常排進計劃。"""
    day = pd.Timestamp("2026-12-22")

    def row(val):
        return pd.DataFrame({"sig_a": [False], "sig_b": [False], "sig_a_s": [True], "sig_b_s": [False],
                             "atr": [2.0], "close": [100.0], "vr": [3.0 if val < 1e8 else 2.0], "val20": [val]}, index=[day])
    prepped = {"1101": row(0.2e8), "1102": row(5e8)}                  # 量比高的那檔反而冷門
    fut, names = {c: {"mini": "QSF"} for c in prepped}, {"1101": "冷門", "1102": "熱門"}
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e8)
    st = paper.new_ledger("AI")
    st["thin"] = [{"code": "stale"}]
    got = paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)
    assert [c["code"] for c in got] == ["1102"]
    assert [r["code"] for r in st["thin"]] == ["1101"]                # 昨天的舊記錄被洗掉
    monkeypatch.setattr(liquidity, "min_value", lambda: 0.0)
    got = paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)
    assert [c["code"] for c in got] == ["1101", "1102"] and st["thin"] == []      # 關掉濾網：量比高的排前面，和以前一樣


def test_long_signals_are_filtered_the_same_way(monkeypatch):
    day = pd.Timestamp("2026-12-22")
    prepped = {c: pd.DataFrame({"sig_a": [True], "sig_b": [False], "sig_a_s": [False], "sig_b_s": [False], "atr": [2.0],
                                "close": [100.0], "vr": [2.0], "val20": [v]}, index=[day]) for c, v in (("1101", 0.3e8), ("1102", 2e8))}
    fut, names = {c: {"mini": "QSF"} for c in prepped}, {"1101": "甲", "1102": "乙"}
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e8)
    st = paper.new_ledger("AI")
    got = paper.make_plan(st, day, prepped, fut, names, {}, {}, True, {"1101": "有題材"})     # 有題材的本來排前面，冷門一樣不做
    assert [c["code"] for c in got] == ["1102"]
    assert st["thin"][0]["side"] == 1 and st["thin"][0]["code"] == "1101"


def test_the_report_lists_the_stocks_skipped_for_liquidity_and_says_nothing_otherwise(monkeypatch):
    st = paper.new_ledger("AI")
    assert paper.thin_text(st) == ""
    st["thin"] = [{"code": "1440", "name": "南紡", "setup": "反彈", "side": -1, "val": 0.08e8},
                  {"code": "2915", "name": "潤泰全", "setup": "反彈", "side": -1, "val": 0.64e8},
                  {"code": "1101", "name": "台泥", "setup": "跌破", "side": -1, "val": None}]
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e8)
    t = paper.thin_text(st, limit=2)
    assert "流動性不足、不做" in t and "1 億" in t
    assert "・1440 南紡｜反彈｜20 日均成交值 0.08 億" in t and "・2915 潤泰全｜反彈｜20 日均成交值 0.64 億" in t
    assert "另有 1 檔" in t and "台泥" not in t
    assert "不明" in paper.thin_text(st, limit=5)
    # 計劃文字：沒有合格標的時也要看到為什麼
    text = paper.plan_text(st, False, "明天", "空頭")
    assert "沒有符合條件的標的" in text and "南紡" in text
    st["plan"] = [{"code": "2330", "name": "台積", "setup": "跌破", "side": -1, "contract": "QSF", "qty": 1, "close": 100.0,
                   "stop_est": 103.0, "target_est": 94.0, "risk_est": 600.0, "margin_est": 2000.0}]
    both = paper.plan_text(st, False, "明天", "空頭")
    assert "・2330 台積" in both and "・1440 南紡" in both


# ---------------------------------------------------------------- 4. AI 決策包

def cand(**kw):
    from market_intel.trade import ai_judge
    args = dict(ref=100.0, atr=2.0, info={"mini": "QSF"}, rate=0.2025, equity=500_000.0, reserved=0.0, p=paper.PARAMS,
                setup="突破", sources=["日線突破"])
    args.update(kw)
    return ai_judge.candidate("2330", "台積", **args)


def test_candidate_carries_the_liquidity_in_yi_and_is_unchanged_without_a_floor():
    c = cand(val20=3.2e8)
    assert c["liq_yi"] == 3.2 and c["doable"] is True and c["blocked"] == "" and c["sizing"]["qty"] >= 1
    assert cand()["liq_yi"] is None                                 # 沒給成交值：欄位在，值空；不擋（沒有下限）
    assert cand(val20=0.0)["doable"] is True                        # 沒下限時，再冷門都照舊算口數


def test_a_thin_candidate_is_not_doable_and_says_why(monkeypatch):
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e8)
    c = cand(val20=0.08e8)
    assert c["doable"] is False and c["sizing"] is None
    assert "流動性不足" in c["blocked"] and "0.08 億" in c["blocked"]
    assert c["liq_yi"] == 0.08
    assert cand(val20=1e8)["doable"] is True                        # 剛好等於下限
    c = cand(val20=None)                                            # 成交值不明＝不做
    assert c["doable"] is False and "算不出來" in c["blocked"]
    short = cand(val20=0.08e8, side=-1)
    assert short["doable"] is False and "流動性不足" in short["blocked"] and short["side"] == -1


def test_the_blocked_reason_for_a_liquid_stock_is_still_the_old_sizing_reason(monkeypatch):
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e8)
    big = cand(ref=2000.0, atr=60.0, info={"std": "XYF"}, val20=9e8)    # 一口停損虧損遠超過每筆上限
    assert big["doable"] is False and "超過每筆上限" in big["blocked"] and "流動性" not in big["blocked"]


def test_a_thin_stock_is_still_listed_as_blocked_in_the_packet_not_as_a_candidate(monkeypatch):
    from test_trade_ai import post_packet            # 決策包的共用輸入（8046 南電：今天放量突破）
    free = post_packet()
    assert free["rules"]["min_value_yi"] == 0.0
    assert [c["code"] for c in free["candidates"]] == ["8046"]
    assert free["candidates"][0]["liq_yi"] and free["candidates"][0]["liq_yi"] > 0
    monkeypatch.setattr(liquidity, "min_value", lambda: 1e12)         # 下限高到每檔都不夠
    packet = post_packet()
    assert packet["rules"]["min_value_yi"] == 10_000.0
    assert packet["candidates"] == []
    (b,) = packet["blocked"]
    assert b["code"] == "8046" and "流動性不足" in b["why"]


def test_the_packet_floor_follows_the_stock_not_the_account(monkeypatch):
    """下限只看標的的成交值：做多、放空、有沒有持倉的帳戶，結果一樣；夠的標的候選內容和沒開濾網時逐欄相同（除了規則裡的下限）。"""
    from test_trade_ai import post_packet
    free = post_packet()
    val_yi = free["candidates"][0]["liq_yi"]
    monkeypatch.setattr(liquidity, "min_value", lambda: (val_yi - 0.5) * liquidity.YI)      # 下限比這檔低：照常是候選
    same = post_packet()
    assert same["candidates"] == free["candidates"] and same["blocked"] == free["blocked"]
    assert same["rules"]["min_value_yi"] == round(val_yi - 0.5, 2)
