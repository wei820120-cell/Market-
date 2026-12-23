"""成交明細（trade/statement.py；2026-12-24 使用者：交給你下單並記錄，到時候我要看明細）的測試。

守四件事：
1. 帳本每一次成交（進場、+2R 先出一半、最後出場，做多與放空）都記進持倉的 fills，成交價、口數、手續費、期交稅、滑價用手算的數字逐項驗證，
   而且記 fills 沒有改到任何結算結果（原本的逐筆損益、權益不變）。
2. 明細文字：每一行的價位、口數、成本、損益、R、毛損益、做多與放空各自的成績、持倉的浮動損益（空單正負號相反）。
3. 舊帳（還沒有 fills）也能列：用進出場價補，成本標「未記錄」。
4. 出口：盤後結算會寫明細檔、「明細」指令的解析與回覆、AI 帳還沒有成交時的說明。
"""
from __future__ import annotations

import re

import pandas as pd
import pytest

from market_intel.trade import backtest as bt
from market_intel.trade import paper, real, statement
from test_trade_paper_short import (DAYS, FUT, SIM_CFG, book, bear_world, cost, post, run_days, short_plan,   # noqa: F401
                                    sim_state)


@pytest.fixture
def cfg(monkeypatch):
    box = {"trade_paper": dict(SIM_CFG)}
    monkeypatch.setattr(paper.config, "settings", lambda: box)
    return box["trade_paper"]


def long_plan(**over):
    p = {"code": "9001", "name": "測試", "setup": "突破", "atr": 2.0, "info": {"mini": "QSF", "std": "LYF"}, "risk_pct": 0.02,
         "contract": "QSF", "mult": 100, "qty": 6, "close": 100.0, "stop_est": 97.0, "target_est": 106.0, "risk_est": 1800.0,
         "margin_est": 2025.0, "vr": 2.4, "theme": "低軌衛星"}
    p.update(over)
    return p


def short_trade_state():
    """放空 6 口 @100（停損 103）→ 12/19 到 +2R（94）先補 3 口 → 12/20 保本出場 @100。"""
    st = sim_state(short_plan(vr=1.8))
    st["regime"] = "空頭"
    run_days(st, [(100, 101, 99, 99.5), (98, 98.5, 93, 94.5), (96, 100.5, 95, 99)])
    return st


def long_trade_state():
    """做多 6 口 @100（停損 97）→ 12/19 到 +2R（106）先出 3 口 → 12/20 保本出場 @100。"""
    st = sim_state(long_plan())
    st["regime"] = "多頭"
    run_days(st, [(100, 101, 99, 100.5), (101, 107, 100.5, 106.5), (101, 102, 99, 100)], ma20=50.0)
    return st


# ---------------------------------------------------------------- 1. 成交紀錄

def test_cost_parts_add_up_to_the_settlement_cost(cfg):
    for st in ({"sim": True}, {}, None):
        for price, qty, mult in ((100, 6, 100), (1145.5, 2, 100), (35.7, 3, 2000)):
            assert sum(paper.cost_parts(price, mult, qty, st)) == pytest.approx(paper._cost(price, mult, qty, st), rel=1e-12)
    fee, tax, slip = paper.cost_parts(100, 100, 6, {"sim": True})
    assert (fee, tax, slip) == (pytest.approx(120), pytest.approx(1.2), pytest.approx(60))          # 手續費 20×6、期交稅 10 萬×十萬分之 2、滑價 0.1%
    assert paper.cost_parts(100, 100, 6, {}) == (pytest.approx(300), pytest.approx(1.2), pytest.approx(60))   # 非模擬帳（AI 帳）：手續費單邊 50


def test_short_trade_records_every_fill_with_its_own_cost(cfg):
    st = short_trade_state()
    (c,) = st["closed"]
    assert [f["k"] for f in c["fills"]] == ["in", "half", "out"]
    a, b, z = c["fills"]
    assert (a["d"], a["px"], a["q"], a["fee"], a["tax"], a["slip"]) == ("2026-12-18", 100.0, 6, 120.0, 1.2, 60.0)
    assert (b["d"], b["px"], b["q"], b["fee"], b["tax"], b["slip"]) == ("2026-12-19", 94.0, 3, 60.0, 0.56, 28.2)
    assert (z["d"], z["px"], z["q"], z["fee"], z["tax"], z["slip"]) == ("2026-12-20", 100.0, 3, 60.0, 0.6, 30.0)
    assert a["why"] == "跌破｜量比 1.8｜計劃當時大盤 空頭"
    costs = sum(f["fee"] + f["tax"] + f["slip"] for f in c["fills"])
    assert costs == pytest.approx(cost(100, 6) + cost(94, 3) + cost(100, 3), abs=0.02)             # 各筆四捨五入到分，總和和結算的成本相符


