"""台股休市日行事曆（config/market_holidays.yaml、trade/holidays.py）。

行事曆寫錯的代價：把真的有開的日子當休市，AI 那天不進場；所以除了讀取的邏輯，連檔案內容也要檢查（每個日子都是平日、沒有重複、
2026 年的天數和證交所公告的全年交易日數對得上）。
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from market_intel.trade import holidays as hd
from market_intel.utils import TW_TZ


def test_the_shipped_calendar_is_clean():
    cal = hd.load()
    assert cal, "行事曆檔案讀不到或是空的"
    for day, why in cal.items():
        assert datetime.strptime(day, "%Y-%m-%d").weekday() < 5, f"{day} 是週末，不用列"
        assert why and why != "休市", f"{day} 沒寫原因"
    raw_keys = [line.split(":")[0] for line in hd.PATH.read_text(encoding="utf-8").splitlines()
                if line[:2] == "20" and ":" in line]
    assert len(raw_keys) == len(set(raw_keys)) == len(cal), "有重複的日期，或有日期被略過（格式不對）"


def test_2026_matches_the_published_trading_day_count():
    """證交所公告 2026 全年交易日 243 天：261 個平日 − 18 個排定的休市日（含春節前兩天只辦理結算交割、沒有交易的日子）。
    颱風臨時休市（2026-07-10 巴威、2026-10-23 薔琵）不在公告的 243 天裡，事後補列，所以分開對帳。"""
    weekdays = sum(1 for d in pd.bdate_range("2026-01-01", "2026-12-31"))
    closed_2026 = {d: why for d, why in hd.load().items() if d.startswith("2026-")}
    typhoon = {d for d, why in closed_2026.items() if "颱風" in why}
    scheduled = [d for d in closed_2026 if d not in typhoon]
    assert weekdays == 261 and len(scheduled) == 18
    assert weekdays - len(scheduled) == 243
    assert typhoon == {"2026-07-10", "2026-10-23"} and weekdays - len(closed_2026) == 241


def test_known_closures_and_open_days():
    assert hd.closed("2026-12-25") == "行憲紀念日"                           # 2026-12-25 證交所休市（這個日子是排程驗證時查證過的）
    assert hd.is_closed("2026-02-27") and hd.is_closed("2026-04-06") and hd.is_closed("2027-02-10")
    assert not hd.is_closed("2026-12-28")                                    # 週一開盤（AI 模擬的第一個交易日）
    assert not hd.is_closed("2026-12-24") and not hd.is_closed("2026-12-31")
    assert not hd.is_closed("2026-02-11") and not hd.is_closed("2026-02-23")    # 春節前最後交易日、春節後開紅盤
    assert not hd.is_closed("2027-02-01") and not hd.is_closed("2027-02-11")
    assert hd.closed("2031-01-01") is None                                   # 沒列的年份＝不知道（None），不是開市也不是休市


def test_typhoon_closures_are_listed_and_move_the_previous_trading_day():
    assert "颱風" in hd.closed("2026-07-10") and "颱風" in hd.closed("2026-10-23")
    assert hd.previous_trading_day("2026-07-13") == "2026-07-09"            # 7/10（週五）颱風休市
    assert hd.previous_trading_day("2026-10-27") == "2026-10-22"            # 10/23 颱風、10/24～25 週末、10/26 光復節補假


def test_all_the_date_types_are_accepted():
    assert hd.is_closed(date(2026, 12, 25)) and hd.is_closed(datetime(2026, 12, 25, 8, 30, tzinfo=TW_TZ))
    assert hd.is_closed(pd.Timestamp("2026-12-25")) and hd.is_closed("2026-12-25 08:30:00")
    assert not hd.is_closed(pd.Timestamp("2026-12-28"))


def test_a_missing_or_broken_file_means_no_calendar(tmp_path):
    assert hd.load(tmp_path / "nope.yaml") == {}
    bad = tmp_path / "bad.yaml"
    bad.write_text("這: [不是: 對照表\n", encoding="utf-8")
    assert hd.load(bad) == {} and not hd.is_closed("2026-12-25", bad)
    bad.write_text("- 2026-12-25\n- 2026-12-26\n", encoding="utf-8")                 # 清單不是對照表
    assert hd.load(bad) == {}
    bad.write_text("", encoding="utf-8")
    assert hd.load(bad) == {}


def test_bad_entries_are_skipped_but_good_ones_stay(tmp_path):
    f = tmp_path / "h.yaml"
    f.write_text('2026-12-25: 行憲紀念日\n2026-12-26: 週六（不用列）\n"2026-13-45": 不是真的日期\nabc: 亂寫\n2026-12-28:\n', encoding="utf-8")
    assert hd.load(f) == {"2026-12-25": "行憲紀念日", "2026-12-28": "休市"}        # 原因空白＝「休市」；週六、假日期、亂鍵略過
    f.write_text('2026-12-25: 行憲紀念日\n"2026-1-5": 月日沒補零（查詢時永遠對不上，不如略過）\n2026-1-6: 沒加引號也一樣是字串\n', encoding="utf-8")
    assert hd.load(f) == {"2026-12-25": "行憲紀念日"}


def test_previous_trading_day_skips_weekends_and_listed_closures():
    assert hd.previous_trading_day("2026-12-10") == "2026-12-09"
    assert hd.previous_trading_day("2026-12-28") == "2026-12-24"            # 週一：跳過週末，也跳過 12/25 行憲紀念日
    assert hd.previous_trading_day("2026-12-29") == "2026-12-28"
    assert hd.previous_trading_day("2026-02-23") == "2026-02-11"            # 春節後開紅盤：前一個交易日是封關日 2/11（2/12、2/13 只辦理結算交割）
    assert hd.previous_trading_day("2027-02-11") == "2027-02-01"
    assert hd.previous_trading_day(pd.Timestamp("2026-12-28 08:35")) == "2026-12-24"
    assert hd.previous_trading_day("2031-06-11") == "2031-06-10"             # 行事曆沒涵蓋的年份：只跳過週末


def test_previous_trading_day_with_a_custom_calendar(tmp_path):
    f = tmp_path / "h.yaml"
    f.write_text("2026-12-09: 臨時休市\n", encoding="utf-8")
    assert hd.previous_trading_day("2026-12-10", f) == "2026-12-08"
