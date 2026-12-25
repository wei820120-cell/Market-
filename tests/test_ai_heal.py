"""盤前自我修復（cli._ai_heal、ai_judge.heal_needed）與休市日行事曆的接線（盤前決策包、_market_open_today、盤後略過）。

合成資料：60 檔的小宇宙（自我修復要有 50 檔以上的日 K 才算抓得夠）。"""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from test_trade_ai import (LAST_BAR, NOW, TZ, _trade_args, add_bar, ai_on, bars,  # noqa: F401  ai_on 是 fixture
                           index_frame, post_packet)

from market_intel import cli, notify
from market_intel.fetchers.tw_realtime import Quote
from market_intel.trade import ai_judge, holidays

CODES = [f"{3000 + i}" for i in range(60)]
UNIVERSE = {c: {"std": "AAF", "mini": "AAM"} for c in CODES}


def wire(monkeypatch, now=NOW, bars_end=LAST_BAR, short_data: bool = False):
    """把網路函式換成合成資料。回傳 _yahoo_histories 每次被問到的檔數（看有沒有重抓全市場）。"""
    asked: list[int] = []
    listings = {c: {"name": f"股{c}", "market": "tse"} for c in CODES}

    def hist(want, listings_, range_="3mo"):
        asked.append(len(want))
        if short_data and len(want) > 30:
            want = want[:10]                                      # 全市場那次只回 10 檔：抓得不夠
        return {c: bars(breakout=(int(c) % 4 == 0), base=100 + int(c) % 50, end=bars_end) for c in want}
    idx = index_frame(end=bars_end)
    monkeypatch.setattr(cli, "now_tw", lambda: now)
    monkeypatch.setattr(ai_judge, "now_tw", lambda: now)
    monkeypatch.setattr(cli, "_listings", lambda: listings)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: UNIVERSE)
    monkeypatch.setattr(cli, "_yahoo_histories", hist)
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y": (idx, None))
    monkeypatch.setattr(cli, "_margin_rates", lambda: {c: 0.2 for c in CODES})
    monkeypatch.setattr(cli.overnight, "build", lambda *a, **k: ("🌙 開盤前環境", "green"))
    return asked


def seed(pool_asof: str | None, levels_asof: str | None, codes=("3000",)):
    """存一份候選池與關卡（asof＝None 就不存）。"""
    if pool_asof:
        ai_judge._write_json(ai_judge.POOL_PATH, {"asof": pool_asof, "codes": {c: {"sources": ["日線突破", "昨晚候選池"], "quality": 1} for c in codes}})
    if levels_asof:
        ai_judge.save_levels({c: {"hh20": 1.0, "ma60": 1.0, "atr": 1.0, "avg_lots": 1000.0, "ret20": 0.0} for c in codes}, levels_asof)


# ---------------------------------------------------------------- 該不該重建（heal_needed）

def test_heal_needed_tells_missing_stale_and_fresh_apart(ai_on):
    assert ai_judge.heal_needed(NOW) == ["候選池沒有存檔", "關卡沒有存檔"]
    seed(LAST_BAR, "2026-12-07")
    assert ai_judge.heal_needed(NOW) == ["關卡只到 2026-12-07（最新應該是 2026-12-09）"]
    seed(LAST_BAR, LAST_BAR)
    assert ai_judge.heal_needed(NOW) == []
    ai_judge._write_json(ai_judge.POOL_PATH, {"asof": LAST_BAR, "codes": {}})            # 昨晚真的沒有候選：新鮮但是空的，不用重建
    assert ai_judge.heal_needed(NOW) == [] and ai_judge.load_pool() == {}


def test_heal_needed_follows_the_trading_calendar(ai_on, monkeypatch):
    mon = datetime(2026, 12, 28, 8, 35, tzinfo=TZ)                                         # 12/25 休市：週一盤前要的是週四（12/24）的資料
    monkeypatch.setattr(ai_judge, "now_tw", lambda: mon)
    seed("2026-12-24", "2026-12-24")
    assert ai_judge.heal_needed(mon) == []
    seed("2026-12-23", "2026-12-24")
    assert ai_judge.heal_needed(mon) == ["候選池只到 2026-12-23（最新應該是 2026-12-24）"]
    after_cny = datetime(2027, 2, 11, 8, 35, tzinfo=TZ)                                     # 春節後第一天：最新一根是 2/1，9 天前也算新鮮
    monkeypatch.setattr(ai_judge, "now_tw", lambda: after_cny)
    seed("2027-02-01", "2027-02-01")
    assert ai_judge.heal_needed(after_cny) == []
    assert set(ai_judge.load_pool()) == {"3000"} and set(ai_judge.load_levels()) == {"3000"}     # 沒有被「超過 5 天」丟掉
    seed("2027-01-29", "2027-02-01")
    assert ai_judge.heal_needed(after_cny) == ["候選池只到 2027-01-29（最新應該是 2027-02-01）"]
    assert ai_judge.load_pool() == {}                                                       # 少了一個交易日的候選池太舊，不用


