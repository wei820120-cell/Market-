"""名單推播的放空支援（2026-12-23 使用者：研究組跟選股組都有支援）。

大盤空頭（加權收盤 < 60 日線、20 日線 < 60 日線）時：研究組的可卡位標的多一節「可放空」，事件族群／領先名單／盤中突破的大盤那一行
改成「空頭：只放空」；選股組盤後名單多一節「放空候選」。AI 進出場判斷開著時，這些名單也存成 AI 的候選來源（放空的標 side＝-1）。
全部用合成資料；數字用獨立算法（價差、風險上限）手算對照。只做多的行為另用「舊版輸出原文」守住：多頭、或放空沒開時，
所有名單推播必須和以前一個字都不差（goldens 是用合併前的舊程式產生的）。
"""
from __future__ import annotations

import json
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from market_intel import cli, config, notify
from market_intel.fetchers.tw_realtime import Quote
from market_intel.trade import ai_judge, candidates, early, event_group, intraday, paper, real
from market_intel.trade import backtest as bt

from test_trade_ai import (FUT, NAMES, NOW, RATES, TZ, ai_on, bars, index_frame, _wire_network)  # noqa: F401
from test_trade_ai_short import chop_index, down_bars

LISTINGS = {"8046": {"name": "南電", "market": "tse"}, "2368": {"name": "金像電", "market": "tse"}}


@pytest.fixture
def lists_on(monkeypatch):
    real_settings = config.settings
    monkeypatch.setattr(config, "settings", lambda: {**real_settings(), "trade_lists": {"shorts": True}})


@pytest.fixture
def lists_off(monkeypatch):
    real_settings = config.settings
    monkeypatch.setattr(config, "settings", lambda: {**real_settings(), "trade_lists": {"shorts": False}})


def bounce_bars(rally: float = 0.006) -> pd.DataFrame:
    """下跌趨勢裡跌破前低（−4%）後連漲 6 天，最後一天摸到 20 日線附近、收在 20 日線下：反彈受阻（sig_b_s）。"""
    df = down_bars(breakdown=False).copy()
    c = df["close"].copy()
    c.iloc[-7] = c.iloc[-8] * 0.96
    for k in range(6, 0, -1):
        c.iloc[-k] = c.iloc[-k - 1] * (1 + rally)
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": df["volume"]})


def locked_down_bars() -> pd.DataFrame:
    """最後一天一字跌停（開＝高＝低＝收，−10%）、放量：日線上是跌破訊號，但隔天不一定放得到空。"""
    df = down_bars(breakdown=False).copy()
    px = float(df["close"].iloc[-2]) * 0.9
    df.iloc[-1, df.columns.get_loc("open")] = px
    df.iloc[-1, df.columns.get_loc("high")] = px
    df.iloc[-1, df.columns.get_loc("low")] = px
    df.iloc[-1, df.columns.get_loc("close")] = px
    df.iloc[-1, df.columns.get_loc("volume")] = 3e6
    return df


def short_fut(*codes: str) -> dict:
    return {c: {"std": "LYF", "mini": "QSF"} for c in codes}


# ---------------------------------------------------------------- 設定開關與大盤狀態

def test_shorts_enabled_parses_the_flag(monkeypatch):
    real_settings = config.settings
    for val, want in ((True, True), (False, False), ("on", True), ("TRUE", True), ("false", False), ("0", False), (1, True),
                      (0, False), (None, False), ("garbage", False), ([], False)):
        monkeypatch.setattr(config, "settings", lambda v=val: {"trade_lists": {"shorts": v}})
        assert candidates.shorts_enabled() is want, val
    monkeypatch.setattr(config, "settings", lambda: {})
    assert candidates.shorts_enabled() is False                         # 沒設定＝照舊
    monkeypatch.setattr(config, "settings", real_settings)
    assert candidates.shorts_enabled() is True                          # settings.yaml 預設開（只改推播文字）


def test_regime_for_three_regimes_and_old_format(monkeypatch, lists_on):
    up, dn, chop = index_frame(True), index_frame(False), chop_index()
    assert not bool(bt.market_ok(chop).iloc[-1]) and not bool(bt.market_ok_short(chop).iloc[-1])      # 先確認合成資料真的是盤整
    assert candidates.regime_for(up) == (True, "多頭")
    assert candidates.regime_for(dn) == (False, "空頭")
    assert candidates.regime_for(chop) == (False, "盤整")
    for bad in (None, dn.iloc[:30], dn.iloc[:60]):                      # 資料不到 61 天：不做多也不放空
        assert candidates.regime_for(bad) == (False, "盤整")
    real_settings = config.settings
    monkeypatch.setattr(config, "settings", lambda: {**real_settings(), "trade_lists": {"shorts": False}})
    assert candidates.regime_for(up) == (True, None)                    # 放空沒開：regime＝None＝舊格式，做多濾網照舊
    assert candidates.regime_for(dn) == (False, None) and candidates.regime_for(chop) == (False, None)
    assert candidates.regime_for(None) == (False, None)


# ---------------------------------------------------------------- rows_short：放空訊號與口數

