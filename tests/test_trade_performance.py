"""績效總覽（trade/performance.py、「績效」指令、盤後績效檔）。

合成資料、數字全部在測試裡用獨立算法手算（statistics、加減乘除）對照，不是拿程式輸出當答案：
平均 R 與標準誤、勝率、獲利因子、最大回撤（已平倉損益曲線）、多空／型態／出場原因分組、AI 對 B 的差與誤差範圍、
樣本不夠時一律說「還不能下結論」。接線：指令解析、cli 指令處理、盤後寫檔、設定開關、檔案路徑不碰真的 state/。
"""
from __future__ import annotations

import logging
import math
import statistics

import pytest

from market_intel import cli, config, notify, research
from market_intel.trade import paper, performance, real, review

P = paper.PARAMS


def rec(pnl: float, r: float, day: int, **kw) -> dict:
    """一筆平倉記錄（模擬帳格式）：r 直接給；出場日 2026-12-<day>，讓排序有依據。"""
    base = {"code": "1477", "name": "聚陽", "contract": "KSF", "mult": 100, "qty": 0, "qty0": 2, "entry": 100.0, "stop": 95.0, "r0": 5.0,
            "entry_date": "2026-11-20", "exit_date": f"2026-12-{day:02d}", "exit": 100.0, "pnl": pnl, "r": r, "half_done": False,
            "days": 3, "realized": pnl, "setup": "突破", "reason": "停損"}
    return {**base, **kw}


def ledger(closed_=(), capital: float = 100_000.0, positions=(), plan=(), equity: float | None = None, sim: bool = False) -> dict:
    """sim＝True：純模擬帳（有 sim 標記；沒標的舊 10 萬帳第一次載入會被轉成新的 50 萬帳，平倉記錄不帶過去）。"""
    cap = float(capital)
    return {"capital": cap, "equity": cap + sum(x["pnl"] for x in closed_) if equity is None else equity, "positions": list(positions),
            "closed": list(closed_), "plan": list(plan), "start": "2026-11-20", "last_date": "2026-12-24", **({"sim": True} if sim else {})}


# A 組：10 筆，R ＝ +3、-1、-1、+2、-1、-1、+4、-1、-1、+1（獨立手算：平均 0.4、獲利因子 10000/6000）
A_PNL = [3000, -1000, -1000, 2000, -1000, -1000, 4000, -1000, -1000, 1000]
A_R = [3.0, -1.0, -1.0, 2.0, -1.0, -1.0, 4.0, -1.0, -1.0, 1.0]


def a_rows(**kw) -> list[dict]:
    return [rec(p, r, i + 1, **kw) for i, (p, r) in enumerate(zip(A_PNL, A_R))]


# ---------------------------------------------------------------- 1. 數字（獨立手算對照）

def test_summary_numbers_match_a_hand_calculation():
    rows = performance.rows_of(ledger(a_rows()), "B")
    sm = performance.summarize(rows, 100_000.0)
    assert sm["n"] == 10 and sm["wins"] == 4 and sm["win_rate"] == pytest.approx(0.4)
    assert sm["avg_r"] == pytest.approx(statistics.fmean(A_R)) == pytest.approx(0.4)
    assert sm["se_r"] == pytest.approx(statistics.stdev(A_R) / math.sqrt(10)) == pytest.approx(0.61824, abs=1e-4)
    assert sm["profit_factor"] == pytest.approx(10000 / 6000)
    assert sm["avg_win"] == pytest.approx(2500) and sm["avg_loss"] == pytest.approx(-1000)
    assert sm["expectancy"] == pytest.approx(400) and sm["total_pnl"] == pytest.approx(4000)
    assert sm["best"] == 4000 and sm["worst"] == -1000


