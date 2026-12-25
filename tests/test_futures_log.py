"""微台計畫帳觸發紀錄（market_intel/trade/futures_log.py）：即時記錄、歷史補錄、排成人看的表、不碰真的 state/。"""
from __future__ import annotations

import json

from market_intel.trade import futures_day as fd
from market_intel.trade import futures_log as fl

from test_futures_day import CFG, NIGHT_CFG, TREND, at   # noqa: E402  同資料夾的測試共用模擬報價


def _run(session="night"):
    """把多方趨勢日一筆筆餵進 step，回傳（狀態、每筆觸發的訊號清單）。"""
    cfg = dict(CFG)
    st = fd.new_day("2026-10-30")
    batches = []
    for ts, p in TREND:
        sigs = fd.step(st, ts, p, cfg, [])
        if sigs:
            batches.append(sigs)
    return st, batches, cfg


def test_alert_carries_full_timestamp():
    _, batches, _ = _run()
    assert all("ts" in s and s["ts"].startswith("2026-10-30T") for b in batches for s in b)


def test_record_appends_events_with_running_pnl_and_dedupes(tmp_path):
    st, batches, cfg = _run()
    p = tmp_path / "futures_day.json"
    for b in batches:
        fl.record(st, b, cfg, "day", p)
    fl.record(st, batches[0], cfg, "day", p)            # 同一筆重送：不重複記
    d = fl.load(p)
    assert len(d["sessions"]) == 1
    s = d["sessions"][0]
    assert s["date"] == "2026-10-30" and s["session"] == "day" and s["source"] == "即時"
    assert len(s["events"]) == sum(len(b) for b in batches)
    assert s["events"][0]["kind"] in ("進場", "盤面") and s["events"][0]["ts"]
    snap = fd.snapshot(st, cfg)
    assert s["summary"]["entries"] == st["entries"] and s["summary"]["twd"] == snap["twd"]
    assert s["summary"]["twd"] == round(snap["pts"] * cfg["contract_multiplier"]) - snap["fee"] - snap["tax"] and snap["fee"] > 0 and snap["tax"] > 0      # 元＝價差 × 每點 − 手續費 − 期交稅
    assert (tmp_path / "futures_log.md").exists()


def test_record_does_not_touch_real_state_dir(tmp_path):
    before = fl.LOG_PATH.read_bytes() if fl.LOG_PATH.exists() else None
    st, batches, cfg = _run()
    fl.record(st, batches[0], cfg, "night", tmp_path / "futures_day.json")
    after = fl.LOG_PATH.read_bytes() if fl.LOG_PATH.exists() else None
    assert before == after


def test_refresh_updates_final_pnl_only_for_known_sessions(tmp_path):
    st, batches, cfg = _run()
    p = tmp_path / "futures_day.json"
    fl.refresh(st, cfg, "day", True, p)                 # 這場沒觸發過：不建立空紀錄
    assert fl.load(p)["sessions"] == []
    fl.record(st, batches[0], cfg, "day", p)
    fl.refresh(st, cfg, "day", True, p)
    s = fl.load(p)["sessions"][0]
    assert s["finished"] is True and s["summary"]["pts"] == fd.snapshot(st, cfg)["pts"]