def test_rows_short_breakdown_numbers_are_hand_computed():
    rs = candidates.rows_short(["8046"], {"8046": down_bars()}, FUT, NAMES, 500_000, RATES)
    assert len(rs) == 1
    x = rs[0]
    row = bt.prepare(down_bars(), paper.PARAMS).iloc[-1]
    close, atr = float(row["close"]), float(row["atr"])
    stop, dist = close + 1.5 * atr, 1.5 * atr
    risk_cap = 500_000 * 0.02
    qty = int(risk_cap // (dist * 100))                                 # 小型股期每口 100 股；風險是限制（保證金準備遠大於這個口數）
    assert qty * close * 100 * 0.216 * 3 < 500_000 and qty >= 1
    assert (x["code"], x["name"], x["signal"], x["side"], x["contract"], x["qty"]) == ("8046", "南電", "跌破", -1, "QSF", qty)
    assert x["close"] == pytest.approx(close) and x["stop"] == pytest.approx(stop) and x["stop"] > x["close"]   # 停損在進場價上方
    assert x["dist"] == pytest.approx(dist) and x["risk"] == pytest.approx(dist * 100 * qty) and x["risk"] <= risk_cap
    assert x["need"] == pytest.approx(dist * 100 / 0.02)                # 一口停損虧損 / 2%
    assert x["pct"] == pytest.approx(-4.0) and x["vr"] == pytest.approx(3.0)
    assert x["gap"] == pytest.approx((0.96 / 0.99 - 1) * 100, abs=1e-6)  # 收盤是前一天的 96%、前 20 日最低是前一天最低（收盤 99%）
    assert x["locked"] is False and x["warn"] == "" and x["info"] == FUT["8046"]
    assert bt.size(500_000, close, stop, FUT["8046"], paper.PARAMS, RATES["8046"], 0.0, -1)[2] == qty    # 和下單規則同一個算法
    assert bt.size(500_000, close, stop, FUT["8046"], paper.PARAMS, RATES["8046"], 0.0, 1) == ("", 0, 0)  # 方向沒帶＝停損在上方，算不出口數


def test_rows_short_too_small_equity_gets_no_lots_and_the_capital_needed():
    x = candidates.rows_short(["8046"], {"8046": down_bars()}, FUT, NAMES, 1_000, RATES)[0]
    assert x["qty"] == 0 and x["risk"] == pytest.approx(x["dist"] * 100) and x["need"] == pytest.approx(x["dist"] * 100 / 0.02)


def test_rows_short_signal_kinds_and_order():
    bounce = bt.prepare(bounce_bars(), paper.PARAMS).iloc[-1]
    assert bool(bounce["sig_b_s"]) and not bool(bounce["sig_a_s"])      # 先確認合成資料真的是反彈受阻
    near = bt.prepare(down_bars(breakdown=False), paper.PARAMS).iloc[-1]
    assert not bool(near["sig_a_s"]) and not bool(near["sig_b_s"])
    expensive = down_bars(base=1000.0, drop=600.0)                      # 只有一般股期、一口停損虧損遠超過 2%：有訊號但做不了
    hist = {"8046": down_bars(), "2368": bounce_bars(), "1101": down_bars(breakdown=False), "2002": expensive,
            "9001": bars(), "9002": down_bars(), "9003": down_bars().iloc[-60:]}
    fut = {**short_fut("8046", "2368", "1101"), "2002": {"std": "XXF"}, "9003": {"std": "YYF"}}   # 9001 上漲、9002 沒有股期、9003 資料太短
    rs = candidates.rows_short(list(hist), hist, fut, {}, 500_000, {})
    assert [(x["code"], x["signal"]) for x in rs] == [("8046", "跌破"), ("2368", "反彈"), ("2002", "跌破"), ("1101", "接近跌破")]
    by = {x["code"]: x for x in rs}
    assert by["2002"]["qty"] == 0 and by["8046"]["qty"] >= 1 and by["2368"]["qty"] >= 1      # 可做的在前，做不了的在後，接近跌破最後
    assert 0 < by["1101"]["gap"] <= 3 and by["1101"]["close"] < float(near["ma60"])          # 接近跌破：還在 20 日低上方 3% 內、在 60 日線下
    assert by["2368"]["name"] == "2368"                                                     # 沒有名稱對照就用代號


def near_gap_bars(gap_pct: float) -> pd.DataFrame:
    """一路下跌的股票，最後一天（一字棒、沒放量）收在前 20 日最低上方 gap_pct%：前 20 日最低不含今天，不受今天這根影響。"""
    df = down_bars(breakdown=False).copy()
    ll = float(bt.prepare(df, paper.PARAMS)["ll"].iloc[-1])
    for col in ("open", "high", "low", "close"):
        df.iloc[-1, df.columns.get_loc(col)] = ll * (1 + gap_pct / 100)
    return df


@pytest.mark.parametrize("gap,signal", [(0.5, "接近跌破"), (2.9, "接近跌破"), (3.1, ""), (3.5, ""), (4.9, ""), (8.0, "")])
def test_rows_short_near_break_window_is_three_percent_above_the_20_day_low(gap, signal):
    rs = candidates.rows_short(["8046"], {"8046": near_gap_bars(gap)}, FUT, NAMES, 500_000, RATES)
    assert [x["signal"] for x in rs] == ([signal] if signal else [])
    if signal:
        assert rs[0]["gap"] == pytest.approx(gap, abs=1e-6)


def test_rows_short_near_break_needs_the_close_below_the_60_day_line():
    idx = pd.bdate_range(end="2026-12-09", periods=200)
    close = pd.Series(np.linspace(100, 200, 200), index=idx)                    # 一路上漲的股票
    df = pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1e6})
    ll = float(bt.prepare(df, paper.PARAMS)["ll"].iloc[-1])
    for col in ("open", "high", "low", "close"):
        df.iloc[-1, df.columns.get_loc(col)] = ll * 1.02                       # 最後一天跌到前 20 日低上方 2%（但還在 60 日線上）
    row = bt.prepare(df, paper.PARAMS).iloc[-1]
    assert 0 < (row["close"] / row["ll"] - 1) * 100 <= 3 and row["close"] > row["ma60"]      # 前提：離前 20 日低 3% 內、但在 60 日線上
    assert not bool(row["sig_a_s"]) and not bool(row["sig_b_s"])
    assert candidates.rows_short(["8046"], {"8046": df}, FUT, NAMES, 500_000, RATES) == []     # 在 60 日線上就不算「接近跌破」


def test_rows_short_skips_disposal_stocks_and_flags_attention_stocks(monkeypatch):
    hist = {"8046": down_bars(), "2368": down_bars(base=107)}
    rs = candidates.rows_short(list(hist), hist, FUT, NAMES, 500_000, RATES, {"8046": ["處置股"], "2368": ["注意股"]})
    assert [x["code"] for x in rs] == ["2368"] and rs[0]["warn"] == "注意股"      # 處置股（分盤撮合）B 帳也不做
    assert [x["code"] for x in candidates.rows_short(list(hist), hist, FUT, NAMES, 500_000, RATES, None)] == ["8046", "2368"]