def test_max_drawdown_follows_the_closed_pnl_curve_in_exit_order():
    """權益曲線 100000→103000→102000→101000→103000→102000→101000→105000→104000→103000→104000：
    最深一段從高點 103000 回落到 101000＝−2000（−2000/103000）。"""
    sm = performance.summarize(performance.rows_of(ledger(a_rows()), "B"), 100_000.0)
    assert sm["max_dd"] == pytest.approx(-2000) and sm["max_dd_pct"] == pytest.approx(-2000 / 103000)
    assert performance.summarize(performance.rows_of(ledger(a_rows()), "B"))["max_dd_pct"] is None          # 沒給本金就不算比例


def test_a_losing_start_is_a_drawdown_from_the_starting_capital():
    """第一筆就賠：回撤要從起始本金算（100,000 → 97,000＝−3,000），不是從第一筆之後的 97,000 起算。"""
    sm = performance.summarize(performance.rows_of(ledger([rec(-3000, -1.0, 1), rec(1000, 0.5, 2)]), "B"), 100_000.0)
    assert sm["max_dd"] == pytest.approx(-3000) and sm["max_dd_pct"] == pytest.approx(-0.03)


def test_rows_are_ordered_by_exit_date_not_by_record_order():
    shuffled = list(reversed(a_rows()))
    assert [r["exit_date"] for r in performance.rows_of(ledger(shuffled), "B")] == [f"2026-12-{d:02d}" for d in range(1, 11)]
    assert performance.summarize(performance.rows_of(ledger(shuffled), "B"), 100_000.0)["max_dd"] == pytest.approx(-2000)


def test_all_wins_has_no_loss_instead_of_a_division_error():
    sm = performance.summarize(performance.rows_of(ledger([rec(500, 1.0, 1), rec(700, 1.4, 2)]), "B"))
    assert sm["profit_factor"] is None and sm["no_loss"] is True and sm["avg_loss"] is None and sm["win_rate"] == 1.0
    assert "沒有虧損" in performance._pf(sm)


def test_a_break_even_trade_counts_as_a_loss_like_the_review_stats_do():
    """和 review.stats 同一個慣例：損益 > 0 才算賺，剛好 0 算沒賺到（勝率不灌水）。"""
    rows = performance.rows_of(ledger([rec(1000, 1.0, 1), rec(0, 0.0, 2), rec(-500, -1.0, 3)]), "B")
    sm = performance.summarize(rows)
    assert sm["wins"] == 1 and sm["win_rate"] == pytest.approx(1 / 3) and sm["avg_loss"] == pytest.approx(-250)
    assert sm["profit_factor"] == pytest.approx(1000 / 500)
    rs = review.stats(rows)
    assert rs["wins"] == sm["wins"] and rs["profit_factor"] == pytest.approx(sm["profit_factor"])


def test_a_single_trade_has_no_standard_error():
    sm = performance.summarize(performance.rows_of(ledger([rec(500, 1.0, 1)]), "B"))
    assert sm["n"] == 1 and sm["avg_r"] == 1.0 and sm["se_r"] is None and performance.interval(sm) is None
    assert "算不出誤差範圍" in performance.verdict(sm, 30)


def test_empty_account_summary():
    assert performance.summarize([]) == {"n": 0}
    assert "還沒有平倉紀錄" in performance.verdict({"n": 0})


def test_trades_without_an_r_value_still_count_for_pnl_but_not_for_the_average_r():
    rows = performance.rows_of(ledger([rec(1000, 1.0, 1), {**rec(-500, 0, 2), "r": None, "r0": 0.0}]), "B")
    sm = performance.summarize(rows)
    assert sm["n"] == 2 and sm["r_n"] == 1 and sm["avg_r"] == 1.0 and sm["total_pnl"] == 500


# ---------------------------------------------------------------- 2. 分組：多空、型態、出場原因

