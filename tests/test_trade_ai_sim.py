"""AI 帳是獨立的 50 萬純模擬帳（2026-12-25 使用者：做模擬交易；AI 本金選「50 萬純模擬」）。

開關 config trade_ai.sim_account：
  關（預設）＝舊行為：AI 帳 10 萬、照回測預設成本、決策包的口數／名額／準備金和實單帳共用。
  開＝AI 帳本金與交易成本照 trade_paper（50 萬、手續費單邊 20、期交稅十萬分之二、滑價），
     決策包的權益、口數、名額、準備金只看 AI 帳自己，實單持倉不占 AI 的名額、也不列在 AI 的決策包裡；實單帳不受影響。
全部用合成資料；數字用手算（價格 × 乘數 × 口數 × 費率）對照，不是拿程式輸出當答案。
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd
import pytest

from market_intel import config
from market_intel.trade import ai_judge, exit_watch, paper, real, statement
from market_intel.trade import backtest as bt

from test_trade_ai import (FUT, LAST_BAR, NOW, POST, RATES, TZ, add_bar, ai_on, bars, dec_of, enter, make_inp,  # noqa: F401
                           pos, post_packet, quote)

# 模組載入（收集）時還沒被 conftest 的 autouse 蓋掉：拿真正的函式來測設定的解析
REAL_AI_SIM = paper.ai_sim_account
REAL_SETTINGS = ai_judge.settings

D1 = pd.Timestamp("2026-12-10")


@pytest.fixture
def ai_sim(monkeypatch):
    """AI 判斷開著、AI 帳是 50 萬純模擬帳。"""
    cfg = {**ai_judge.DEFAULTS, "enabled": True, "sim_account": True}
    monkeypatch.setattr(paper, "ai_sim_account", lambda: True)
    monkeypatch.setattr(ai_judge, "settings", lambda: cfg)
    monkeypatch.setattr(ai_judge, "now_tw", lambda: NOW)
    return cfg


def _cfg_of(monkeypatch, trade_ai) -> None:
    monkeypatch.setattr(config, "settings", lambda: {"trade_ai": trade_ai} if trade_ai is not ... else {})


# ---------------------------------------------------------------- 開關的解析：沒設定或壞值＝關（舊行為）

@pytest.mark.parametrize("raw,want", [
    (True, True), (False, False), (1, True), (0, False), ("true", True), ("True", True), (" on ", True), ("yes", True), ("1", True),
    ("false", False), ("off", False), ("0", False), ("", False), (None, False), ([], False), ({}, False), ("no", False),
])
def test_ai_sim_account_parses_values(monkeypatch, raw, want):
    _cfg_of(monkeypatch, {"sim_account": raw})
    assert REAL_AI_SIM() is want


def test_ai_sim_account_missing_section_is_off(monkeypatch):
    _cfg_of(monkeypatch, ...)                     # 整個 trade_ai 區塊都沒有
    assert REAL_AI_SIM() is False
    _cfg_of(monkeypatch, None)                    # 區塊是空的
    assert REAL_AI_SIM() is False


def test_defaults_keep_the_old_behaviour():
    assert ai_judge.DEFAULTS["sim_account"] is False        # 預設不開：沒有設定時和以前一模一樣
    assert ai_judge.sim_account({}) is False and ai_judge.sim_account({"sim_account": False}) is False
    assert ai_judge.sim_account({"sim_account": True}) is True


def test_settings_follows_the_same_switch_as_the_ledger(monkeypatch):
    """決策包看的開關（ai_judge.settings）和帳本看的開關（paper.is_sim）來源相同：不會一邊 50 萬、一邊 10 萬。"""
    monkeypatch.setattr(paper, "ai_sim_account", REAL_AI_SIM)
    _cfg_of(monkeypatch, {"enabled": True, "sim_account": True})
    assert REAL_SETTINGS()["sim_account"] is True and paper.is_sim("AI") is True
    _cfg_of(monkeypatch, {"enabled": True, "sim_account": False})
    assert REAL_SETTINGS()["sim_account"] is False and paper.is_sim("AI") is False
    _cfg_of(monkeypatch, {"enabled": True})
    assert REAL_SETTINGS()["sim_account"] is False and paper.is_sim("AI") is False
    _cfg_of(monkeypatch, {"enabled": True, "sim_account": "false"})              # 字串 "false" 兩邊都當關
    assert REAL_SETTINGS()["sim_account"] is False and paper.is_sim("AI") is False


def test_live_config_turns_the_sim_account_on():
    """上線的 config/settings.yaml 要把它開著（使用者選「50 萬純模擬」）；測試預設把它蓋成關，所以這裡直接讀設定檔。"""
    assert (config.settings().get("trade_ai") or {}).get("sim_account") is True


# ---------------------------------------------------------------- 帳本：本金、成本

def test_is_sim_only_changes_for_the_ai_ledger(monkeypatch):
    assert paper.is_sim("AI") is False and paper.is_sim("B") is True
    monkeypatch.setattr(paper, "ai_sim_account", lambda: True)
    assert paper.is_sim("AI") is True and paper.is_sim("B") is True
    assert paper.is_sim("ZZ") is False                       # 開著也只動 AI 帳，其他名字不受影響
    assert paper.is_sim() is True                            # 預設名字 B


def test_new_ai_ledger_is_50萬_sim_when_on_and_10萬_when_off(monkeypatch):
    old = paper.load(ai_judge.LEDGER)
    assert old["capital"] == paper.PARAMS.capital == 100000 and old["equity"] == 100000 and "sim" not in old
    monkeypatch.setattr(paper, "ai_sim_account", lambda: True)
    new = paper.load(ai_judge.LEDGER)
    assert new["capital"] == paper.settings()["capital"] == 500000 and new["equity"] == 500000 and new["sim"] is True
    assert new["positions"] == [] and new["plan"] == [] and new["closed"] == []


def test_existing_10萬_ai_ledger_is_converted_once_when_switched_on(monkeypatch):
    """已經有舊的 10 萬 AI 帳檔時開開關：和當初 B 帳轉 50 萬一樣，持倉照舊、權益重設、舊成績收進 prior（不刪）。"""
    st = paper.load(ai_judge.LEDGER)
    st.update(equity=104000.0, closed=[{"code": "8046", "pnl": 4000}], positions=[pos(qty=1)])
    paper.save(st, ai_judge.LEDGER)
    monkeypatch.setattr(paper, "ai_sim_account", lambda: True)
    new = paper.load(ai_judge.LEDGER)
    assert new["sim"] is True and new["capital"] == 500000 and new["equity"] == 500000 and new["closed"] == []
    assert new["prior"][-1]["capital"] == 100000 and new["prior"][-1]["equity"] == 104000.0
    assert new["prior"][-1]["closed"] == [{"code": "8046", "pnl": 4000}] and len(new["positions"]) == 1


def test_sim_ai_ledger_uses_trade_paper_costs_and_old_one_uses_backtest_defaults():
    c = paper.settings()
    notional = 170.0 * 100 * 2                                  # 價格 × 乘數 × 口數
    sim = {"sim": True}
    want_sim = 2 * c["fee_per_side"] + notional * c["tax_rate"] + notional * c["slippage"]
    assert paper._cost(170.0, 100, 2, sim) == pytest.approx(want_sim) and want_sim == pytest.approx(2 * 20 + 34000 * 0.00002 + 34000 * c["slippage"])
    assert paper._cost(170.0, 100, 2, {}) == pytest.approx(2 * bt.FEE + notional * bt.TAX + notional * bt.SLIP)
    assert paper._cost(170.0, 100, 2) == paper._cost(170.0, 100, 2, {})


# ---------------------------------------------------------------- 決策包：權益、名額、準備金只看 AI 帳

def _held_real(code="2368", name="金像電", contract="CDF", mult=2000, price=150.0):
    rst = real.load()
    real.buy(rst, code, name, contract, mult, price, 1, 3.0, 0.216)
    return rst


def test_basis_returns_the_real_account_when_off_and_the_ai_ledger_when_on():
    rst, ast = _held_real(), {"equity": 500000.0, "capital": 500000.0, "positions": [pos("9999")], "sim": True}
    assert ai_judge.basis(rst, ast, {"sim_account": False}) is rst and ai_judge.basis(rst, ast, {}) is rst
    b = ai_judge.basis(rst, ast, {"sim_account": True})
    assert b == {"equity": 500000.0, "capital": 500000.0, "positions": []}
    assert rst["positions"] and rst["equity"] == 100000                  # 實單帳原封不動


def test_packet_off_keeps_sharing_equity_slots_and_reserve_with_the_real_account():
    rst = _held_real()
    pk = post_packet(real_st=rst)
    acc = pk["account"]
    assert acc["equity"] == 100000 and acc["risk_cap"] == 2000 and acc["slots_used"] == 1 and acc["slots_free"] == 2
    assert acc["reserved"] == pytest.approx(150.0 * 2000 * 1 * 0.216 * 3)               # 實單的 3 倍保證金準備金，手算
    assert "sim" not in acc and "note" not in acc                                      # 舊行為：決策包長得和以前一樣
    assert pk["candidates"] == [] and [x["source"] for x in pk["positions"]] == ["real"]


def test_packet_on_sizes_from_the_ai_ledger_and_ignores_real_positions(ai_sim):
    rst = _held_real()                                   # 實單帳持有金像電 1 口：關著時它把保證金準備金占滿
    ast = paper.load(ai_judge.LEDGER)
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=ast))
    acc = pk["account"]
    assert acc["equity"] == 500000 and acc["risk_cap"] == 10000                          # 2% × 50 萬
    assert acc["slots_used"] == 0 and acc["slots_free"] == paper.PARAMS.max_pos == 3
    assert acc["reserved"] == 0 and acc["margin_free"] == 500000 and acc["sim"] is True and "AI 模擬帳" in acc["note"]
    assert pk["positions"] == []                                                         # 實單持倉不列進 AI 的決策包
    c = {x["code"]: x for x in pk["candidates"]}["8046"]
    s = c["sizing"]
    assert s["qty"] == int(acc["risk_cap"] // c["one_lot_loss"]) == 19                   # 風險上限 ÷ 一口虧損，向下取整
    assert s["risk"] <= acc["risk_cap"] and s["reserve"] <= acc["equity"]
    assert s["risk"] == pytest.approx(paper.PARAMS.atr_mult * c["atr"] * s["mult"] * s["qty"], abs=1)       # 停損距離 1.5ATR × 乘數 × 口數
    assert pk["rates"].get("8046") == RATES["8046"]


def test_packet_on_lists_ai_positions_and_counts_their_slots_and_reserve(ai_sim):
    ast = paper.load(ai_judge.LEDGER)
    ast["positions"] = [pos("2330", "台積電", qty=1, entry=1000.0, stop=950.0, mult=2000, contract="CDF", src="AI")]
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=_held_real(), ai_st=ast))
    assert pk["account"]["slots_used"] == 1 and pk["account"]["slots_free"] == 2
    assert pk["account"]["reserved"] == pytest.approx(1000.0 * 2000 * 1 * paper.PARAMS.margin_rate * 3)     # 只算 AI 自己的持倉
    assert [(x["source"], x["code"]) for x in pk["positions"]] == [("ai", "2330")]


def test_packet_on_candidate_held_only_by_the_real_account_is_still_a_candidate(ai_sim):
    """實單帳持有的股票，AI 模擬帳照樣可以做（兩個帳互不相干）；AI 自己持有的才排除。"""
    rst = _held_real("8046", "南電", "QSF", 100, 150.0)
    ast = paper.load(ai_judge.LEDGER)
    assert "8046" in {x["code"] for x in ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=ast))["candidates"]}
    ast["positions"] = [pos("8046", "南電", qty=1, entry=150.0, stop=140.0, src="AI")]
    assert "8046" not in {x["code"] for x in ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=ast))["candidates"]}


def test_packet_on_does_not_change_the_real_account_or_its_inputs(ai_sim):
    rst, ast = _held_real(), paper.load(ai_judge.LEDGER)
    before = json.dumps([rst, ast], sort_keys=True, default=str)
    inp = make_inp(real_st=rst, ai_st=ast)
    ai_judge.build_packet("post", POST, inp)
    assert json.dumps([rst, ast], sort_keys=True, default=str) == before and inp.real_st is rst      # 輸入沒被改


# ---------------------------------------------------------------- 驗證：名額只算 AI 帳

def _three_ai_positions() -> dict:
    ast = paper.load(ai_judge.LEDGER)
    ast["positions"] = [pos(c, c, qty=1, entry=50.0, stop=45.0, src="AI") for c in ("1101", "1102", "1103")]
    return ast


def test_validate_on_real_positions_do_not_use_up_ai_slots(ai_sim, monkeypatch):
    rst = real.load()
    for c in ("1101", "1102", "1103"):
        real.buy(rst, c, c, f"Q{c[-1]}F", 100, 50.0, 1, 3.0, 0.216)        # 實單帳已經滿 3 檔（契約代碼不同，才不會當成加碼）
    ast = paper.load(ai_judge.LEDGER)
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=ast))
    res = ai_judge.validate(dec_of(enter()), pk, rst, ast, ai_sim)
    assert [x["code"] for x in res.accepted] == ["8046"] and not res.rejected          # AI 帳還有 3 個名額
    # 對照：關著（舊行為）時實單的 3 檔把名額占滿
    off = {**ai_sim, "sim_account": False}
    monkeypatch.setattr(paper, "ai_sim_account", lambda: False)
    monkeypatch.setattr(ai_judge, "settings", lambda: off)
    pk_off = ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=paper.load(ai_judge.LEDGER)))
    res_off = ai_judge.validate(dec_of(enter()), pk_off, rst, paper.load(ai_judge.LEDGER), off)
    assert not res_off.accepted


def test_validate_on_ai_positions_fill_the_slots(ai_sim):
    ast = _three_ai_positions()
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=real.load(), ai_st=ast))
    assert pk["account"]["slots_free"] == 0
    res = ai_judge.validate(dec_of(enter()), pk, real.load(), ast, ai_sim)
    assert not res.accepted and "已滿" in res.rejected[0]["why"]


def test_validate_on_uses_the_ai_ledger_equity_not_the_real_one(ai_sim):
    rst, ast = _held_real(), paper.load(ai_judge.LEDGER)
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=ast))
    res = ai_judge.validate(dec_of(enter(qty=100)), pk, rst, ast, ai_sim)             # 想做 100 口：被風險上限砍回 19 口
    assert [x["qty"] for x in res.accepted] == [19] and any("19 口" in n for n in res.notes)
    assert res.accepted[0]["risk_est"] <= 10000


def test_validate_on_counts_ai_plan_reserve_but_not_real_reserve(ai_sim):
    """AI 自己已經掛著的計劃占 AI 的名額與準備金；實單的不算。"""
    rst, ast = _held_real(), paper.load(ai_judge.LEDGER)
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=rst, ai_st=ast))
    res = ai_judge.validate(dec_of(enter(qty=1)), pk, rst, ast, ai_sim)
    ai_judge.apply(ast, res, pk, dec_of(enter(qty=1)), POST)
    exp = ai_judge.exposure(ai_judge.basis(rst, ast, ai_sim), ast, pk["rates"])
    assert exp["n"] == 1 and set(exp["pending"]) == {"8046"} and exp["held"] == {}


# ---------------------------------------------------------------- 發布與推播文字

def test_publish_in_sim_mode_records_into_a_50萬_ledger_and_says_no_report_needed(ai_sim):
    from test_trade_ai import _decision_file, _publish
    ai_judge.save_packet(ai_judge.build_packet("post", POST, make_inp(real_st=_held_real(), ai_st=paper.load(ai_judge.LEDGER))))
    out, sent = _publish(_decision_file(enter(qty=3)))
    assert len(sent) == 1 and "🟢 進場" in sent[0] and "3 口" in sent[0]
    assert "AI 模擬帳" in sent[0] and "不用回報成交" in sent[0] and "明細 AI" in sent[0]
    assert "成交後回報" not in sent[0] and "沒進" not in sent[0]                       # 純模擬：沒有「回報成交／沒進」這回事
    st = paper.load(ai_judge.LEDGER)
    assert st["sim"] is True and st["capital"] == 500000 and [x["qty"] for x in st["plan"]] == [3]
    saved = json.loads(paper._path(ai_judge.LEDGER).read_text(encoding="utf-8"))
    assert saved["sim"] is True and saved["capital"] == 500000 and saved["equity"] == 500000


def test_publish_off_still_tells_you_to_report_fills(ai_on):
    from test_trade_ai import _decision_file, _publish
    ai_judge.save_packet(post_packet())
    out, sent = _publish(_decision_file(enter(qty=1)))
    assert "成交後回報" in sent[0] and "沒進" in sent[0] and "AI 模擬帳（純模擬）" not in sent[0]
    assert "sim" not in paper.load(ai_judge.LEDGER) and paper.load(ai_judge.LEDGER)["capital"] == 100000


def test_cancel_only_message_has_no_sim_footer(ai_sim):
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=real.load(), ai_st=paper.load(ai_judge.LEDGER)))
    ast = paper.load(ai_judge.LEDGER)
    ai_judge.apply(ast, ai_judge.validate(dec_of(enter(qty=1)), pk, real.load(), ast, ai_sim), pk, dec_of(enter(qty=1)), POST)
    dec = dec_of({"code": "8046", "action": "cancel", "reason": "改變主意"})
    res = ai_judge.validate(dec, pk, real.load(), ast, ai_sim)
    msg = ai_judge.format_message(pk, dec, res, ai_sim)
    assert "取消先前的計劃" in msg and "🧪" not in msg and "成交後回報" not in msg


# ---------------------------------------------------------------- 成交：口數用 AI 帳權益、成本照 trade_paper

def _fill_plan(qty: int):
    pk = ai_judge.build_packet("post", POST, make_inp(real_st=real.load(), ai_st=paper.load(ai_judge.LEDGER)))
    ast = paper.load(ai_judge.LEDGER)
    dec = dec_of(enter(qty=qty))
    ai_judge.apply(ast, ai_judge.validate(dec, pk, real.load(), ast, ai_judge.settings()), pk, dec, POST)
    paper.save(ast, ai_judge.LEDGER)
    d1 = add_bar(bars(), "2026-12-10", o=170.0, h=173.0, low=169.0, c=172.0)
    prepped = {"8046": bt.prepare(d1, paper.PARAMS)}
    plan = paper.load(ai_judge.LEDGER)["plan"][0]                        # 成交前的計劃（atr 是決策包那天的）
    events = ai_judge.settle_ledger(D1, prepped, RATES, "2026-12-10")
    return paper.load(ai_judge.LEDGER), events, prepped, plan


def test_fill_in_sim_mode_charges_trade_paper_costs_and_records_the_breakdown(ai_sim):
    st, events, _, _ = _fill_plan(qty=5)
    p = st["positions"][0]
    c = paper.settings()
    notional = 170.0 * p["mult"] * p["qty"]                                           # 開盤價 170 成交
    fee, tax, slip = p["qty"] * 20, notional * 0.00002, notional * c["slippage"]
    assert p["qty"] == 5 and p["entry"] == 170.0 and any("AI 帳進場" in e for e in events)
    assert p["realized"] == pytest.approx(-(fee + tax + slip))                          # 進場成本先記成負的已實現
    f = p["fills"][0]
    assert f["k"] == "in" and f["px"] == 170.0 and f["q"] == 5
    assert f["fee"] == pytest.approx(fee) and f["tax"] == pytest.approx(tax) and f["slip"] == pytest.approx(slip)
    assert st["sim"] is True and st["capital"] == 500000


def test_fill_in_off_mode_keeps_the_backtest_default_costs(ai_on):
    st, _, _, _ = _fill_plan(qty=1)
    p = st["positions"][0]
    notional = 170.0 * p["mult"] * p["qty"]
    assert p["realized"] == pytest.approx(-(bt.FEE * p["qty"] + notional * bt.TAX + notional * bt.SLIP))
    f = p["fills"][0]
    assert f["fee"] == pytest.approx(bt.FEE * p["qty"]) and f["tax"] == pytest.approx(notional * bt.TAX)
    assert f["slip"] == pytest.approx(notional * bt.SLIP) and "sim" not in st


def test_fill_resizes_with_the_ai_ledger_equity_not_the_plan_alone(ai_sim):
    """成交那天照實際開盤價重算口數，用 AI 帳權益（50 萬）；Claude 想做的口數只是上限。"""
    st, _, _, plan = _fill_plan(qty=50)                       # 決策包階段就被砍到 19 口以內
    p, atr = st["positions"][0], plan["atr"]
    stop = 170.0 - 1.5 * atr                                  # 成交那天用開盤價 170 重算停損（距離仍是 1.5ATR）
    assert p["qty"] == int(10000 // (1.5 * atr * p["mult"])) == 19 and p["stop"] == pytest.approx(stop, abs=0.01)
    assert p["qty"] * (170.0 - p["stop"]) * p["mult"] <= 10000


def test_exit_of_a_sim_ai_position_pays_sim_costs_too(ai_sim):
    """出場一樣照 trade_paper 的成本：停損那一筆的 fills 費用和 50 萬帳 B 一致，權益 50 萬起算。"""
    st, _, prepped, _ = _fill_plan(qty=2)
    entry, stop = st["positions"][0]["entry"], st["positions"][0]["stop"]
    d2 = add_bar(bars(), "2026-12-10", o=170.0, h=173.0, low=169.0, c=172.0)
    d2 = add_bar(d2, "2026-12-11", o=entry - 1, h=entry, low=stop - 5, c=stop - 3)      # 隔天跳水，碰到停損
    ai_judge.settle_ledger(pd.Timestamp("2026-12-11"), {"8046": bt.prepare(d2, paper.PARAMS)}, RATES, "2026-12-11")
    st = paper.load(ai_judge.LEDGER)
    assert st["positions"] == [] and len(st["closed"]) == 1
    outs = [f for f in st["closed"][0]["fills"] if f["k"] == "out"]
    assert len(outs) == 1 and outs[0]["fee"] == pytest.approx(20 * outs[0]["q"])
    assert st["equity"] < 500000 and st["capital"] == 500000


def test_statement_for_the_ai_ledger_starts_from_50萬(ai_sim):
    st, _, prepped, _ = _fill_plan(qty=2)
    text = statement.render(st, "AI", statement.closes_of(st, D1, prepped))
    assert "起始 500,000" in text and "AI 模擬帳" in text
    body = statement.path_of("AI").read_text(encoding="utf-8")        # 盤後結算也把它寫成檔案（write_statement）
    assert "起始 500,000" in body


# ---------------------------------------------------------------- 即時停損／停利提醒的措辭

def _sim_ledger(**kw) -> dict:
    return {"sim": True, "capital": 500000, "equity": 500000, "plan": [], **kw}


def test_exit_rows_of_a_sim_ledger_are_marked_and_say_no_report_needed():
    ast = _sim_ledger(positions=[pos("8046", "南電", qty=2, entry=100.0, stop=94.0)])
    r = exit_watch.rows({"positions": []}, ast, {})[0]
    assert r["src"] == "ai" and r["sim"] is True
    now = datetime(2026, 12, 10, 10, 0, tzinfo=TZ)
    stop, target = exit_watch.stop_text(r, 93.0, now), exit_watch.target_text(r, 112.0, now, 2.0)
    for t in (stop, target):
        assert "AI 模擬帳" in t and "不會下單" in t and "也不用回報" in t
        assert "出場後回報" not in t and "沒進" not in t
    assert "請出場 2 口" in stop and "先出 1 口" in target


def test_exit_rows_of_a_sim_ledger_plan_rows_are_marked_too():
    ast = _sim_ledger(positions=[], plan=[{"code": "1101", "name": "台泥", "contract": "CDF", "mult": 2000, "qty": 1, "atr": 2.0,
                                           "fill": "open", "ref": 40.0}])
    rows = exit_watch.rows({"positions": []}, ast, {"1101": quote("1101", 37.0, open_=40.0)})
    assert len(rows) == 1 and rows[0]["src"] == "plan" and rows[0]["sim"] is True
    assert "沒進" not in exit_watch.stop_text(rows[0], 36.0, datetime(2026, 12, 10, 10, 0, tzinfo=TZ))


def test_exit_rows_of_the_old_ledger_keep_asking_for_reports():
    ast = {"plan": [], "positions": [pos("8046", "南電", qty=2, entry=100.0, stop=94.0)]}
    r = exit_watch.rows({"positions": []}, ast, {})[0]
    assert "sim" not in r
    now = datetime(2026, 12, 10, 10, 0, tzinfo=TZ)
    assert "出場後回報" in exit_watch.stop_text(r, 93.0, now) and "沒進" in exit_watch.stop_text(r, 93.0, now)
    assert "出場後回報" in exit_watch.target_text(r, 112.0, now, 2.0)


def test_exit_rows_short_sim_position_says_cover_without_reporting():
    ast = _sim_ledger(positions=[pos("8046", "南電", qty=2, entry=100.0, stop=106.0, side=-1, r0=6.0)])
    r = exit_watch.rows({"positions": []}, ast, {})[0]
    now = datetime(2026, 12, 10, 10, 0, tzinfo=TZ)
    assert r["sim"] is True and r["side"] == -1
    for t in (exit_watch.stop_text(r, 107.0, now), exit_watch.target_text(r, 88.0, now, 2.0)):
        assert "回補" in t and "AI 模擬帳" in t and "沒進" not in t


def test_real_positions_in_the_exit_rows_are_never_marked_sim():
    """AI 帳是模擬帳也一樣：實單持倉的提醒還是請你出場後回報。"""
    rows = exit_watch.rows({"positions": [pos("2330", "台積電", contract="CDF", mult=2000, entry=1000.0, stop=950.0)]}, _sim_ledger(positions=[]), {})
    assert rows[0]["src"] == "real" and "sim" not in rows[0]
    assert "出場後回報" in exit_watch.stop_text(rows[0], 940.0, datetime(2026, 12, 10, 10, 0, tzinfo=TZ))


# ---------------------------------------------------------------- 指令：「沒進」「說明」

def test_skip_command_is_refused_for_the_sim_ledger_and_leaves_it_untouched(ai_sim):
    from market_intel import cli
    from test_trade_ai import _listings
    ast = paper.load(ai_judge.LEDGER)
    ast["positions"] = [pos("8046", "南電", qty=1, entry=150.0, stop=140.0, src="AI")]
    paper.save(ast, ai_judge.LEDGER)
    before = paper._path(ai_judge.LEDGER).read_text(encoding="utf-8")
    msg = cli._trade_skip("南電", real.load(), _listings(), FUT)
    assert "純模擬帳" in msg and "沒有「沒進」" in msg and "取消 南電" in msg
    assert paper._path(ai_judge.LEDGER).read_text(encoding="utf-8") == before            # 沒有標成 user_skipped、檔案沒被改
    assert not paper.load(ai_judge.LEDGER)["positions"][0].get("user_skipped")


def test_help_text_lists_the_right_ai_line(monkeypatch):
    from market_intel import cli
    assert "沒進 亞泥" not in real.HELP_AI_SIM and "不用回報成交" in real.HELP_AI_SIM and "明細 AI" in real.HELP_AI_SIM
    assert "沒進 亞泥" in real.HELP_AI
    cfg = {**ai_judge.DEFAULTS, "enabled": False, "sim_account": True}
    monkeypatch.setattr(ai_judge, "settings", lambda: cfg)
    assert cli._ai_help() == ""                                                  # AI 判斷關著：說明不提 AI
    cfg["enabled"] = True
    assert cli._ai_help() == real.HELP_AI_SIM                                    # 純模擬帳：不用回報、沒有「沒進」
    cfg["sim_account"] = False
    assert cli._ai_help() == real.HELP_AI                                        # 舊行為
