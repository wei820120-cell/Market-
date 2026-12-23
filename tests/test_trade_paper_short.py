"""模擬帳 B 可以放空（2026-12-23 使用者：「大盤空頭／盤整，不開新倉」這個條件可以改，可以建空單）的測試。

守五件事：
1. 放空關掉、或大盤是多頭時，帳本逐日的狀態和事件文字跟加放空之前一模一樣（固定種子的合成資料，數字來自改之前的 paper.py）。
2. 放空打開時，模擬帳逐筆等於回測引擎（trade/backtest.py）的空方：同一份資料、同一組規則，進出場日、價位、損益、原因、期末權益都一樣。
3. 空方的每個分支（進場、跳空停損、+2R 回補一半、站回均線、時間停損、漲停鎖死、跌停放不到空）用手算的數字逐項驗證。
4. 大盤盤整（不是多頭也不是空頭）一樣不開新倉；對照帳、AI 帳、實單帳都不放空。
5. 報表、盤前、盤後整條流程的文字與正負號。
合成資料只能驗證程式有做對事；放空在真實行情的成績要看雲端回測（README「多空都做的回測」）。
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from market_intel.trade import backtest as bt
from market_intel.trade import paper
from test_trade_short import D, FUT, bear_stock, make_data   # 同資料夾的測試共用合成資料

ROOT = Path(__file__).resolve().parent.parent
SIM_CFG = {"capital": 500_000, "fee_per_side": 20, "tax_rate": 0.00002, "slippage": 0.001, "shorts": True}


@pytest.fixture
def cfg(monkeypatch):
    """把 trade_paper 設定固定成上線的值（含放空打開），不受 config/settings.yaml 以後調整的影響。"""
    box = {"trade_paper": dict(SIM_CFG)}
    monkeypatch.setattr(paper.config, "settings", lambda: box)
    return box["trade_paper"]


def cost(price, qty, mult=100):
    """一次成交的成本（手算）：每口手續費 20 ＋ 契約價值 ×（期交稅十萬分之二 ＋ 滑價 0.1%）。"""
    return qty * (20 + price * mult * (0.00002 + 0.001))


# ---------------------------------------------------------------- 1. 設定與大盤狀態

def test_shorts_switch_reads_the_config_and_defaults_to_off(monkeypatch):
    def with_value(v):
        monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": {"shorts": v}})
        return paper.shorts_enabled()
    monkeypatch.setattr(paper.config, "settings", lambda: {})
    assert paper.shorts_enabled() is False                        # 沒設定＝只做多（舊行為）
    monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": {}})
    assert paper.shorts_enabled() is False
    monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": None})
    assert paper.shorts_enabled() is False
    assert [with_value(v) for v in (True, "true", "True", " on ", "yes", "1", 1)] == [True] * 7
    assert [with_value(v) for v in (False, "false", "off", "no", "0", "", 0, None, [], {}, "abc")] == [False] * 11


def test_repo_config_turns_shorts_on_for_b_only():
    assert paper.shorts_enabled() is True                         # config/settings.yaml 現在的值（要關請有意識地改這個測試）
    assert paper.settings()["capital"] == 500_000                 # 放空沒動到本金、成本設定
    assert paper.active_variants() == {}                          # 對照帳預設還是關的
    for q in [paper.PARAMS] + [v[1] for v in paper.VARIANTS.values()]:
        assert q.shorts is False and q.longs is True              # 引擎的空方開關不動；B 帳放空走 make_plan(short_ok) 這條路


def test_regime_label_has_three_states_only_when_shorts_are_on():
    assert paper.regime_of(True, False, True) == "多頭"
    assert paper.regime_of(False, True, True) == "空頭"
    assert paper.regime_of(False, False, True) == "盤整"
    for s in (False, True):                                       # 多頭濾網成立時一律多頭
        assert paper.regime_of(True, s, True) == paper.regime_of(True, s, False) == "多頭"
    assert paper.regime_of(False, False, False) == "空頭／盤整"    # 放空關掉：舊的二分法，標籤不變
    assert paper.regime_of(False, True, False) == "空頭／盤整"


def test_market_lines_for_every_regime():
    assert paper.market_text(True, None, "明天") == "🟢 多頭，可以依計劃進場"
    assert paper.market_text(True, "多頭", "明天") == "🟢 多頭，可以依計劃進場"
    assert paper.market_text(True, "多頭", "今天") == "🟢 多頭"
    assert paper.market_text(False, None, "明天") == "🔴 空頭／盤整，明天先不要下新單"            # 舊格式一字不差
    assert paper.market_text(False, "空頭／盤整", "今天") == "🔴 空頭／盤整，今天先不要下新單"
    assert paper.market_text(False, "空頭", "明天") == "🔴 空頭，明天只放空（模擬），不做多"
    assert paper.market_text(False, "盤整", "今天") == "🟡 盤整（不是多頭也不是空頭），今天先不要下新單"


# ---------------------------------------------------------------- 2. 計劃：空頭才找空方訊號

def bear_state(day_index=D, equity=500_000.0, n=135, path=None):
    """手工做的下跌股（第 D 天放量跌破＝空方訊號）＋ 空頭大盤；回傳（帳本, prepped, 訊號日, 股期, 名稱）。"""
    df, _ = bear_stock(n, path if path is not None else [0.995] * 20)
    st = paper.new_ledger("AI")
    st["capital"] = st["equity"] = float(equity)
    prepped = {"2330": bt.prepare(df, paper.PARAMS)}
    return st, prepped, df.index[day_index], FUT, {"2330": "台積"}, df


def test_make_plan_builds_a_short_plan_with_the_stop_above_and_the_target_below():
    st, prepped, day, fut, names, df = bear_state()
    plan = paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)
    (c,) = plan
    close, atr = float(df["close"].iloc[D]), float(prepped["2330"]["atr"].iloc[D])
    assert c["side"] == -1 and c["setup"] == "跌破" and c["code"] == "2330" and c["theme"] == ""
    assert c["stop_est"] == pytest.approx(close + 1.5 * atr) and c["stop_est"] > close      # 空單停損在進場價上方
    assert c["target_est"] == pytest.approx(close - 2 * (c["stop_est"] - close)) and c["target_est"] < close
    contract, mult, qty = bt.size(500_000, close, c["stop_est"], FUT["2330"], paper.PARAMS, None, 0, -1)
    assert (c["contract"], c["mult"], c["qty"]) == (contract, mult, qty) and qty >= 1
    assert c["risk_est"] == pytest.approx((c["stop_est"] - close) * mult * qty) and c["risk_est"] > 0
    assert c["margin_est"] == pytest.approx(close * mult * qty * paper.PARAMS.margin_rate)
    assert st["blocked"] == []


def test_without_short_ok_a_bear_market_still_plans_nothing():
    st, prepped, day, fut, names, _ = bear_state()
    assert paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None) == []          # 舊行為：空頭／盤整不開新倉
    assert paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=False) == []


def test_in_a_bull_market_only_long_signals_count_even_if_both_flags_are_given():
    st, prepped, day, fut, names, _ = bear_state()
    assert paper.make_plan(st, day, prepped, fut, names, {}, {}, True, None, short_ok=True) == []   # 這檔只有空方訊號；多頭優先、不混空單


def test_short_plan_ignores_research_themes_and_never_lands_in_the_blocked_list():
    st, prepped, day, fut, names, _ = bear_state()
    (c,) = paper.make_plan(st, day, prepped, fut, names, {}, {}, False, {"2330": "AI伺服器"}, short_ok=True)
    assert c["theme"] == ""                                       # 題材是做多的理由，空單不掛題材
    small, prepped, day, fut, names, df = bear_state(equity=3_000)   # 3,000 的 2% 風險、連一口的保證金準備金都不夠
    stop = float(df["close"].iloc[D]) + 1.5 * float(prepped["2330"]["atr"].iloc[D])
    assert bt.size(3_000, float(df["close"].iloc[D]), stop, FUT["2330"], paper.PARAMS, None, 0, -1)[2] == 0   # 守住情境：真的算不出 1 口
    assert paper.make_plan(small, day, prepped, fut, names, {}, {}, False, {"2330": "AI伺服器"}, short_ok=True) == []
    assert small["blocked"] == []                                 # 做多有題材算不出口數會列進「做不了」清單；空單不列


def test_short_plan_skips_disposition_stocks_and_held_ones_and_respects_the_slots():
    st, prepped, day, fut, names, _ = bear_state()
    assert paper.make_plan(st, day, prepped, fut, names, {}, {"2330": ["處置股票"]}, False, None, short_ok=True) == []
    st["positions"] = [{"code": "2330", "setup": "跌破", "side": -1, "entry": 1, "mult": 100, "qty": 1}]
    assert paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True) == []     # 已經持有
    st["positions"] = [{"code": c, "setup": s, "entry": 1, "mult": 100, "qty": 1}                          # 多空共用 3 檔名額
                       for c, s in (("1101", "突破"), ("1102", "拉回"), ("1103", "跌破"))]
    assert paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True) == []


def signal_world(rows):
    """手工的訊號表（只有 make_plan 看的欄位）：rows＝{代號: (跌破?, 反彈?, 量比)}，收盤都是 100、ATR 2。"""
    day = pd.Timestamp("2026-12-22")
    prepped = {c: pd.DataFrame({"sig_a": [False], "sig_b": [False], "sig_a_s": [a], "sig_b_s": [b],
                                "atr": [2.0], "close": [100.0], "vr": [vr]}, index=[day]) for c, (a, b, vr) in rows.items()}
    return day, prepped, {c: {"mini": "QSF"} for c in rows}, {c: c for c in rows}


def test_short_candidates_are_ranked_breakdown_first_then_volume_ratio_and_one_name_one_setup():
    """同一天候選比名額多：跌破排在反彈前面（即使反彈的量比比較大），同型態再比量比；和做多「突破先、拉回後」一樣。"""
    day, prepped, fut, names = signal_world({"1101": (True, False, 1.6), "1102": (False, True, 3.0), "1103": (True, False, 2.0)})

    def pick(held, rows=None):
        st = paper.new_ledger("AI")
        st["positions"] = [{"code": f"90{i}", "setup": "突破", "entry": 1, "mult": 100, "qty": 1} for i in range(held)]
        return [(c["code"], c["setup"]) for c in paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)]
    assert pick(2) == [("1103", "跌破")]                                 # 只剩 1 個名額：量比 2.0 的跌破，不是量比 3.0 的反彈
    assert pick(1) == [("1103", "跌破"), ("1101", "跌破")]               # 2 個名額：兩檔跌破，反彈再大的量比也排後面
    assert pick(0) == [("1103", "跌破"), ("1101", "跌破"), ("1102", "反彈")]
    both = signal_world({"1104": (True, True, 1.7)})                     # 同一檔兩種訊號都成立：標成跌破（和做多標成突破一樣）
    st = paper.new_ledger("AI")
    assert [c["setup"] for c in paper.make_plan(st, both[0], both[1], both[2], both[3], {}, {}, False, None, short_ok=True)] == ["跌破"]


def test_plan_text_for_shorts_and_for_the_range_bound_market():
    st, prepped, day, fut, names, df = bear_state()
    st["plan"] = paper.make_plan(st, day, prepped, fut, names, {}, {}, False, None, short_ok=True)
    text = paper.plan_text(st, False, "明天", "空頭")
    c = st["plan"][0]
    assert "明天計劃（開盤放空；停損＝進場價 + 1.5×ATR，在進場價上方" in text
    assert f"・2330 台積｜跌破｜放空 {c['contract']} {c['qty']} 口" in text and f"停損約 {c['stop_est']:,.1f}" in text
    assert "不開新倉" not in text
    st["plan"] = []
    assert paper.plan_text(st, False, "明天", "空頭").startswith("📋 明天計劃：大盤空頭，可以放空，但沒有符合條件的標的（或持倉已滿 3 檔）")
    assert paper.plan_text(st, False, "今天", "盤整") == "📋 今天計劃：大盤盤整（不是多頭也不是空頭），不開新倉（持倉照停損與出場規則處理）"
    assert paper.plan_text(st, False, "今天") == "📋 今天計劃：大盤空頭／盤整，不開新倉（持倉照停損與出場規則處理）"   # 舊格式
    assert paper.plan_text(st, False, "今天", "空頭／盤整") == paper.plan_text(st, False, "今天")


# ---------------------------------------------------------------- 3. 結算：手算每個分支（空單 100 元進場、ATR 2 → 停損 103、1R＝3、+2R＝94）

DAYS = [pd.Timestamp("2026-12-18") + pd.Timedelta(days=i) for i in range(20)]


def book(rows, ma20=105.0, start=0, close0=100.0):
    """手工日 K：rows＝[(開, 高, 低, 收)…]，從 DAYS[start] 起連續排；加上前一天（收盤 close0）給漲跌停判斷用。"""
    days = DAYS[start - 1:start + len(rows)] if start else [DAYS[0] - pd.Timedelta(days=1)] + DAYS[:len(rows)]
    allrows = [(close0,) * 4] + list(rows)
    return {"9001": pd.DataFrame({"open": [r[0] for r in allrows], "high": [r[1] for r in allrows],
                                  "low": [r[2] for r in allrows], "close": [r[3] for r in allrows],
                                  "ma20": [ma20] * len(allrows)}, index=days)}


def short_plan(**over):
    p = {"code": "9001", "name": "測試", "setup": "跌破", "atr": 2.0, "info": {"mini": "QSF", "std": "LYF"}, "risk_pct": 0.02,
         "contract": "QSF", "mult": 100, "qty": 6, "close": 100.0, "stop_est": 103.0, "target_est": 94.0,
         "risk_est": 1800.0, "margin_est": 2025.0, "side": -1}
    p.update(over)
    return p


def sim_state(plan=None, equity=100_000.0):
    """50 萬純模擬帳，但權益設成 10 萬：2% 風險 2,000 ÷（3 元 × 100 股）＝ 6 口，手算比較單純。"""
    st = paper.new_ledger("B")
    st["capital"] = st["equity"] = equity
    st["plan"] = [plan or short_plan()]
    return st


def run_days(st, rows, **kw):
    prepped = book(rows, **kw)
    events = []
    for day in prepped["9001"].index[1:]:
        events.append(paper.settle(st, day, prepped, {}))
    return events


def test_short_entry_cover_half_at_2r_then_breakeven_exit_with_every_number(cfg):
    st = sim_state()
    ev = run_days(st, [(100, 101, 99, 99.5),       # 第 1 天：開盤 100 放空，停損 103，沒碰到
                       (98, 98.5, 93, 94.5),       # 第 2 天：最低 93 ≤ 94（+2R），回補價 min(開 98, 94)＝94，先補 3 口
                       (96, 100.5, 95, 99)])       # 第 3 天：最高 100.5 ≥ 停損（已移到成本 100）→ 保本出場，價 max(開 96, 100)＝100
    assert "🟣 模擬放空 9001 測試｜QSF 6 口 @ 100.0｜停損 103.0（進場價上方）｜跌破" in ev[0][0]
    assert ev[1] == ["🎯 9001 小型測試 到 +2R 94.0，先回補 3 口，停損移到成本"]
    assert ev[2][0].startswith("✅ 模擬回補 9001 小型測試 @ 100.0（保本出場）")
    (c,) = st["closed"]
    assert st["positions"] == [] and st["plan"] == []
    assert c["side"] == -1 and c["entry"] == 100.0 and c["exit"] == 100.0 and c["reason"] == "保本出場"
    assert c["qty0"] == 6 and c["qty"] == 3 and c["r0"] == 3.0 and c["half_done"] is True and c["stop"] == 100.0
    expect = -cost(100, 6) + (100 - 94) * 100 * 3 - cost(94, 3) + 0 - cost(100, 3)   # 進場成本 ＋ 回補一半的價差 − 成本 ＋ 最後保本（價差 0）− 成本
    assert c["pnl"] == round(expect) == 1439
    assert c["r"] == round(expect / (3.0 * 100 * 6), 2) == 0.8
    assert st["equity"] == pytest.approx(100_000 + expect)
    assert c["exit_date"] == str(DAYS[2].date()) and c["entry_date"] == str(DAYS[0].date()) and c["days"] == 3


def test_short_stop_fills_at_the_stop_price_or_at_the_gap_open_whichever_is_worse(cfg):
    st = sim_state()
    run_days(st, [(100, 101, 99, 100), (101, 103.5, 100.5, 103)])             # 盤中碰到停損 103，開盤 101 還沒到
    (c,) = st["closed"]
    assert c["exit"] == 103.0 and c["reason"] == "停損"
    expect = -cost(100, 6) - (103 - 100) * 100 * 6 - cost(103, 6)
    assert c["pnl"] == round(expect) and c["r"] == round(expect / (3.0 * 100 * 6), 2) < -1.0   # 不到 −1R 以外還多了成本
    gap = sim_state()
    ev = run_days(gap, [(100, 101, 99, 100), (104, 105, 103.5, 104.5)])       # 開盤直接跳空到 104 > 停損 103：用開盤價補
    (g,) = gap["closed"]
    assert g["exit"] == 104.0 and g["reason"] == "停損"
    assert g["pnl"] == round(-cost(100, 6) - 4 * 100 * 6 - cost(104, 6)) and g["pnl"] < c["pnl"]
    assert "🔴 模擬回補 9001 小型測試 @ 104.0（停損）" in ev[1][0]


def test_short_covers_at_the_next_open_when_the_close_is_back_above_the_20ma_but_not_on_day_one(cfg):
    st = sim_state()
    ev = run_days(st, [(100, 101, 99, 99.5),      # 第 1 天收盤 99.5 > 均線 98，但第一天不看均線（和做多「第 2 天起」對稱）
                       (99, 100, 98.5, 99.5),     # 第 2 天收盤還在均線上 → 明天開盤回補
                       (99.2, 100, 98, 99)], ma20=98.0)
    assert "站回 20 日線" not in "".join(ev[0])
    assert ev[1] == ["⚠️ 9001 小型測試 收盤站回 20 日線，明天開盤回補"]
    (c,) = st["closed"]
    assert c["reason"] == "站回20日線" and c["exit"] == 99.2 and c["exit_date"] == str(DAYS[2].date())   # 隔天開盤價
    assert c["pnl"] == round(-cost(100, 6) + (100 - 99.2) * 100 * 6 - cost(99.2, 6))


def test_short_time_stop_after_ten_days_without_reaching_1r(cfg):
    st = sim_state()
    flat = [(100, 100.5, 99.5, 99.8)] * 11          # 收盤 99.8 > 進場 − 1R＝97：一直沒到 +1R；均線在 105 之上不會觸發站回
    ev = run_days(st, flat)
    assert not any("持有" in e for day in ev[:9] for e in day)
    assert ev[9] == ["⚠️ 9001 小型測試 持有 10 天未達 +1R，明天開盤回補"]
    (c,) = st["closed"]
    assert c["reason"] == "時間停損" and c["exit_date"] == str(DAYS[10].date()) and c["exit"] == 100.0
    half = sim_state()                              # 已經回補過一半（half_done）就不再走時間停損
    run_days(half, [(100, 101, 99, 100), (98, 98.5, 93, 99)] + [(99, 99.5, 98.5, 99)] * 11)
    assert half["positions"] and half["positions"][0]["half_done"] and half["positions"][0]["exit_next"] == ""


def test_exact_touches_count_and_a_gap_past_the_target_fills_at_the_open(cfg):
    """剛好碰到停損價、目標價就算成交；開盤直接跳空越過目標價，回補用開盤價（比目標價更好）。"""
    touch_stop = sim_state()
    run_days(touch_stop, [(100, 101, 99, 100), (101, 103.0, 100.5, 102)])         # 最高剛好 103＝停損價
    assert touch_stop["closed"][0]["exit"] == 103.0 and touch_stop["closed"][0]["reason"] == "停損"
    touch_goal = sim_state()
    run_days(touch_goal, [(100, 101, 99, 100), (97, 98, 94.0, 96)])               # 最低剛好 94＝+2R
    (x,) = touch_goal["positions"]
    assert x["half_done"] and x["qty"] == 3 and x["stop"] == 100.0
    assert x["realized"] == pytest.approx(-cost(100, 6) + (100 - 94) * 100 * 3 - cost(94, 3))
    gap = sim_state()
    run_days(gap, [(100, 101, 99, 100), (92, 93, 90, 91)])                        # 開盤 92 就低於目標 94：補在 92
    assert gap["positions"][0]["realized"] == pytest.approx(-cost(100, 6) + (100 - 92) * 100 * 3 - cost(92, 3))
    just_short = sim_state()
    run_days(just_short, [(100, 101, 99, 100), (97, 98, 94.01, 96)])              # 最低 94.01 還沒到 94：不回補
    assert not just_short["positions"][0]["half_done"] and just_short["positions"][0]["qty"] == 6
    below_stop = sim_state()
    run_days(below_stop, [(100, 101, 99, 100), (101, 102.99, 100.5, 102)])        # 最高 102.99 還沒到 103：不停損
    assert below_stop["positions"] and below_stop["closed"] == []


def test_close_exactly_on_the_ma_or_on_the_1r_line_does_not_trigger_the_cover(cfg):
    st = sim_state()
    ev = run_days(st, [(100, 100.5, 99.5, 98.0), (100, 100.5, 99.5, 98.0)], ma20=98.0)     # 收盤剛好等於 20 日線：還沒站回
    assert ev == [[ev[0][0]], []] and "站回" not in "".join(ev[0] + ev[1]) and st["positions"][0]["exit_next"] == ""
    t = sim_state()
    ev = run_days(t, [(100, 100.5, 96.5, 97.0)] * 10)                                       # 第 10 天收盤剛好是進場 − 1R＝97：算「到 +1R」，不走時間停損
    assert all("持有" not in e for day in ev for e in day) and t["positions"][0]["exit_next"] == ""
    u = sim_state()
    ev = run_days(u, [(100, 100.5, 96.5, 97.01)] * 10)                                      # 97.01 > 97：沒到 +1R → 時間停損
    assert ev[9] == ["⚠️ 9001 小型測試 持有 10 天未達 +1R，明天開盤回補"] and u["positions"][0]["exit_next"] == "時間停損"


def test_limit_up_lock_defers_the_cover_to_the_next_open_that_trades(cfg):
    st = sim_state()
    ev = run_days(st, [(100, 101, 99, 100),
                       (109.5, 109.5, 109.5, 109.5),   # 一字漲停鎖死（+9.5%）：停損 103 早就碰到，但補不到
                       (108, 109, 107, 108.5)])        # 第 3 天開盤 108 有成交：用開盤價補
    assert ev[1] == ["🔒 9001 小型測試 漲停鎖死，今天回補不到，順延到下一個能成交的開盤（已排定：停損）"]
    (c,) = st["closed"]
    assert c["locked_days"] == 1 and c["reason"] == "停損" and c["exit"] == 108.0 and c["exit_date"] == str(DAYS[2].date())
    assert c["pnl"] == round(-cost(100, 6) - 8 * 100 * 6 - cost(108, 6))                  # 比停損價 103 補多虧了 5 元


def test_a_locked_limit_down_open_cannot_be_shorted_and_the_plan_is_dropped(cfg):
    st = sim_state()
    ev = run_days(st, [(90, 90, 90, 90), (90, 91, 89, 90)])    # 前收 100、開 90 一字跌停（−10%）：放不到空
    assert ev[0] == ["⏭ 9001 測試 開盤跌停鎖死，放不到空，放棄"] and ev[1] == []
    assert st["positions"] == [] and st["closed"] == [] and st["plan"] == [] and st["equity"] == 100_000
    ok = sim_state()
    run_days(ok, [(90, 91, 90, 90.5)])                          # 同樣跌 10% 但不是一字（有成交）→ 放得到
    assert len(ok["positions"]) == 1 and ok["positions"][0]["entry"] == 90.0


def test_short_entry_is_skipped_when_slots_are_full_or_one_lot_does_not_fit(cfg):
    full = sim_state()
    full["positions"] = [{"code": c, "name": c, "setup": "突破", "contract": "QSF", "mult": 100, "qty": 1, "qty0": 1,
                          "entry_date": "2026-12-01", "entry": 50.0, "stop": 45.0, "r0": 5.0, "realized": 0.0,
                          "half_done": False, "days": 1, "exit_next": ""} for c in ("1101", "1102", "1103")]
    ev = run_days(full, [(100, 101, 99, 100)])
    assert [x["code"] for x in full["positions"]] == ["1101", "1102", "1103"] and ev == [[]]
    tiny = sim_state(equity=2_000)                              # 風險 40 元，一口停損就要虧 300 → 算不出 1 口
    ev = run_days(tiny, [(100, 101, 99, 100)])
    assert tiny["positions"] == [] and "算不出 1 口，放棄" in ev[0][0]


def test_long_positions_and_plans_keep_the_exact_old_format_and_text(cfg):
    st = sim_state(plan=short_plan(side=1, setup="突破", stop_est=97.0, target_est=106.0))
    del st["plan"][0]["side"]                                   # 做多的計劃沒有 side 欄位
    ev = run_days(st, [(100, 101, 99, 100)])
    (x,) = st["positions"]
    assert "side" not in x and x["stop"] == 97.0 and x["r0"] == 3.0
    assert ev[0] == ["🟢 模擬進場 9001 測試｜QSF 6 口 @ 100.0｜停損 97.0｜突破"]


def test_a_short_in_the_book_is_still_managed_when_the_switch_is_turned_off(cfg):
    st = sim_state()
    run_days(st, [(100, 101, 99, 100)])
    cfg["shorts"] = False                                        # 關掉放空：結算看持倉自己的 side，已經有的空單照規則出場
    assert paper.shorts_enabled() is False
    prepped = book([(100, 101, 99, 100), (104, 105, 103.5, 104.5)])
    paper.settle(st, DAYS[1], prepped, {})
    assert st["positions"] == [] and st["closed"][0]["reason"] == "停損" and st["closed"][0]["side"] == -1


# ---------------------------------------------------------------- 4. 報表、盤前

def short_position(**over):
    p = {"code": "2330", "name": "台積", "setup": "跌破", "contract": "QSF", "mult": 100, "qty": 6, "qty0": 6, "side": -1,
         "entry_date": "2026-12-18", "entry": 100.0, "stop": 103.0, "r0": 3.0, "realized": -181.2, "half_done": False,
         "days": 3, "exit_next": ""}
    p.update(over)
    return p


def long_position(**over):
    p = {k: v for k, v in short_position(stop=97.0).items() if k != "side"}      # 做多的持倉沒有 side 欄位
    p.update(over)
    return p


def test_report_marks_the_short_position_and_signs_the_unrealized_correctly(cfg):
    st = paper.new_ledger("B")
    st["positions"] = [short_position()]
    day = pd.Timestamp("2026-12-22")
    prepped = {"2330": pd.DataFrame({"close": [97.0]}, index=[day])}
    text = paper.report(st, day, [], False, prepped, "空頭")
    assert "大盤：🔴 空頭，明天只放空（模擬），不做多" in text
    assert "・2330 小型台積（空） QSF 6 口｜放空價 100.0 現價 97.0｜未實現 +1,619｜停損（上方） 103.0｜第 3 天" in text   # (100−97)×100×6 − 181.2
    assert f"💰 權益 {500_000 + 3 * 100 * 6 - 181.2:,.0f}" in text
    rising = {"2330": pd.DataFrame({"close": [102.0]}, index=[day])}
    assert "未實現 -1,381" in paper.report(st, day, [], False, rising, "空頭")                                       # 價格漲＝空單虧
    legacy = paper.report({**st, "positions": [long_position(stop=103.0)]}, day, [], True, prepped)
    assert "・2330 小型台積 QSF 6 口｜成本 100.0 現價 97.0｜未實現 -1,981｜停損 103.0｜第 3 天" in legacy                 # 做多的格式與正負號不變


def test_comparison_line_signs_short_positions_too(cfg):
    st = paper.new_ledger("B")
    st["positions"] = [short_position(), short_position(code="2317", side=1, entry=100.0, stop=97.0, realized=0.0)]
    st["plan"] = [{"code": "2454", "name": "聯發科", "qty": 2, "side": -1}, {"code": "2308", "name": "台達電", "qty": 1}]
    day = pd.Timestamp("2026-12-22")
    prepped = {"2330": pd.DataFrame({"close": [97.0]}, index=[day]), "2317": pd.DataFrame({"close": [97.0]}, index=[day])}
    line = paper._line("B", st, day, prepped, False)
    assert f"權益 {500_000 + 3 * 100 * 6 - 181.2 - 3 * 100 * 6:,.0f}" in line      # 空單賺 1,800、多單虧 1,800
    assert "明天：2454 聯發科 放空 2口、2308 台達電 1口" in line


def test_run_pre_says_what_the_market_is_and_warns_about_gap_ups_for_shorts(cfg, monkeypatch):
    def pre(regime, plan=None, positions=None, env=None):
        st = paper.new_ledger("B")
        st.update(regime=regime, plan=plan or [], positions=positions or [])
        paper.save(st)
        return paper.run_pre(env)
    sp = short_plan(side=-1)
    sp.update(qty=3, margin_est=2025.0)
    assert pre("多頭").startswith("🌅 進出場（模擬）盤前") and "大盤：🟢 多頭" in pre("多頭")
    assert "大盤：🔴 空頭／盤整，今天先不要下新單" in pre("空頭／盤整") and "不開新倉" in pre("空頭／盤整")   # 舊檔照舊文字
    assert "大盤：🟡 盤整（不是多頭也不是空頭），今天先不要下新單" in pre("盤整") and "不開新倉" in pre("盤整")
    text = pre("空頭", plan=[sp], positions=[short_position(exit_next="站回20日線")], env=("🌐 隔夜：美股下跌", "red"))
    assert "大盤：🔴 空頭，今天只放空（模擬），不做多" in text
    assert "持倉：2330 小型台積（空單，停損 103.0，開盤回補）" in text
    assert "開盤放空" in text and "放空 QSF 3 口" in text
    assert "隔夜燈號是看做多的跳空下殺風險；放空要留意的是開盤跳空上漲" in text
    assert "隔夜燈號是看做多" not in pre("空頭", env=("🌐 隔夜：美股下跌", "red"))              # 沒有計劃就不用提醒
    assert "加權日線雖是多頭，但隔夜環境偏空" in pre("多頭", env=("🌐 隔夜：美股下跌", "red"))   # 多頭的原有提醒不變
    assert "持倉：2330 小型台積（停損 97.0）" in pre("多頭", positions=[long_position()])                 # 做多持倉的盤前文字不變


# ---------------------------------------------------------------- 5. 整條流程（run_post）

def bear_world(n_days):
    """空頭世界：一檔穩定下跌的股票（第 D 天放量跌破）＋ 一路下跌的大盤；取前 n_days 天當作「今天收盤」。"""
    df, index_df = bear_stock(135, [0.995] * 20)
    return df.iloc[:n_days], index_df.iloc[:n_days]


def post(df, index_df, today=None, themes=None):
    return paper.run_post({"2330": df}, index_df, FUT, {"2330": "台積"}, {"2330": 0.2025}, {}, today or f"{index_df.index[-1]:%Y-%m-%d}", themes)


def test_bear_market_with_shorts_on_plans_a_short_then_enters_it_next_day(cfg):
    df, index_df = bear_world(D + 1)                                           # 訊號日收盤
    msg = post(df, index_df)
    assert "大盤：🔴 空頭，明天只放空（模擬），不做多" in msg and "明天計劃（模擬本金 50 萬，開盤放空；停損＝進場價 + 1.5×ATR" in msg and "跌破｜放空 QSF" in msg
    st = paper.load()
    assert st["regime"] == "空頭" and st["plan"][0]["side"] == -1 and st["positions"] == []
    qty = st["plan"][0]["qty"]
    df2, index2 = bear_world(D + 2)                                            # 隔天：開盤成交
    msg2 = post(df2, index2)
    st = paper.load()
    (x,) = st["positions"]
    assert x["side"] == -1 and x["qty"] == qty and x["entry"] == pytest.approx(df2["open"].iloc[D + 1]) and x["stop"] > x["entry"]
    assert x["r0"] == pytest.approx(x["stop"] - x["entry"]) and x["realized"] < 0                    # 進場成本記進 realized
    assert f"🟣 模擬放空 2330 台積｜QSF {qty} 口 @ {x['entry']:,.1f}" in msg2 and "・2330 小型台積（空） QSF" in msg2
    assert "放空價" in msg2 and "停損（上方）" in msg2
    mtm = -(float(df2["close"].iloc[D + 1]) - x["entry"]) * x["mult"] * x["qty"] + x["realized"]    # 價格往下掉＝空單帳面賺
    assert f"💰 權益 {500_000 + mtm:,.0f}" in msg2 and mtm > -cost(x["entry"], x["qty"]) * 1.01 - 1


def test_bear_market_with_shorts_off_is_exactly_the_old_behaviour(cfg):
    cfg["shorts"] = False
    df, index_df = bear_world(D + 1)
    msg = post(df, index_df)
    st = paper.load()
    assert st["regime"] == "空頭／盤整" and st["plan"] == []
    assert "大盤：🔴 空頭／盤整，明天先不要下新單" in msg and "📋 明天計劃：大盤空頭／盤整，不開新倉" in msg
    assert "放空" not in msg and "盤整（不是" not in msg


def test_range_bound_market_opens_nothing_even_with_shorts_on_and_a_short_signal(cfg):
    df, _ = bear_world(D + 1)
    idx = df.index
    close = np.r_[np.linspace(100, 160, len(idx) - 12), 160 * 0.985 ** np.arange(1, 13)]    # 先漲再快跌：收盤 < 60 日線，但 20 日線還在 60 日線上
    index_df = pd.DataFrame({"close": close}, index=idx)
    assert not bt.market_ok(index_df).iloc[-1] and not bt.market_ok_short(index_df).iloc[-1]   # 守住情境：多頭、空頭濾網都不成立
    assert bool(bt.prepare(df, paper.PARAMS)["sig_a_s"].iloc[-1])                              # 股票這天確實有跌破訊號
    msg = post(df, index_df)
    st = paper.load()
    assert st["regime"] == "盤整" and st["plan"] == [] and st["positions"] == []
    assert "大盤：🟡 盤整（不是多頭也不是空頭），明天先不要下新單" in msg and "📋 明天計劃：大盤盤整" in msg


def test_comparison_ledgers_never_short_even_when_b_does(cfg):
    cfg["variants"] = ["A", "Q3"]
    df, index_df = bear_world(D + 1)
    msg = post(df, index_df)
    assert paper.load()["plan"] and paper.load()["plan"][0]["side"] == -1                      # B 有空單計劃
    for name in ("A", "Q3"):
        v = paper.load(name)
        assert v["plan"] == [] and v["positions"] == [] and v["regime"] == "空頭／盤整"   # 對照帳只做多：大盤空頭就是沒計劃、標籤也維持舊的
    assert "明天：無" in msg and "放空" in msg


def test_only_run_post_ever_asks_for_short_plans():
    """其他帳（對照帳 A／T3／Q3／L、AI 帳、實單帳、各種推播）都不放空：程式裡只有 B 帳盤後結算（paper.run_post）呼叫時會傳 short_ok。"""
    hits = {}
    for f in (ROOT / "market_intel").rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef):
                for call in ast.walk(fn):
                    if isinstance(call, ast.Call) and any(k.arg == "short_ok" for k in call.keywords):
                        hits.setdefault(str(f.relative_to(ROOT)), set()).add(fn.name)
    assert hits == {"market_intel/trade/paper.py": {"run_post"}}


# ---------------------------------------------------------------- 6. 逐筆比對：改動前的做多結果、回測引擎的空方

def replay(data, fut, index_df, st, p=None, longs=True, shorts=False):
    """每天：先結算（成交昨天的計劃、處理出場），再用今天收盤產生明天的計劃——和 run_post 一天做的事一樣（沒有推播與存檔）。"""
    prepped = {c: bt.prepare(df, p or paper.PARAMS) for c, df in data.items() if len(df) > 80}
    mkt, mkt_s = bt.market_ok(index_df), bt.market_ok_short(index_df)
    names = {c: c for c in data}
    events = []
    for i, day in enumerate(index_df.index):
        if i:
            events += paper.settle(st, day, prepped, {}, p)
        st["plan"] = paper.make_plan(st, day, prepped, fut, names, {}, {}, bool(mkt[day]) and longs, None, p,
                                     short_ok=bool(mkt_s[day]) and shorts)
        st["last_date"] = str(day.date())
    return events


def digest(st):
    rows = [(c["code"], c["setup"], c["entry_date"], c["exit_date"], c["reason"]) for c in st["closed"]]
    return len(rows), round(sum(c["pnl"] for c in st["closed"])), round(st["equity"]), hashlib.md5(json.dumps(rows).encode()).hexdigest()[:12]


# 加放空之前（只做多）的 paper.py 在 make_data(seed) 上的結果：{(種子, 帳): (筆數, 總損益, 已實現權益, 逐筆雜湊)}
GOLDEN_LONG_ONLY = {
    (7, "B"): (36, -26220, 473782, "7da5ad073a8e"), (7, "AI"): (36, -25170, 74830, "7da5ad073a8e"),
    (11, "B"): (39, 113899, 613894, "5b607c348bd3"), (11, "AI"): (39, 610, 100609, "5b607c348bd3"),
    (23, "B"): (43, -105909, 394091, "47a946adfb3f"), (23, "AI"): (43, -38899, 61101, "47a946adfb3f"),
}


@pytest.mark.parametrize("seed,ledger", list(GOLDEN_LONG_ONLY))
def test_long_only_replays_are_unchanged_by_the_short_support(cfg, seed, ledger):
    data, fut, index_df = make_data(seed=seed)
    cfg["shorts"] = False
    st = paper.new_ledger(ledger)
    events = replay(data, fut, index_df, st)
    assert digest(st) == GOLDEN_LONG_ONLY[(seed, ledger)]
    assert all("side" not in x for x in st["closed"]) and all("side" not in c for c in st["plan"])    # 帳本檔案格式也沒變
    assert not any("放空" in e or "回補" in e for e in events)


REASON = {"站回均線": "站回20日線", "跌破均線": "跌破20日線"}   # 引擎和模擬帳對同一個出場的叫法不同（模擬帳沿用自己做多時的「跌破20日線」）


def total_equity(st, data):
    """權益＋未平倉部位市值（和引擎期末權益同一口徑）。"""
    mtm = sum(x.get("side", 1) * (float(data[x["code"]]["close"].iloc[-1]) - x["entry"]) * x["mult"] * x["qty"] + x["realized"]
              for x in st["positions"])
    return st["equity"] + mtm


def engine_vs_paper(data, fut, index_df, capital, longs=True):
    """同一份資料、同一組規則，跑一次回測引擎、一次模擬帳逐日重播；回傳（引擎逐筆, 模擬帳逐筆, 引擎結果, 模擬帳）。"""
    p = bt.Params(exit_ma="ma20", shorts=True, longs=longs, capital=capital)
    res = bt.run(data, fut, index_df, p, None)
    st = paper.new_ledger("AI")           # 非純模擬帳：成本照回測預設，才跟引擎同一個口徑
    st["capital"] = st["equity"] = float(capital)
    replay(data, fut, index_df, st, None, longs=longs, shorts=True)
    eng = sorted((t["code"], t["entry_date"], t["exit_date"], round(t["entry"], 4), round(t["exit"], 4),
                  REASON.get(t["reason"], t["reason"]), t["side"], t["qty0"], round(t["pnl"])) for t in res["trades"])
    pap = sorted((c["code"], c["entry_date"], c["exit_date"], round(c["entry"], 4), round(c["exit"], 4),
                  c["reason"], c.get("side", 1), c["qty0"], round(c["pnl"])) for c in st["closed"])
    return eng, pap, res, st


def assert_same(eng, pap, res, st, data, label):
    assert [e[:8] for e in pap] == [e[:8] for e in eng], label
    assert [e[8] for e in pap] == pytest.approx([e[8] for e in eng], abs=1), label                # 損益（四捨五入到元）
    assert total_equity(st, data) == pytest.approx(res["期末權益"], abs=1 + len(st["positions"])), label


def test_paper_account_replays_the_backtest_engine_trade_for_trade(cfg):
    """同一份資料、同一組規則：模擬帳（用上線的 paper.PARAMS 與 make_plan／settle）和回測引擎的多空結果逐筆一樣。
    種子 9 有「+2R 回補一半、再保本出場」的空單；10 萬本金時保證金常常卡住口數，50 萬比較寬：兩種口數都要對。"""
    seen_setups, seen_reasons, n_short, n_half = set(), set(), 0, 0
    for seed in (7, 9, 11, 23):
        data, fut, index_df = make_data(seed=seed)
        for capital in (100_000, 500_000):
            for longs in (True, False):
                eng, pap, res, st = engine_vs_paper(data, fut, index_df, capital, longs)
                assert_same(eng, pap, res, st, data, f"種子 {seed} 本金 {capital} {'多空' if longs else '只空'}")
                shorts = [c for c in st["closed"] if c.get("side", 1) < 0]
                seen_setups |= {c["setup"] for c in shorts}
                seen_reasons |= {c["reason"] for c in shorts}
                n_short += len(shorts)
                n_half += sum(bool(c["half_done"]) for c in shorts)
    # 比對真的走過空方的各條路（不然「逐筆相同」可能只是兩邊都沒空單）
    assert n_short >= 150 and n_half >= 20 and seen_setups == {"跌破", "反彈"}
    assert {"停損", "保本出場", "站回20日線", "時間停損"} <= seen_reasons


def test_paper_account_replays_the_engine_on_the_limit_lock_paths_too(cfg):
    """合成資料裡沒有一字漲跌停，漲停鎖死回補不到、跌停鎖死放不到空這兩條用手工下跌股和引擎逐筆比對。"""
    cases = {
        "跌停放不到空": ([0.90] + [1.0] * 14, (D + 1,), 125, 0),                                   # D+1 一字跌停：整個訊號作廢
        "漲停鎖死兩天": ([0.995, 0.995, 1.10, 1.10, 0.98, 1.0, 1.0, 1.0], (D + 3, D + 4), 115, 1),  # 第三天開盤才補得到
        "沒有鎖死": ([0.995] * 20 + [1.08] + [1.0] * 10, (), 135, 1),                              # 跌 20 天，大反彈站回 20 日線
    }
    ledgers = {}
    for name, (path, flat, n, trades) in cases.items():
        df, index_df = bear_stock(n, path, flat=flat)
        eng, pap, res, st = engine_vs_paper({"2330": df}, FUT, index_df, 500_000)
        assert_same(eng, pap, res, st, {"2330": df}, name)
        assert len(pap) == trades and all(c[6] == -1 for c in pap), name
        ledgers[name] = st
    assert ledgers["跌停放不到空"]["positions"] == []
    (stuck,) = ledgers["漲停鎖死兩天"]["closed"]
    assert stuck["locked_days"] == 2 and stuck["reason"] == "停損"
    assert ledgers["沒有鎖死"]["closed"][0]["reason"] == "站回20日線"


def test_the_replay_with_shorts_on_but_a_bull_market_everywhere_equals_long_only(cfg):
    """放空打開、但大盤從來不是空頭（鏡像的反面）：結果和只做多完全一樣。"""
    data, fut, index_df = make_data(seed=7)
    rising = pd.DataFrame({"close": np.linspace(100, 300, len(index_df))}, index=index_df.index)
    a, b = paper.new_ledger("AI"), paper.new_ledger("AI")
    replay(data, fut, rising, a, None, longs=True, shorts=True)
    replay(data, fut, rising, b, None, longs=True, shorts=False)
    assert a["closed"] == b["closed"] and a["positions"] == b["positions"] and a["equity"] == b["equity"]
    assert a["closed"] and all("side" not in c for c in a["closed"])