def test_groups_split_long_and_short_setups_and_exit_reasons():
    rows = performance.rows_of(ledger([
        rec(1000, 1.0, 1, setup="突破", reason="停利"),
        rec(-500, -1.0, 2, setup="拉回", reason="停損"),
        rec(800, 1.6, 3, setup="跌破", reason="跌破20日線", side=-1),
        rec(-400, -1.0, 4, setup="反彈", reason="停損", side=-1),
        rec(-300, -0.6, 5, setup="跌破", reason="時間停損", side=-1),
        rec(200, 0.4, 6, setup="", reason="停利"),
    ]), "AI")
    side = dict(performance.grouped(rows, performance.side_of))
    assert side["放空"]["n"] == 3 and side["放空"]["total_pnl"] == pytest.approx(100) and side["做多"]["n"] == 3 and side["做多"]["total_pnl"] == pytest.approx(700)
    assert side["放空"]["avg_r"] == pytest.approx((1.6 - 1.0 - 0.6) / 3)
    setups = dict(performance.grouped(rows, lambda r: r.get("setup") or "未標"))
    assert setups["跌破"]["n"] == 2 and setups["未標"]["n"] == 1 and set(setups) == {"突破", "拉回", "跌破", "反彈", "未標"}
    reasons = dict(performance.grouped(rows, lambda r: r["reason"]))
    assert reasons["停損"]["n"] == 2 and reasons["停利"]["total_pnl"] == pytest.approx(1200)
    ordered = [k for k, _ in performance.grouped(rows, performance.side_of)]
    assert ordered == ["做多", "放空"] or ordered == ["放空", "做多"]
    assert performance.grouped(rows, lambda r: r["reason"])[0][1]["n"] >= performance.grouped(rows, lambda r: r["reason"])[-1][1]["n"]   # 筆數多的在前


def test_a_real_account_trade_without_side_or_setup_counts_as_long_and_unlabelled():
    x = {k: v for k, v in rec(1000, 2.0, 1).items() if k not in ("side", "setup", "reason", "r")}
    rows = performance.rows_of(ledger([x]), "real")
    assert performance.side_of(rows[0]) == "做多" and rows[0]["setup"] == "" and rows[0]["r"] == pytest.approx(1000 / (5.0 * 100 * 2))


# ---------------------------------------------------------------- 3. 判定：樣本不夠不下結論

def _sm(rs: list[float]) -> dict:
    return performance.summarize([{"pnl": r * 1000, "r": r, "reason": "停利"} for r in rs])


def test_verdict_refuses_to_conclude_on_a_small_sample_even_when_it_looks_great():
    sm = _sm([1.0, 1.2, 1.1, 0.9, 1.3] * 4)                          # 20 筆全是賺的，誤差範圍遠大於 0
    assert sm["n"] == 20 and performance.interval(sm)[0] > 0
    v = performance.verdict(sm, 30)
    assert "還不能下結論" in v and "20 筆" in v and "不到 30 筆" in v
    assert "明顯大於 0" in performance.verdict(sm, 20)             # 同樣的數字，樣本門檻到了才會下判斷


def test_verdict_three_outcomes_once_the_sample_is_big_enough():
    up, down, flat = _sm([1.0, 1.2] * 20), _sm([-1.0, -1.2] * 20), _sm([2.0, -2.0] * 20)
    assert "明顯大於 0" in performance.verdict(up, 30)
    assert "明顯小於 0" in performance.verdict(down, 30)
    assert "看不出平均 R 和 0 有差別" in performance.verdict(flat, 30)
    lo, hi = performance.interval(up)
    assert lo == pytest.approx(1.1 - 2 * statistics.stdev([1.0, 1.2] * 20) / math.sqrt(40)) and hi > lo > 0
    assert f"{up['avg_r']:+.2f}" in performance.verdict(up, 30)


def test_threshold_comes_from_the_settings(monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"trade_performance": {"min_trades": 8}})
    assert performance.settings()["min_trades"] == 8
    assert "不到 8 筆" in performance.verdict(_sm([1.0, 1.2, 1.1, 0.9, 1.3, 1.0]))
    assert "明顯大於 0" in performance.verdict(_sm([1.0, 1.2, 1.1, 0.9, 1.3, 1.0, 1.1, 1.2]))


# ---------------------------------------------------------------- 4. AI 對 B