def test_backfill_uses_stored_alert_keys_and_skips_days_without_entries(tmp_path):
    cfg = dict(CFG)
    st = fd.new_day("2026-11-05")
    st.update(dir="short", entries=2, adds=2, realized_pts=-382.0, open=42623.0, day_high=43114.0, day_low=41666.0, last_price=41696.0,
              entry_bar="20261105-1200", qualified=True,
              alerts=["qualified", "enter1", "add:20261105-0920", "stop1", "enter2", "ext:2:2", "stop2"])
    p = tmp_path / "futures_day.json"
    assert fl.backfill(st, cfg, "day", p) is True
    assert fl.backfill(st, cfg, "day", p) is False      # 已經有了：不重複補
    flat = fd.new_day("2026-11-06")
    assert fl.backfill(flat, cfg, "day", p) is False    # 沒進場 → 沒有觸發，不補
    s = fl.load(p)["sessions"][0]
    assert s["source"] == "補錄" and s["summary"]["gross_twd"] == -3820
    assert s["summary"]["fee"] == 160 and s["summary"]["tax"] == 72 and s["summary"]["twd"] == -4052       # 4 次成交（2 進場＋2 加碼）× 來回 2 邊 × 20 元；期交稅 42,623 × 10 × 十萬分之 2 ≈ 9 元 × 8 邊
    assert [e["kind"] for e in s["events"]] == ["盤面", "進場", "加碼", "停損", "進場", "加碼", "停損"]
    assert s["events"][2]["time"] == "約 09:25"                   # 加碼代號自帶 5 分 K 時間
    assert s["events"][4]["time"].startswith("約 12:00～12:05")   # 最後一次進場用 entry_bar
    assert s["events"][1]["time"] == ""                           # 沒留存的時間不亂編


def test_render_md_has_totals_cumulative_and_overnight_label(tmp_path):
    cfg = dict(CFG)
    p = tmp_path / "futures_day.json"
    for date, pts in (("2026-11-04", -220.0), ("2026-11-05", 300.0)):
        st = fd.new_day(date)
        st.update(dir="long", entries=1, adds=0, realized_pts=pts, open=1.0, day_high=2.0, day_low=0.5, last_price=1.5, alerts=["enter1"])
        fl.backfill(st, cfg, "day", p)
    st, batches, ncfg = _run()
    st["date"] = "2026-11-06N"
    night = [dict(s, ts="2026-11-07T01:20:00+08:00", time="01:20") for s in batches[0]]
    fl.record(st, night, ncfg, "night", p)
    md = (tmp_path / "futures_log.md").read_text(encoding="utf-8")
    assert "| 2026-11-04 | 日盤 | 做多 | 1 | 0 | -220 | -2,240 | -2,240 | 補錄 |" in md          # 每場 1 口來回手續費 40 元已扣
    assert "| 2026-11-05 | 日盤 | 做多 | 1 | 0 | +300 | +2,960 | +720 | 補錄 |" in md
    assert "已扣手續費 40 元" in md and "手續費單邊每口 20 元、期交稅十萬分之 2，開倉、平倉各收一次" in md
    assert "隔天 01:20" in md and "夜盤" in md
    assert fl.stats(fl.load(p))["n"] == 3


def test_load_tolerates_missing_or_broken_file(tmp_path):
    p = tmp_path / "futures_day.json"
    assert fl.load(p) == {"sessions": []}
    (tmp_path / "futures_log.json").write_text("{壞掉", encoding="utf-8")
    assert fl.load(p) == {"sessions": []}
    assert json.loads(json.dumps(fl.load(p))) == {"sessions": []}


# ---------------------------------------------------------------- 規則參數隨場次記錄；中途改規則，報表要標出來（累計損益不能默默跨越兩套規則）

def _record_day(p, day, cfg, finished=True):
    st, batches, _ = _run()
    st["date"] = day
    for b in batches:
        fl.record(st, b, cfg, "day", p)
    fl.refresh(st, cfg, "day", finished, p)
    return st


def test_sessions_record_the_rule_parameters_they_ran_with(tmp_path):
    p = tmp_path / "futures_day.json"
    _record_day(p, "2026-10-30", dict(CFG))
    r = fl.load(p)["sessions"][0]["rules"]
    assert r["stop_pct"] == 0.15 and r["stop_noise_mult"] == 0 and r["exit_times"] == ["13:10", "13:25"] and r["max_entries"] == 2


