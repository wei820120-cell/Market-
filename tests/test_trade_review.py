"""每天賺賠逐筆檢討（trade/review.py）。

全部用合成資料、數字都能手算：驗證的是「程式算出來的檢討」——R、出場原因、持有期間最高／最深、抓到幾成漲幅、
有沒有照計劃、當日損益（和前一次快照比）、累計成績、不漏列也不重複列平倉。
Claude 寫的文字檢討（盤後決策檔 review 欄 → 隔天盤前結論）與盤後報告的接線在 test_trade_ai.py。
存檔路徑由 conftest 的 autouse fixture 導到暫存資料夾。"""
from __future__ import annotations

import json

import pandas as pd
import pytest

from market_intel import config
from market_intel.trade import paper, review

P = paper.PARAMS


def frame(rows: list[tuple], start: str = "2026-12-01") -> pd.DataFrame:
    """rows＝[(開, 高, 低, 收)…]，從 start 起連續的營業日。2026-12-01 是週二。"""
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=pd.bdate_range(start=start, periods=len(rows)))
    df["volume"] = 1e6
    return df


def closed(**kw) -> dict:
    """一筆平倉記錄：成本 100、停損 95（1R＝5 點）、2 口（每點 100 元）→ 1R＝1,000 元。"""
    base = {"code": "1477", "name": "聚陽", "contract": "KSF", "mult": 100, "qty": 0, "qty0": 2, "entry": 100.0, "stop": 95.0, "r0": 5.0,
            "entry_date": "2026-12-01", "exit_date": "2026-12-07", "exit": 108.0, "pnl": 1500, "half_done": False, "days": 3,
            "realized": 1500.0}
    return {**base, **kw}


def real_state(equity: float = 100000.0, positions=None, closed_=None) -> dict:
    return {"capital": 100000, "equity": equity, "positions": positions or [], "closed": closed_ or []}


# 持有 5 個交易日（12/01～12/07）：最高 110（+2.0R）、最低 98（−0.4R）
BARS_UP = [(100, 102, 98, 101), (101, 104, 99, 103), (103, 110, 101, 109), (109, 109, 105, 106), (106, 108, 104, 108)]


# ---------------------------------------------------------------- 單筆：出場原因與 R

@pytest.mark.parametrize("kw,want", [
    ({"reason": "跌破20日線"}, "跌破20日線"),             # 模擬帳結算時記下的原因直接用
    ({"exit": 95.4}, "停損"),                            # 停損價 95 ＋ 0.1R（0.5）以內
    ({"exit": 90.0}, "停損"),                            # 跳空更差也是停損
    ({"half_done": True, "exit": 100.6}, "保本出場"),     # +2R 先出一半之後，剩下的出在成本附近
    ({"exit": 100.6}, "自行出場"),                        # 沒出過一半、只是剛好出在成本附近：不叫保本出場（保本是 +2R 之後才有的）
    ({"exit": 109.6}, "停利"),                           # 到 +2R（100 ＋ 10 的 95%＝109.5）
    ({"exit": 103.0}, "自行出場"),
    ({"r0": 0.0}, "出場"),                               # 資料不全：不亂猜
])
def test_exit_reason(kw, want):
    assert review.exit_reason(closed(**kw), P) == want


def test_r_multiple_uses_recorded_value_or_recomputes_from_pnl():
    assert review.r_multiple(closed(r=1.23)) == 1.23
    assert review.r_multiple(closed()) == 1.5                         # 1,500 ÷（5 點 × 100 × 2 口）
    assert review.r_multiple(closed(qty0=None)) is None               # 舊記錄沒有原始口數：算不出就不顯示
    assert review.r_multiple(closed(r0=0)) is None


def test_closed_row_extremes_capture_and_days():
    r = review.closed_row(closed(), frame(BARS_UP), P, "real")
    assert (r["mfe_r"], r["mae_r"], r["days"]) == (2.0, -0.4, 5)
    assert r["capture"] == 0.75 and r["r"] == 1.5 and r["reason"] == "自行出場"     # 每口平均賺 7.5 點 ÷ 最高點漲幅 10 點
    assert r["label"] == "小型聚陽" and r["stop0"] == 95.0 and r["target"] == 110.0 and r["flags"] == []