def test_compare_reports_the_difference_with_its_error_band():
    ai_r, b_r = [1.0, 2.0, -1.0, 3.0] * 10, [0.5, -1.0, 1.0, -0.5] * 10
    ai, b = _sm(ai_r), _sm(b_r)
    diff = statistics.fmean(ai_r) - statistics.fmean(b_r)
    se = math.sqrt((statistics.stdev(ai_r) ** 2) / 40 + (statistics.stdev(b_r) ** 2) / 40)
    out = performance.compare(ai, b, 30)
    assert f"{diff:+.2f}" in out and f"{diff - 2 * se:+.2f}～{diff + 2 * se:+.2f}" in out and "AI 40 筆、B 40 筆" in out
    assert out.endswith("AI 明顯比較好") == (diff - 2 * se > 0)


def test_compare_says_not_enough_when_either_side_is_small_or_empty():
    big, small = _sm([1.0, 2.0, -1.0, 3.0] * 10), _sm([0.5, -1.0, 1.0, -0.5])
    assert performance.compare(big, small, 30).endswith("樣本不夠，還不能說誰比較好")
    assert "還沒有平倉紀錄" in performance.compare({"n": 0}, big, 30) and "還沒有平倉紀錄" in performance.compare(big, {"n": 0}, 30)
    assert "算不出誤差範圍" in performance.compare(_sm([1.0]), big, 30)


def test_compare_calls_a_wash_a_wash():
    a, b = _sm([1.0, -1.0] * 20), _sm([1.2, -0.8] * 20)
    assert performance.compare(a, b, 30).endswith("看不出差別")


# ---------------------------------------------------------------- 5. 文字

def test_render_lists_each_account_and_the_honest_footer():
    accts = [("real", "實單（你回報的成交）", ledger()), ("B", "模擬帳 B", ledger(a_rows(), 500_000.0)), ("AI", "AI 模擬帳", ledger(a_rows()[:3], 500_000.0))]
    out = performance.render(accts)
    assert out.startswith("📊 績效總覽（") and "【實單（你回報的成交）】" in out and "【模擬帳 B】" in out and "【AI 模擬帳】" in out
    assert "還沒有平倉紀錄" in out.split("【模擬帳 B】")[0]                                                 # 實單沒有平倉
    b = out.split("【模擬帳 B】")[1].split("【AI 模擬帳】")[0]
    assert "勝率 40%（4 勝 6 敗）" in b and "平均 R +0.40 ± 1.24" in b and "獲利因子 1.67" in b
    assert "平均賺 +2,500／平均賠 -1,000" in b and "每筆平均 +400" in b and "累計損益 +4,000" in b and "最大回撤 -2,000（-0.4%）" in b
    assert "多空：做多 10 筆（+4,000、平均 R +0.40）" in b and "型態：突破 10 筆" in b and "出場：停損 10 筆" in b
    assert "判定：樣本 10 筆，不到 30 筆，還不能下結論" in b
    assert "AI 對 B" in out and "AI 比 B 每筆平均 R" in out
    assert out.rstrip().endswith("筆數少時數字大起大落是正常的。") and "樣本不到 30 筆不下結論" in out


def test_render_shows_open_positions_and_the_waiting_plan_without_counting_them_as_results():
    pos = [{"code": "2330", "qty": 2}, {"code": "2317", "qty": 0}]                  # qty 0＝已出完、不算持倉
    out = performance.render([("B", "模擬帳 B", ledger(a_rows(), 500_000.0, positions=pos, plan=[{"code": "2376"}, {"code": "9904"}]))])
    assert "已平倉 10 筆、持倉 1 檔、等開盤 2 檔" in out and "AI 對 B" not in out


def test_short_trades_appear_in_their_own_line():
    rows = [rec(800, 1.6, 1, side=-1, setup="跌破", reason="停利"), rec(-400, -1.0, 2, side=-1, setup="反彈"), rec(300, 0.5, 3)]
    out = performance.render([("AI", "AI 模擬帳", ledger(rows, 500_000.0))])
    assert "多空：放空 2 筆（+400、平均 R +0.30）、做多 1 筆（+300、平均 R +0.50）" in out
    assert "型態：" in out and "跌破 1 筆" in out and "反彈 1 筆" in out and "突破 1 筆" in out


