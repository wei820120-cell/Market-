"""進出場純模擬帳改 50 萬、手續費單邊 20、期交稅計入（2026-12-17 使用者要求）的測試。

重點：
- 五個純模擬帳（B、A、T3、Q3、L）用 config 的 trade_paper（本金 50 萬、手續費、期交稅、滑價）；實單帳（real.json）與 AI 模擬帳完全不動。
- 舊的 10 萬模擬帳第一次載入時轉成 50 萬新帳：持倉與計劃照舊、舊成績整份收進 prior、載入本身不寫檔、轉完再載入不會重複轉。
- 成本逐筆算對：進場、+2R 出一半、最後出場各一次，手續費、期交稅、滑價各自進得了損益（逐項用數字驗，不是只比大小）。
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd
import pytest

from market_intel.trade import backtest as bt
from market_intel.trade import paper, real

SIM_CFG = {"capital": 500_000, "fee_per_side": 20, "tax_rate": 0.00002, "slippage": 0.001}


@pytest.fixture
def cfg(monkeypatch):
    """把 trade_paper 設定固定成使用者指定的值，不受 config/settings.yaml 以後調整的影響。"""
    box = {"trade_paper": dict(SIM_CFG)}
    monkeypatch.setattr(paper.config, "settings", lambda: box)
    return box["trade_paper"]


def legacy_state(**over) -> dict:
    """舊的 10 萬模擬帳（沒有 sim 標記）的樣子。"""
    st = {"start": "2026-10-04", "capital": 100000, "equity": 100088.66, "positions": [], "closed": [
        {"code": "1101", "name": "台泥", "setup": "拉回", "entry_date": "2026-10-07", "exit_date": "2026-11-06",
         "pnl": 596, "r": 0.4, "reason": "停損"}], "plan": [], "last_date": "2026-12-17", "regime": "空頭／盤整", "blocked": []}
    st.update(over)
    return st


def pos(code="9001", qty=2, **over) -> dict:
    p = {"code": code, "name": "測試", "setup": "突破", "contract": "QSF", "mult": 100, "qty": qty, "qty0": qty,
         "entry_date": "2026-12-10", "entry": 100.0, "stop": 97.0, "r0": 3.0, "realized": -50.0,
         "half_done": False, "days": 3, "exit_next": ""}
    p.update(over)
    return p


def plan_item(code="9001", **over) -> dict:
    p = {"code": code, "name": "測試", "setup": "突破", "atr": 2.0, "info": {"mini": "QSF", "std": "LYF"}, "risk_pct": 0.02,
         "contract": "QSF", "mult": 100, "qty": 6, "close": 100.0, "stop_est": 97.0, "target_est": 106.0,
         "risk_est": 1800.0, "margin_est": 2025.0}
    p.update(over)
    return p


DAYS = [pd.Timestamp("2026-12-18"), pd.Timestamp("2026-12-19"), pd.Timestamp("2026-12-22")]


def bars() -> dict:
    """三天：第 1 天開盤 100 進場（ATR 2 → 停損 97、1R＝3）；第 2 天衝到 +2R（106）先出一半；第 3 天跌回成本 100 保本出場。"""
    rows = {  # open, high, low, close
        DAYS[0]: (100.0, 101.0, 99.0, 100.0),
        DAYS[1]: (100.0, 107.0, 99.0, 106.0),
        DAYS[2]: (101.0, 102.0, 99.5, 100.0),
    }
    df = pd.DataFrame({"open": [r[0] for r in rows.values()], "high": [r[1] for r in rows.values()],
                       "low": [r[2] for r in rows.values()], "close": [r[3] for r in rows.values()],
                       "ma20": [90.0] * 3}, index=list(rows))
    return {"9001": df}


def run_three_days(st: dict) -> dict:
    st["plan"] = [plan_item()]
    prepped = bars()
    ev = []
    for d in DAYS:
        ev += paper.settle(st, d, prepped, {})
    assert len(st["closed"]) == 1 and not st["positions"], ev
    return st["closed"][0]


# ---------------------------------------------------------------- 設定與成本公式

def test_repo_config_has_the_requested_sim_settings():
    """config/settings.yaml 現在的值就是使用者指定的：本金 50 萬、單邊手續費 20、期交稅十萬分之二（要改請有意識地改這個測試）。"""
    c = paper.settings()
    assert c["capital"] == 500_000 and c["fee_per_side"] == 20 and c["tax_rate"] == pytest.approx(0.00002)
    assert c["slippage"] == pytest.approx(0.001)
    assert paper.active_variants() == {}      # 使用者：直接 50 萬一個帳、不是 5 個 10 萬 → 對照帳預設全關


def test_settings_fall_back_on_missing_or_bad_values(monkeypatch):
    monkeypatch.setattr(paper.config, "settings", lambda: {})
    assert paper.settings() == paper.SIM_DEFAULTS
    bad = {"trade_paper": {"capital": "abc", "fee_per_side": -5, "tax_rate": None, "slippage": 0}}
    monkeypatch.setattr(paper.config, "settings", lambda: bad)
    c = paper.settings()
    assert c["capital"] == 500_000          # 不是數字 → 預設
    assert c["fee_per_side"] == 20          # 負的 → 預設
    assert c["tax_rate"] == pytest.approx(0.00002)   # 沒填 → 預設
    assert c["slippage"] == 0.0             # 0 是合法值（＝不算滑價），不能被當成沒填
    monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": {"capital": 0}})
    assert paper.settings()["capital"] == 500_000    # 本金 0 會讓報酬率除以 0 → 預設


def test_backtest_cost_defaults_unchanged_and_overridable():
    """回測用的預設成本一個字都沒變；模擬帳靠 fee／tax／slip 參數帶自己的值（0 也要生效）。"""
    assert bt.cost(100, 100, 3) == pytest.approx(3 * (50 + 100 * 100 * (0.00002 + 0.001)))   # 180.6
    assert bt.cost(100, 100, 3, fee=20) == pytest.approx(3 * (20 + 10.2))
    assert bt.cost(100, 100, 3, fee=20, tax=0, slip=0) == pytest.approx(60)
    assert bt.cost(100, 100, 3, slip=0) == pytest.approx(3 * (50 + 100 * 100 * 0.00002))     # slip＝0 不能被當成「沒給」
    assert bt.cost(100, 100, 3, tax=0) == pytest.approx(3 * (50 + 100 * 100 * 0.001))
    assert (bt.FEE, bt.TAX, bt.SLIP) == (50.0, 0.00002, 0.001)


def test_cost_note_line(cfg):
    assert paper.cost_note() == "🧾 損益已扣：手續費單邊 20 元／口、期交稅十萬分之 2、滑價 0.1%／邊"
    cfg.update(fee_per_side=0, tax_rate=0, slippage=0)
    assert paper.cost_note() == "🧾 損益沒有扣交易成本"
    cfg.update(fee_per_side=25, tax_rate=0.00004, slippage=0.0005)
    assert paper.cost_note() == "🧾 損益已扣：手續費單邊 25 元／口、期交稅十萬分之 4、滑價 0.05%／邊"


# ---------------------------------------------------------------- 新帳與舊帳轉換

def test_new_sim_ledgers_start_at_500k_and_others_stay_at_100k(cfg):
    for name in ("B", "A", "T3", "Q3", "L", "S"):             # S＝強勢股交易員（trade/strong.py），一樣是 50 萬純模擬帳
        st = paper.load(name)
        assert st["capital"] == 500_000 and st["equity"] == 500_000 and st["sim"] is True, name
        assert st["positions"] == [] and st["closed"] == [] and st["plan"] == [] and st["last_date"] is None
    assert set(paper.SIM_NAMES) == {"B", "A", "T3", "Q3", "L", "S"}
    ai = paper.load("AI")                         # AI 模擬帳不是這次要改的：照舊 10 萬、沒有 sim 標記
    assert ai["capital"] == 100_000 and ai["equity"] == 100_000 and "sim" not in ai
    r = real.load()                               # 實單帳同樣照舊
    assert r["capital"] == 100_000 and r["equity"] == 100_000


def test_load_converts_legacy_ledger_without_writing_and_save_makes_it_stick(cfg, monkeypatch):
    monkeypatch.setattr(paper, "now_tw", lambda: datetime(2026, 12, 18, 9, 0))
    old = legacy_state(positions=[pos()], plan=[plan_item("9002")])
    paper.STATE.parent.mkdir(parents=True, exist_ok=True)
    paper.STATE.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    before = paper.STATE.read_bytes()

    st = paper.load()
    assert paper.STATE.read_bytes() == before            # 載入只是讀，不能寫檔（realtime 也會讀）
    assert st["sim"] is True and st["capital"] == 500_000 and st["equity"] == 500_000
    assert st["start"] == "2026-12-18" and st["closed"] == []         # 新帳從 0 筆起算
    assert st["positions"] == old["positions"] and st["plan"] == old["plan"]   # 持倉與計劃照舊
    assert st["last_date"] == "2026-12-17" and st["regime"] == "空頭／盤整"      # 結算進度也照舊（不會重複結算、也不會漏結算）
    assert len(st["prior"]) == 1
    pr = st["prior"][0]
    assert pr["capital"] == 100000 and pr["equity"] == 100088.66 and pr["start"] == "2026-10-04" and pr["end"] == "2026-12-17"
    assert pr["closed"] == old["closed"]                 # 舊的成績整份留著，不刪

    paper.save(st)
    again = paper.load()
    assert again == json.loads(json.dumps(st))           # 存了以後再載入：不會再轉一次、prior 不會變長
    assert len(again["prior"]) == 1 and again["capital"] == 500_000


def test_every_sim_ledger_converts_but_ai_ledger_does_not(cfg):
    for name in ("B", "A", "T3", "Q3", "L", "AI"):
        paper.save(legacy_state(), name)
    for name in ("B", "A", "T3", "Q3", "L"):
        st = paper.load(name)
        assert st["sim"] and st["capital"] == 500_000 and len(st["prior"]) == 1, name
    ai = paper.load("AI")
    assert ai["capital"] == 100000 and "sim" not in ai and "prior" not in ai and len(ai["closed"]) == 1


def test_converted_plan_is_sized_with_the_new_equity(cfg):
    """舊帳等開盤的計劃，成交那天用新權益重算口數（10 萬時 6 口，50 萬時 33 口）。"""
    st = paper.convert_to_sim(legacy_state(plan=[plan_item()]))
    paper.settle(st, DAYS[0], bars(), {})
    assert [x["qty"] for x in st["positions"]] == [33]
    old = legacy_state(plan=[plan_item()])               # 對照：沒轉的舊帳照 10 萬算
    paper.settle(old, DAYS[0], bars(), {})
    assert [x["qty"] for x in old["positions"]] == [6]


# ---------------------------------------------------------------- 成本逐筆算對

def test_sim_ledger_costs_every_fill_with_fee_20_tax_and_slippage(cfg):
    """33 口 @100：進場 33×(20＋100×100×0.00102)；+2R 出 16 口 @106；剩 17 口保本 @100 出場。逐筆用數字對。"""
    st = paper.new_ledger("B")
    c = run_three_days(st)
    entry_cost = 33 * (20 + 100 * 100 * 0.00102)                       # 996.6
    half_cost = 16 * (20 + 106 * 100 * 0.00102)                         # 492.992
    last_cost = 17 * (20 + 100 * 100 * 0.00102)                         # 513.4
    pnl = -entry_cost + (106 - 100) * 100 * 16 - half_cost + 0 - last_cost
    assert pnl == pytest.approx(7597.008)
    assert c["qty0"] == 33 and c["reason"] == "保本出場" and c["exit"] == 100.0
    assert c["pnl"] == round(pnl) == 7597
    assert st["equity"] == pytest.approx(500_000 + pnl)
    assert c["r"] == pytest.approx(round(pnl / (3 * 100 * 33), 2))


def test_tax_alone_is_charged_at_two_per_hundred_thousand(cfg):
    cfg.update(fee_per_side=0, slippage=0)                               # 只剩期交稅
    st = paper.new_ledger("B")
    c = run_three_days(st)
    tax = 2e-5 * 100 * 100 * 33 + 2e-5 * 106 * 100 * 16 + 2e-5 * 100 * 100 * 17      # 6.6 + 3.392 + 3.4
    gross = (106 - 100) * 100 * 16
    assert st["equity"] == pytest.approx(500_000 + gross - tax)
    assert c["pnl"] == round(gross - tax)


def test_fee_alone_is_twenty_per_lot_per_side(cfg):
    cfg.update(tax_rate=0, slippage=0)
    st = paper.new_ledger("B")
    run_three_days(st)
    fee = 20 * 33 + 20 * 16 + 20 * 17                                     # 進場 33 口、出一半 16 口、剩下 17 口各收一次
    assert st["equity"] == pytest.approx(500_000 + (106 - 100) * 100 * 16 - fee)


def test_config_changes_apply_live_to_sim_ledgers(cfg):
    """手續費是每次成交時讀設定：改設定檔就生效，不必重建帳戶。"""
    st = paper.new_ledger("B")
    cfg.update(fee_per_side=30)
    run_three_days(st)
    exact = -33 * (30 + 10.2) + 9600 - 16 * (30 + 10.812) - 17 * (30 + 10.2)
    assert st["equity"] == pytest.approx(500_000 + exact)


def test_ai_and_legacy_ledgers_keep_backtest_costs(cfg):
    """沒有 sim 標記的帳戶（AI 帳、沒轉的舊帳）照回測預設成本：手續費單邊 50。10 萬 → 6 口。"""
    st = legacy_state(closed=[])
    c = run_three_days(st)
    pnl = -6 * (50 + 10.2) + 6 * 100 * 3 - 3 * (50 + 10.812) - 3 * (50 + 10.2)
    assert pnl == pytest.approx(1075.764)
    assert c["qty0"] == 6 and c["pnl"] == round(pnl)
    assert st["equity"] == pytest.approx(100088.66 + pnl)
    assert paper._cost(100, 100, 1, {"capital": 100000}) == bt.cost(100, 100, 1)
    assert paper._cost(100, 100, 1) == bt.cost(100, 100, 1)
    assert paper._cost(100, 100, 1, {"sim": True}) == pytest.approx(20 + 10.2)


def test_real_account_is_untouched_by_the_sim_settings(cfg):
    """實單帳照舊：本金 10 萬、目標 20 萬、賣出成本用回測的單邊 50，不管 trade_paper 怎麼設。"""
    cfg.update(capital=900_000, fee_per_side=999, tax_rate=0.01, slippage=0.5)
    st = real.load()
    assert st["capital"] == 100_000 and real.TARGET == 200_000
    real.buy(st, "9001", "測試", "QSF", bt.MINI, 100.0, 1, 2.0, 0.2025)
    msg = real.sell(st, "QSF", "測試", 110.0, 1)
    expected = (110 - 100) * 100 * 1 - (50 * 1 * 2 + (100 + 110) * 100 * 1 * 0.00002)    # 899.58
    assert st["equity"] == pytest.approx(100_000 + expected)
    assert "目標 200,000" in msg and "報酬 +0.9%" in msg


# ---------------------------------------------------------------- 報告文字

def test_report_and_plan_text_for_sim_vs_legacy(cfg):
    day = pd.Timestamp("2026-12-18")
    st = paper.new_ledger("B")
    st["plan"] = [plan_item()]
    msg = paper.report(st, day, [], True, {})
    assert "起始 500,000｜報酬 +0.0%" in msg
    assert "🎯 目標 1,000,000，還差 500,000｜進度 0%" in msg              # 目標＝本金翻倍；沿用舊的 20 萬會讓進度變成負的
    assert "🧾 損益已扣：手續費單邊 20 元／口、期交稅十萬分之 2、滑價 0.1%／邊" in msg
    assert "📋 明天計劃（模擬本金 50 萬，開盤進場" in msg and "已平倉 0 筆" in msg
    st["equity"] = 625_000
    msg2 = paper.report(st, day, [], True, {})
    assert "報酬 +25.0%" in msg2 and "進度 25%" in msg2 and "還差 375,000" in msg2
    old = legacy_state(plan=[plan_item()])
    msg = paper.report(old, day, [], True, {})
    assert "🎯 目標 200,000" in msg and "🧾" not in msg and "模擬本金" not in msg    # 舊格式（沒轉的帳）一個字不變
    assert paper.target_of(old) == paper.TARGET == 200_000 and paper.target_of(st) == 1_000_000


def test_blocked_text_names_the_ledgers_own_capital():
    row = {"code": "2368", "name": "金像電", "theme": "AI", "setup": "突破", "contract": "VGF", "risk_one": 25000.0,
           "need_capital": 1_250_000.0}
    sim = {"capital": 500_000, "blocked": [row]}
    assert "有題材、有訊號，但 50 萬本金規則做不了" in paper.blocked_text(sim) and "上限 10,000" in paper.blocked_text(sim)
    old = {"capital": 100_000, "blocked": [row]}
    assert "10 萬本金規則做不了" in paper.blocked_text(old) and "上限 2,000" in paper.blocked_text(old)
    assert "10 萬本金規則做不了" in paper.blocked_text({"blocked": [row]})      # 沒有 capital 欄位的舊測試資料照舊 10 萬
    assert paper.blocked_text({"capital": 500_000, "blocked": []}) == ""


# ---------------------------------------------------------------- 整條流程

def breakout_day():
    """合成資料：200 個交易日緩升、最後一天放量突破 → 大盤多頭、有一檔突破訊號。回傳（日 K, 股期清單, 今天）。"""
    import numpy as np
    idx = pd.date_range("2025-01-01", periods=200, freq="B", tz="UTC")
    close = pd.Series(np.linspace(100, 160, 200), index=idx)
    close.iloc[-1] = close.iloc[-2] * 1.04
    vol = pd.Series(1e6, index=idx)
    vol.iloc[-1] = 3e6
    df = pd.DataFrame({"open": close * 0.995, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": vol})
    return df, {"8046": {"std": "LYF", "mini": "QSF"}}, f"{idx[-1]:%Y-%m-%d}"


def post(df, fut, today, rates=None):
    return paper.run_post({"8046": df}, df, fut, {"8046": "南電"}, rates if rates is not None else {"8046": 0.216}, {}, today)


def test_run_post_default_runs_only_b_and_leaves_the_old_comparison_files_alone(cfg):
    """直接 50 萬、不是 5 個帳：預設只結算 B；A、T3、Q3、L 的舊檔一個位元都不動、報告沒有並排模擬、也沒有新建對照帳。"""
    df, fut, today = breakout_day()
    for name in ("B", "A", "T3", "Q3", "L"):
        paper.save(legacy_state(last_date="2026-12-01"), name)
    frozen = {n: paper._path(n).read_bytes() for n in ("A", "T3", "Q3", "L")}
    assert paper.active_variants() == {}

    msg = post(df, fut, today)

    assert "並排模擬" not in msg and "對照組" not in msg and "實際下單照 B" not in msg
    assert "起始 500,000" in msg and "🧾 損益已扣：手續費單邊 20 元／口" in msg and "模擬本金 50 萬" in msg
    qty = paper.load()["plan"][0]["qty"]
    last = float(df["close"].iloc[-1])
    stop = last - paper.PARAMS.atr_mult * float(bt.prepare(df, paper.PARAMS)["atr"].iloc[-1])
    big = bt.size(500_000, last, stop, fut["8046"], paper.PARAMS, 0.216, 0)[2]
    small = bt.size(100_000, last, stop, fut["8046"], paper.PARAMS, 0.216, 0)[2]
    assert qty == big and big >= 4 * small >= 4           # 口數照 50 萬算（約 10 萬時的 5 倍），不是照 10 萬
    saved = json.loads(paper._path("B").read_text(encoding="utf-8"))
    assert saved["sim"] is True and saved["capital"] == 500_000 and saved["last_date"] == today
    assert len(saved["prior"]) == 1 and saved["prior"][0]["capital"] == 100000 and saved["prior"][0]["closed"]
    assert {n: paper._path(n).read_bytes() for n in frozen} == frozen                       # 對照帳舊檔原封不動
    assert post(df, fut, today, {}) == ""                                                    # 同一天不重算，也不會再轉一次
    assert len(paper.load()["prior"]) == 1


def test_comparison_ledgers_can_be_turned_back_on_and_then_run_at_500k(cfg):
    """trade_paper.variants 列進來的對照帳才跑（名字不分大小寫、不認得的忽略），跑的時候同樣是 50 萬、同樣的成本。"""
    cfg["variants"] = ["a", "L", "ZZ"]
    assert list(paper.active_variants()) == ["A", "L"]
    df, fut, today = breakout_day()
    for name in ("B", "A", "T3", "Q3", "L"):
        paper.save(legacy_state(last_date="2026-12-01"), name)
    frozen = {n: paper._path(n).read_bytes() for n in ("T3", "Q3")}

    msg = post(df, fut, today)

    assert "並排模擬（純模擬、不下單；B 是現行規則，A、L 是對照組" in msg and "T3 品質分級" not in msg and "Q3 高勝率" not in msg
    for name in ("B", "A", "L"):
        saved = json.loads(paper._path(name).read_text(encoding="utf-8"))
        assert saved["sim"] is True and saved["capital"] == 500_000 and saved["last_date"] == today, name
        assert len(saved["prior"]) == 1 and saved["prior"][0]["capital"] == 100000, name
    assert {n: paper._path(n).read_bytes() for n in frozen} == frozen                       # 沒列的 T3、Q3 不動


def test_variants_setting_is_forgiving(monkeypatch):
    """variants 填什麼都不能讓機器人壞掉：沒填、空、單一字串、大小寫不同、數字、重複、不認得的名字。"""
    for value, expected in [(None, []), ([], []), ("A", ["A"]), (["t3", " Q3 "], ["T3", "Q3"]), (5, []), ([None, 7], []),
                            (["A", "A"], ["A"]), (("L",), ["L"])]:
        monkeypatch.setattr(paper.config, "settings", lambda value=value: {"trade_paper": {"variants": value}})
        assert list(paper.active_variants()) == expected, value
    monkeypatch.setattr(paper.config, "settings", lambda: {})
    assert paper.active_variants() == {}
    # 沒開任何對照帳：run_variants 什麼都不算、回空字串（B 的報告後面不會多一段）
    assert paper.run_variants({}, pd.Timestamp("2026-12-18"), {}, {}, pd.DataFrame(), {}, {}, {}, {}, "2026-12-18", None, True) == ""


def test_lead_plan_for_l_does_nothing_unless_l_is_turned_on(cfg):
    from market_intel import cli
    assert cli._lead_paper_plan([], {}, {}, {}, True) == "" and not paper._path("L").exists()


def test_lead_plan_only_touches_ledgers_that_have_an_extra_slot(cfg, monkeypatch):
    """A 打開了也不該被領先名單動到（它沒有領先專用位）；只有 L 會收到計劃，而且用 50 萬。"""
    from market_intel import cli
    cfg["variants"] = ["A", "L"]
    seen = []
    monkeypatch.setattr(cli, "_margin_rates", lambda: {})
    monkeypatch.setattr(paper, "add_lead_plan", lambda st, *a, **k: seen.append(st["capital"]) or [])
    text = cli._lead_paper_plan([], {}, {}, {}, True)
    assert seen == [500_000] and "模擬帳戶 L" in text and "模擬帳戶 A" not in text
    assert paper._path("L").exists() and not paper._path("A").exists()


def test_run_pre_header_and_plan_use_the_sim_scale(cfg):
    st = paper.new_ledger("B")
    st.update(regime="多頭", plan=[plan_item()])
    paper.save(st)
    text = paper.run_pre()
    assert "進出場（模擬）盤前" in text and "模擬本金 50 萬" in text
