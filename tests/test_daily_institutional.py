"""盤後報告等三大法人公布（cli._institutional_when_ready）：12/1 17:07 開跑的報告，證交所 17:09 還沒公布今天的三大法人，
報告拿到前一天（11/30）的資料，選股分數裡的『法人買 X 億』就是前一天的。現在改成：今天是交易日但法人還是前一天的，就等（最多 60 分鐘），
等不到就用前一天的、報告註明、而且不計入選股分數。"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from market_intel import cli, config
from market_intel.fetchers import tw_daily
from market_intel.utils import TW_TZ

TODAY, YESTERDAY = date(2026, 12, 1), date(2026, 11, 30)
INST = pd.DataFrame({"code": ["2330"], "foreign": [1000.0], "trust": [0.0]})


def day_of(d: str | None) -> pd.DataFrame:
    df = pd.DataFrame({"code": ["2330"], "close": [100.0]})
    if d:
        df.attrs["date"] = d
    return df


class Clock:
    """假的時間：sleep 會讓 now_tw 與 time.monotonic 一起往前走。"""

    def __init__(self, hh=17, mm=10):
        self.now = datetime(2026, 12, 1, hh, mm, tzinfo=TW_TZ)
        self.mono = 1000.0
        self.sleeps = []

    def sleep(self, s):
        self.sleeps.append(s)
        self.mono += s
        from datetime import timedelta
        self.now += timedelta(seconds=s)


def setup(monkeypatch, clock, results, conf=None):
    """results＝fetch_latest_institutional 依序回傳的 (日期, DataFrame)；用完就一直回最後一個。"""
    calls = []

    def fetch():
        calls.append(1)
        return results[min(len(calls) - 1, len(results) - 1)]
    monkeypatch.setattr(tw_daily, "fetch_latest_institutional", fetch)
    monkeypatch.setattr(cli, "now_tw", lambda: clock.now)
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock.mono)
    monkeypatch.setattr(config, "settings", lambda: {"daily": {"inst_wait": conf}} if conf is not None else {})
    return calls


def test_no_waiting_when_fresh_or_holiday_or_market_date_unknown(monkeypatch):
    c = Clock()
    calls = setup(monkeypatch, c, [(TODAY, INST)])
    assert cli._institutional_when_ready(day_of("2026-12-01"), c.sleep)[0] == TODAY and c.sleeps == [] and len(calls) == 1      # 已經是今天的
    calls = setup(monkeypatch, c, [(YESTERDAY, INST)])
    assert cli._institutional_when_ready(day_of("2026-11-30"), c.sleep)[0] == YESTERDAY and c.sleeps == []                      # 行情還是前一天：今天休市或行情還沒更新
    assert cli._institutional_when_ready(day_of(None), c.sleep)[0] == YESTERDAY and c.sleeps == []                              # 行情日期讀不到：不等


def test_waits_until_the_institutional_data_is_published(monkeypatch):
    c = Clock()
    calls = setup(monkeypatch, c, [(YESTERDAY, INST), (YESTERDAY, INST), (TODAY, INST)])
    d, inst = cli._institutional_when_ready(day_of("2026-12-01"), c.sleep)
    assert d == TODAY and not inst.empty and c.sleeps == [150, 150] and len(calls) == 3


def test_gives_up_after_the_maximum_wait_and_returns_the_old_data(monkeypatch):
    c = Clock()
    calls = setup(monkeypatch, c, [(YESTERDAY, INST)])
    d, _ = cli._institutional_when_ready(day_of("2026-12-01"), c.sleep)
    assert d == YESTERDAY and len(c.sleeps) == 24 and sum(c.sleeps) == 3600          # 60 分鐘、每 150 秒一次
    assert not cli._inst_is_fresh(day_of("2026-12-01"), d)


def test_stops_at_the_cutoff_time_and_can_be_switched_off(monkeypatch):
    c = Clock(18, 50)
    setup(monkeypatch, c, [(YESTERDAY, INST)])
    cli._institutional_when_ready(day_of("2026-12-01"), c.sleep)
    assert sum(c.sleeps) <= 600                                                      # 19:00 一到就不等（18:50 起最多再等 10 分鐘）
    c = Clock()
    setup(monkeypatch, c, [(YESTERDAY, INST)], conf={"max_minutes": 0})
    assert cli._institutional_when_ready(day_of("2026-12-01"), c.sleep)[0] == YESTERDAY and c.sleeps == []     # max_minutes: 0＝不等
    c = Clock()
    setup(monkeypatch, c, [(YESTERDAY, INST)], conf={"max_minutes": 10, "poll_seconds": 60, "until": "23:00"})
    cli._institutional_when_ready(day_of("2026-12-01"), c.sleep)
    assert c.sleeps == [60] * 10                                                     # 設定檔可以改


def test_inst_is_fresh_only_when_it_matches_the_market_date():
    assert cli._inst_is_fresh(day_of("2026-12-01"), TODAY) is True
    assert cli._inst_is_fresh(day_of("2026-12-01"), YESTERDAY) is False
    assert cli._inst_is_fresh(day_of(None), YESTERDAY) is True                       # 行情日期讀不到就不判斷
    assert cli._inst_is_fresh(day_of("2026-12-01"), None) is False                   # 沒有法人資料
    assert cli._market_date(day_of("2026-12-01")) == TODAY and cli._market_date(day_of("亂碼")) is None and cli._market_date(pd.DataFrame()) is None


def test_real_settings_have_the_wait_defaults():
    conf = config.settings()["daily"]["inst_wait"]
    assert {**cli.INST_WAIT_DEFAULTS, **conf} == cli.INST_WAIT_DEFAULTS