def test_markdown_version_has_headings_and_is_the_same_numbers():
    accts = [("B", "模擬帳 B", ledger(a_rows(), 500_000.0))]
    md, plain = performance.render(accts, md=True), performance.render(accts)
    assert md.startswith("# 📊 績效總覽") and "### 模擬帳 B" in md and "【" not in md
    assert "勝率 40%（4 勝 6 敗）" in md and "勝率 40%（4 勝 6 敗）" in plain


def test_reply_fits_in_one_telegram_message_even_with_many_groups():
    many = [rec(100 * (i % 7 - 3), (i % 7 - 3) / 2, 1 + i % 28, setup=f"型態{i % 9}", reason=f"原因{i % 11}", side=-1 if i % 3 else 1) for i in range(300)]
    accts = [("real", "實單（你回報的成交）", ledger(many)), ("B", "模擬帳 B", ledger(many, 500_000.0)), ("AI", "AI 模擬帳", ledger(many, 500_000.0))]
    out = performance.reply(accts=accts)
    assert len(out) < 3800 and "…另 " in out                                         # 分組最多列 6 種，其餘用「另 N 種」帶過


# ---------------------------------------------------------------- 6. 要列哪些帳

def test_ai_account_is_listed_only_when_the_ai_judge_is_on_or_it_has_records():
    empty = ledger()
    assert [k for k, _, _ in performance.accounts(ledger(), ledger(), empty, ai_on=False)] == ["real", "B"]
    assert [k for k, _, _ in performance.accounts(ledger(), ledger(), empty, ai_on=True)] == ["real", "B", "AI"]
    used = ledger(a_rows()[:2])
    assert [k for k, _, _ in performance.accounts(ledger(), ledger(), used, ai_on=False)] == ["real", "B", "AI"]


def test_strong_trader_account_is_listed_only_when_enabled_or_it_has_records():
    empty, used = ledger(), ledger(a_rows()[:2], 500_000.0)
    keys = lambda **kw: [k for k, _, _ in performance.accounts(ledger(), ledger(), empty, ai_on=False, **kw)]   # noqa: E731
    assert keys(s_st=empty, s_on=False) == ["real", "B"]
    assert keys(s_st=empty, s_on=True) == ["real", "B", "S"]
    assert keys(s_st=used, s_on=False) == ["real", "B", "S"]                      # 關掉了但有紀錄：成績還是要看得到
    both = [k for k, _, t in performance.accounts(ledger(), ledger(), used, ai_on=False, s_st=used, s_on=True)]
    assert both == ["real", "B", "AI", "S"]
    title = {k: t for k, t, _ in performance.accounts(ledger(), ledger(), empty, ai_on=False, s_st=used, s_on=True)}
    assert title["S"] == "強勢股交易員 S"


def test_strong_trader_default_follows_the_setting_and_the_saved_file(monkeypatch):
    from market_intel.trade import strong
    monkeypatch.setattr(strong, "enabled", lambda: True)
    assert [k for k, _, _ in performance.accounts(ledger(), ledger(), ledger(), ai_on=False)][-1] == "S"
    monkeypatch.setattr(strong, "enabled", lambda: False)
    assert [k for k, _, _ in performance.accounts(ledger(), ledger(), ledger(), ai_on=False)] == ["real", "B"]
    paper.save(ledger(a_rows()[:3], 500_000.0, sim=True), "S")
    assert [k for k, _, _ in performance.accounts(ledger(), ledger(), ledger(), ai_on=False)] == ["real", "B", "S"]