def test_fresh_keeps_the_old_five_day_rule_when_the_calendar_has_no_entry(ai_on, monkeypatch):
    monkeypatch.setattr(ai_judge, "now_tw", lambda: datetime(2031, 6, 11, 8, 35, tzinfo=TZ))   # 行事曆沒涵蓋的年份：原本「5 天內」的判斷照舊
    seed("2031-06-06", "2031-06-03")
    assert set(ai_judge.load_pool()) == {"3000"} and ai_judge.load_levels() == {}


def test_heal_is_remembered_for_the_day(ai_on):
    assert ai_judge.heal_note("2026-12-10") == ""
    ai_judge.heal_record("2026-12-10", "候選池沒有存檔；已重建")
    assert ai_judge.heal_needed(NOW) == [] and ai_judge.heal_note("2026-12-10") == "候選池沒有存檔；已重建"
    assert ai_judge.heal_note("2026-12-11") == ""


def test_packet_carries_the_heal_note_only_when_there_is_one(ai_on):
    from test_trade_ai import make_inp
    assert "heal" not in ai_judge.build_packet("pre", NOW, make_inp())
    assert ai_judge.build_packet("pre", NOW, make_inp(heal="候選池沒有存檔"))["heal"] == "候選池沒有存檔"


# ---------------------------------------------------------------- 盤前決策包的自我修復（cli）

def test_cold_start_rebuilds_pool_and_levels_without_touching_the_packet_files(ai_on, monkeypatch):
    asked = wire(monkeypatch)
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["heal"].startswith("候選池沒有存檔、關卡沒有存檔；已用 60 檔全市場日 K（到 2026-12-09）當場重建，候選 ")
    pool, levels = ai_judge.load_pool(), ai_judge.load_levels()
    assert pool and all("昨晚候選池" in v["sources"] for v in pool.values()) and set(levels) == set(CODES)
    assert json.loads(ai_judge.POOL_PATH.read_text(encoding="utf-8"))["asof"] == LAST_BAR               # 資料日期是最後一根日 K，不是今天
    assert json.loads(ai_judge.LEVELS_PATH.read_text(encoding="utf-8"))["asof"] == LAST_BAR
    assert pk["id"] == "2026-12-10-pre" and pk["candidates"] and {c["code"] for c in pk["candidates"]} <= set(pool)
    assert all("昨晚候選池" in c["sources"] for c in pk["candidates"])
    assert json.loads((ai_judge.PACKET_DIR / "latest.json").read_text(encoding="utf-8"))["id"] == "2026-12-10-pre"
    assert not (ai_judge.PACKET_DIR / f"{LAST_BAR}-post.json").exists()                            # 重建用的盤後決策包不存檔、不是 Claude 要讀的
    assert asked[0] == 60 and asked[1] == 0                                                         # 全市場抓一次；盤前決策包要的日 K 直接用，不重抓
    assert ai_judge.heal_note("2026-12-10") == pk["heal"]


def test_a_retry_in_the_same_morning_does_not_rebuild_again(ai_on, monkeypatch):
    asked = wire(monkeypatch)
    first = cli._ai_slot_packet("pre", NOW)
    asked.clear()
    second = cli._ai_slot_packet("pre", NOW)
    assert second["heal"] == first["heal"] and max(asked) < 60                                      # 沿用說明、不重抓全市場


def test_nothing_is_rebuilt_when_last_nights_files_are_there(ai_on, monkeypatch):
    asked = wire(monkeypatch)
    seed(LAST_BAR, LAST_BAR, codes=("3000", "3004"))
    pk = cli._ai_slot_packet("pre", NOW)
    assert "heal" not in pk and max(asked) <= 2 and {c["code"] for c in pk["candidates"]} <= {"3000", "3004"}
    assert ai_judge.heal_note("2026-12-10") == ""