def test_report_is_untouched_when_the_rules_never_change(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    p = tmp_path / "futures_day.json"
    _record_day(p, "2026-10-30", dict(CFG))
    _record_day(p, "2026-11-02", dict(CFG))
    data = fl.load(p)
    assert fl.rule_changes(data) == [] and len(fl.segments(data)) == 1
    md = (tmp_path / "futures_log.md").read_text(encoding="utf-8")
    assert "規則參數" not in md and "各段小計" not in md
    assert "規則參數" not in fl.performance_text(data, datetime(2026, 11, 3, tzinfo=ZoneInfo("Asia/Taipei")))
    legacy = {"sessions": [{"date": "2026-11-04", "session": "day", "source": "補錄", "events": [], "summary": {"entries": 1, "pts": -10, "twd": -100}},
                           {"date": "2026-11-05", "session": "day", "events": [], "summary": {"entries": 1, "pts": 5, "twd": 50}, "rules": {"stop_pct": 0.15}}]}
    assert fl.rule_changes(legacy) == []          # 舊場次沒記規則、之後只有一種記錄的規則：不憑空判定「改過」


def test_report_flags_a_mid_stream_rule_change_and_splits_the_subtotals(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    p = tmp_path / "futures_day.json"
    _record_day(p, "2026-10-30", dict(CFG))
    _record_day(p, "2026-11-02", dict(CFG, stop_noise_mult=3.0))
    data = fl.load(p)
    ch = fl.rule_changes(data)
    assert len(ch) == 1 and ch[0]["date"] == "2026-11-02" and ch[0]["changes"] == [("stop_noise_mult", 0.0, 3.0)]
    segs = fl.segments(data)
    assert [g["from"] for g in segs] == ["2026-10-30", "2026-11-02"] and sum(g["n"] for g in segs) == fl.stats(data)["n"] == 2
    md = (tmp_path / "futures_log.md").read_text(encoding="utf-8")
    assert "規則參數在中途改過" in md and "2026-11-02 日盤起：stop_noise_mult 0.0→3.0" in md
    assert "第 1 段（2026-10-30 起）" in md and "第 2 段（2026-11-02 起）" in md
    txt = fl.performance_text(data, datetime(2026, 11, 3, tzinfo=ZoneInfo("Asia/Taipei")))
    assert "規則參數在 11/02 日盤起改過（stop_noise_mult 0.0→3.0）" in txt


def _record_night(p, day_id, cfg):
    st, batches, _ = _run()
    st["date"] = day_id
    for b in batches:
        fl.record(st, b, cfg, "night", p)
    fl.refresh(st, cfg, "night", True, p)


def test_day_and_night_have_different_rules_by_design_and_are_never_flagged_against_each_other(tmp_path):
    p = tmp_path / "futures_day.json"
    for day in ("2026-10-30", "2026-11-02", "2026-11-03"):
        _record_day(p, day, dict(CFG))                                   # 日盤規則
        _record_night(p, day + "N", dict(NIGHT_CFG))                     # 夜盤本來就用不同的時段與門檻
    data = fl.load(p)
    assert data["sessions"][0]["rules"] != data["sessions"][1]["rules"]    # 日盤與夜盤的規則參數確實不同
    assert fl.rule_changes(data) == [] and len(fl.segments(data)) == 1
    assert "規則參數" not in (tmp_path / "futures_log.md").read_text(encoding="utf-8")
    _record_day(p, "2026-11-04", dict(CFG, stop_pct=0.3))                # 只有日盤改了規則
    _record_night(p, "2026-11-04N", dict(NIGHT_CFG))
    ch = fl.rule_changes(fl.load(p))
    assert [(c["date"], c["session"]) for c in ch] == [("2026-11-04", "日盤")] and ch[0]["changes"] == [("stop_pct", 0.15, 0.3)]
    segs = fl.segments(fl.load(p))
    assert [g["from"] for g in segs] == ["2026-10-30", "2026-11-04"] and [g["n"] for g in segs] == [6, 2]      # 切點日當天的日盤與夜盤都歸新的一段


# ---------------------------------------------------------------- 手續費（單邊每口 fee_per_side 元，開倉、平倉各一次）

def _fee_state(alerts, lots=0, realized=0.0, avg=None, last=100.0):
    st = fd.new_day("2026-12-01")
    st.update(dir="long", entries=1, realized_pts=realized, lots=lots, avg=avg, last_price=last, alerts=list(alerts),
              open=100.0, day_high=101.0, day_low=99.0)
    return st


def test_fee_counts_every_fill_open_and_close_and_prepays_the_close_of_open_lots():
    cfg = dict(CFG, fee_per_side=20, unit_lots=1, tax_rate=0)
    st = _fee_state(["qualified", "enter1", "add:20261201-0920", "ext:1:3", "stop1", "enter2"], realized=-30.0, lots=1, avg=100.0, last=100.0)
    assert fd.fee_lots(st, cfg) == 4 and fd.fee_twd(st, cfg) == 4 * 2 * 20            # 開 4 口、全部來回：還沒平的那口先預扣平倉那邊
    snap = fd.snapshot(st, cfg)
    assert snap["gross_twd"] == -300 and snap["fee"] == 160 and snap["twd"] == -460 and snap["pts"] == -30.0
    assert fd.snapshot(st, dict(cfg, fee_per_side=0))["twd"] == -300                   # 設 0＝不算手續費，和以前一樣
    assert fd.fee_twd(st, dict(cfg, unit_lots=3)) == 12 * 2 * 20                         # 每次成交 3 口


def test_fee_is_in_summary_text_risk_line_and_entry_stop_estimate():
    cfg = dict(CFG, fee_per_side=20, tax_rate=0)
    st = _fee_state(["enter1"], realized=5.0)
    assert "手續費 40 元" in fd.summary(st, cfg) and "淨 " in fd.summary(st, cfg)
    assert "手續費單邊每口 20 元" in fd._risk_line(cfg) and "手續費" not in fd._risk_line(dict(cfg, fee_per_side=0))
    sigs, _ = fd.replay(TREND, cfg)
    assert "含手續費 40 元）" in sigs[0]["text"]                                         # 進場訊息的「這一單停損約虧」含來回手續費


def test_fee_does_not_change_the_signals():
    a, sa = fd.replay(TREND, dict(CFG, fee_per_side=0, tax_rate=0))
    b, sb = fd.replay(TREND, dict(CFG, fee_per_side=20, tax_rate=0.00002))
    assert [(x["kind"], x["time"], x["price"]) for x in a] == [(x["kind"], x["time"], x["price"]) for x in b]
    assert sa["realized_pts"] == sb["realized_pts"] and sa["entries"] == sb["entries"] and sa["adds"] == sb["adds"]


def test_legacy_sessions_without_fee_get_it_from_their_events_once(tmp_path):
    ev = lambda kind: {"ts": None, "time": "", "kind": kind, "price": 1.0, "text": kind}      # noqa: E731
    legacy = {"sessions": [
        {"date": "2026-11-12", "session": "day", "source": "即時", "events": [ev("盤面"), ev("進場"), ev("加碼"), ev("加碼"), ev("停損")],
         "summary": {"dir": "long", "entries": 1, "adds": 2, "lots_left": 0, "pts": 100.0, "twd": 1000}},
        {"date": "2026-11-16", "session": "day", "source": "補錄", "events": [],
         "summary": {"dir": None, "entries": 2, "adds": 3, "lots_left": 0, "pts": 50.0, "twd": 500}},
        {"date": "2026-11-17", "session": "day", "source": "即時", "events": [ev("進場")],
         "summary": {"dir": "long", "entries": 1, "adds": 0, "lots_left": 0, "pts": 1.0, "twd": 10, "gross_twd": 10, "fee": 0}},       # 已經有 fee：不動
        {"date": "2026-11-18", "session": "day", "source": "即時", "events": [], "summary": {"entries": 0, "pts": 0, "twd": 0}},
        {"date": "2026-10-30", "session": "day", "source": "即時", "events": [ev("進場")],
         "summary": {"dir": "long", "entries": 1, "adds": 0, "lots_left": 1, "pts": 0.0, "twd": 0}}]}               # 上線前的 10/30 測試紀錄：不收手續費
    p = tmp_path / "futures_day.json"
    (tmp_path / "futures_log.json").write_text(json.dumps(legacy), encoding="utf-8")
    a = fl.load(p)["sessions"]
    assert (a[0]["summary"]["gross_twd"], a[0]["summary"]["fee"], a[0]["summary"]["twd"]) == (1000, 3 * 40, 880)       # 進場＋2 加碼＝3 口
    assert (a[1]["summary"]["gross_twd"], a[1]["summary"]["fee"], a[1]["summary"]["twd"]) == (500, 5 * 40, 300)         # 補錄、沒有事件：用彙總的 2＋3 估
    assert a[2]["summary"]["fee"] == 0 and a[2]["summary"]["twd"] == 10 and "fee" not in a[3]["summary"]
    assert a[4]["summary"]["fee"] == 0 and a[4]["summary"]["twd"] == 0
    fl.save({"sessions": a}, p)                                                        # 存下來之後再讀：不會重複扣
    b = {x["date"]: x["summary"]["twd"] for x in fl.load(p)["sessions"]}
    assert (b["2026-11-12"], b["2026-11-16"], b["2026-11-17"], b["2026-10-30"]) == (880, 300, 10, 0)
    st = fl.stats(fl.load(p))
    assert st["twd"] == 880 + 300 + 10 and st["fee"] == 120 + 200 and st["pts"] == 151.0


def test_reports_show_the_fee(tmp_path):
    from datetime import datetime
    cfg = dict(CFG, fee_per_side=20, tax_rate=0)
    p = tmp_path / "futures_day.json"
    st = _fee_state(["enter1", "add:20261201-0920", "stop1"], realized=60.0)
    st["date"] = "2026-12-01"
    fl.backfill(st, cfg, "day", p)
    data = fl.load(p)
    now = datetime.fromisoformat("2026-12-02T10:00:00+08:00")
    assert "已扣手續費 80 元" in fl.performance_text(data, now)
    assert "已扣手續費 80 元" in fl.pnl_line(_fee_state(["enter1", "add:20261201-0920", "stop1"], realized=60.0), cfg, "night", path=p)
    md = fl.render_yearly_md(data, now)
    assert "| 元（淨） | 手續費 |" in md and "| +520 | 80 |" in md
    assert "已扣手續費 80 元" in fl.monthly_text(data, now) and "已扣手續費 80 元" in fl.yearly_text(data, now)
    assert "已扣手續費 80 元" in "\n".join(fl.settle(data, datetime.fromisoformat("2027-01-02T10:00:00+08:00")))


# ---------------------------------------------------------------- 期交稅（契約價值的十萬分之二，買賣各一次，四捨五入到元）

def test_tax_is_rounded_half_up_per_fill_and_scales_with_lots():
    cfg = dict(CFG, tax_rate=0.00002, contract_multiplier=10, unit_lots=1)
    assert fd.tax_side(38_500, cfg) == 8 and fd.tax_side(35_500, cfg) == 7 and fd.tax_side(44_000, cfg) == 9      # 7.7→8、7.1→7、8.8→9
    assert fd.tax_side(37_500, cfg) == 8 and fd.tax_side(42_500, cfg) == 9                                          # 7.5、8.5 都進位（不是銀行家捨入）
    assert fd.tax_side(38_500, cfg, 3) == 23 and fd.tax_side(38_500, dict(cfg, tax_rate=0)) == 0


def test_snapshot_nets_fee_and_tax_and_both_stay_out_of_the_signals():
    cfg = dict(CFG, fee_per_side=20, tax_rate=0.00002, unit_lots=1)
    st = _fee_state(["enter1", "add:20261201-0920", "stop1"], realized=60.0)
    st["open"] = 38_500.0
    snap = fd.snapshot(st, cfg)
    assert (snap["gross_twd"], snap["fee"], snap["tax"], snap["twd"]) == (600, 80, 32, 488)        # 2 口：手續費 2×2×20；期交稅 2×2×8
    assert fd.snapshot(st, dict(cfg, tax_rate=0))["twd"] == 520 and fd.snapshot(st, dict(cfg, fee_per_side=0, tax_rate=0))["twd"] == 600
    a, sa = fd.replay(TREND, dict(CFG, fee_per_side=0, tax_rate=0))
    b, sb = fd.replay(TREND, dict(CFG, fee_per_side=20, tax_rate=0.00002))
    assert [(x["kind"], x["time"], x["price"]) for x in a] == [(x["kind"], x["time"], x["price"]) for x in b] and sa["realized_pts"] == sb["realized_pts"]
    assert "期交稅" in b[0]["text"] and "期交稅" not in a[0]["text"]                                # 進場訊息的停損估計列出期交稅（設 0 就不列）


def test_daily_loss_cap_ignores_fee_and_tax():
    cfg = dict(CFG, capital=200_000, daily_loss_pct=0.5, stop_pct=5.0, contract_multiplier=50, fee_per_side=20, tax_rate=0.00002)
    sigs, st = fd.replay(TREND, cfg)
    cfg0 = dict(cfg, fee_per_side=0, tax_rate=0)
    sigs0, st0 = fd.replay(TREND, cfg0)
    assert [(s["kind"], s["time"]) for s in sigs] == [(s["kind"], s["time"]) for s in sigs0] and st["halted"] == st0["halted"]


def test_legacy_sessions_get_tax_from_their_open_price_and_borrow_the_previous_open(tmp_path):
    ev = lambda kind: {"ts": None, "time": "", "kind": kind, "price": 1.0, "text": kind}      # noqa: E731
    legacy = {"sessions": [
        {"date": "2026-11-12", "session": "day", "source": "即時", "events": [ev("進場"), ev("停損")],
         "summary": {"dir": "long", "entries": 1, "adds": 0, "lots_left": 0, "pts": 10.0, "twd": 100, "open": 38_500.0}},
        {"date": "2026-11-16", "session": "day", "source": "補錄", "events": [],
         "summary": {"dir": None, "entries": 2, "adds": 0, "lots_left": 0, "pts": 10.0, "twd": 100, "open": None}}]}
    (tmp_path / "futures_log.json").write_text(json.dumps(legacy), encoding="utf-8")
    a = fl.load(tmp_path / "futures_day.json")["sessions"]
    assert (a[0]["summary"]["fee"], a[0]["summary"]["tax"], a[0]["summary"]["twd"]) == (40, 16, 100 - 40 - 16)
    assert (a[1]["summary"]["fee"], a[1]["summary"]["tax"], a[1]["summary"]["twd"]) == (80, 4 * 8, 100 - 80 - 32)      # 沒有開盤價：借前一場的 38,500


def test_reports_show_fee_and_tax(tmp_path):
    from datetime import datetime
    cfg = dict(CFG, fee_per_side=20, tax_rate=0.00002)
    p = tmp_path / "futures_day.json"
    st = _fee_state(["enter1", "add:20261201-0920", "stop1"], realized=60.0)
    st["open"] = 38_500.0
    fl.backfill(st, cfg, "day", p)
    data = fl.load(p)
    now = datetime.fromisoformat("2026-12-02T10:00:00+08:00")
    assert "已扣手續費 80 元、期交稅 32 元" in fl.performance_text(data, now)
    assert "已扣手續費 80 元、期交稅 32 元" in fl.monthly_text(data, now) and "已扣手續費 80 元、期交稅 32 元" in fl.yearly_text(data, now)
    assert "| 元（淨） | 手續費 | 期交稅 |" in fl.render_yearly_md(data, now) and "| +488 | 80 | 32 |" in fl.render_yearly_md(data, now)
    assert "已扣手續費 80 元、期交稅 32 元" in "\n".join(fl.settle(data, datetime.fromisoformat("2027-01-02T10:00:00+08:00")))


def test_trade_details_mfe_mae_hold_and_stats(tmp_path):
    cfg = dict(CFG)
    st = fd.new_day("2026-10-30")
    p = tmp_path / "futures_day.json"
    for ts, px in TREND:                     # 和即時一樣：每一筆報價觸發就記（事件裡的口數、累計點數才是當下的）
        sigs = fd.step(st, ts, px, cfg, [])
        if sigs:
            fl.record(st, sigs, cfg, "day", p)
    fl.refresh(st, cfg, "day", True, p)
    d = fl.load(p)
    trades = d["sessions"][0]["trades"]
    assert len(trades) == 1, "趨勢日：一次進場，分批出場不算結束，全出才算一筆"
    t = trades[0]
    assert t["adds"] >= 1 and t["lots_max"] >= 2 and t["why"] == "收盤出場"
    assert t["entry"] == 20040 and t["mae"] <= 0 <= t["mfe"] and t["hold_min"] > 200
    assert abs(t["pts"] - d["sessions"][0]["summary"]["pts"]) < 0.11
    ts_ = fl.trade_stats(d)
    assert ts_["n"] == 1 and ts_["win"] == 1 and ts_["lose"] == 0
    md = fl.render_md(d)
    assert "逐筆交易" in md and "最大浮盈" in md


def test_shadow_one_lot_ledger_replays_archived_days_once(tmp_path):
    import json as _json
    from market_intel.trade import futures_day as _fd
    state = tmp_path / "futures_day.json"
    arch = tmp_path / "futures_ticks"
    arch.mkdir()
    for day in ("2026-12-21", "2026-12-22"):
        ticks = [[ts.replace(year=2026, month=12, day=int(day[-2:])).isoformat(timespec="seconds"), p] for ts, p in TREND]
        (arch / f"{day}.json").write_text(_json.dumps({"date": day, "ticks": ticks, "exch": None}), encoding="utf-8")
    (arch / "2026-12-22N.json").write_text(_json.dumps({"date": "2026-12-22N", "ticks": [], "exch": None}), encoding="utf-8")   # 夜盤存檔不處理
    cfg = dict(CFG, max_lots=4)
    lp = tmp_path / "log" / "futures_log.json"
    n = fl.shadow_sync(cfg, state, lp)
    assert n == 2
    d = fl.load(lp)
    s1 = [s for s in d["sessions"] if s["session"] == "day1"]
    assert len(s1) == 2 and all(s["source"] == "影子重播" and s["summary"]["entries"] for s in s1)
    assert all(e["lots_after"] <= 1 for s in s1 for e in s["events"])                          # 最多 1 口、不加碼
    assert not any(e["kind"] == "加碼" for s in s1 for e in s["events"])
    assert s1[0]["trades"] and s1[0]["trades"][0]["lots_max"] == 1
    assert fl.shadow_sync(cfg, state, lp) == 0                                                  # 再跑一次不重複
    assert len([s for s in fl.load(lp)["sessions"] if s["session"] == "day1"]) == 2
    assert "A1 一口版（影子）" in fl.performance_text(d, now_tw_for_test()) and "一口版" in fl.reply("一口版", d, now_tw_for_test())
    assert not any("一口版" in t for t in fl.settle({"sessions": d["sessions"]}, now_tw_for_test()))      # 影子帳不推月結


def now_tw_for_test():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime(2026, 12, 30, 15, 0, tzinfo=ZoneInfo("Asia/Taipei"))