def test_compare_names_the_two_accounts_it_compares():
    s_r, b_r = [1.0, 2.0, -1.0, 3.0] * 10, [0.5, -1.0, 1.0, -0.5] * 10
    out = performance.compare(_sm(s_r), _sm(b_r), 30, "S", "B")
    assert out.startswith("S 比 B 每筆平均 R") and "S 40 筆、B 40 筆" in out and "AI" not in out
    assert out.endswith("S 明顯比較好") == (out.count("明顯比較好") == 1)
    assert performance.compare({"n": 0}, _sm(b_r), 30, "S", "B") == "S 帳或 B 帳還沒有平倉紀錄，沒辦法比"
    assert performance.compare(_sm([1.0]), _sm(b_r), 30, "S", "B").startswith("S 1 筆、B 40 筆")
    assert performance.compare(_sm([1.0, -1.0] * 20), _sm([1.2, -0.8] * 20), 30, "S", "B").endswith("看不出差別")
    assert performance.compare(_sm([-2.0, 0.0] * 20), _sm([2.0, 1.0] * 20), 30, "S", "B").endswith("S 明顯比較差")


def test_render_compares_the_strong_trader_with_b_only_when_both_have_records():
    s_rows = [rec(100 * (i % 5 - 1), (i % 5 - 1) / 1.0, 1 + i % 28) for i in range(12)]
    accts = [("B", "模擬帳 B", ledger(a_rows(), 500_000.0)), ("S", "強勢股交易員 S", ledger(s_rows, 500_000.0))]
    out = performance.render(accts)
    assert "【強勢股交易員 S】" in out and "S 對 B（同樣的 50 萬純模擬、同樣的成本" in out and "S 比 B 每筆平均 R" in out
    assert "AI 對 B" not in out
    assert "### S 對 B" in performance.render(accts, md=True)
    only_s = performance.render([("S", "強勢股交易員 S", ledger(s_rows, 500_000.0))])
    assert "S 對 B" not in only_s and "【強勢股交易員 S】" in only_s
    with_ai = performance.render(accts + [("AI", "AI 模擬帳", ledger(a_rows()[:4], 500_000.0))])
    assert "AI 對 B" in with_ai and "S 對 B" in with_ai


def test_accounts_read_the_saved_ledgers_by_default(monkeypatch):
    paper.save(ledger(a_rows(), 500_000.0, sim=True), "B")
    paper.save(ledger(a_rows()[:4], 500_000.0, sim=True), "AI")
    accts = performance.accounts(ai_on=True)
    assert [k for k, _, _ in accts] == ["real", "B", "AI"] and len(accts[1][2]["closed"]) == 10 and len(accts[2][2]["closed"]) == 4
    assert accts[0][2]["closed"] == []                                              # 實單帳沒有檔：全新的空帳，不報錯


# ---------------------------------------------------------------- 7. 檔案：盤後寫、可關閉、失敗不拖累

def test_write_creates_the_markdown_file_and_overwrites_it(tmp_path):
    path = tmp_path / "sub" / "performance.md"
    accts = [("B", "模擬帳 B", ledger(a_rows(), 500_000.0))]
    assert performance.write(path, accts=accts) == path
    first = path.read_text(encoding="utf-8")
    assert first.startswith("# 📊 績效總覽") and first.endswith("\n") and "累計損益 +4,000" in first
    performance.write(path, accts=[("B", "模擬帳 B", ledger(a_rows()[:2], 500_000.0))])
    assert "累計損益 +2,000" in path.read_text(encoding="utf-8") and "累計損益 +4,000" not in path.read_text(encoding="utf-8")


def test_write_defaults_to_the_guarded_state_path_and_never_the_real_one(tmp_path):
    assert performance.PATH != performance.ROOT / "state" / "trade" / "performance.md"      # conftest 已導到暫存資料夾
    assert performance.write(accts=[("B", "模擬帳 B", ledger())]) == performance.PATH and performance.PATH.exists()


def test_disabled_writes_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "settings", lambda: {"trade_performance": {"enabled": False}})
    assert performance.enabled() is False and performance.write(tmp_path / "p.md", accts=[]) is None and not (tmp_path / "p.md").exists()


