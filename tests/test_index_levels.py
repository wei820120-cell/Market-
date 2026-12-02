"""大盤季線提醒（market_intel/analysis/index_levels.py）：均線怎麼算、各級提醒什麼時候報、跨天怎麼記。"""
from __future__ import annotations

import json

import pytest

from market_intel import config
from market_intel.analysis import index_levels as il

CFG = {**il.DEFAULTS}


def lv_at(price, level=45000.0, high=None, days=60, slope_day=-30.0):
    """測試提醒規則用：直接給一個「現在的位置」，不用真的算均線。"""
    return {"price": price, "high": high if high is not None else price, "ma": {20: 40500.0, 60: level, 240: 41000.0}, "ma_days": days,
            "level": level, "dist_pct": (level / price - 1) * 100, "pts": level - price, "below": price < level,
            "slope": slope_day * 5, "slope_day": slope_day, "deduct": None}


def test_compute_intraday_uses_yesterdays_closes_plus_now():
    closes = list(range(1, 101))                       # 1..100，到昨天為止
    lv = il.compute(closes, price=101.0, high=103.0)
    assert lv["price"] == 101.0 and lv["high"] == 103.0
    assert lv["ma"][5] == pytest.approx((97 + 98 + 99 + 100 + 101) / 5)             # 最後 4 筆收盤＋現在
    assert lv["ma"][60] == pytest.approx(sum(range(42, 101), 0) / 60 + 101 / 60)    # 59 筆收盤（42..100）＋現在
    assert lv["level"] == lv["ma"][60] and lv["below"] is False and lv["dist_pct"] < 0
    assert lv["deduct"] == 42                           # 明天這條均線會扣掉最舊的那筆（今天的視窗是 42..100 與現在）
    assert 120 not in lv["ma"]                          # 資料只有 100 筆：算不出半年線就不給


def test_compute_after_close_uses_last_n_closes():
    closes = list(range(1, 101))
    lv = il.compute(closes)                              # 沒給 price：最後一筆就是最新收盤
    assert lv["price"] == 100 and lv["ma"][5] == pytest.approx(98.0) and lv["ma"][60] == pytest.approx(sum(range(41, 101)) / 60)
    assert lv["deduct"] == 41
    assert lv["slope"] == pytest.approx(lv["ma"][60] - sum(range(36, 96)) / 60)     # 5 個交易日前的季線＝去掉最後 5 筆


def test_compute_slope_intraday_matches_after_close_view():
    closes = [100.0 + (i % 9) for i in range(130)]
    now_price = 104.0
    intraday = il.compute(closes, price=now_price)
    settled = il.compute(closes + [now_price])           # 同一天收在 now_price 的盤後算法：兩邊要一致
    for n in (5, 20, 60, 120):
        assert intraday["ma"][n] == pytest.approx(settled["ma"][n])
    assert intraday["slope"] == pytest.approx(settled["slope"])
    assert intraday["dist_pct"] == pytest.approx(settled["dist_pct"])


def test_compute_needs_enough_history():
    assert il.compute([1.0] * 30, price=1.0) is None and il.compute([], price=1.0) is None and il.compute([], None) is None
    assert il.compute([float(i) for i in range(1, 61)], price=61.0)["level"] > 0


def test_distance_signs_below_and_above():
    below = il.compute([100.0] * 59 + [90.0], price=90.0)               # 季線約 99.8、指數 90 → 還差約 +10.9%
    assert below["below"] and below["dist_pct"] == pytest.approx((below["level"] / 90 - 1) * 100) and below["pts"] > 0
    above = il.compute([100.0] * 60, price=110.0)
    assert not above["below"] and above["dist_pct"] < 0 and above["pts"] < 0


# ---------------------------------------------------------------- 提醒規則

def run(prices, cfg=None, state=None, today="20261202", **kw):
    """一連串的指數價位依序餵進去，回傳 [(price, 事件種類, 級距)]。"""
    state = {} if state is None else state
    out = []
    for p in prices:
        for ev in il.next_events(lv_at(p, **kw), state, cfg or CFG, today):
            out.append((p, ev["kind"], ev.get("tier")))
    return out


def test_approach_alerts_once_per_tier_in_order():
    ev = run([40000, 42800, 42900, 43500, 43600, 44300, 44700, 44900])             # 季線 45,000：離線 12.5%, 5.1%, 4.9%, 3.4%, 3.2%, 1.6%, 0.7%, 0.2%
    assert [(k, t) for _, k, t in ev if k == "approach"] == [("approach", 5.0), ("approach", 3.0), ("approach", 1.5), ("approach", 0.5)]
    assert [p for p, k, _ in ev if k == "approach"] == [42900, 44300, 44700, 44900]       # 5% 在 4.9%、3% 在 1.6%（43,600 還差 3.2%，沒進 3%）、1.5% 在 0.7%、0.5% 在 0.2%