def test_rows_short_marks_a_flat_limit_down_bar_and_orders_it_last(monkeypatch):
    hist = {"8046": locked_down_bars(), "2368": down_bars(base=107)}
    rs = candidates.rows_short(list(hist), hist, FUT, NAMES, 500_000, RATES)
    assert [(x["code"], x["signal"], x["locked"]) for x in rs] == [("2368", "跌破", False), ("8046", "跌破", True)]
    no_lock = bt.Params(**{**paper.PARAMS.__dict__, "short_lock": False})
    monkeypatch.setattr(candidates, "PARAMS", no_lock)                  # 沒開漲跌停鎖死假設：不標
    assert [x["locked"] for x in candidates.rows_short(list(hist), hist, FUT, NAMES, 500_000, RATES)] == [False, False]


def test_rows_short_a_locked_bar_goes_after_the_others_even_with_a_bigger_volume_ratio():
    calm = down_bars(base=107).copy()
    calm.iloc[-1, calm.columns.get_loc("volume")] = 2e6                 # 量比約 2（仍 ≥ 1.5，有跌破訊號），比鎖死那檔的 3 小
    hist = {"8046": locked_down_bars(), "2368": calm}
    rs = candidates.rows_short(list(hist), hist, FUT, NAMES, 500_000, RATES)
    assert [(x["code"], x["signal"], x["locked"], x["qty"] >= 1) for x in rs] == [("2368", "跌破", False, True), ("8046", "跌破", True, True)]
    assert rs[0]["vr"] < rs[1]["vr"]                                    # 鎖死的排後面，不是因為量比小：放不到空的單比量大更不該排前面


# ---------------------------------------------------------------- 訊息

GOLD_BULL = ('🎯 可卡位標的：PCB\n⚡ 盤中資金湧入\n大盤：🟢 多頭\n\n🔥突破 8046 南電 166.09（+4.0%）量比 3.0｜一般 LYF／小型 QSF\n'
             '  🟢 可做 QSF 3 口｜停損 160.88｜最大虧損 1,561\n\n👀差 0.8% 突破 2368 金像電 167.00（+0.2%）量比 1.0｜一般 CDF／小型 QXF\n'
             '  🟢 可做 QXF 4 口｜停損 162.11｜最大虧損 1,957\n\n規則：只做多、停損 −1.5ATR、+2R 出一半、跌破 20 日線出場｜成交後回報：名稱 價位 口數')
GOLD_BEAR = GOLD_BULL.replace("⚡ 盤中資金湧入\n", "").replace("大盤：🟢 多頭", "大盤：🔴 空頭／盤整，依規則先不要下新單")


def _long_rows() -> list[dict]:
    hist = {"8046": bars(), "2368": bars(breakout=False, base=107)}
    return candidates.rows(list(hist), hist, FUT, NAMES, 100_000, RATES)


def test_message_is_byte_identical_to_the_old_format_without_regime_or_in_a_bull_market():
    rs = _long_rows()
    assert candidates.message("PCB", "⚡ 盤中資金湧入", rs, True) == GOLD_BULL                  # 舊版輸出原文（合併前的程式產生）
    assert candidates.message("PCB", "", rs, False) == GOLD_BEAR
    assert candidates.message("PCB", "", [], False) == "🎯 可卡位標的：PCB\n大盤：🔴 空頭／盤整，依規則先不要下新單\n這個題材裡沒有股票期貨標的"
    short = candidates.rows_short(["8046"], {"8046": down_bars()}, FUT, NAMES, 500_000, RATES)
    for kw in ({}, {"regime": None}, {"regime": "多頭"}, {"regime": None, "rs_short": short}, {"regime": "多頭", "rs_short": short}):
        assert candidates.message("PCB", "⚡ 盤中資金湧入", rs, True, **kw) == GOLD_BULL        # 多頭、或放空沒開：不列放空，一個字都不差
    assert candidates.message("PCB", "", rs, False, rs_short=short) == GOLD_BEAR               # 沒給 regime：就算有放空名單也不列


def test_message_bear_market_lists_shorts_after_the_long_rows():
    rs = _long_rows()
    hist = {"8046": down_bars(), "2368": down_bars(breakdown=False, base=107), "1101": locked_down_bars()}
    short = candidates.rows_short(list(hist), hist, short_fut(*hist), {"8046": "南電", "2368": "金像電", "1101": "台泥"}, 500_000, {})
    msg = candidates.message("PCB", "", rs, False, regime="空頭", rs_short=short)
    assert "大盤：🔴 空頭：依規則多單不開新倉，模擬帳只放空；下面做多的名單只供觀察" in msg
    assert "🔴 空頭／盤整，依規則先不要下新單" not in msg
    assert msg.index("🔥突破 8046") < msg.index("📉 可放空（大盤空頭｜模擬放空，機器人不下單）：")      # 做多名單在前（只供觀察）、放空一節在後
    lines = msg.split("\n")
    x = {r["code"]: r for r in short}["8046"]
    i = lines.index(f"🔻跌破 8046 南電 {x['close']:,.2f}（-4.0%）量比 3.0｜一般 LYF／小型 QSF")
    assert lines[i + 1] == f"  🟣 可放空 QSF {x['qty']} 口｜停損 {x['stop']:,.2f}（進場價上方）｜最大虧損 {x['risk']:,.0f}"
    assert any(l.startswith("🔻跌破 1101 台泥") and l.endswith("⛔今天跌停鎖死，明天不一定放得到空") for l in lines)
    assert any(l.startswith("👀差 ") and " 跌破 2368 金像電 " in l for l in lines)
    assert "規則（放空）" not in msg                                   # 規則寫在最後一行統一說明，不重複
    assert msg.endswith("放空只記模擬帳（機器人不下單），不用回報")
    assert "規則：大盤多頭只做多、空頭只放空｜做多＝20 日高突破、停損 −1.5ATR；放空＝20 日低跌破（放量、60 日線下）或反彈受阻、停損 +1.5ATR" in msg
    assert "規則：只做多" not in msg