def test_a_write_failure_only_warns(tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert performance.write(blocker / "performance.md", accts=[("B", "模擬帳 B", ledger())]) is None
    assert "績效總覽寫入失敗" in caplog.text


# ---------------------------------------------------------------- 8. 指令與盤後接線

@pytest.mark.parametrize("text", ["績效", "績效總覽", "績效報告", "成績", "成績單", "/績效", " 績效 ", "performance", "/Performance"])
def test_command_parsing(text):
    assert real.parse(text) == {"cmd": "performance"}


def test_command_parsing_does_not_swallow_trade_reports_or_other_commands():
    assert real.parse("績效科技 50 1口")["cmd"] == "fill"                                # 公司名稱裡有「績效」不是指令
    assert real.parse("績效 國巨") is None or real.parse("績效 國巨").get("cmd") != "performance"
    assert real.parse("明細") == {"cmd": "statement", "which": ""} and real.parse("持倉") == {"cmd": "positions"}
    assert "績效" in real.HELP


def _wire_commands(monkeypatch, texts, sent):
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "1:x")
    monkeypatch.setattr(cli.notify, "owner_chat", lambda ch: "9")
    monkeypatch.setattr(research, "load_offset", lambda tok: None)
    monkeypatch.setattr(research, "save_offset", lambda tok, off: None)
    monkeypatch.setattr(cli.notify, "get_updates", lambda ch, off: [{"update_id": i, "message": {"chat": {"id": 9}, "text": t}} for i, t in enumerate(texts, 1)])
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market", **k: sent.append((channel, text)))
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})


def test_telegram_command_replies_with_the_overview_and_changes_no_file(monkeypatch):
    paper.save(ledger(a_rows(), 500_000.0, sim=True), "B")
    real.save(ledger(a_rows()[:2]))
    before = {p: p.read_bytes() for p in (paper._path("B"), real.STATE)}
    sent: list = []
    _wire_commands(monkeypatch, ["績效"], sent)
    cli._trade_commands()
    assert len(sent) == 1 and sent[0][0] == "trade" and sent[0][1].startswith("📊 績效總覽")
    assert "【實單（你回報的成交）】" in sent[0][1] and "【模擬帳 B】" in sent[0][1] and "累計損益 +4,000" in sent[0][1]
    assert {p: p.read_bytes() for p in before} == before                           # 只讀：兩個帳的檔案位元組完全沒變


def test_telegram_command_when_disabled_or_broken_still_answers(monkeypatch):
    sent: list = []
    _wire_commands(monkeypatch, ["績效"], sent)
    monkeypatch.setattr(config, "settings", lambda: {"trade_performance": {"enabled": False}})
    cli._trade_commands()
    assert sent[-1][1] == "績效總覽目前關閉（設定 trade_performance.enabled）"
    monkeypatch.setattr(config, "settings", lambda: {})
    monkeypatch.setattr(performance, "accounts", lambda **k: (_ for _ in ()).throw(OSError("壞檔")))
    cli._trade_commands()
    assert "暫時算不出來" in sent[-1][1]


def test_post_close_file_helper_writes_the_file_and_swallows_failures(monkeypatch, caplog):
    paper.save(ledger(a_rows(), 500_000.0, sim=True), "B")
    cli._trade_performance_file(ledger(a_rows()[:3]))
    text = performance.PATH.read_text(encoding="utf-8")
    assert text.startswith("# 📊 績效總覽") and "### 模擬帳 B" in text and "### 實單（你回報的成交）" in text
    monkeypatch.setattr(performance, "accounts", lambda **k: (_ for _ in ()).throw(ValueError("壞資料")))
    with caplog.at_level(logging.WARNING):
        cli._trade_performance_file(None)                                           # 不丟例外
    assert "績效檔寫入失敗" in caplog.text


def test_shipped_settings_have_the_block_and_defaults_match():
    import yaml
    from pathlib import Path
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "settings.yaml").read_text(encoding="utf-8"))
    assert cfg["trade_performance"] == {"enabled": True, "min_trades": 30} == performance.DEFAULTS