def test_a_stale_pool_is_rebuilt_and_only_the_stale_part_is_named(ai_on, monkeypatch):
    wire(monkeypatch)
    seed("2026-12-07", LAST_BAR)
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["heal"].startswith("候選池只到 2026-12-07（最新應該是 2026-12-09）；已用 60 檔")
    assert json.loads(ai_judge.POOL_PATH.read_text(encoding="utf-8"))["asof"] == LAST_BAR


def test_a_failed_rebuild_keeps_the_old_files_and_still_builds_the_packet(ai_on, monkeypatch):
    asked = wire(monkeypatch, short_data=True)
    seed("2026-12-07", "2026-12-07")
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["id"] == "2026-12-10-pre" and "候選池只到 2026-12-07" in pk["heal"] and "當場重建失敗（RuntimeError）" in pk["heal"]
    assert json.loads(ai_judge.POOL_PATH.read_text(encoding="utf-8"))["asof"] == "2026-12-07"       # 舊的存檔原封不動
    asked.clear()
    again = cli._ai_slot_packet("pre", NOW)
    assert again["heal"] == pk["heal"] and max(asked) < 60                                          # 失敗了也不在同一個早上一直重抓


def test_mid_slot_never_rebuilds(ai_on, monkeypatch):
    now = datetime(2026, 12, 10, 13, 5, tzinfo=TZ)
    asked = wire(monkeypatch, now=now)
    monkeypatch.setattr(cli.sector_flow, "expected_fraction", lambda n: 0.9)
    monkeypatch.setattr(cli.tw_realtime, "fetch_quotes", lambda codes, listings: {})
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {})
    pk = cli._ai_slot_packet("mid", now)
    assert "heal" not in pk and max(asked) < 60 and ai_judge.heal_note("2026-12-10") == ""
    ai_judge.heal_record("2026-12-10", "候選池沒有存檔；已用 250 檔全市場日 K 當場重建")          # 早上盤前重建過：收盤前的決策包不帶這句（那是盤前的事）
    pk = cli._ai_slot_packet("mid", now)
    assert "heal" not in pk and ai_judge.heal_note("2026-12-10").startswith("候選池沒有存檔")


# ---------------------------------------------------------------- 休市日行事曆的接線

CLOSED = datetime(2026, 12, 25, 8, 35, tzinfo=TZ)                                             # 行憲紀念日（週五）


def test_pre_packet_on_a_calendar_holiday_says_closed_and_lists_nothing(ai_on, monkeypatch):
    asked = wire(monkeypatch, now=CLOSED)
    pk = cli._ai_slot_packet("pre", CLOSED)
    assert pk["id"] == "2026-12-25-pre" and pk["market_open_today"] is False and pk["candidates"] == []
    assert "heal" not in pk and max(asked) < 60                                                 # 休市日不為了重建名單去抓全市場


def test_pre_packet_on_an_unlisted_day_never_claims_the_market_is_open(ai_on, monkeypatch):
    wire(monkeypatch)
    seed(LAST_BAR, LAST_BAR)
    assert cli._ai_slot_packet("pre", NOW)["market_open_today"] is None                          # 行事曆沒列＝不知道，不是「有開」


def _indices(date):
    return lambda: {"加權指數": Quote(code="t00", name="加權指數", market="tse", price=1.0, prev_close=1.0, open=1.0, high=1.0, low=1.0,
                                      volume_lots=1.0, time="09:10:00", date=date)}


def test_market_open_today_uses_the_calendar_but_live_quotes_win(monkeypatch):
    noon = datetime(2026, 12, 25, 13, 8, tzinfo=TZ)
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", _indices("20261224"))
    assert cli._market_open_today(noon) is False
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {})
    assert cli._market_open_today(noon) is False                                                # 報價抓不到：行事曆說休市就是休市（以前是 None）
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: (_ for _ in ()).throw(RuntimeError("連線失敗")))
    assert cli._market_open_today(noon) is False
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", _indices("20261225"))
    assert cli._market_open_today(noon) is True                                                 # 行事曆萬一寫錯：報價日期是今天，以報價為準
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {})
    assert cli._market_open_today(NOW) is None                                                  # 行事曆沒列的日子：和以前一樣
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", _indices("20261209"))
    assert cli._market_open_today(NOW) is False