def test_message_bear_market_without_short_rows_and_choppy_market():
    rs = _long_rows()
    bear = candidates.message("PCB", "", rs, False, regime="空頭", rs_short=[])
    assert "大盤：🔴 空頭：依規則多單不開新倉" in bear and "📉" not in bear and bear.endswith("放空只記模擬帳（機器人不下單），不用回報")
    short = candidates.rows_short(["8046"], {"8046": down_bars()}, FUT, NAMES, 500_000, RATES)
    chop = candidates.message("PCB", "", rs, False, regime="盤整", rs_short=short)
    assert "大盤：🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單" in chop and "📉" not in chop     # 盤整：多空都不開新倉，不列放空
    assert chop.replace("🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單", "🔴 空頭／盤整，依規則先不要下新單") == GOLD_BEAR
    assert candidates.message("PCB", "", [], False, regime="空頭", rs_short=short).endswith("這個題材裡沒有股票期貨標的")


def test_short_section_formats_every_case():
    hist = {"8046": down_bars(), "2368": bounce_bars(), "1101": down_bars(breakdown=False), "2002": down_bars(base=1000.0, drop=600.0),
            "2603": locked_down_bars()}
    fut = {**short_fut("8046", "2368", "1101", "2603"), "2002": {"std": "XXF"}}
    rs = candidates.rows_short(list(hist), hist, fut, {"8046": "南電", "2368": "金像電", "1101": "台泥", "2002": "貴股", "2603": "長榮"},
                               500_000, {}, {"2368": ["注意股"]})
    text = candidates.short_section(rs, limit=10)
    lines = text.split("\n")
    assert lines[0] == "" and lines[1] == "📉 可放空（大盤空頭｜模擬放空，機器人不下單）：" and lines[-1] == candidates.SHORT_NOTE
    by = {x["code"]: x for x in rs}
    assert any(l.startswith("↪️反彈受阻 2368 金像電 ") and l.endswith("｜⚠注意股") for l in lines)
    assert any(l.startswith("👀差 ") and " 跌破 1101 台泥 " in l for l in lines)
    assert f"  🟡 停損 {by['2002']['stop']:,.2f}｜一口虧 {by['2002']['risk']:,.0f} 超過 2% 上限，需本金約 {by['2002']['need']:,.0f}" in lines
    assert any("🔻跌破 2603 長榮" in l and "⛔今天跌停鎖死" in l for l in lines)
    assert len([l for l in lines if l.startswith("  🟣 可放空")]) == len([x for x in rs if x["qty"]])
    cut = candidates.short_section(rs, limit=2, note=False, header="自訂標題")
    assert cut.split("\n")[0] == "自訂標題" and cut.count("  🟣") + cut.count("  🟡") == 2 and candidates.SHORT_NOTE not in cut
    assert candidates.short_section([]) == ""


# ---------------------------------------------------------------- 領先名單、事件族群、盤中突破：只改大盤那一行

def _lead_args():
    moves = [{"name": "美光", "sym": "MU", "pct": 6.1, "thr": 4.0, "themes": ["記憶體"]}]
    picks = [{"code": "2327", "close": 500.0, "ret5": 0.02, "ret20": 0.05, "gap": 0.03, "why": ["美光 +6.1%"], "themes": ["記憶體"],
              "ret120": 0.2}]
    rows = {"2327": {"info": {"std": "LXF", "mini": "QEF"}, "qty": 1, "contract": "QEF", "stop": 480.0, "risk": 2000.0}}
    return moves, picks, rows


def test_lead_message_market_line_by_regime():
    moves, picks, rows = _lead_args()
    base = early.lead_message("12/23", moves, picks, rows, {"2327": "國巨"}, False)
    assert "大盤：🔴 空頭／盤整，依規則先不要下新單" in base
    for rg in (None, "多頭"):
        assert early.lead_message("12/23", moves, picks, rows, {"2327": "國巨"}, False, regime=rg) == base
    bear = early.lead_message("12/23", moves, picks, rows, {"2327": "國巨"}, False, regime="空頭")
    assert "大盤：🔴 空頭：依規則多單不開新倉（模擬帳只放空），這份做多名單只供觀察" in bear
    chop = early.lead_message("12/23", moves, picks, rows, {"2327": "國巨"}, False, regime="盤整")
    assert "大盤：🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單" in chop
    for text, old in ((bear, "🔴 空頭：依規則多單不開新倉（模擬帳只放空），這份做多名單只供觀察"),
                      (chop, "🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單")):
        assert text.replace(old, "🔴 空頭／盤整，依規則先不要下新單") == base                     # 只差大盤那一行
    assert "🟢 多頭" in early.lead_message("12/23", moves, picks, rows, {"2327": "國巨"}, True, regime="多頭")


def test_event_group_message_market_line_by_regime():
    now = datetime(2026, 12, 23, 10, 30, tzinfo=TZ)
    group = {"theme": "PCB", "n_up": 4, "n": 6, "n_locked": 1}
    cands = [{"code": "2368", "name": "金像電", "price": 800.0, "pct": 6.2, "tier": "追價", "info": {"std": "CDF", "mini": "QXF"},
              "watch": False, "limit_up": False, "above60": True, "qty": 1, "contract": "QXF", "stop": 760.0, "risk": 4000.0,
              "need": 50000}]
    base = event_group.message(group, cands, ["重大事件：X"], False, now)
    assert "大盤：🔴 空頭／盤整——依規則不開新倉，名單只供觀察，風險自負" in base
    for rg in (None, "多頭"):
        assert event_group.message(group, cands, ["重大事件：X"], False, now, regime=rg) == base
    bear = event_group.message(group, cands, ["重大事件：X"], False, now, regime="空頭")
    chop = event_group.message(group, cands, ["重大事件：X"], False, now, regime="盤整")
    assert "大盤：🔴 空頭——依規則多單不開新倉（模擬帳只放空），名單只供觀察，風險自負" in bear
    assert "大盤：🟡 盤整——多空都不開新倉，名單只供觀察，風險自負" in chop
    assert bear.replace("🔴 空頭——依規則多單不開新倉（模擬帳只放空），名單只供觀察，風險自負", "🔴 空頭／盤整——依規則不開新倉，名單只供觀察，風險自負") == base