def test_jumping_over_tiers_reports_only_the_nearest_one():
    ev = run([40000, 44900])                                                       # 一口氣從 12.5% 到 0.2%
    assert [(p, k, t) for p, k, t in ev if k == "approach"] == [(44900, "approach", 0.5)]
    again = run([44900, 44950])                                                    # 同一個 state 內不會再報
    assert [e for e in again if e[1] == "approach"] != []                          # 新 state 重來才會報；下面測同 state


def test_same_state_does_not_repeat_and_reset_after_pulling_away():
    st = {}
    first = run([44000, 44100, 44000], state=st)                                   # 2.3%：報 3%；之後在同一級不重複
    assert [(k, t) for _, k, t in first if k == "approach"] == [("approach", 3.0)]
    assert run([43900, 44200], state=st) == []                                     # 還在 3% 這一級內
    run([41000], state=st)                                                         # 拉開到 7% 以外（9.8%）：級距作廢
    again = run([43000, 43700], state=st)                                          # 重新反彈：5% 與 3% 都重新報
    assert [(k, t) for _, k, t in again if k == "approach"] == [("approach", 5.0), ("approach", 3.0)]


def test_touch_and_reject_once_per_day():
    st = {}
    ev = il.next_events(lv_at(44800, high=45010), st, CFG, "20261202")            # 最高碰到 45,010
    assert [e["kind"] for e in ev] == ["approach", "touch"] or [e["kind"] for e in ev] == ["touch", "approach"] or {"touch"} <= {e["kind"] for e in ev}
    ev2 = il.next_events(lv_at(44400, high=45010), st, CFG, "20261202")           # 從最高點回落 1.4%：回落提醒
    assert [e["kind"] for e in ev2] == ["reject"]
    assert il.next_events(lv_at(44300, high=45010), st, CFG, "20261202") == []     # 當天不重複
    ev3 = il.next_events(lv_at(44800, high=45010), st, CFG, "20261203")           # 隔天重新記
    assert "touch" in [e["kind"] for e in ev3]


def test_touch_tolerance():
    ev = il.next_events(lv_at(44900, high=44940), {}, CFG, "d")                   # 最高 44,940 離 45,000 只差 0.13%：算碰到（容許 0.15%）
    assert "touch" in [e["kind"] for e in ev]
    ev = il.next_events(lv_at(44800, high=44900), {}, CFG, "d")                   # 差 0.22%：還沒碰到
    assert "touch" not in [e["kind"] for e in ev]


def test_crossing_up_and_down_and_no_daily_repeat_when_above():
    st = {}
    ev = []
    for p in (44900, 45100, 45200, 44800):                                         # 下 → 上 → 上 → 下
        ev += [(p, e["kind"]) for e in il.next_events(lv_at(p), st, CFG, "20261202")]
    kinds = [k for _, k in ev]
    assert ("45100", "above") == (str(ev[kinds.index("above")][0]), "above") and kinds.count("above") == 1
    assert kinds.count("below") == 1 and ev[kinds.index("below")][0] == 44800
    # 長期都在季線上面：隔天、再隔天都不會天天報「站上」
    st2 = {}
    il.next_events(lv_at(46000), st2, CFG, "20261202")
    assert il.next_events(lv_at(46100), st2, CFG, "20261203") == [] and il.next_events(lv_at(46200), st2, CFG, "20261204") == []


def test_dropping_below_is_not_a_rebound_approach():
    st = {}
    il.next_events(lv_at(45500), st, CFG, "d1")                                    # 在季線上
    ev = il.next_events(lv_at(44900), st, CFG, "d1")                               # 跌破（離線 0.2%）
    assert [e["kind"] for e in ev] == ["below"]                                    # 不報「反彈接近 0.5%」
    assert il.next_events(lv_at(44950), st, CFG, "d1") == []                       # 在附近來回也不報
    il.next_events(lv_at(41000), st, CFG, "d2")                                    # 跌遠了
    ev = il.next_events(lv_at(43700), st, CFG, "d2")                               # 重新反彈到 2.9%
    assert [(e["kind"], e.get("tier")) for e in ev] == [("approach", 3.0)] or ("approach", 5.0) in [(e["kind"], e.get("tier")) for e in ev]