def test_recording_fills_does_not_change_any_settlement_number(cfg):
    st = short_trade_state()
    (c,) = st["closed"]
    expect = -cost(100, 6) + (100 - 94) * 100 * 3 - cost(94, 3) + 0 - cost(100, 3)               # 和 test_trade_paper_short 同一筆手算
    assert c["pnl"] == round(expect) == 1439 and c["r"] == 0.8
    lg = long_trade_state()
    (c2,) = lg["closed"]
    expect2 = -cost(100, 6) + (106 - 100) * 100 * 3 - cost(106, 3) + 0 - cost(100, 3)
    assert c2["pnl"] == round(expect2) and c2["reason"] == "保本出場"


def test_long_trade_fills_and_why_with_volume_ratio_theme_and_regime(cfg):
    st = long_trade_state()
    (c,) = st["closed"]
    assert "side" not in c                                                         # 做多的紀錄沒有 side 欄位（和以前一樣）
    assert [(f["k"], f["d"], f["px"], f["q"]) for f in c["fills"]] == [
        ("in", "2026-12-18", 100.0, 6), ("half", "2026-12-19", 106.0, 3), ("out", "2026-12-20", 100.0, 3)]
    assert c["fills"][0]["why"] == "突破｜量比 2.4｜題材 低軌衛星｜計劃當時大盤 多頭"


def test_positions_without_a_regime_or_volume_ratio_still_get_a_clean_why():
    assert paper.entry_why({"setup": "跌破"}) == "跌破"
    assert paper.entry_why({"setup": "突破", "vr": 1.55, "theme": ""}, "多頭") == "突破｜量比 1.6｜計劃當時大盤 多頭"
    assert paper.entry_why({"setup": "反彈", "theme": "AI"}, "空頭") == "反彈｜題材 AI｜計劃當時大盤 空頭"


# ---------------------------------------------------------------- 2. 明細文字

def test_closed_short_trade_text_has_every_number(cfg):
    st = short_trade_state()
    t = statement.trade(st["closed"][0], True)
    txt = statement.trade_text(t, 1)
    lines = txt.split("\n")
    assert lines[0] == "1. ✅ 小型測試（9001）放空｜跌破｜QSF 6 口"
    assert lines[1] == "　理由：跌破｜量比 1.8｜計劃當時大盤 空頭"
    assert lines[2] == "　放空 12/18 @100.00 ×6口｜成本 181"
    assert lines[3] == "　+2R 先補一半 12/19 @94.00 ×3口｜成本 89"
    assert lines[4] == "　回補（保本出場） 12/20 @100.00 ×3口｜成本 91"
    assert lines[5] == "　原停損 103.00（進場價上方 3.00）"
    assert lines[6] == "　損益 +1,439（+0.8R）｜毛損益 +1,800｜成本 361（手續費 240／期交稅 2／滑價 118）｜持有 3 天"
    assert t["gross"] == pytest.approx(1800, abs=0.5) and t["cost"] == pytest.approx(360.56, abs=0.01)


def test_closed_long_trade_text_uses_long_words(cfg):
    st = long_trade_state()
    txt = statement.trade_text(statement.trade(st["closed"][0], True), 7)
    lines = txt.split("\n")
    assert lines[0] == "7. ✅ 小型測試（9001）做多｜突破｜QSF 6 口"
    assert lines[1] == "　理由：突破｜量比 2.4｜題材 低軌衛星｜計劃當時大盤 多頭"
    assert lines[2].startswith("　進場 12/18 @100.00 ×6口｜成本 ")
    assert lines[3].startswith("　+2R 先出一半 12/19 @106.00 ×3口｜成本 ")
    assert lines[4].startswith("　出場（保本出場） 12/20 @100.00 ×3口")
    assert lines[5] == "　原停損 97.00（進場價下方 3.00）"