def test_intraday_message_market_line_by_regime():
    sig = {"code": "2330", "name": "台積電", "price": 1000.0, "pct": 2.0, "hh20": 990.0, "pace": 2.1, "atr": 15.0}
    now = datetime(2026, 12, 23, 10, 0, tzinfo=TZ)
    info = {"std": "CDF", "mini": "QFF"}
    base = intraday.message(sig, info, "半導體", 100_000, 0.2, False, "alert", now)
    assert "🔴 大盤空頭／盤整：依規則不開新倉，先不要下單" in base
    for rg in (None, "多頭"):
        assert intraday.message(sig, info, "半導體", 100_000, 0.2, False, "alert", now, regime=rg) == base
    bear = intraday.message(sig, info, "半導體", 100_000, 0.2, False, "alert", now, regime="空頭")
    chop = intraday.message(sig, info, "半導體", 100_000, 0.2, False, "confirm", now, regime="盤整")
    assert "🔴 大盤空頭：依規則多單不開新倉（模擬帳只放空），先不要下單" in bear and "🟡 大盤盤整：多空都不開新倉，先不要下單" in chop
    assert bear.replace("🔴 大盤空頭：依規則多單不開新倉（模擬帳只放空），先不要下單", "🔴 大盤空頭／盤整：依規則不開新倉，先不要下單") == base
    ok = intraday.message(sig, info, "半導體", 1_000_000, 0.2, True, "alert", now, regime="多頭")       # 多頭：沒有大盤那一行，照規則算口數
    assert ok == intraday.message(sig, info, "半導體", 1_000_000, 0.2, True, "alert", now) and "🟢 2% 規則可做" in ok and "大盤" not in ok


# ---------------------------------------------------------------- cli 接線

def _wire_lists(monkeypatch, index: pd.DataFrame, hist: dict | None = None, alerts: dict | None = None):
    sent: list = []
    hist = hist if hist is not None else {"8046": down_bars(), "2368": bars(base=107)}
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="3mo": {c: hist[c] for c in codes if c in hist})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d": (index, {}))
    monkeypatch.setattr(cli, "_margin_rates", lambda: RATES)
    monkeypatch.setattr(cli, "_risk_alerts", lambda: alerts or {})
    return sent


def test_push_candidates_in_a_bear_market_adds_the_short_section(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(False))
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "🔥 資金湧入", FUT)
    assert len(sent) == 1 and sent[0][0] == "trade"
    text = sent[0][1]
    assert "大盤：🔴 空頭：依規則多單不開新倉，模擬帳只放空" in text and "📉 可放空（大盤空頭｜模擬放空，機器人不下單）：" in text
    sec = text.split("📉 可放空")[1]
    assert "🔻跌破 8046 南電" in sec and "2368" not in sec              # 2368 上漲，沒有放空訊號
    x = candidates.rows_short(["8046"], {"8046": down_bars()}, FUT, NAMES, paper.load()["equity"], RATES)[0]
    assert f"🟣 可放空 QSF {x['qty']} 口｜停損 {x['stop']:,.2f}（進場價上方）" in sec     # 口數用模擬帳 B（50 萬）算，不是實單帳
    assert paper.load()["equity"] == 500_000 and x["qty"] > bt.size(real.load()["equity"], x["close"], x["stop"], FUT["8046"],
                                                                   paper.PARAMS, RATES["8046"], 0.0, -1)[2]


def test_push_candidates_only_hands_shorts_to_the_ai_in_a_bear_market(monkeypatch, lists_on):
    seen = []
    monkeypatch.setattr(ai_judge, "route", lambda kind, text, **kw: seen.append(kw.get("short_codes")) or True)
    for idx in (index_frame(True), chop_index(), index_frame(False)):                       # 多頭、盤整、空頭
        _wire_lists(monkeypatch, idx, {"8046": down_bars(), "2368": bars(base=107)})
        cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    assert seen == [[], [], ["8046"]]                                                      # 放空訊號只有空頭才算（多頭、盤整的 8046 照樣是下跌股，但不是放空候選）


