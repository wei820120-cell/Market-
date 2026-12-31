"""強勢股交易員 S 帳（trade/strong.py，2026-12-31 使用者：再開一個 50 萬帳戶的交易員做選股組強勢標的，要有加碼策略、風險可以放大）的測試。

守六件事：
1. 設定：trade_strong 缺的、壞的欄位用預設；預設關著（關著＝整套完全不動作）；本金與成本照 trade_paper。
2. 逐筆對照：同一份資料、同一組規則，帳本逐日重播（settle＋make_plan）和回測引擎的強勢股模式（bt.run）每一筆的進出場日、價位、口數、
   損益、原因、期末權益都一樣——拉回補碼、突破補碼、不分批、移動停損各一組，不然「一樣」可能只是兩邊都沒補碼。
3. 結算的每個分支用手算的數字驗證：分批進場、補碼、停損、跳空、一字漲停放棄、準備金不足放棄、成交明細的每一筆。
4. 計劃：領漲股才收（大盤不是多頭也收）、流動性、處置股、持有、名單排前面、算不出口數的列「做不了」。
5. 報告、成交明細（含補碼）、「明細 S」指令。
6. 整合：run_post 一天只結算一次、關著不寫檔、出錯不影響 B。
合成資料只能驗證程式有做對事；強勢股策略在真實行情的成績要看雲端回測（README「強勢股交易員」）。
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from market_intel.trade import backtest as bt
from market_intel.trade import liquidity, paper, real, statement, strong
from test_trade_short import make_data

SIM = {"capital": 500_000, "fee_per_side": 20, "tax_rate": 0.00002, "slippage": 0.001}
OPEN = {"enabled": True, "min_value_yi": 0}          # 合成資料的成交值很小：測試用的設定先把流動性下限拿掉（要測的另外開）
# 手算與逐筆對照用的固定一組（不跟著 config 預設值變：預設值會依回測調整，手算的數字不該跟著動）
HAND = {**strong.DEFAULTS, **OPEN, "atr_mult": 2.5, "scale": "pullback", "bear_block": False, "long_lock": True}


REAL_SETTINGS = strong.settings            # conftest 會把 strong.settings 換成「一律關閉」；這裡留一份真的（模組載入時還沒換）


@pytest.fixture
def cfg(monkeypatch):
    """固定 trade_paper 與 trade_strong 的設定，不受 config/settings.yaml 以後調整的影響；回傳 trade_strong 的 dict（測試可以改）。"""
    box = {"trade_paper": dict(SIM), "trade_strong": dict(OPEN)}
    monkeypatch.setattr(paper.config, "settings", lambda: box)
    monkeypatch.setattr(strong, "settings", REAL_SETTINGS)
    return box["trade_strong"]


# ---------------------------------------------------------------- 1. 設定

def test_defaults_are_off_and_the_repo_config_matches_the_documented_values():
    s = strong.DEFAULTS
    assert s["enabled"] is False and s["risk_pct"] == 0.03 and s["atr_mult"] == 3.0 and s["half_out"] is False
    assert s["scale"] == "breakout" and s["bear_long"] is True and s["bear_block"] is True and s["max_pos"] == 4
    assert s["list_first"] is True and s["list_only"] is False and s["min_value_yi"] == 2.0
    assert strong.LEDGER == "S" and "S" in paper.SIM_NAMES and paper.is_sim("S")


def test_missing_or_bad_settings_fall_back_to_the_defaults(monkeypatch):
    def with_cfg(c):
        monkeypatch.setattr(paper.config, "settings", lambda: {"trade_strong": c})
        return REAL_SETTINGS()
    assert with_cfg(None) == strong.DEFAULTS and with_cfg({}) == strong.DEFAULTS and with_cfg("abc") == strong.DEFAULTS
    s = with_cfg({"enabled": "true", "risk_pct": "0.04", "max_pos": 3.0, "scale": "BREAKOUT", "exit_ma": "ma10", "half_out": "on",
                  "min_value_yi": 1.5, "rank_by": "vr", "bear_long": "no"})
    assert (s["enabled"], s["risk_pct"], s["max_pos"], s["scale"], s["exit_ma"], s["half_out"], s["min_value_yi"], s["rank_by"],
            s["bear_long"]) == (True, 0.04, 3, "breakout", "ma10", True, 1.5, "vr", False)
    assert isinstance(s["max_pos"], int)
    bad = with_cfg({"risk_pct": "abc", "max_pos": 0, "atr_mult": -1, "scale": "chase", "exit_ma": "ma5", "rs_min": 2,
                    "init_frac": float("nan"), "min_value_yi": -3, "pb_ma": "ma60", "trail_atr": "x", "time_stop": 1000})
    assert bad == strong.DEFAULTS                            # 全部壞值＝全部用預設，不丟錯
    assert with_cfg({"scale": ""})["scale"] == ""            # 空字串是合法選項（一次進滿）


def test_params_follow_the_sim_account_costs_and_the_strong_settings(cfg, monkeypatch):
    p = strong.params()
    assert p.strong and p.longs and not p.shorts and p.rs_all and p.capital == 500_000
    assert (p.fee, p.tax, p.slip) == (20, 0.00002, 0.001)                        # 成本照 trade_paper，不是回測預設
    assert (p.risk_pct, p.atr_mult, p.max_pos, p.half_out, p.scale) == (0.03, 3.0, 4, False, "breakout")
    assert p.bear_long and p.bear_block
    assert p.breakout_n == paper.PARAMS.breakout_n and p.vol_ratio == paper.PARAMS.vol_ratio     # prepare() 共用，兩邊訊號一樣
    cfg.update(min_value_yi=2.0)
    assert strong.params().min_value == 2e8
    monkeypatch.setattr(liquidity, "min_value", lambda: 5e8)                                  # 全域下限比較高就用全域的
    assert strong.params().min_value == 5e8 and strong.floor() == 5e8


# ---------------------------------------------------------------- 2. 逐筆對照回測引擎

def replay(data, fut, index_df, st, p, **plan_kw):
    """每天：先結算（成交昨天的計劃、跑引擎的一天），再用今天收盤產生明天的計劃——和 strong.run_post 一天做的事一樣（沒有推播與存檔）。"""
    prepped = {c: bt.prepare(df, p) for c, df in data.items() if len(df) > 80}
    names = {c: c for c in data}
    events = []
    for i, day in enumerate(index_df.index):
        if i:
            events += strong.settle(st, day, prepped, {}, p)
        st["plan"] = strong.make_plan(st, day, prepped, fut, names, {}, {}, index_df, p, **plan_kw)
        st["last_date"] = str(day.date())
    return events


def total_equity(st, data):
    mtm = sum((float(data[x["code"]]["close"].iloc[-1]) - x["entry"]) * x["mult"] * x["qty"] + x["realized"] for x in st["positions"])
    return st["equity"] + mtm


def engine_vs_ledger(data, fut, index_df, **over):
    p = strong.params({**HAND, **over})
    res = bt.run(data, fut, index_df, p, None)
    st = paper.new_ledger("S")
    events = replay(data, fut, index_df, st, p)
    eng = sorted((t["code"], t["setup"], t["entry_date"], t["exit_date"], round(t["entry"], 4), round(t["exit"], 4), t["reason"],
                  t["qty0"], round(t["pnl"])) for t in res["trades"])
    led = sorted((c["code"], c["setup"], c["entry_date"], c["exit_date"], round(c["entry"], 4), round(c["exit"], 4), c["reason"],
                  c["qty0"], round(c["pnl"])) for c in st["closed"])
    return eng, led, res, st, events


GRID = {
    "拉回補碼": {},
    "突破補碼": {"scale": "breakout"},
    "上線預設（3 ATR、突破補碼、空頭不開新倉）": {"atr_mult": 3.0, "scale": "breakout", "bear_block": True},
    "盤整照收、空頭不開新倉（拉回補碼）": {"bear_block": True},
    "突破補碼兩次": {"scale": "breakout", "max_adds": 2, "add_r": 0.5, "init_frac": 0.4, "add_frac": 0.3},
    "不分批、+2R 賣一半": {"scale": "", "half_out": True},
    "不分批、移動停損": {"scale": "", "trail_atr": 3.0},
    "拉回補碼 + 10 日線出場": {"exit_ma": "ma10", "pb_ma": "ma20"},
    "放寬領漲條件": {"rs_min": 0.4, "rel_min": -0.5, "rs_trend": False},
    "大盤不是多頭就停手": {"bear_long": False},
    "口數有容量上限": {"cap_value_pct": 0.05},
}


@pytest.mark.parametrize("name", list(GRID))
def test_ledger_replays_the_backtest_engine_trade_for_trade(cfg, name):
    trades, adds = 0, 0
    for seed in (7, 11, 23):
        data, fut, index_df = make_data(seed=seed)
        eng, led, res, st, _ = engine_vs_ledger(data, fut, index_df, **GRID[name])
        assert led == eng, f"{name} 種子 {seed}"
        assert total_equity(st, data) == pytest.approx(res["期末權益"], abs=1 + len(st["positions"])), f"{name} 種子 {seed}"
        trades += len(led)
        adds += sum(int(c.get("adds", 0)) for c in st["closed"])
    assert trades >= 5, f"{name}：三組資料合起來只有 {trades} 筆，比對沒意義"
    if name in ("拉回補碼", "突破補碼", "突破補碼兩次", "上線預設（3 ATR、突破補碼、空頭不開新倉）"):
        assert adds >= 1, f"{name}：沒有任何一筆補到碼，補碼那條路沒被比對到"


def test_the_grid_exercises_staged_entries_adds_trailing_stops_and_the_bear_market_longs(cfg):
    """全部組合加起來要真的走過：分批進場、補碼、先賣一半、移動停損、大盤不是多頭時的多單、各種出場原因。"""
    staged = adds = halves = trail = bear = 0
    reasons, setups = set(), set()
    for name, over in GRID.items():
        for seed in (7, 11, 23):
            data, fut, index_df = make_data(seed=seed)
            _, _, res, st, _ = engine_vs_ledger(data, fut, index_df, **over)
            staged += sum(c["qty"] < c["qty0"] or c.get("adds") for c in st["closed"])
            adds += sum(int(c.get("adds", 0)) for c in st["closed"])
            halves += sum(bool(c["half_done"]) for c in st["closed"])
            reasons |= {c["reason"] for c in st["closed"]}
            setups |= {c["setup"] for c in st["closed"]}
            trail += sum(c["reason"] == "移動停損" for c in st["closed"])
            mk = bt.market_ok(index_df)
            bear += sum(not bool(mk.get(pd.Timestamp(c["entry_date"], tz=index_df.index.tz) - pd.Timedelta(days=1), True))
                        for c in st["closed"])
    assert staged >= 5 and adds >= 5 and halves >= 3
    assert {"停損", "跌破均線"} <= reasons and setups == {"突破", "拉回"}
    assert trail >= 1


# ---------------------------------------------------------------- 3. 結算的每個分支（手算）

def bars(opens, highs, lows, closes, ma20=90.0, ma10=95.0, atr=2.0, start="2026-12-01"):
    idx = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "ma10": ma10, "ma20": ma20, "ma60": 80.0,
                         "atr": atr}, index=idx)


def ledger(equity=500_000.0, plan=None):
    st = paper.new_ledger("S")
    st["capital"] = st["equity"] = float(equity)
    st["plan"] = plan or []
    return st


def plan_item(code="2330", price=100.0, atr=2.0, setup="突破", info=None, **kw):
    return {"code": code, "name": "台積", "setup": setup, "atr": atr, "close": price, "info": info or {"mini": "QSF"}, "val20": 5e9, **kw}


def cost(price, qty, mult=100):
    return qty * (20 + price * mult * (0.00002 + 0.001))


P = strong.params(HAND)


def test_the_first_fill_is_a_trial_batch_sized_from_the_real_open(cfg):
    day = pd.Timestamp("2026-12-02")
    d = bars([100, 101], [100, 102], [100, 100], [100, 101])            # 第二天開 101
    st = ledger(plan=[plan_item()])
    ev = strong.settle(st, day, {"2330": d}, {}, P)
    (x,) = st["positions"]
    stop = 101 - 2.5 * 2.0                                              # 停損＝開盤價 − 2.5ATR
    full = int((500_000 * 0.03) // ((101 - stop) * 100))               # 風險 3%，小型契約每口 100 股
    full = min(full, int(500_000 // (101 * 100 * 0.2025 * 3)))        # 準備金上限
    assert x["qty0"] == full and x["qty"] == x["bought"] == max(1, int(full * 0.5)) and x["unit"] == max(1, round(full * 0.5))
    assert x["entry"] == 101 and x["base"] == 101 and x["stop"] == stop and x["r0"] == 101 - stop and x["contract"] == "QSF"
    assert x["realized"] == pytest.approx(-cost(101, x["qty"]))
    assert x["fills"][0]["k"] == "in" and x["fills"][0]["q"] == x["qty"] and "突破" in x["fills"][0]["why"]
    assert st["plan"] == [] and x["days"] == 1
    assert any("S 模擬進場 2330" in e and f"滿額 {full} 口，先進 {x['qty']} 口" in e for e in ev)


def test_one_lot_is_never_split_and_scale_off_buys_the_full_size(cfg):
    day = pd.Timestamp("2026-12-02")
    d = bars([100, 100], [100, 101], [100, 100], [100, 100])
    tiny = ledger(equity=30_000, plan=[plan_item()])                    # 3 萬本金：風險上限 900、一口（小型）停損虧 500 → 只算得出 1 口
    strong.settle(tiny, day, {"2330": d}, {}, P)
    assert [x["qty"] for x in tiny["positions"]] == [1] and tiny["positions"][0]["qty0"] == 1
    off = strong.params({**HAND, "scale": ""})
    st = ledger(plan=[plan_item()])
    strong.settle(st, day, {"2330": d}, {}, off)
    x = st["positions"][0]
    assert x["qty"] == x["qty0"] == x["bought"] and x["qty"] >= 2


def test_a_plan_is_dropped_when_the_open_is_locked_limit_up_or_nothing_can_be_sized(cfg):
    day = pd.Timestamp("2026-12-02")
    locked = bars([100, 110], [100, 110], [100, 110], [100, 110])      # 開＝高＝低＝收，漲 10%：一字漲停
    st = ledger(plan=[plan_item()])
    ev = strong.settle(st, day, {"2330": locked}, {}, P)
    assert st["positions"] == [] and any("一字漲停鎖死" in e for e in ev)
    unlocked = strong.params({**HAND, "long_lock": False})
    st = ledger(plan=[plan_item()])
    strong.settle(st, day, {"2330": locked}, {}, unlocked)
    assert len(st["positions"]) == 1                                    # 關掉鎖死規則：照買（樂觀假設）
    d = bars([100, 100], [100, 101], [100, 100], [100, 100])
    st = ledger(equity=3_000, plan=[plan_item()])
    ev = strong.settle(st, day, {"2330": d}, {}, P)
    assert st["positions"] == [] and any("算不出 1 口" in e for e in ev)


def test_slots_held_names_and_missing_bars_are_skipped(cfg):
    day = pd.Timestamp("2026-12-02")
    d = bars([100, 100], [100, 101], [100, 100], [100, 100])
    st = ledger(plan=[plan_item("2330"), plan_item("2330"), plan_item("1101"), plan_item("1102"), plan_item("1103"), plan_item("1104")])
    prepped = {c: d for c in ("2330", "1101", "1102", "1103", "1104")}
    strong.settle(st, day, prepped, {}, P)
    assert [x["code"] for x in st["positions"]] == ["2330", "1101", "1102", "1103"]      # 最多 4 檔、同一檔只進一次
    st2 = ledger(plan=[plan_item("9999")])
    strong.settle(st2, day, {"2330": d}, {}, P)                         # 沒有這檔的日 K
    assert st2["positions"] == []


def held(entry=100.0, qty=2, full=4, stop=95.0, **kw):
    r0 = entry - stop
    x = {"code": "2330", "name": "台積", "setup": "突破", "contract": "QSF", "mult": 100, "qty": qty, "qty0": full, "entry_date": "2026-12-01",
         "entry": entry, "stop": stop, "r0": r0, "realized": -cost(entry, qty), "half_done": False, "days": 0, "exit_next": "",
         "base": entry, "bought": qty, "unit": 2, "peak": entry, "adds": 0, "add_next": False,
         "fills": [paper.fill_rec("in", pd.Timestamp("2026-12-01"), entry, qty, 100, paper.new_ledger("S"))]}
    x.update(kw)
    return x


def test_a_pullback_add_is_confirmed_at_the_close_and_filled_at_the_next_open(cfg):
    d = bars([100, 108, 106, 104], [100, 112, 109, 108], [100, 107, 103, 103], [100, 111, 106, 107], ma10=104.0)
    # 第 2 天最高 112 ≥ +1R（105）→ 峰值；最低 107 碰不到 10 日線 104×1.01；第 3 天最低 103 ≤ 105.04、收 106 > 104 → 收盤確認，隔天開盤補
    st = ledger()
    st["positions"] = [held()]
    prepped = {"2330": d}
    e1 = strong.settle(st, d.index[1], prepped, {}, P)
    assert st["positions"][0]["add_next"] is False and st["positions"][0]["peak"] == 112 and not any("補碼" in e for e in e1)
    e2 = strong.settle(st, d.index[2], prepped, {}, P)
    assert st["positions"][0]["add_next"] is True and any("明天開盤補碼" in e for e in e2)
    e3 = strong.settle(st, d.index[3], prepped, {}, P)
    x = st["positions"][0]
    assert x["adds"] == 1 and x["bought"] == x["qty"] == 4 and x["add_next"] is False
    assert x["entry"] == pytest.approx((100 * 2 + 104 * 2) / 4)           # 補在開盤 104
    assert x["stop"] == 100 + 0.0 * x["r0"]                              # 補完停損拉到試單價（成本）
    assert x["realized"] == pytest.approx(-cost(100, 2) - cost(104, 2))
    assert [f["k"] for f in x["fills"]] == ["in", "add"] and x["fills"][1]["px"] == 104 and x["fills"][1]["q"] == 2
    assert any("S 補碼 2330" in e and "共 4 口" in e for e in e3)


def test_a_breakout_add_fills_at_the_trigger_or_the_gap_open(cfg):
    p = strong.params({**HAND, "scale": "breakout", "add_r": 1.0})
    d = bars([100, 103, 112], [100, 106, 118], [100, 101, 111], [100, 105, 115])   # 第 2 天最高 106 ≥ 105（+1R）→ 補在 105；
    st = ledger()
    st["positions"] = [held()]
    ev = strong.settle(st, d.index[1], {"2330": d}, {}, p)
    x = st["positions"][0]
    assert x["adds"] == 1 and x["fills"][1]["px"] == 105 and x["qty"] == 4 and any("S 補碼" in e for e in ev)
    st = ledger()
    st["positions"] = [held(adds=1, bought=4, qty=4, entry=102.5, stop=100.0)]    # 已補滿：不會再補
    strong.settle(st, d.index[2], {"2330": d}, {}, p)
    assert st["positions"][0]["adds"] == 1 and len(st["positions"][0]["fills"]) == 1


def test_stop_gap_and_the_exit_next_paths_close_with_the_right_price_reason_and_r(cfg):
    d = bars([100, 90], [100, 91], [100, 88], [100, 89])               # 第 2 天開盤 90，跳空跌破停損 95
    st = ledger()
    st["positions"] = [held()]
    ev = strong.settle(st, d.index[1], {"2330": d}, {}, P)
    (c,) = st["closed"]
    assert st["positions"] == [] and c["exit"] == 90 and c["reason"] == "停損" and c["exit_date"] == str(d.index[1].date())
    pnl = (90 - 100) * 100 * 2 - cost(100, 2) - cost(90, 2)
    assert c["pnl"] == round(pnl) and c["r"] == round(pnl / (5 * 100 * 4), 2)     # R＝損益 ÷（每股風險 × 每口股數 × 計劃滿額口數）
    assert st["equity"] == pytest.approx(500_000 + pnl) and [f["k"] for f in c["fills"]] == ["in", "out"]
    assert any("S 模擬出場 2330" in e and "（停損）" in e for e in ev)

    d2 = bars([100, 101, 99], [100, 102, 100], [100, 99, 97], [100, 99, 98], ma20=100.0)   # 第 2 天收盤 99 < 20 日線 100 → 隔天開盤出
    st = ledger()
    st["positions"] = [held(days=1)]
    e1 = strong.settle(st, d2.index[1], {"2330": d2}, {}, P)
    assert st["positions"][0]["exit_next"] == "跌破均線" and any("明天開盤出場" in e for e in e1)
    strong.settle(st, d2.index[2], {"2330": d2}, {}, P)
    assert st["closed"][0]["reason"] == "跌破均線" and st["closed"][0]["exit"] == 99


def test_half_out_and_the_trailing_stop_follow_the_engine_when_switched_on(cfg):
    p = strong.params({**HAND, "scale": "", "half_out": True})
    d = bars([100, 104, 112], [100, 112, 113], [100, 103, 111], [100, 111, 112], ma10=90.0, ma20=90.0)   # 第 2 天最高 112 ≥ +2R（110）
    st = ledger()
    st["positions"] = [held(qty=4, full=4, bought=4, days=1)]
    ev = strong.settle(st, d.index[1], {"2330": d}, {}, p)
    x = st["positions"][0]
    assert x["half_done"] is True and x["qty"] == 2 and x["stop"] == 100 and [f["k"] for f in x["fills"]] == ["in", "half"]
    assert x["fills"][1]["px"] == 110 and any("先出 2 口" in e for e in ev)
    one = ledger()
    one["positions"] = [held(qty=1, full=1, bought=1, days=1)]
    ev = strong.settle(one, d.index[1], {"2330": d}, {}, p)
    assert one["positions"][0]["qty"] == 1 and one["positions"][0]["half_done"] and any("只有 1 口不分批" in e for e in ev)
    tp = strong.params({**HAND, "scale": "", "trail_atr": 3.0})
    st = ledger()
    st["positions"] = [held(qty=4, full=4, bought=4, days=1)]
    strong.settle(st, d.index[1], {"2330": d}, {}, tp)
    assert st["positions"][0]["stop"] == pytest.approx(112 - 3 * 2.0) and st["positions"][0]["half_done"] is False     # 最高價 − 3ATR


def test_positions_without_todays_bar_are_left_alone(cfg):
    d = bars([100, 100], [100, 101], [100, 99], [100, 100])
    st = ledger()
    st["positions"] = [held()]
    strong.settle(st, pd.Timestamp("2027-01-04"), {"2330": d}, {}, P)
    assert st["positions"][0]["days"] == 0 and st["closed"] == []


# ---------------------------------------------------------------- 4. 計劃

def signal_world(rows, day="2026-12-22", fillers=0):
    """手工的訊號表：rows＝{代號: dict(突破?, 拉回?, ret120, 近 20 日漲幅, 多頭排列?, 成交值, 量比)}；回傳（日期, prepped, futures, names）。
    領漲百分位是跟全體比的，所以另外補 fillers 檔沒有訊號、近 120 日漲幅很差的陪榜股，讓 rows 裡的股票百分位落在想要的位置。"""
    d = pd.Timestamp(day)
    rows = {**rows, **{f"9{i:03d}": {"sig_a": False, "ret120": -0.5 - i * 0.01} for i in range(fillers)}}
    prepped = {}
    for c, r in rows.items():
        r = {"sig_a": True, "sig_b": False, "ret120": 0.5, "ret20": 0.2, "trend": True, "val20": 5e9, "vr": 2.0, "atr": 2.0, **r}
        prepped[c] = pd.DataFrame({"sig_a": [r["sig_a"]], "sig_b": [r["sig_b"]], "ret120": [r["ret120"]], "ret20": [r["ret20"]],
                                   "val20": [r["val20"]], "vr": [r["vr"]], "atr": [r["atr"]], "close": [100.0],
                                   "ma20": [95.0 if r["trend"] else 105.0], "ma60": [90.0]}, index=[d])
    return d, prepped, {c: {"mini": "QSF"} for c in rows}, {c: f"股{c}" for c in rows}


def index_for(day, bull=True, ret20=0.0):
    """大盤：多頭＝一路上漲；空頭＝一路下跌；近 20 日漲幅用最後一段調。"""
    idx = pd.bdate_range(end=day, periods=130)
    close = np.linspace(100, 160, len(idx)) if bull else np.linspace(160, 100, len(idx))
    return pd.DataFrame({"close": close}, index=idx)


def plan_of(rows, bull=True, st=None, p=None, alerts=None, fillers=0, **kw):
    d, prepped, fut, names = signal_world(rows, fillers=fillers)
    st = st or ledger()
    plan = strong.make_plan(st, d, prepped, fut, names, {}, alerts or {}, index_for(d, bull), p or P, **kw)
    return st, plan


def test_only_leaders_pass_and_the_bear_market_still_takes_them_when_bear_long_is_on(cfg):
    rows = {f"11{i:02d}": {"ret120": i / 10} for i in range(10)}        # 10 檔：近 120 日漲幅百分位 0.1～1.0（代號越後面越強）
    rows["1109"]["trend"] = False                                       # 最強的那檔不是多頭排列
    rows["1108"]["ret20"] = -0.5                                         # 第二強的近 20 日比大盤弱
    # 剩 1107（百分位剛好 0.8）過關；1106 以下百分位不到
    for bull in (True, False):
        st, plan = plan_of(rows, bull=bull)
        assert [c["code"] for c in plan] == ["1107"] and plan[0]["rs"] == pytest.approx(0.8) and plan[0]["side"] == 1, bull
    loose = strong.params({**HAND, "rs_min": 0.6})
    assert [c["code"] for c in plan_of(rows, p=loose)[1]] == ["1107", "1106", "1105"]       # 百分位 0.8、0.7、0.6
    no_rel = strong.params({**HAND, "rel_min": -9.0, "rs_trend": False})
    assert [c["code"] for c in plan_of(rows, p=no_rel)[1]] == ["1109", "1108", "1107"]       # 拿掉相對大盤與多頭排列的條件
    off = strong.params({**HAND, "bear_long": False})
    assert plan_of(rows, bull=False, p=off)[1] == []                                          # 關掉 bear_long：大盤不是多頭就停手
    assert [c["code"] for c in plan_of(rows, bull=True, p=off)[1]] == ["1107"]                # 多頭照收
    both = {"1100": {"sig_a": True, "sig_b": True, "ret120": 1.0}}                           # 同一檔突破、拉回兩個訊號都成立：標突破
    assert [c["setup"] for c in plan_of(both, fillers=10)[1]] == ["突破"]
    only_b = {"1100": {"sig_a": False, "sig_b": True, "ret120": 1.0}}
    assert [c["setup"] for c in plan_of(only_b, fillers=10)[1]] == ["拉回"]


def flat_index(day):
    """盤整的大盤：一直 100（收盤 = 60 日線，不是多頭也不是空頭）。"""
    idx = pd.bdate_range(end=day, periods=130)
    return pd.DataFrame({"close": np.full(len(idx), 100.0)}, index=idx)


def test_bear_block_stops_new_positions_in_a_bear_market_but_range_markets_still_take_leaders(cfg):
    rows = {f"11{i:02d}": {"ret120": i / 10} for i in range(10)}
    rows["1109"]["trend"] = False                                       # 最強的那檔不是多頭排列
    rows["1108"]["ret20"] = -0.5                                         # 第二強的近 20 日比大盤弱：只剩 1107 過關
    d, prepped, fut, names = signal_world(rows)
    blk = strong.params({**HAND, "bear_block": True})

    def codes(index, p):
        return [c["code"] for c in strong.make_plan(ledger(), d, prepped, fut, names, {}, {}, index, p)]
    assert strong.regime_of(index_for(d, bull=False), d) == "空頭" and strong.regime_of(flat_index(d), d) == "盤整"
    assert codes(index_for(d, bull=False), blk) == []                 # 大盤空頭：領漲股回測也是賠的，不開新倉
    assert codes(flat_index(d), blk) == ["1107"]                      # 盤整照收
    assert codes(index_for(d, bull=True), blk) == ["1107"]            # 多頭照收
    assert codes(index_for(d, bull=False), P) == ["1107"]             # bear_block 關掉：空頭也收（P 是手算用的固定組）
    both_off = strong.params({**HAND, "bear_block": True, "bear_long": False})
    assert codes(flat_index(d), both_off) == [] and codes(index_for(d, bull=True), both_off) == ["1107"]   # bear_long 關掉：盤整也停手
    # 計劃文字說明為什麼今天沒有東西，不是壞掉
    st = ledger()
    assert "大盤空頭，不開新倉" in strong.plan_text(st, "空頭", "明天", blk) and "回測領漲股在空頭是賠的" in strong.plan_text(st, "空頭", "明天", blk)
    assert "沒有符合條件的領漲股" in strong.plan_text(st, "盤整", "明天", blk)
    assert strong.regime_note("多頭", blk) == "" and strong.regime_note("空頭", blk) == "（不開新倉）"
    assert strong.regime_note("盤整", blk) == "（照樣收領漲股的多單）" and strong.regime_note("空頭", P) == "（照樣收領漲股的多單）"
    assert strong.regime_note("盤整", both_off) == "（不開新倉）"


def test_bear_block_removes_exactly_the_bear_regime_entries_in_the_engine_and_the_ledger(cfg):
    """合成行情裡有空頭日產生的訊號：關掉 bear_block 會進場、打開就一筆都沒有（盤整與多頭的單不受影響）。引擎和帳本兩邊都一樣。"""
    seen_bear = 0
    for seed in (7, 11, 23):
        data, fut, index_df = make_data(seed=seed)
        mk, mb = bt.market_ok(index_df), bt.market_ok_short(index_df)
        days = list(index_df.index)
        prev = {days[i]: days[i - 1] for i in range(1, len(days))}

        def regime(entry):
            d = prev[pd.Timestamp(entry, tz=index_df.index.tz)]          # 進場日前一天＝訊號日的大盤階段
            return "多頭" if mk[d] else ("空頭" if mb[d] else "盤整")
        eng_off, led_off, *_ = engine_vs_ledger(data, fut, index_df, bear_block=False)
        eng_on, led_on, *_ = engine_vs_ledger(data, fut, index_df, bear_block=True)
        assert eng_on == led_on and eng_off == led_off
        seen_bear += sum(regime(t[2]) == "空頭" for t in eng_off)
        assert all(regime(t[2]) != "空頭" for t in eng_on), seed
    assert seen_bear >= 5, "合成行情裡沒有空頭日的進場，bear_block 的比對沒意義"


def test_list_only_keeps_just_the_listed_names_and_says_so(cfg):
    rows = {f"11{i:02d}": {"ret120": 0.80 + i * 0.01} for i in range(9)}
    listed = {"1102": "選股組強勢標的", "1105": "選股組強勢標的"}
    _, plan = plan_of(rows, fillers=40, listed=listed, list_only=True)
    assert [c["code"] for c in plan] == ["1105", "1102"]               # 只剩名單上的，排序還是領漲的先
    assert plan_of(rows, fillers=40, listed={}, list_only=True)[1] == []   # 沒有名單＝今天沒東西可做
    assert len(plan_of(rows, fillers=40, listed=listed)[1]) == 8      # 沒開 list_only：名單外的照做
    st = ledger()
    st["list_note"] = "只做選股組強勢標的名單上的（今天名單 0 檔）"
    assert "只做選股組強勢標的名單上的（今天名單 0 檔）" in strong.plan_text(st, "多頭", "明天", P)


def test_ranking_uses_the_leader_percentile_and_the_list_goes_first_only_when_asked(cfg):
    rows = {f"11{i:02d}": {"ret120": 0.80 + i * 0.01} for i in range(9)}          # 9 檔都過關（有陪榜股墊底）；代號越後面越強
    _, plan = plan_of(rows, fillers=40)
    assert [c["code"] for c in plan] == ["1108", "1107", "1106", "1105", "1104", "1103", "1102", "1101"]   # 取前 max_pos×2＝8 檔，領漲百分位高的先
    listed = {"1100": "選股組強勢標的", "1102": "選股組強勢標的"}
    _, plan = plan_of(rows, fillers=40, listed=listed)
    assert [c["code"] for c in plan][:2] == ["1108", "1107"]                       # 預設不把名單排前面（和回測引擎的排序一樣）
    st, plan = plan_of(rows, fillers=40, listed=listed, list_first=True)
    assert [c["code"] for c in plan] == ["1102", "1100", "1108", "1107", "1106", "1105", "1104", "1103"]    # 名單上的先，各組內還是領漲的先
    assert {c["code"] for c in plan if c.get("src")} == {"1100", "1102"} and plan[0]["src"].startswith("📌")
    assert "選股組強勢標的" in strong.entry_why(plan[0]) and "近 120 日漲幅前" in strong.entry_why(plan[0])
    by_vr = strong.params({**HAND, "rank_by": "vr"})
    vr_rows = {"1100": {"ret120": 0.9, "vr": 1.6}, "1101": {"ret120": 0.8, "vr": 3.0}, "1102": {"ret120": 0.95, "vr": 2.0, "sig_a": False, "sig_b": True}}
    assert [c["code"] for c in plan_of(vr_rows, fillers=40, p=by_vr)[1]] == ["1101", "1100", "1102"]      # 量比 3.0、1.6、拉回的量比打 5 折＝1.0
    assert [c["code"] for c in plan_of(vr_rows, fillers=40)[1]] == ["1100", "1101", "1102"]               # 領漲百分位排序；拉回的分數一樣打 5 折，排在突破後面


def test_thin_stocks_are_skipped_and_reported_and_held_or_disposed_ones_too(cfg):
    p = strong.params({**HAND, "min_value_yi": 2.0})
    rows = {"1101": {"val20": 0.8e8, "ret120": 0.9}, "1102": {"val20": 3e8, "ret120": 0.85}, "1103": {"val20": float("nan"), "ret120": 0.88},
            "1104": {"val20": 3e8, "ret120": 0.95}, "1105": {"val20": 3e8, "ret120": 0.97}}
    st = ledger()
    st["positions"] = [held(code="1104")]
    st, plan = plan_of(rows, st=st, p=p, alerts={"1105": ["處置股票"]}, fillers=40)
    assert [c["code"] for c in plan] == ["1102"]
    assert {t["code"] for t in st["thin"]} == {"1101", "1103"} and st["thin"][0]["val"] in (80_000_000, None)
    assert "流動性不足" in strong.plan_text(st, "多頭", "明天", p) and "2 億" in strong.plan_text(st, "多頭", "明天", p)


def test_cap_by_traded_value_and_unsizable_names_are_listed_as_blocked(cfg):
    rows = {"1101": {"atr": 40.0, "ret120": 0.9}}                       # 停損 100 元、一口（100 股）風險 1 萬 ≤ 3% 的 1.5 萬 → 做得了
    st, plan = plan_of(rows)
    assert plan[0]["qty"] >= 1 and plan[0]["qty_full"] >= plan[0]["qty"] and plan[0]["risk_est"] <= 500_000 * 0.03
    st, plan = plan_of({"1101": {"atr": 400.0, "ret120": 0.9}})            # 停損 1,000 元：一口風險 10 萬，3% 上限只有 1.5 萬
    assert plan[0]["qty"] == 0 and plan[0]["qty_full"] == 0 and st["blocked"][0]["code"] == "1101"
    assert "超過每筆上限" in st["blocked"][0]["why_blocked"]
    st["plan"] = plan
    text = strong.plan_text(st, "多頭", "明天", P)
    assert "口數算不出來" in text and "1101" in text and "要做 1 口需本金約" in text


def test_the_plan_text_covers_every_regime_and_the_empty_cases(cfg):
    st = ledger()
    assert "沒有符合條件的領漲股" in strong.plan_text(st, "多頭", "明天", P)
    assert "大盤空頭，沒有符合條件的領漲股" in strong.plan_text(st, "空頭", "明天", P)
    assert "大盤盤整，沒有符合條件的領漲股" in strong.plan_text(st, "盤整", "明天", P)
    off = strong.params({**HAND, "bear_long": False})
    assert "不開新倉" in strong.plan_text(st, "空頭", "明天", off)
    st["positions"] = [held(code=c) for c in "1101 1102 1103 1104".split()]
    assert "持倉已滿" in strong.plan_text(st, "多頭", "明天", P)
    st, plan = plan_of({"1101": {"ret120": 0.9}})
    st["plan"] = plan
    text = strong.plan_text(st, "多頭", "明天", P)
    assert "・1101 股1101" in text and "先進" in text and "停損約" in text and "20 日均成交值 50.0 億" in text


# ---------------------------------------------------------------- 5. 報告與明細

def test_the_report_lists_positions_the_account_and_the_plan(cfg):
    d = bars([100, 100], [100, 101], [100, 99], [100, 108])
    st = ledger()
    st["positions"] = [held()]
    st["closed"] = [{"pnl": 1000}, {"pnl": -500}]
    text = strong.report(st, d.index[1], ["🟢 事件甲"], "盤整", {"2330": d}, P)
    assert "強勢股交易員 S（模擬 50 萬）盤後 12/02" in text and "大盤：盤整（照樣收領漲股的多單）" in text and "事件甲" in text
    assert "滿額 4，已補 0 次" in text and "未實現" in text and "已平倉 2 筆，勝率 50%" in text and "權益" in text
    off = strong.params({**HAND, "bear_long": False})
    assert "不開新倉" in strong.report(ledger(), d.index[1], [], "空頭", {}, off)
    assert "手續費單邊 20 元／口" in text                                      # 帳是純模擬帳：報告附成本說明


def test_the_statement_shows_staged_entries_adds_and_the_s_title(cfg):
    st = ledger()
    x = held(adds=1, bought=4, qty=4, entry=102.0)
    x["fills"].append(paper.fill_rec("add", pd.Timestamp("2026-12-03"), 104.0, 2, 100, st))
    st["positions"] = [x]
    text = statement.render(st, "S", {"2330": 108.0})
    assert "強勢股交易員 S" in text and "補碼 12/03 @104.00 ×2口" in text and "4 口（計劃滿額 4）" not in text    # 補滿了：只顯示 4 口
    y = held(qty=2, full=4, bought=2)
    st["positions"] = [y]
    assert "2 口（計劃滿額 4）" in statement.render(st, "S", {"2330": 101.0})
    assert statement.title_of("S") == "強勢股交易員 S"
    assert real.parse("明細 S") == {"cmd": "statement", "which": "S"} and real.parse("明細 s") == {"cmd": "statement", "which": "S"}
    st["plan"] = [{"code": "1101", "name": "x", "mult": 100, "contract": "QSF", "qty": 0, "setup": "突破", "close": 100.0},
                  {"code": "1102", "name": "y", "mult": 100, "contract": "QSF", "qty": 2, "setup": "突破", "close": 100.0, "stop_est": 95.0}]
    text = statement.render(st, "S")
    assert "1102" in text and "1101" not in text.split("【等開盤的計劃")[1]        # 算不出口數的計劃不列在「等開盤的計劃」


def test_the_statement_command_replies_for_s(cfg, monkeypatch):
    monkeypatch.setattr(statement, "DIR", paper.STATE.parent)
    assert "還沒有開始" in statement.reply("S", loader=paper.load)
    st = paper.load("S")
    st["last_date"] = "2026-12-31"
    paper.save(st, "S")
    assert "強勢股交易員 S" in statement.reply("S", loader=paper.load)
    assert "強勢股交易員 S" in statement.reply("全部", loader=paper.load)


# ---------------------------------------------------------------- 6. 整合

def world(n=130):
    data, fut, index_df = make_data(n_stocks=10, n=450, seed=11)
    return data, fut, index_df


def run_day(i, data, fut, index_df, **kw):
    """用資料的前 i+1 天跑一次盤後（和 cmd_trade 傳給 paper.run_post 的東西一樣的形狀）。"""
    sub_idx = index_df.iloc[:i + 1]
    sub = {c: d.loc[d.index <= sub_idx.index[-1]] for c, d in data.items()}
    prepped = {c: bt.prepare(df, paper.PARAMS) for c, df in sub.items() if len(df) > 80}
    day = sub_idx.index[-1]
    return strong.run_post(day, f"{day:%Y-%m-%d}", prepped, sub_idx, fut, {c: c for c in data}, {}, {}, None, **kw), day


def test_run_post_does_nothing_when_disabled_and_writes_no_files(cfg, monkeypatch):
    cfg["enabled"] = False
    data, fut, index_df = world()
    text, _ = run_day(300, data, fut, index_df)
    assert text == "" and not paper._path("S").exists()
    assert not (statement.DIR / "statement_S.md").exists()


def test_run_post_settles_once_a_day_and_keeps_a_stable_ledger(cfg, monkeypatch):
    monkeypatch.setattr(statement, "DIR", paper.STATE.parent)
    data, fut, index_df = world()
    seen = False
    for i in range(280, 450):
        text, day = run_day(i, data, fut, index_df)
        assert text.startswith("━━━━ 強勢股交易員 S") and f"盤後 {day:%m/%d}" in text
        assert run_day(i, data, fut, index_df)[0] == ""                    # 同一天第二次：已結算過，什麼都不做
        seen = seen or bool(paper.load("S")["positions"])
    st = paper.load("S")
    assert st["last_date"] == f"{index_df.index[-1]:%Y-%m-%d}" and st["sim"] is True and st["capital"] == 500_000
    assert seen and (st["closed"] or st["positions"])
    assert json.loads(paper._path("S").read_text(encoding="utf-8"))["equity"] == st["equity"]
    assert (statement.DIR / "statement_S.md").exists()


def test_run_post_with_list_only_reports_that_there_is_no_list(cfg, monkeypatch):
    monkeypatch.setattr(statement, "DIR", paper.STATE.parent)
    data, fut, index_df = world()
    span = range(280, 450)
    for i in span:                                     # 先跑一次沒開 list_only 的：同一段行情裡 S 確實會進場（否則下面的「一筆都沒做」沒有意義）
        run_day(i, data, fut, index_df)
    free = paper.load("S")
    assert free["list_note"] == "" and len(free["closed"]) + len(free["positions"]) >= 3
    paper._path("S").unlink()
    cfg["list_only"] = True
    texts = [run_day(i, data, fut, index_df)[0] for i in span]
    assert all("只做選股組強勢標的名單上的（今天名單 0 檔）" in t for t in texts if "沒有符合條件" in t)
    assert any("沒有符合條件" in t for t in texts)
    st = paper.load("S")
    assert st["list_note"].startswith("只做選股組強勢標的名單上的") and not st["positions"] and not st["closed"]     # 沒名單、一筆都沒做


def test_b_account_runs_the_s_account_inside_the_post_close_and_survives_its_failure(cfg, monkeypatch):
    """paper.run_post 結尾順便跑 S；S 出任何錯都只記警告，B 的報告照常。"""
    monkeypatch.setattr(statement, "DIR", paper.STATE.parent)
    data, fut, index_df = world()
    sub_idx = index_df.iloc[:380]
    sub = {c: d.loc[d.index <= sub_idx.index[-1]] for c, d in data.items()}
    today = f"{sub_idx.index[-1]:%Y-%m-%d}"
    names = {c: c for c in data}
    msg = paper.run_post(sub, sub_idx, fut, names, {}, {}, today, None)
    assert msg and "強勢股交易員 S" in msg and paper._path("S").exists()

    def boom(*a, **k):
        raise RuntimeError("S 壞了")
    monkeypatch.setattr(strong, "run_post", boom)
    paper._path("B").unlink()
    msg2 = paper.run_post(sub, sub_idx, fut, names, {}, {}, today, None)
    assert msg2 and "強勢股交易員 S" not in msg2 and "進出場（模擬）盤後" in msg2


def test_listed_codes_reads_the_picks_notes_of_today_and_last_nights_late_list(cfg, monkeypatch):
    from market_intel.trade import ai_judge
    notes_today = [{"kind": "選股組強勢標的", "codes": ["2330", "2454"], "ts": "10:30"},
                   {"kind": "選股組放空候選", "codes": ["1101"], "ts": "10:30", "side": -1},
                   {"kind": "領先名單", "codes": ["9999"], "ts": "08:30"}]
    monkeypatch.setattr(ai_judge, "notes_for_pre", lambda today, after="15:30": notes_today)
    got = strong.listed_codes("2026-12-31")
    assert set(got) == {"2330", "2454"} and set(got.values()) == {"選股組強勢標的"}

    def boom(*a, **k):
        raise OSError("讀不到")
    monkeypatch.setattr(ai_judge, "notes_for_pre", boom)
    assert strong.listed_codes("2026-12-31") == {}                      # 讀不到名單：只是少一點排序加分


def test_ledger_parity_check_used_by_the_cloud_backtest_reports_agreement_and_differences(cfg, monkeypatch):
    from market_intel.trade import strong_backtest
    data, fut, index_df = make_data(seed=11)
    par = strong_backtest.ledger_parity(data, fut, index_df, {}, over={"min_value_yi": 0})
    assert par["一致"] is True and par["筆數"] == par["帳本筆數"] >= 5 and par["差異"] == []
    assert par["帳本期末權益"] == pytest.approx(par["引擎期末權益"], abs=20) and par["補碼筆數"] >= 1
    real_settle = strong.settle

    def sloppy(st, day, prepped, rates, p=None):          # 故意讓帳本少算一點成本：檢查要抓得出來
        ev = real_settle(st, day, prepped, rates, p)
        for x in st["positions"]:
            x["realized"] -= 1.0
        return ev
    monkeypatch.setattr(strong, "settle", sloppy)
    bad = strong_backtest.ledger_parity(data, fut, index_df, {}, over={"min_value_yi": 0})
    assert bad["一致"] is False and bad["差異"]