def test_losing_trade_is_marked_and_the_markdown_version_uses_headings_and_bullets(cfg):
    st = sim_state(short_plan())
    run_days(st, [(100, 101, 99, 99.5), (101, 104, 100, 103)])                   # 第 2 天最高 104 ≥ 停損 103 → 停損，價 max(開 101, 103) = 103
    (c,) = st["closed"]
    assert c["reason"] == "停損" and c["exit"] == 103.0 and c["pnl"] < 0
    t = statement.trade(c, True)
    txt = statement.trade_text(t, 1)
    assert txt.split("\n")[0].startswith("1. 🔻 小型測試（9001）放空")
    md = statement.trade_text(t, 1, md=True)
    assert md.split("\n")[0].startswith("### 1. 🔻") and all(x.startswith("- ") for x in md.split("\n")[1:])
    assert "回補（停損） 12/19 @103.00 ×6口" in md


def test_summary_splits_long_and_short_and_adds_up(cfg):
    st = short_trade_state()
    lg = long_trade_state()
    st["closed"] += lg["closed"]                                                  # 一筆空單賺 1,439、一筆多單
    sm = statement.summary(st)
    assert sm["n"] == 2 and sm["short"]["n"] == 1 and sm["long"]["n"] == 1
    assert sm["short"]["pnl"] == 1439 and sm["short"]["avg_r"] == pytest.approx(0.8) and sm["short"]["win"] == 1.0
    assert sm["long"]["pnl"] == lg["closed"][0]["pnl"]
    assert sm["fee"] == pytest.approx(240 + 240) and sm["unknown_cost"] is False        # 兩筆各 6 口進、3 口出、3 口出 → 手續費各 240
    assert sm["float"] is None and sm["total"] == sm["equity"]                          # 沒給收盤價就不算浮動損益


def test_render_header_lists_returns_costs_and_the_simulation_disclaimer(cfg):
    st = short_trade_state()
    st["start"], st["last_date"] = "2026-12-18", "2026-12-20"
    out = statement.render(st, "B")
    head = out.split("\n")
    assert head[0] == "📒 成交明細｜模擬帳 B｜2026-12-18 ～ 2026-12-20"
    assert head[1] == f"權益（只含已實現） {st['equity']:,.0f}（{st['equity'] / st['capital'] - 1:+.1%}）｜已實現 {st['equity']:,.0f}｜起始 100,000"
    assert "已平倉 1 筆（賺 1／賠 0，勝率 100%）｜平均 +0.80R｜獲利因子 —" in out
    assert "做多：0 筆" in out and "放空：1 筆 +1,439，平均 +0.80R，勝率 100%" in out
    assert "成本合計 361（手續費 240／期交稅 2／滑價 118）" in out
    assert out.rstrip().endswith("機器人只提醒、不會下單。")


def test_open_positions_show_floating_pnl_with_the_sign_of_their_side(cfg):
    st = sim_state(short_plan())
    run_days(st, [(100, 101, 99, 99.5)])                                          # 放空 6 口 @100，收 99.5
    (x,) = st["positions"]
    t = statement.trade(x, False, 99.5)
    assert t["unreal"] == pytest.approx(-(99.5 - 100) * 100 * 6 + x["realized"]) and t["unreal"] > 0     # 空單：價格往下＝帳面賺（扣掉進場成本）
    assert t["r_now"] == pytest.approx(0.5 / 3)
    txt = statement.trade_text(t)
    assert txt.split("\n")[0] == "📌 小型測試（9001）放空｜跌破｜QSF 6 口"
    assert "持倉 6 口｜現價 99.50｜浮動 +119（+0.2R）｜停損（上方） 103.00｜第 1 天" in txt
    no_price = statement.trade_text(statement.trade(x, False, None))
    assert "浮動損益見盤後報告" in no_price
    sm = statement.summary(st, {"9001": 99.5})
    assert sm["float"] == pytest.approx(t["unreal"]) and sm["total"] == pytest.approx(st["equity"] + t["unreal"])
    out = statement.render(st, "B", {"9001": 99.5})
    assert "【持倉】" in out and "權益 " in out and "持倉浮動 +119" in out