def test_picks_short_section_does_not_fetch_anything_when_the_lists_switch_is_off(monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": False}})
    calls = []
    out = cli._picks_short_section(LISTINGS, lambda: calls.append("index") or index_frame(False), lambda: calls.append("data") or {})
    assert out == ("", []) and calls == []


def test_push_candidates_bull_market_or_lists_off_is_the_old_message(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(True))
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    assert "大盤：🟢 多頭" in sent[0][1] and "📉" not in sent[0][1] and "規則：只做多" in sent[0][1]     # 多頭：做多名單，沒有放空一節
    sent.clear()
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": False}})              # 放空沒開：空頭照舊「先不要下新單」
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d": (index_frame(False), {}))
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    assert "大盤：🔴 空頭／盤整，依規則先不要下新單" in sent[0][1] and "📉" not in sent[0][1] and "規則：只做多" in sent[0][1]


def test_push_candidates_attention_stocks_flagged_disposal_skipped(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(False), {"8046": down_bars(), "2368": down_bars(base=107)}, {"8046": ["處置股"], "2368": ["注意股"]})
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    sec = sent[0][1].split("📉 可放空")[1]
    assert "2368 金像電" in sec and "⚠注意股" in sec and "8046" not in sec


def test_push_candidates_short_failure_does_not_lose_the_list(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(False))

    def boom(*a, **k):
        raise RuntimeError("壞了")
    monkeypatch.setattr(candidates, "rows_short", boom)
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    assert len(sent) == 1 and "大盤：🔴 空頭：依規則多單不開新倉" in sent[0][1]            # 放空一節產生失敗：名單照推，只是少了那一節
    assert "📉" not in sent[0][1] and "🔥突破 2368 金像電" in sent[0][1]


def test_push_candidates_feed_ai_with_short_codes(monkeypatch, ai_on, lists_on):
    ai_on["mute_lists"] = False
    sent = _wire_lists(monkeypatch, index_frame(False))
    monkeypatch.setattr(ai_judge, "now_tw", lambda: NOW)
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    assert len(sent) == 1                                               # mute_lists 關著：照推，AI 另存一份
    notes = ai_judge.notes_for(f"{NOW:%Y-%m-%d}")
    longs = [n for n in notes if "side" not in n]
    shorts = [n for n in notes if n.get("side") == -1]
    assert [n["kind"] for n in notes] == ["可卡位標的", "可卡位標的"]
    assert longs[0]["codes"] == ["8046", "2368"] and shorts[0]["codes"] == ["8046"] and shorts[0]["title"] == "PCB"
    pk = ai_judge.build_packet("pre", NOW, ai_judge.PacketInput(
        prepped={c: bt.prepare(df, paper.PARAMS) for c, df in {"8046": down_bars()}.items()}, futures=FUT, names=NAMES, rates=RATES,
        alerts={}, real_st=real.load(), ai_st=paper.load(ai_judge.LEDGER), index_df=index_frame(False), day=index_frame(False).index[-1],
        notes=notes))
    got = {c["code"]: c for c in pk["candidates"]}
    assert got["8046"]["side"] == -1 and any(s.startswith("放空名單·可卡位標的") for s in got["8046"]["sources"])


def test_push_candidates_ai_muted_lists_still_note_short_codes(monkeypatch, ai_on, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(False))
    monkeypatch.setattr(ai_judge, "now_tw", lambda: NOW)
    assert ai_judge.muted() is True
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "", FUT)
    assert sent == [] and [n.get("side") for n in ai_judge.notes_for(f"{NOW:%Y-%m-%d}")] == [None, -1]    # 靜音：只存檔


def test_lead_list_market_line_follows_the_regime(monkeypatch, lists_on):
    from test_core import _early_stock
    from market_intel.fetchers import tw_daily
    uidx = pd.date_range("2026-09-01", periods=30, freq="B", tz="UTC") + pd.Timedelta(hours=13, minutes=30)
    mu = pd.DataFrame({"close": [100.0] * 29 + [106.0], "volume": 1e6}, index=uidx)
    quiet = _early_stock()
    lead_map = {"MU": {"name": "美光", "pct": 4.0, "themes": ["記憶體"]}}
    sent = _wire_lists(monkeypatch, index_frame(False), {"1111": quiet})
    monkeypatch.setattr(config, "us_lead", lambda: lead_map)
    monkeypatch.setattr(config, "themes", lambda: {"tw": {"記憶體": ["1111"]}})
    monkeypatch.setattr(cli.yahoo, "fetch_many", lambda syms, range_="3mo": {"MU": mu})
    monkeypatch.setattr(real, "load", lambda: {"equity": 100_000, "positions": []})
    monkeypatch.setattr(paper, "active_variants", lambda: {})
    monkeypatch.setattr(tw_daily, "load_alerts", lambda: {})
    fut = {"1111": {"mini": "QSF"}}
    listings = {"1111": {"name": "甲"}}
    text = cli.push_lead_list(listings, fut)
    assert "大盤：🔴 空頭：依規則多單不開新倉（模擬帳只放空），這份做多名單只供觀察" in text and "1111 甲" in text
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d": (chop_index(), {}))
    assert "大盤：🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單" in cli.push_lead_list(listings, fut)
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": False}})
    assert "大盤：🔴 空頭／盤整，依規則先不要下新單" in cli.push_lead_list(listings, fut)
    assert len(sent) == 3


def _intraday_wiring(monkeypatch, index: pd.DataFrame):
    sent = _wire_lists(monkeypatch, index, {"8046": bars(breakout=False)})
    monkeypatch.setattr(cli, "now_tw", lambda: NOW)
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="6mo": {c: bars(breakout=False) for c in codes})
    monkeypatch.setattr(cli, "_trade_theme_map", lambda: {"8046": "PCB"})
    monkeypatch.setattr(real, "load", lambda: {"equity": 100_000, "positions": []})
    return sent


def test_intraday_setup_carries_the_regime_and_the_alert_uses_it(monkeypatch, lists_on):
    sent = _intraday_wiring(monkeypatch, index_frame(False))
    monkeypatch.setattr(cli, "_listings", lambda: LISTINGS)
    tr = cli._trade_intraday_setup(LISTINGS, FUT)
    assert tr["market_ok"] is False and tr["regime"] == "空頭" and "8046" in tr["levels"]
    lv = tr["levels"]["8046"]
    q = Quote("8046", "南電", "tse", lv["hh20"] * 1.02, lv["hh20"], lv["hh20"], lv["hh20"] * 1.03, lv["hh20"], lv["avg_lots"] * 1.2, "10:00")
    cli._trade_intraday_check(tr, {"8046": q}, FUT, NOW.replace(hour=10, minute=0))
    assert len(sent) == 1 and "🔴 大盤空頭：依規則多單不開新倉（模擬帳只放空），先不要下單" in sent[0][1]
    up = cli._trade_intraday_setup(LISTINGS, FUT)
    assert up["regime"] == "空頭"
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d": (index_frame(True), {}))
    tr_up = cli._trade_intraday_setup(LISTINGS, FUT)
    assert tr_up["market_ok"] is True and tr_up["regime"] == "多頭"
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": False}})
    tr_old = cli._trade_intraday_setup(LISTINGS, FUT)
    assert tr_old["regime"] is None and tr_old["market_ok"] is True