def test_first_run_above_is_silent_and_empty_levels():
    assert il.next_events(lv_at(46000), {}, CFG, "d") == [] and il.next_events(None, {}, CFG, "d") == []


# ---------------------------------------------------------------- 文字

def test_messages_contain_the_numbers_you_need():
    lv = lv_at(43500, high=43600)
    t = il.message({"kind": "approach", "tier": 3.0}, lv, -0.69, {**CFG, "note": "反彈到季線附近＝你說的減碼區"})
    assert "接近季線" in t and "3%" in t and "還差 3.4%" in t and "43,500" in t and "45,000" in t and "-0.69%" in t
    assert "月線 40,500" in t and "年線" in t and "減碼區" in t and "還在下彎" in t
    assert "碰到季線" in il.message({"kind": "touch"}, lv_at(44990, high=45010), None, CFG)
    assert "站上季線" in il.message({"kind": "above"}, lv_at(45100), None, CFG)
    assert "跌破季線" in il.message({"kind": "below"}, lv_at(44900), None, CFG)
    assert "回落" in il.message({"kind": "reject"}, lv_at(44400, high=45010), None, CFG)


def test_context_line_and_slope_note():
    line = il.context_line(lv_at(41252.0))
    assert "加權 41,252" in line and "季線 45,000" in line and "距季線 還差 +9.1%" in line and "月線 40,500" in line
    assert "之上" in il.context_line(lv_at(46000))
    assert "下彎" in il.slope_note(lv_at(41252, slope_day=-30)) and "上揚" in il.slope_note(lv_at(41252, slope_day=40)) and "走平" in il.slope_note(lv_at(41252, slope_day=0.2))
    assert il.slope_note({**lv_at(41252), "slope_day": None}) == ""


def test_real_settings_load_and_are_sane():
    cfg = il.settings()
    assert cfg["enabled"] and cfg["ma"] == 60 and sorted(cfg["approach_pct"], reverse=True) == cfg["approach_pct"]
    assert cfg["reset_pct"] > max(cfg["approach_pct"]) and "減碼" in cfg["note"]
    assert config.settings()["index_levels"]["ma"] == 60


def test_no_touch_alert_when_the_day_started_above_the_line():
    st = {}
    il.next_events(lv_at(45300, high=45300), st, CFG, "d1")                      # 今天先在季線上面
    ev = il.next_events(lv_at(44700, high=45300), st, CFG, "d1")                 # 跌破；今天最高 45,300 當然碰過季線，但不是反彈碰到
    assert [e["kind"] for e in ev] == ["below"]
    assert il.next_events(lv_at(44600, high=45300), st, CFG, "d1") == []
    nxt = il.next_events(lv_at(44800, high=44800), st, CFG, "d2")                # 隔天從下面反彈，才有 touch／approach 的資格
    assert [e["kind"] for e in nxt] == []                                         # 還沒到級距（離線 0.4% 但剛跌破的級距已記為經過，要拉開 7% 以外才重算）


# ---------------------------------------------------------------- cli 串接

from datetime import datetime  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402

from market_intel import cli  # noqa: E402
from market_intel.utils import TW_TZ  # noqa: E402


def quote(price, high=None, chg=-0.3, date="20261203"):
    return NS(price=price, high=high if high is not None else price, change_pct=chg, date=date)


def setup_state(monkeypatch, tmp_path, closes=None):
    """季線約 45,000：前 59 筆收盤平均 45,000。"""
    sent = []
    monkeypatch.setattr(cli, "INDEX_LEVELS_PATH", tmp_path / "index_levels.json")
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    closes = closes or [45000.0] * 70
    monkeypatch.setattr(cli, "_index_closes", lambda range_="2y", through_yesterday=True: list(closes))
    return sent, cli._index_levels_setup()