def test_pending_plan_is_listed_as_a_simulated_order(cfg):
    st = sim_state(short_plan(reason="跌破 20 日低，量比 1.8"))
    out = statement.render(st, "AI")
    assert "【等開盤的計劃（模擬委託，還沒成交）】" in out
    assert "・9001 小型測試 放空｜跌破｜QSF 6 口｜參考價 100.00｜停損約 103.00｜最大虧損約 1,800｜跌破 20 日低，量比 1.8" in out
    st["plan"][0]["user_skipped"] = True
    assert "等開盤的計劃" not in statement.render(st, "AI")                        # 你說沒進的不列


# ---------------------------------------------------------------- 3. 舊帳

def old_closed(**over):
    c = {"code": "2330", "name": "台積電", "setup": "突破", "contract": "LYF", "mult": 2000, "qty": 1, "qty0": 1, "entry_date": "2026-12-18",
         "entry": 1000.0, "stop": 970.0, "r0": 30.0, "realized": -100.0, "half_done": False, "days": 4, "exit_next": "",
         "exit_date": "2026-12-22", "exit": 970.0, "pnl": -60_500, "r": -1.01, "reason": "停損"}
    c.update(over)
    return c


def test_old_closed_trade_without_fills_still_lists_with_unknown_cost():
    t = statement.trade(old_closed(), True)
    txt = statement.trade_text(t, 3)
    lines = txt.split("\n")
    assert lines[0] == "3. 🔻 台積電（2330）做多｜突破｜LYF 1 口"
    assert lines[1] == "　進場 12/18 @1,000.00 ×1口"                             # 沒記成本就不寫成本
    assert lines[2] == "　出場（停損） 12/22 @970.00 ×1口"
    assert lines[-1] == "　損益 -60,500（-1.0R）｜成本未記錄｜持有 4 天"
    assert t["gross"] is None and t["cost_known"] is False


def test_old_trade_with_a_half_exit_gets_a_placeholder_line_for_the_unrecorded_price():
    t = statement.trade(old_closed(qty0=4, qty=2, half_done=True, pnl=1200, r=0.3, reason="跌破20日線", exit=1040.0), True)
    kinds = [(f["k"], f["q"], f["px"]) for f in t["fills"]]
    assert kinds == [("in", 4, 1000.0), ("half", 2, None), ("out", 2, 1040.0)]
    assert "+2R 先出一半 — @— ×2口" in statement.trade_text(t)


def test_summary_flags_unknown_costs_in_the_header():
    st = {"capital": 100_000.0, "equity": 39_500.0, "positions": [], "closed": [old_closed()], "plan": [], "start": "2026-12-01",
          "last_date": "2026-12-22"}
    out = statement.render(st, "AI")
    assert "，有些舊成交沒記成本" in out and "模擬帳 AI" not in out and "AI 模擬帳" in out


# ---------------------------------------------------------------- 4. 出口

def test_run_post_writes_the_statement_file_and_it_never_breaks_settlement(cfg, monkeypatch):
    from test_trade_paper_short import D
    df, index_df = bear_world(D + 1)
    post(df, index_df)
    path = statement.path_of("B")
    assert path.exists()
    body = path.read_text(encoding="utf-8")
    assert body.startswith("# 📒 成交明細｜模擬帳 B｜") and "【等開盤的計劃（模擬委託，還沒成交）】" in body and "放空｜跌破｜" in body
    df2, index2 = bear_world(D + 2)
    post(df2, index2)                                                              # 隔天放空成交
    body = path.read_text(encoding="utf-8")
    assert "【持倉】" in body and re.search(r"### 📌 小型台積（2330）放空｜跌破", body) and "放空 " in body

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(statement, "write", boom)
    df3, index3 = bear_world(D + 3)
    assert post(df3, index3)                                                       # 明細檔寫不出來，結算與推播照做
    assert paper.load()["last_date"] == f"{index3.index[-1]:%Y-%m-%d}"


def test_statement_command_parsing_does_not_swallow_trade_reports():
    assert real.parse("明細") == {"cmd": "statement", "which": ""}
    assert real.parse("明細 AI") == {"cmd": "statement", "which": "AI"}
    assert real.parse("明細ai") == {"cmd": "statement", "which": "AI"}
    assert real.parse("成交明細 全部") == {"cmd": "statement", "which": "全部"}
    assert real.parse("/statement b") == {"cmd": "statement", "which": "B"}
    assert real.parse("帳單") == {"cmd": "statement", "which": ""}
    fill = real.parse("亞泥 35.7 1口")
    assert fill and fill["cmd"] == "fill" and fill["query"] == "亞泥"
    assert real.parse("明細科技 12 1口")["cmd"] == "fill"                          # 公司名稱裡有「明細」不是指令
    assert real.parse("持倉") == {"cmd": "positions"}
    assert "明細" in real.HELP