def test_intraday_setup_regime_none_keeps_the_old_alert_text(monkeypatch, lists_off):
    sent = _intraday_wiring(monkeypatch, index_frame(False))
    tr = cli._trade_intraday_setup(LISTINGS, FUT)
    assert tr["market_ok"] is False and tr["regime"] is None
    lv = tr["levels"]["8046"]
    q = Quote("8046", "南電", "tse", lv["hh20"] * 1.02, lv["hh20"], lv["hh20"], lv["hh20"] * 1.03, lv["hh20"], lv["avg_lots"] * 1.2, "10:00")
    cli._trade_intraday_check(tr, {"8046": q}, FUT, NOW.replace(hour=10, minute=0))
    assert len(sent) == 1 and "🔴 大盤空頭／盤整：依規則不開新倉，先不要下單" in sent[0][1]


# ---------------------------------------------------------------- 選股組：盤後放空候選

def _picks_df(codes=("2330", "2454")) -> pd.DataFrame:
    return pd.DataFrame([{"代號": c, "名稱": n, "漲跌%": 3.0, "股票期貨": "CDF", "理由": "量比2.0", "警示": ""}
                         for c, n in zip(codes, ("台積電", "聯發科"))])


def _wire_picks(monkeypatch, index: pd.DataFrame, hist: dict, alerts=None, futures=None):
    sent = _wire_lists(monkeypatch, index, hist, alerts)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: futures if futures is not None else FUT)
    monkeypatch.setattr(cli, "_report_url", lambda today: "http://r")
    return sent


def test_picks_short_section_only_in_a_strict_bear_market(monkeypatch, lists_on):
    _wire_picks(monkeypatch, index_frame(False), {"8046": down_bars(), "2368": bars()})
    text, codes = cli._picks_short_section(LISTINGS)
    equity = paper.load()["equity"]
    assert codes == ["8046"]
    assert text.startswith("\n\n📉 放空候選（大盤空頭｜共 1 檔有放空訊號，列前 1 檔｜模擬放空，機器人不下單，口數用模擬帳 B 本金 500,000 算）：")
    assert "🔻跌破 8046 南電" in text and text.endswith(candidates.SHORT_NOTE) and equity == 500_000
    for idx in (index_frame(True), chop_index()):                       # 多頭、盤整：不列
        monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d", i=idx: (i, {}))
        assert cli._picks_short_section(LISTINGS) == ("", [])


def test_picks_short_section_off_when_lists_shorts_is_off_or_nothing_qualifies_or_it_fails(monkeypatch, lists_on):
    _wire_picks(monkeypatch, index_frame(False), {"8046": bars(), "2368": bars(base=107)})        # 空頭，但沒有一檔有放空訊號
    assert cli._picks_short_section(LISTINGS) == ("", [])
    _wire_picks(monkeypatch, index_frame(False), {"8046": down_bars()})
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": False}})
    assert cli._picks_short_section(LISTINGS) == ("", [])                # 沒開：連網路都不碰
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": True}})
    monkeypatch.setattr(cli, "_margin_rates", lambda: (_ for _ in ()).throw(RuntimeError("壞了")))
    assert cli._picks_short_section(LISTINGS) == ("", [])                # 失敗：不影響強勢標的推播


def test_picks_short_section_universe_is_the_stock_futures_listings(monkeypatch, lists_on):
    hist = {"8046": down_bars(), "2368": down_bars(base=107), "2330": down_bars(base=114), "00878": down_bars(base=121)}
    fut = {**FUT, "00878": {"std": "ETF"}, "2330": {}}                  # 2330 沒股期；00878 是 ETF（代號 00 開頭）
    listings = {**LISTINGS, "00878": {"name": "ETF"}, "2330": {"name": "台積電"}}
    _wire_picks(monkeypatch, index_frame(False), hist, {"2368": ["處置股"]}, fut)
    text, codes = cli._picks_short_section(listings)
    assert codes == ["8046"] and "2368" not in text and "00878" not in text and "2330" not in text


def test_send_picks_close_is_the_old_message_when_there_is_nothing_to_add(monkeypatch):
    sent = _wire_picks(monkeypatch, index_frame(True), {})
    xq = []
    monkeypatch.setattr(cli, "_send_xq_watchlist", lambda *a, **k: xq.append(a))
    today = datetime(2026, 12, 23, 16, 40, tzinfo=TZ)
    df = _picks_df()
    cli._send_picks_close(df, today, LISTINGS)
    old = cli.picks.picks_message(df, "🎯 盤後強勢標的 12/23", n=10) + "\n\n完整報告：http://r"
    assert sent == [("picks", old)] and len(xq) == 1                    # 和以前一個字都不差，XQ 自選股照附
    sent.clear()
    cli._send_picks_close(df.iloc[0:0], today, LISTINGS)                # 沒有強勢標的、也沒有放空候選：不推
    assert sent == [] and len(xq) == 1


def test_send_picks_close_appends_shorts_and_still_sends_when_there_are_no_strong_picks(monkeypatch, ai_on):
    sent = _wire_picks(monkeypatch, index_frame(False), {})
    xq = []
    monkeypatch.setattr(cli, "_send_xq_watchlist", lambda *a, **k: xq.append(a))
    monkeypatch.setattr(ai_judge, "now_tw", lambda: NOW)
    today = datetime(2026, 12, 23, 16, 40, tzinfo=TZ)
    df = _picks_df()
    short_text = "\n\n📉 放空候選：8046"
    cli._send_picks_close(df, today, LISTINGS, short_text, ["8046", "2368"])
    assert sent == [("picks", cli.picks.picks_message(df, "🎯 盤後強勢標的 12/23", n=10) + short_text + "\n\n完整報告：http://r")]
    notes = ai_judge.notes_for(f"{NOW:%Y-%m-%d}")
    assert [(n["kind"], n["codes"], n.get("side")) for n in notes] == [("選股組強勢標的", ["2330", "2454"], None),
                                                                      ("選股組放空候選", ["8046", "2368"], -1)]
    assert notes[1]["text"] == "📉 放空候選：8046" and notes[0]["title"] == "🎯 盤後強勢標的 12/23"
    sent.clear()
    cli._send_picks_close(df.iloc[0:0], today, LISTINGS, short_text, ["8046"])       # 強勢標的是空的：只推放空候選，標題寫沒有強勢標的
    assert sent == [("picks", "🎯 盤後強勢標的 12/23：今天沒有符合條件的強勢標的" + short_text + "\n\n完整報告：http://r")]
    assert len(xq) == 1                                                  # 沒有強勢標的就沒有 XQ 檔