def test_closed_row_hides_implausible_capture():
    d = frame(BARS_UP)
    assert "capture" not in review.closed_row(closed(pnl=5000, exit=125.0), d, P, "real")      # 回報的價位在 K 棒範圍外（可能打錯價）：不顯示
    r = review.closed_row(closed(pnl=2050), d, P, "real")                                       # 10.25 ÷ 10 ＝ 102.5%：容許一點誤差，最多顯示 100%
    assert r["capture"] == 1.0
    assert "capture" not in review.closed_row(closed(pnl=-300, exit=98.5), d, P, "real")        # 虧損單沒有「抓到幾成」


def test_closed_row_flags_stop_not_executed_only_for_real():
    # 停損價 95：12/03 盤中就碰到（最低 94.5），一路拖到 12/07 才以 92 出場
    d = frame([(100, 101, 94, 100), (100, 101, 99, 100), (99, 100, 94.5, 96), (96, 97, 90, 92), (92, 93, 91, 92)])
    x = closed(exit=92.0, pnl=-800)
    real_flags = review.closed_row(x, d, P, "real")["flags"]
    assert any("12/03 盤中就碰到停損價 95.00（最低 94.50）" in f and "12/07 才出場" in f for f in real_flags)
    assert any("比停損價 95.00 差 -0.6R" in f for f in real_flags)              # 出場價比停損價差 3 點＝0.6R
    ai_flags = review.closed_row(x, d, P, "ai")["flags"]
    assert len(ai_flags) == 1 and "差 -0.6R" in ai_flags[0]                      # 模擬帳照規則出場，沒有「停損沒執行」；跳空滑價兩邊都會標


def test_closed_row_stop_check_ignores_entry_day_and_exit_day():
    d = frame([(100, 101, 94, 100), (100, 101, 99, 100), (99, 100, 98, 99), (99, 100, 98, 99), (99, 100, 94, 95)])
    r = review.closed_row(closed(exit=95.0, pnl=-500), d, P, "real")
    assert r["reason"] == "停損" and r["flags"] == []                            # 進場日（可能早於成交）、出場日（可能就是出場那天）的低點不算


def test_closed_row_flags_early_loss_cut_for_real_only():
    r = review.closed_row(closed(exit=97.0, pnl=-600), None, P, "real")
    assert r["reason"] == "自行出場" and any("還沒碰到停損價 95.00 就先出場" in f for f in r["flags"])
    assert review.closed_row(closed(exit=97.0, pnl=-600), None, P, "ai")["flags"] == []


def test_closed_row_without_bars_still_gives_the_basics():
    r = review.closed_row(closed(), None, P, "real")
    assert "mfe_r" not in r and "capture" not in r and r["pnl"] == 1500 and r["days"] == 3 and r["flags"] == []


# ---------------------------------------------------------------- 持倉

def _open_pos(**kw) -> dict:
    base = {"code": "1477", "name": "聚陽", "contract": "KSF", "mult": 100, "qty": 2, "qty0": 2, "entry": 98.0, "stop": 93.0, "r0": 5.0,
            "entry_date": "2026-12-08", "days": 2, "half_done": False, "realized": 0.0}
    return {**base, **kw}


def test_open_row_today_pnl_and_distance_to_stop_and_target():
    d = frame([(98, 99, 97, 98), (98, 101, 98, 100), (100, 104, 99, 103)], start="2026-12-08")      # 12/08～12/10
    day = pd.Timestamp("2026-12-10")
    r = review.open_row(_open_pos(), d, day, P, "real")
    assert r["close"] == 103.0 and r["today_pnl"] == 600 and r["unreal"] == 1000 and r["r_now"] == 1.0   # 今天 (103−100)×100×2
    assert r["to_stop_r"] == 2.0 and r["to_target_r"] == 1.0 and r["target"] == 108.0
    today_entry = review.open_row(_open_pos(entry_date="2026-12-10", entry=101.0, stop=96.0), d, day, P, "real")
    assert today_entry["today_pnl"] == 400 == today_entry["unreal"]                                 # 今天才進場：從成本算，不是從昨天收盤算
    half = review.open_row(_open_pos(half_done=True, stop=98.0), d, day, P, "real")
    assert half["to_target_r"] is None and half["to_stop_r"] == 1.0                                 # 已經出過一半：不再有 +2R 目標，停損在成本
    assert "today_pnl" not in review.open_row(_open_pos(), None, day, P, "real")                    # 沒有今天的 K 棒：不亂算


