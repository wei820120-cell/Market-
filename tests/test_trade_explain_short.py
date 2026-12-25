"""「檢查 名稱」指令（real.explain、cli._trade_explain）認多空：大盤空頭時看放空的訊號（跌破／反彈）、停損在上方，
盤整多空都不開新倉；放空開關關著時和以前一模一樣。合成資料；口數用 bt.size 獨立算對照。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from test_trade_ai import LAST_BAR, FUT, bars, index_frame
from test_trade_ai_short import chop_index, down_bars

from market_intel import cli, net
from market_intel.trade import paper, real
from market_intel.trade import backtest as bt

INFO = {"std": "LXF", "mini": "QEF"}


def explain(df, regime: str, shorts_on: bool = True, equity: float = 500_000.0, rate: float = 0.2) -> str:
    ok, ok_s = {"多頭": (True, False), "空頭": (False, True), "盤整": (False, False)}[regime]
    return real.explain("2327", "國巨", df, INFO, ok, equity, rate, ok_s, shorts_on)


def test_bear_market_looks_at_the_short_signals_with_the_stop_above():
    df = down_bars()                                                       # 一路下跌、最後一天放量跌破
    msg = explain(df, "空頭")
    d = bt.prepare(df, paper.PARAMS).iloc[-1]
    close, atr = float(d["close"]), float(d["atr"])
    assert "大盤：🔴 空頭（模擬帳只放空、不做多）" in msg
    assert "跌破訊號：✅" in msg and "反彈訊號：" in msg and "前 20 日低" in msg and "收在下方" in msg
    assert f"停損約 {close + 1.5 * atr:,.1f}，在進場價上方" in msg                       # 空單的停損在進場價上方
    contract, mult, qty = bt.size(500_000.0, close, close + 1.5 * atr, INFO, paper.PARAMS, 0.2, side=-1)
    assert qty >= 1 and f"✅ 規則允許：放空 {contract} {qty} 口" in msg and "只有模擬帳 B、AI 帳會放空" in msg
    assert "不開新倉" not in msg                                                          # 以前這裡只會說「大盤空頭，不開新倉」


def test_bear_market_without_a_short_signal_says_so():
    msg = explain(down_bars(breakdown=False), "空頭")
    assert "跌破訊號：❌" in msg and "❌ 今天沒有放空進場訊號" in msg


def test_a_long_signal_in_a_bear_market_is_a_counter_trend_trade():
    msg = explain(bars(), "空頭")                                         # 上漲突破的股票，但大盤空頭
    assert "突破訊號：✅" in msg and "❌ 今天沒有放空進場訊號（有做多訊號，但大盤空頭，不做逆勢單）" in msg


def test_bull_market_only_trades_long_even_if_a_short_signal_shows_up():
    msg = explain(bars(), "多頭")
    assert "大盤：🟢 多頭（只做多）" in msg and "停損約" in msg and "在進場價下方" in msg
    contract, mult, qty = bt.size(500_000.0, float(bars()["close"].iloc[-1]), float(bars()["close"].iloc[-1]) -
                                  1.5 * float(bt.prepare(bars(), paper.PARAMS)["atr"].iloc[-1]), INFO, paper.PARAMS, 0.2)
    assert f"✅ 規則允許：做多 {contract} {qty} 口" in msg and "放空" not in msg.split("✅ 規則允許")[1]
    msg = explain(down_bars(), "多頭")
    assert "跌破訊號：✅" in msg and "❌ 今天沒有做多進場訊號（有放空訊號，但大盤多頭，不做逆勢單）" in msg


def test_a_range_bound_market_opens_nothing_in_either_direction():
    msg = explain(down_bars(), "盤整")
    assert "大盤：🟡 盤整（多空都不開新倉）" in msg and "❌ 大盤盤整，多空都不開新倉（這檔今天有訊號也不做）" in msg
    assert "多空都不開新倉" in explain(bars(breakout=False), "盤整").splitlines()[-1] and "有訊號也不做" not in explain(bars(breakout=False), "盤整")


def test_a_signal_the_capital_cannot_afford_names_the_capital_needed():
    msg = explain(down_bars(), "空頭", equity=5_000.0)                     # 一口小型的停損風險 172 > 5,000 × 2%，保證金準備金也不夠
    d = bt.prepare(down_bars(), paper.PARAMS).iloc[-1]
    need = 1.5 * float(d["atr"]) * bt.MINI / paper.PARAMS.risk_pct
    assert f"❌ 有放空訊號但 0.5 萬本金規則做不了，要做 1 口需本金約 {need:,.0f}" in msg


def test_with_shorts_off_it_reads_exactly_like_before():
    """放空開關關著：沒有跌破／反彈那兩行，大盤不是多頭就一句「不開新倉」，停損還是在下方。"""
    for df, regime in ((bars(), "多頭"), (bars(), "空頭"), (down_bars(), "空頭"), (bars(breakout=False), "盤整")):
        msg = explain(df, regime, shorts_on=False, equity=100_000.0)
        assert "跌破訊號" not in msg and "反彈訊號" not in msg and "在進場價下方" in msg and "放空" not in msg
    assert "大盤：🔴 空頭／盤整（不開新倉）" in explain(bars(), "空頭", shorts_on=False)
    assert explain(bars(), "空頭", shorts_on=False).splitlines()[-1] == "❌ 大盤空頭，不開新倉"           # 有突破訊號但大盤不是多頭
    assert explain(down_bars(), "空頭", shorts_on=False).splitlines()[-1] == "❌ 今天沒有進場訊號"
    assert explain(bars(), "多頭", shorts_on=False, equity=100_000.0).startswith("🔎 國巨（2327）")
    assert "大盤：🟢 多頭\n" in explain(bars(), "多頭", shorts_on=False)


# ---------------------------------------------------------------- cli 包裝：旗標從加權指數與設定來；放空用模擬帳 B 的權益

def _wire(monkeypatch, index_up: bool | None, shorts_on: bool, b_equity: float = 500_000.0):
    idx = chop_index() if index_up is None else index_frame(index_up)
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="1y": {codes[0]: down_bars()})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y": (idx, None))
    monkeypatch.setattr(net, "get_json", lambda *a, **k: [{"UnderlyingSecurityCode": "2327", "InitialMarginRate": "20.0%"}])
    monkeypatch.setattr(paper, "shorts_enabled", lambda: shorts_on)
    st = paper.new_ledger("B") if hasattr(paper, "new_ledger") else paper.load()
    st["equity"] = b_equity
    monkeypatch.setattr(paper, "load", lambda name="B": st)


def test_cli_bear_market_sizes_the_short_on_the_sim_account_not_the_real_account(monkeypatch):
    _wire(monkeypatch, index_up=False, shorts_on=True)
    msg = cli._trade_explain("國巨", {"2327": {"name": "國巨", "market": "tse"}}, {"2327": INFO}, 100_000.0)
    assert "大盤：🔴 空頭（模擬帳只放空、不做多）" in msg and "跌破訊號：" in msg and "在進場價上方" in msg          # 旗標有傳進 explain（舊版措辭裡也有「大盤：🔴 空頭」）
    assert "權益 500,000" in msg and "每筆風險上限：權益 500,000 × 2% = 10,000" in msg
    assert "放空只有模擬帳執行：上面用模擬帳 B 的權益 500,000 算，不是實單帳的本金" in msg


def test_cli_bull_market_keeps_using_the_real_account_equity(monkeypatch):
    _wire(monkeypatch, index_up=True, shorts_on=True)
    msg = cli._trade_explain("國巨", {"2327": {"name": "國巨", "market": "tse"}}, {"2327": INFO}, 100_000.0)
    assert "權益 100,000" in msg and "放空只有模擬帳執行" not in msg


def test_cli_shorts_off_is_unchanged(monkeypatch):
    _wire(monkeypatch, index_up=False, shorts_on=False)
    msg = cli._trade_explain("國巨", {"2327": {"name": "國巨", "market": "tse"}}, {"2327": INFO}, 100_000.0)
    assert "大盤：🔴 空頭／盤整（不開新倉）" in msg and "權益 100,000" in msg and "放空只有模擬帳執行" not in msg


def test_cli_range_bound_market(monkeypatch):
    _wire(monkeypatch, index_up=None, shorts_on=True)
    msg = cli._trade_explain("國巨", {"2327": {"name": "國巨", "market": "tse"}}, {"2327": INFO}, 100_000.0)
    assert "盤整" in msg and "權益 100,000" in msg