def test_send_picks_close_does_not_touch_ai_notes_when_ai_is_off(monkeypatch):
    _wire_picks(monkeypatch, index_frame(False), {})
    monkeypatch.setattr(cli, "_send_xq_watchlist", lambda *a, **k: None)
    cli._send_picks_close(_picks_df(), datetime(2026, 12, 23, 16, 40, tzinfo=TZ), LISTINGS, "\n\n📉 放空候選：8046", ["8046"])
    assert not ai_judge.LISTS_DIR.exists() or not list(ai_judge.LISTS_DIR.glob("*.jsonl"))      # AI 判斷沒開（預設）：不存任何檔


def test_note_picks_list_keeps_the_first_n_codes_and_never_raises(monkeypatch, ai_on):
    monkeypatch.setattr(ai_judge, "now_tw", lambda: NOW)
    df = _picks_df(("2330", "2454"))
    cli._note_picks_list("選股組強勢標的", "09:15 強勢標的", df, "內文", 1, NOW)
    assert [(n["codes"], n["ts"]) for n in ai_judge.notes_for(f"{NOW:%Y-%m-%d}")] == [(["2330"], "08:35")]
    cli._note_picks_list("選股組強勢標的", "x", pd.DataFrame(), "內文", 5)                    # 壞資料（沒有代號欄）：只記警告，不丟例外


# ---------------------------------------------------------------- 盤前決策包也讀昨晚收盤後存的名單

def _write_notes(day: str, rows: list[tuple[str, str, list[str], int]]) -> None:
    ai_judge.LISTS_DIR.mkdir(parents=True, exist_ok=True)
    with (ai_judge.LISTS_DIR / f"{day}-daily-report.jsonl").open("a", encoding="utf-8") as f:
        for ts, kind, codes, side in rows:
            f.write(json.dumps({"ts": ts, "kind": kind, "title": kind, "codes": codes, "text": "", **({"side": -1} if side < 0 else {})},
                               ensure_ascii=False) + "\n")


def test_notes_for_pre_adds_the_previous_evening_but_not_its_daytime_lists():
    _write_notes("2026-12-09", [("10:05", "可卡位標的", ["1101"], 1), ("15:29", "盤中突破", ["1102"], 1),
                                ("15:30", "選股組強勢標的", ["2330"], 1), ("16:40", "選股組放空候選", ["8046"], -1),
                                ("21:05", "可卡位標的", ["2368"], 1)])
    _write_notes("2026-12-10", [("07:35", "領先名單", ["2454"], 1)])
    assert [(n["kind"], n["codes"][0]) for n in ai_judge.notes_for_pre("2026-12-10")] == [
        ("選股組強勢標的", "2330"), ("選股組放空候選", "8046"), ("可卡位標的", "2368"), ("領先名單", "2454")]
    assert [n["codes"][0] for n in ai_judge.notes_for("2026-12-10")] == ["2454"]       # 盤中／收盤前的決策包仍只看當天


def test_notes_for_pre_uses_the_last_earlier_day_with_notes_and_ignores_later_days():
    _write_notes("2026-12-04", [("16:40", "選股組強勢標的", ["2330"], 1)])
    _write_notes("2026-12-11", [("16:40", "選股組放空候選", ["8046"], -1)])          # 週五晚上
    _write_notes("2026-12-14", [("08:00", "領先名單", ["2454"], 1)])                 # 週一早上（今天）
    _write_notes("2026-12-15", [("08:00", "領先名單", ["9999"], 1)])                 # 之後的日子不該被讀
    assert [n["codes"][0] for n in ai_judge.notes_for_pre("2026-12-14")] == ["8046", "2454"]    # 跨週末：讀週五晚上，不是更早的
    assert ai_judge.notes_for_pre("2026-12-01") == []                                  # 之前什麼都沒有、今天也沒有
    assert [n["codes"][0] for n in ai_judge.notes_for_pre("2026-12-04")] == ["2330"]   # 沒有更早的日子：只有今天的（16:40 這則是今天的）
    assert [n["codes"][0] for n in ai_judge.notes_for_pre("2026-12-05")] == ["2330"]   # 隔天早上：昨晚 16:40 的那則進得來


def test_pre_packet_sees_the_picks_group_lists_saved_last_evening(ai_on, monkeypatch):
    _wire_network(monkeypatch)
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y": (index_frame(False), None))     # 空頭
    monkeypatch.setattr(cli, "_yahoo_histories", lambda want, listings, range_="1y": {c: down_bars(breakdown=False) for c in want})
    _write_notes("2026-12-09", [("16:40", "選股組放空候選", ["8046"], -1), ("11:00", "可卡位標的", ["2368"], 1)])
    pk = cli._ai_slot_packet("pre", NOW)
    got = {c["code"]: c for c in pk["candidates"]}
    assert set(got) == {"8046"}                                         # 11:00 的白天名單昨晚的盤後決策包讀過了，不再重讀
    assert got["8046"]["side"] == -1 and got["8046"]["sources"] == ["接近跌破", "放空名單·選股組放空候選：選股組放空候選"]
    _write_notes("2026-12-09", [("16:41", "選股組強勢標的", ["2368"], 1)])      # 昨晚收盤後的做多名單：進得來，但不會變成放空的來源
    got = {c["code"]: c for c in cli._ai_slot_packet("pre", NOW)["candidates"]}
    assert set(got) == {"8046", "2368"} and all(c["side"] == -1 for c in got.values())
    assert all("選股組強勢標的" not in x for x in got["2368"]["sources"]) and got["2368"]["sources"] == ["接近跌破"]