# ---------------------------------------------------------------- 累計成績

def test_stats_scoreboard():
    rows = [review.closed_row(closed(pnl=v, reason=why), None, P, "real")
            for v, why in [(1500, "停利"), (-500, "停損"), (800, "停利"), (-500, "停損"), (-500, "停損")]]
    s = review.stats(rows)
    assert (s["n"], s["wins"], s["win_rate"]) == (5, 2, 0.4)
    assert s["avg_win_r"] == pytest.approx(1.15) and s["avg_loss_r"] == pytest.approx(-0.5) and s["expectancy_r"] == pytest.approx(0.16)
    assert s["profit_factor"] == pytest.approx(1.53) and not s["no_loss"]                           # 賺 2,300 ÷ 賠 1,500
    assert (s["total_pnl"], s["best"], s["worst"], s["streak"]) == (800, 1500, -500, -2)            # 目前連敗 2 筆
    assert list(s["by_reason"].items()) == [("停損", {"n": 3, "pnl": -1500}), ("停利", {"n": 2, "pnl": 2300})]


def test_stats_edge_cases():
    assert review.stats([]) == {"n": 0}
    win = review.closed_row(closed(pnl=500), None, P, "real")
    s = review.stats([win])
    assert s["profit_factor"] is None and s["no_loss"] is True and s["streak"] == 1                 # 沒有虧損單：獲利因子不是數字
    no_qty = review.closed_row(closed(qty0=None), None, P, "real")
    s = review.stats([no_qty])
    assert s["n"] == 1 and s["expectancy_r"] is None and s["avg_win_r"] is None                    # 舊記錄沒口數：R 相關欄位留空，其他照算
    mixed = [review.closed_row(closed(pnl=v), None, P, "real") for v in (-500, 100, 200)]
    assert review.stats(mixed)["streak"] == 2


def test_max_drawdown():
    dd, pct = review.max_drawdown([100, 120, 90, 110, 80, 130])
    assert dd == -40 and pct == pytest.approx(-40 / 120)                                            # 高點 120 → 低點 80
    assert review.max_drawdown([]) == (0.0, 0.0) and review.max_drawdown([1, 2, 3]) == (0.0, 0.0)


def test_account_total_follows_each_account_convention():
    pos = {"code": "1477", "entry": 10.0, "mult": 100, "qty": 1, "realized": 50.0}
    assert review.account_total("real", {"equity": 1000, "positions": [pos]}, {"1477": 12.0}) == (1000.0, 200.0, 1200.0)
    # 模擬帳：已出一半的已實現（連同進場成本）要算進持倉，因為權益到整筆平倉才加
    assert review.account_total("ai", {"equity": 1000, "positions": [pos]}, {"1477": 12.0}) == (1000.0, 250.0, 1250.0)
    assert review.account_total("real", {"equity": 1000, "positions": [pos]}, {}) == (1000.0, 0.0, 1000.0)   # 沒有今天的收盤：用成本，不亂算
    assert review.account_total("real", {"equity": 1000, "positions": [{**pos, "qty": 0}]}, {"1477": 12.0})[1] == 0.0


# ---------------------------------------------------------------- 一天的檢討：快照、當日損益、不漏不重複