def test_reply_defaults_to_b_and_adds_ai_when_the_ai_judge_is_on(cfg):
    st = short_trade_state()
    st["start"], st["last_date"] = "2026-12-18", "2026-12-20"
    empty_ai = {"capital": 100_000.0, "equity": 100_000.0, "positions": [], "closed": [], "plan": []}

    def loader(name):
        return st if name == "B" else empty_ai
    one = statement.reply("", loader)
    assert one.count("成交明細") == 1 and "模擬帳 B" in one and "AI" not in one.split("\n")[0]
    assert "🔗 完整明細：" in one and "statement_B.md" in one
    both = statement.reply("", loader, ai_on=True)
    assert "模擬帳 B" in both and "AI 模擬帳：還沒有任何成交" in both
    assert statement.reply("AI", loader).startswith("AI 模擬帳：還沒有任何成交")
    assert "模擬帳 B" in statement.reply("全部", loader) and "AI 模擬帳：還沒有任何成交" in statement.reply("all", loader)
    assert statement.reply("B", loader, ai_on=True).count("成交明細") == 1


def test_reply_shows_only_the_latest_trades_and_points_to_the_file(cfg):
    st = short_trade_state()
    base = st["closed"][0]
    st["closed"] = [{**base, "exit_date": f"2026-12-{20 + i:02d}"} for i in range(9)]
    out = statement.reply("", lambda n: st)
    assert out.count("放空｜跌破｜QSF 6 口") == statement.LAST_IN_REPLY
    assert f"最近 {statement.LAST_IN_REPLY} 筆；完整的在明細檔" in out
    assert re.search(rf"^{9}\. ", out, re.M) and not re.search(r"^3\. ", out, re.M)       # 編號是整體順序：新的在前（9、8…），最舊的 1、2、3 不在這裡
    full = statement.render(st, "B")
    assert re.search(r"^1\. ", full, re.M) and full.count("放空｜跌破｜QSF 6 口") == 9


def test_write_creates_the_directory_and_the_file(tmp_path):
    st = {"capital": 500_000.0, "equity": 500_000.0, "positions": [], "closed": [], "plan": [], "start": "2026-12-18", "last_date": None}
    p = statement.write("B", st, None, tmp_path / "x" / "statement_B.md")
    assert p.read_text(encoding="utf-8").startswith("# 📒 成交明細｜模擬帳 B｜2026-12-18 ～ —")
    assert "還沒有平倉的交易" in p.read_text(encoding="utf-8")

def test_long_positions_only_gain_the_fills_key_nothing_else_changed(cfg):
    """做多的持倉與已平倉紀錄：欄位和加成交明細之前完全一樣，只多一個 fills。"""
    from test_trade_paper_short import make_data, replay
    old_keys = {"code", "name", "setup", "contract", "mult", "qty", "qty0", "entry_date", "entry", "stop", "r0", "realized", "half_done",
                "days", "exit_next"}
    cfg["shorts"] = False
    data, fut, index_df = make_data(seed=11)
    st = paper.new_ledger("B")
    replay(data, fut, index_df, st)
    assert st["closed"]
    mid = paper.new_ledger("B")
    for n in range(150, 400, 7):                                                    # 找一天帳上正好有持倉
        mid = paper.new_ledger("B")
        replay(data, fut, index_df.iloc[:n], mid)
        if mid["positions"]:
            break
    assert mid["positions"]
    for x in mid["positions"]:
        assert set(x) == old_keys | {"fills"}
    for x in st["closed"]:
        assert set(x) == old_keys | {"fills", "exit_date", "exit", "pnl", "r", "reason"}
        kinds = [f["k"] for f in x["fills"]]
        assert kinds[0] == "in" and kinds[-1] == "out" and kinds.count("in") == 1 and kinds.count("out") == 1 and kinds.count("half") <= 1
        assert sum(f["q"] for f in x["fills"] if f["k"] in ("half", "out")) == x["qty0"]                  # 出場的口數加起來等於進場口數
        assert x["fills"][0]["q"] == x["qty0"]