def test_realtime_check_pushes_each_tier_once_and_persists_state(monkeypatch, tmp_path):
    sent, il_ = setup_state(monkeypatch, tmp_path)
    t = datetime(2026, 12, 3, 10, 0, tzinfo=TW_TZ)
    assert il_ and il_["cfg"]["ma"] == 60
    # 季線＝(59×45,000＋現在)/60，現在 41,252 → 約 44,938；還差約 8.9%
    assert cli._index_levels_check(il_, {"加權指數": quote(41252.0)}, t) == [] and sent == []
    out = cli._index_levels_check(il_, {"加權指數": quote(43000.0)}, t)           # 還差約 4.5%：5% 這一級
    assert len(out) == 1 and "接近季線" in out[0] and sent[0][0] == "market"
    assert cli._index_levels_check(il_, {"加權指數": quote(43050.0)}, t) == []      # 同一級不重複
    out = cli._index_levels_check(il_, {"加權指數": quote(44500.0, high=44600.0)}, t)   # 一次跳到 1.0% 以內：只報 1.5% 這一級
    assert len(out) == 1 and "級距 1.5%" in out[0]
    saved = json.loads(cli.INDEX_LEVELS_PATH.read_text(encoding="utf-8"))
    assert saved["tiers"] and saved["day"] == "20261203"
    # 重新啟動（新的 setup）會從檔案接續，不會把同一級再報一次
    again = cli._index_levels_setup()
    assert cli._index_levels_check(again, {"加權指數": quote(44550.0, high=44600.0)}, t) == []


def test_realtime_check_ignores_stale_or_early_quotes(monkeypatch, tmp_path):
    sent, il_ = setup_state(monkeypatch, tmp_path)
    t = datetime(2026, 12, 3, 10, 0, tzinfo=TW_TZ)
    assert cli._index_levels_check(il_, {"加權指數": quote(44900.0, date="20261202")}, t) == []                    # 資料日期不是今天（休市）
    assert cli._index_levels_check(il_, {"加權指數": quote(44900.0)}, datetime(2026, 12, 3, 9, 1, tzinfo=TW_TZ)) == []   # 09:05 之前不提醒
    assert cli._index_levels_check(il_, {}, t) == [] and cli._index_levels_check(il_, {"加權指數": quote(None)}, t) == []
    assert sent == [] and not cli.INDEX_LEVELS_PATH.exists()


def test_setup_is_off_without_enough_history_or_when_disabled(monkeypatch, tmp_path):
    sent, il_ = setup_state(monkeypatch, tmp_path, closes=[45000.0] * 30)
    assert il_ is None
    monkeypatch.setattr(index_levels_module(), "settings", lambda: {**il.DEFAULTS, "enabled": False})
    monkeypatch.setattr(cli, "_index_closes", lambda *a, **k: [45000.0] * 70)
    assert cli._index_levels_setup() is None


def index_levels_module():
    return cli.index_levels


def test_report_markdown_and_summary_lines(monkeypatch, tmp_path):
    closes = [46000.0] * 40 + [44000.0] * 20 + [41252.0]          # 到今天收盤 41,252
    setup_state(monkeypatch, tmp_path, closes=closes)
    md = cli._index_levels_markdown()
    assert md.startswith("\n## 大盤位置（均線）") and "| 季線（60 日） |" in md and "| 週線（5 日） |" in md and "減碼區" in md
    line = cli._index_levels_line()
    assert line.startswith("📏 加權 41,252") and "距季線 還差" in line
    summary = cli.build_summary(datetime(2026, 12, 3, 16, 36, tzinfo=TW_TZ), None, None, {}, line)
    assert summary.splitlines()[1] == line
    assert "📏" not in cli.build_summary(datetime(2026, 12, 3, 16, 36, tzinfo=TW_TZ), None, None, {})
    monkeypatch.setattr(cli, "_index_closes", lambda *a, **k: None)
    assert cli._index_levels_markdown() == "" and cli._index_levels_line() == ""


def test_overnight_line_gets_the_distance_to_the_line(monkeypatch, tmp_path):
    setup_state(monkeypatch, tmp_path)
    monkeypatch.setattr(cli.overnight, "parts", lambda: ("night", "quotes", "ass"))
    monkeypatch.setattr(cli.overnight, "short_line", lambda *a: "夜盤 +0.4%｜加權現在 -0.3%")
    line = cli._overnight_line({"加權指數": quote(43000.0)})
    assert line.splitlines()[0] == "夜盤 +0.4%｜加權現在 -0.3%" and "距季線 還差" in line.splitlines()[1]
    monkeypatch.setattr(cli, "_index_closes", lambda *a, **k: None)
    assert cli._overnight_line({"加權指數": quote(43000.0)}) == "夜盤 +0.4%｜加權現在 -0.3%"        # 抓不到日 K：只是少一行


def test_manual_command_prints_or_pushes(monkeypatch, tmp_path, capsys):
    sent, _ = setup_state(monkeypatch, tmp_path, closes=[45000.0] * 59 + [41252.0])
    cli.cmd_index_levels(NS(push=False))
    assert "距季線" in capsys.readouterr().out and sent == []
    cli.cmd_index_levels(NS(push=True))
    assert sent and sent[0][1].startswith("📏 大盤位置")