def test_build_day_pnl_comes_from_snapshots_and_rerun_is_idempotent():
    pos = _open_pos(entry=100.0, qty=1, qty0=1, entry_date="2026-12-07", stop=95.0)
    data = {"1477": frame([(100, 101, 99, 100), (100, 104, 100, 103), (103, 105, 102, 104)], start="2026-12-07")}   # 12/07～12/09
    rv1 = review.build(pd.Timestamp("2026-12-07"), real_state(positions=[pos]), None, data)
    a1 = rv1["accounts"]["real"]
    assert a1["day_pnl"] is None and a1["total"] == 100000 and a1["prev_date"] is None             # 第一天沒有可比的
    rv2 = review.build(pd.Timestamp("2026-12-08"), real_state(positions=[pos]), None, data)
    assert rv2["accounts"]["real"]["day_pnl"] == 300 and rv2["accounts"]["real"]["prev_date"] == "2026-12-07"
    again = review.build(pd.Timestamp("2026-12-08"), real_state(positions=[pos]), None, data)
    assert again["accounts"]["real"]["day_pnl"] == 300                                              # 重跑同一天：還是和 12/07 比
    store = json.loads(review.LOG_PATH.read_text(encoding="utf-8"))
    assert sorted(store["real"]) == ["2026-12-07", "2026-12-08"]                                    # 沒有重複的快照
    # 12/09 賣出（權益增加、持倉消失）：合計仍然連得起來
    sold = review.build(pd.Timestamp("2026-12-09"), real_state(equity=100400.0), None, data)["accounts"]["real"]
    assert sold["day_pnl"] == 100 and sold["total"] == 100400 and sold["cum"] == 400 and sold["cum_pct"] == 0.004
    # 之後虧損：最大回落從歷史高點算
    loss = review.build(pd.Timestamp("2026-12-10"), real_state(equity=99900.0), None, data)["accounts"]["real"]
    assert loss["day_pnl"] == -500 and loss["drawdown"]["amount"] == -500 and loss["drawdown"]["pct"] == pytest.approx(-500 / 100400, abs=1e-4)


def test_build_lists_each_closed_trade_exactly_once_including_evening_reports():
    t0 = closed(code="0001", name="舊的", exit_date="2026-12-03")
    t1 = closed(code="1477", exit_date="2026-12-07", exit=108.0, pnl=1500)
    st = real_state(closed_=[t0, t1])
    got = lambda day: [r["code"] for r in review.build(pd.Timestamp(day), st, None, {})["accounts"]["real"]["closed_new"]]   # noqa: E731
    assert got("2026-12-07") == ["1477"]                                                            # 第一次：只列當天的，更早的歷史不灌進來
    # 12/07 盤後檢討之後才回報的賣出：exit_date 是回報當天（12/07），隔天的檢討要列到
    st["closed"].append(closed(code="2610", name="華航", exit_date="2026-12-07", exit=26.0, pnl=300))
    st["closed"].append(closed(code="2368", name="金像電", exit_date="2026-12-08", exit=210.0, pnl=-400))
    assert got("2026-12-08") == ["2610", "2368"]                                                    # 1477 昨天列過了，不重複
    assert got("2026-12-09") == []
    assert got("2026-12-08") == ["2610", "2368"]                                                    # 重跑 12/08：結果一樣（和 12/07 的快照比）


def test_build_ai_account_only_when_it_has_records():
    unused = {"capital": 100000, "equity": 100000.0, "positions": [], "closed": [], "plan": [], "decisions": []}
    assert set(review.build(pd.Timestamp("2026-12-07"), real_state(), unused, {})["accounts"]) == {"real"}
    assert set(review.build(pd.Timestamp("2026-12-08"), real_state(), None, {})["accounts"]) == {"real"}
    used = {**unused, "decisions": [{"id": "2026-12-07-post"}]}
    assert set(review.build(pd.Timestamp("2026-12-09"), real_state(), used, {})["accounts"]) == {"real", "ai"}


def test_build_result_is_json_serialisable():
    ai = {"capital": 100000, "equity": 100500.0, "positions": [], "plan": [], "decisions": [],
          "closed": [closed(reason="保本出場", r=0.28, pnl=500, counter=True, entry_reason="帶量突破", exit_date="2026-12-07")]}
    rv = review.build(pd.Timestamp("2026-12-07"), real_state(closed_=[closed()]), ai, {"1477": frame(BARS_UP)})
    assert json.loads(json.dumps(rv)) == rv