def test_the_deadline_notice_stays_quiet_on_a_calendar_holiday_even_if_quotes_fail(ai_on, monkeypatch):
    late = datetime(2026, 12, 25, 9, 15, tzinfo=TZ)
    monkeypatch.setattr(ai_judge, "now_tw", lambda: late)
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", lambda: {})
    sent = []
    assert ai_judge.deadline_notice(late, send=lambda t: sent.append(t), is_open=lambda: cli._market_open_today(late)) is None
    assert sent == []
    monkeypatch.setattr(cli, "_market_open_today", lambda now: None)                             # 平常日、報價抓不到：還是會提醒（和以前一樣）
    open_day = datetime(2026, 12, 10, 9, 15, tzinfo=TZ)
    monkeypatch.setattr(ai_judge, "now_tw", lambda: open_day)
    assert ai_judge.deadline_notice(open_day, send=lambda t: sent.append(t) or True, is_open=lambda: cli._market_open_today(open_day))
    assert len(sent) == 1


def _post_day(monkeypatch, tmp_path, now, quote_date, bars_end=LAST_BAR):
    from market_intel import net, research
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(net, "get_json", lambda *a, **k: [])
    asked = wire(monkeypatch, now=now, bars_end=bars_end)
    monkeypatch.setattr(cli.tw_realtime, "fetch_indices", _indices(quote_date))
    monkeypatch.setattr(ai_judge, "fetch_pending", lambda *a, **k: {})
    monkeypatch.setattr(cli, "_market_stress_section", lambda *a, **k: "")
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    return asked, sent


def test_post_on_a_calendar_holiday_does_not_fetch_the_whole_market(ai_on, monkeypatch, tmp_path):
    now = datetime(2026, 12, 25, 15, 40, tzinfo=TZ)
    asked, sent = _post_day(monkeypatch, tmp_path, now, "20261224")
    cli.cmd_trade(_trade_args())
    assert asked == [] and sent == []                                                            # 以前休市日每一輪都重抓全市場日 K，一路等到 18:30
    assert json.loads((tmp_path / "state" / "trade" / "slots.json").read_text())["post"] == "2026-12-25"
    cli.cmd_trade(_trade_args())                                                                 # 下一輪：今天已經標過了
    assert asked == []


def test_post_still_runs_when_live_quotes_show_the_market_opened(ai_on, monkeypatch, tmp_path):
    """行事曆萬一把真的有開的日子列成休市：報價日期是今天，盤後照常結算（不能漏掉一天的停損與出場）。"""
    now = datetime(2026, 12, 25, 15, 40, tzinfo=TZ)
    asked, sent = _post_day(monkeypatch, tmp_path, now, "20261225")
    cli.cmd_trade(_trade_args())
    assert asked and asked[0] >= 60


def test_post_still_runs_on_an_unlisted_day_even_if_the_quote_date_looks_old(ai_on, monkeypatch, tmp_path):
    """行事曆沒列的日子（颱風假事先列不出來）：不能只憑「加權報價的日期不是今天」就跳過盤後——報價資料落後時會漏掉當天的停損與出場。
    要「報價不是今天」而且「行事曆列了休市」兩個都成立才略過。"""
    now = datetime(2026, 12, 10, 15, 40, tzinfo=TZ)
    asked, sent = _post_day(monkeypatch, tmp_path, now, "20261209")
    cli.cmd_trade(_trade_args())
    assert asked and asked[0] >= 60


def test_post_close_writes_the_performance_file_without_an_extra_push(ai_on, monkeypatch, tmp_path):
    """盤後結算完（日 K 到今天）：績效總覽檔寫出來；它只是 state/ 底下多一個檔，不多推一則訊息。"""
    from market_intel.trade import performance
    now = datetime(2026, 12, 24, 15, 40, tzinfo=TZ)
    asked, sent = _post_day(monkeypatch, tmp_path, now, "20261224", bars_end="2026-12-24")
    assert not performance.PATH.exists()
    cli.cmd_trade(_trade_args())
    text = performance.PATH.read_text(encoding="utf-8")
    assert text.startswith("# 📊 績效總覽") and "### 實單（你回報的成交）" in text and "### 模擬帳 B" in text
    assert sent and all("績效總覽" not in body for _, body in sent)                                   # 盤後報告照推，但沒有多出績效的訊息


def test_manual_post_is_never_skipped_by_the_calendar(ai_on, monkeypatch, tmp_path):
    now = datetime(2026, 12, 25, 15, 40, tzinfo=TZ)
    asked, sent = _post_day(monkeypatch, tmp_path, now, "20261224")
    cli.cmd_trade(_trade_args(auto=False, post=True))                                            # 手動指令：用最近一個交易日結算，行事曆不攔
    assert asked and asked[0] >= 60