# ---------------------------------------------------------------- 文字

def _sample_review() -> dict:
    ai = {"capital": 100000, "equity": 100500.0, "positions": [], "plan": [], "decisions": [],
          "closed": [closed(code="2368", name="金像電", reason="保本出場", r=0.28, pnl=500, counter=True, entry_reason="帶量突破、題材有研究",
                            exit_date="2026-12-07", half_done=True, exit=100.0)]}
    pos = _open_pos(code="2610", name="華航", contract="CIF", qty=1, qty0=1, entry=25.0, stop=23.5, r0=1.5)
    data = {"1477": frame(BARS_UP),
            "2610": frame([(25, 25.3, 24.8, 25.1), (25.2, 26.1, 25.0, 26.0), (26.0, 26.5, 25.9, 26.2)], start="2026-12-03"),
            "2368": frame(BARS_UP)}
    st = real_state(equity=103200.0, positions=[pos], closed_=[closed(exit_date="2026-12-07")])
    return review.build(pd.Timestamp("2026-12-07"), st, ai, data)


def test_text_shows_each_trade_with_the_numbers_to_review():
    t = review.text(_sample_review())
    assert t.startswith("📊 今日賺賠檢討 12/07") and t.index("【實單】") < t.index("【AI 模擬帳（試行）】")          # 實單在前
    assert "✅ 平倉 小型聚陽（1477）KSF 2 口｜12/01 @100.00 → 12/07 @108.00｜持有 5 個交易日" in t
    assert "損益 +1,500（+1.5R）｜自行出場（不是停損價、也沒到 +2R）｜持有期間最高 +2.0R、最深 -0.4R｜抓到最高點漲幅的 75%" in t
    assert "📌 持倉 小型華航（2610）CIF 1 口｜成本 25.00 → 收" in t and "離停損" in t and "離 +2R 還差" in t
    assert "【AI 模擬帳（試行）】" in t and "（逆大盤）" in t and "當初進場理由：帶量突破、題材有研究" in t
    assert "保本出場（+2R 先出一半、停損移到成本後被碰到）" in t
    assert "累計已平倉 1 筆｜勝率 100%（1/1）" in t and "出場原因：自行出場 1 筆（+1,500）" in t
    assert "這是第一天記錄" in t                                                                       # 第一天沒有前一天可比


def test_text_second_day_shows_day_pnl_and_gap_note():
    review.build(pd.Timestamp("2026-12-07"), real_state(), None, {})
    t = review.text(review.build(pd.Timestamp("2026-12-08"), real_state(equity=100300.0), None, {}))
    assert "【實單】今天 +300｜含未實現權益 100,300（累計 +300，+0.3%）" in t
    t = review.text(review.build(pd.Timestamp("2026-12-21"), real_state(equity=100100.0), None, {}))
    assert "今天 -200（和 12/08 比）" in t                                                             # 中間隔了很多天沒記錄：註明和哪一天比


def test_text_caps_rows_and_handles_a_quiet_day():
    st = real_state(closed_=[closed(code=f"{1000 + i}", exit_date="2026-12-07") for i in range(8)])
    t = review.text(review.build(pd.Timestamp("2026-12-07"), st, None, {}), max_rows=3)
    assert t.count("✅ 平倉") == 3 and "另有 5 筆平倉未列出" in t
    quiet = review.text(review.build(pd.Timestamp("2026-12-08"), real_state(), None, {}))
    assert "今天沒有平倉、也沒有持倉" in quiet and "累計已平倉" not in quiet
    assert review.text(None) == "" and review.text({"date": "2026-12-08", "accounts": {}}) == ""


def test_settings_default_on_and_overridable(monkeypatch):
    assert review.settings() == {"enabled": True, "max_rows": 6} and review.enabled()
    monkeypatch.setattr(config, "settings", lambda: {"trade_review": {"enabled": False, "max_rows": "3"}})
    assert review.settings() == {"enabled": False, "max_rows": 3} and not review.enabled()
    monkeypatch.setattr(config, "settings", lambda: {})
    assert review.settings() == {"enabled": True, "max_rows": 6}
