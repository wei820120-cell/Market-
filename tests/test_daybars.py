"""決策包的日線補齊（trade/daybars.py）與它用的官方資料（tw_daily.fetch_taiex_bar、fetch_day_all 的各市場日期）。

背景：2026-12-29 起盤前決策包的日線每天落後一個交易日（Yahoo 早上還沒有前一個交易日那一根）；現在缺的那一根用證交所、櫃買的官方日行情補，
補不到才在決策包寫 bars_note。測試用合成資料，不連網（conftest 把官方資料預設換成「抓不到」）。"""
from __future__ import annotations

import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from test_ai_heal import CODES, seed, wire
from test_trade_ai import LAST_BAR, NOW, TZ, ai_on, bars, make_inp  # noqa: F401  ai_on 是 fixture

from market_intel import cli
from market_intel.fetchers import tw_daily
from market_intel.trade import ai_judge, daybars
from market_intel.trade import backtest as bt
from market_intel.trade import paper

DAY = LAST_BAR                # NOW（週四 12/10 盤前）的前一個交易日
BEHIND = "2026-12-08"         # 日線停在這天＝落後一個交易日
BAR = {"open": 17000.0, "high": 17100.0, "low": 16900.0, "close": 17050.0}
COLS = ["open", "high", "low", "close", "volume"]


def yahoo_like(end: str = BEHIND, n: int = 120, base: float = 100.0) -> pd.DataFrame:
    """像 Yahoo 的日線：時間戳是 UTC（台北 09:00＝UTC 01:00）。"""
    days = pd.bdate_range(end=end, periods=n)
    idx = pd.DatetimeIndex([pd.Timestamp(f"{d:%Y-%m-%d} 09:00", tz="Asia/Taipei").tz_convert("UTC") for d in days])
    close = pd.Series(np.linspace(base, base + 20, n), index=idx)
    return pd.DataFrame({"open": close * 0.995, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1e6})


def table(rows, dates=None, date=None) -> pd.DataFrame:
    """官方個股日行情的樣子。rows＝[(代號, 市場, 開, 高, 低, 收, 量)]；dates＝各市場的資料日期，date＝整份的資料日期。"""
    df = pd.DataFrame(rows, columns=["code", "market", "open", "high", "low", "close", "volume"])
    df["name"], df["change"], df["value"] = df["code"], 0.0, 0.0
    if dates is not None:
        df.attrs["dates"] = dates
    if date is not None:
        df.attrs["date"] = date
    return df


def official(monkeypatch, tbl=None, bar=BAR):
    monkeypatch.setattr(daybars, "_fetch_stocks", lambda: tbl)
    monkeypatch.setattr(daybars, "_fetch_index", lambda day: bar)


def official_for(codes, end: str = BEHIND, day: str = DAY, market: str = "tse") -> pd.DataFrame:
    """wire() 合成日線（停在 end）的每一檔，在 day 那天的官方行情：開＝前一根收盤、收＝+1%。"""
    rows = []
    for c in codes:
        last = bars(breakout=(int(c) % 4 == 0), base=100 + int(c) % 50, end=end)["close"].iloc[-1]
        rows.append((c, market, last, last * 1.02, last * 0.995, last * 1.01, 3e6))
    return table(rows, dates={"tse": day, "otc": day})


# ---------------------------------------------------------------- 補齊本身

def test_nothing_is_fetched_when_the_bars_are_current(monkeypatch):
    def boom(*a):
        raise AssertionError("日線沒缺，不該連官方資料")
    monkeypatch.setattr(daybars, "_fetch_stocks", boom)
    monkeypatch.setattr(daybars, "_fetch_index", boom)
    hist, idx = {"2609": yahoo_like(DAY)}, yahoo_like(DAY, base=17000.0)
    out = daybars.fill(NOW, hist, idx)
    assert out.hist is hist and out.index_df is idx and out.expected == DAY
    assert (out.patched, out.fixed, out.note, out.still, out.index_missing) == (0, "", "", [], False)


def test_the_missing_day_is_filled_from_the_official_table(monkeypatch):
    hist = {"2609": yahoo_like(), "6488": yahoo_like(base=500.0)}
    idx = yahoo_like(base=17000.0)
    before = {c: df.copy() for c, df in hist.items()}
    rows = {"2609": (60.8, 62.5, 60.7, 62.5, 18283199.0), "6488": (592.0, 618.0, 569.0, 571.0, 23332532.0)}
    official(monkeypatch, table([("2609", "tse", *rows["2609"]), ("6488", "otc", *rows["6488"])], dates={"tse": DAY, "otc": DAY}))
    out = daybars.fill(NOW, hist, idx)
    assert out.patched == 2 and out.index_patched and out.still == [] and not out.index_missing and out.note == ""
    for code, row in rows.items():
        df = out.hist[code]
        assert daybars.last_day(df) == DAY and len(df) == len(before[code]) + 1
        assert df.index[-1] == pd.Timestamp(f"{DAY} 01:00", tz="UTC")                         # 和 Yahoo 同一種時間戳（台北 09:00）
        assert tuple(df.iloc[-1][COLS]) == row
        pd.testing.assert_frame_equal(df.iloc[:-1], before[code])                           # 前面的一根都不動
        assert len(hist[code]) == len(before[code])                                           # 傳進來的不改
    assert daybars.last_day(out.index_df) == DAY and len(idx) == len(before["2609"])
    assert tuple(out.index_df.iloc[-1][COLS]) == (17000.0, 17100.0, 16900.0, 17050.0, 0.0)
    assert "個股 2 檔" in out.fixed and f"加權指數（Yahoo 停在 {BEHIND}）" in out.fixed and DAY in out.fixed


def test_stocks_that_are_already_current_are_left_alone(monkeypatch):
    hist = {"2609": yahoo_like(DAY), "6488": yahoo_like()}
    official(monkeypatch, table([("2609", "tse", 1.0, 1.0, 1.0, 1.0, 1.0), ("6488", "otc", 592.0, 618.0, 569.0, 571.0, 1e6)],
                                dates={"tse": DAY, "otc": DAY}))
    out = daybars.fill(NOW, hist, yahoo_like(DAY, base=17000.0))
    assert out.hist["2609"] is hist["2609"] and daybars.last_day(out.hist["6488"]) == DAY
    assert out.patched == 1 and "個股 1 檔" in out.fixed and "加權指數" not in out.fixed and out.note == ""


@pytest.mark.parametrize("stamp", ["2026-12-08", "2026-12-10"])      # 還沒更新（前一天的）／比預期新的：都不拿來補
def test_a_table_dated_another_day_is_not_used(monkeypatch, stamp):
    hist = {"2609": yahoo_like()}
    official(monkeypatch, table([("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6)], dates={"tse": stamp, "otc": stamp}), bar=None)
    out = daybars.fill(NOW, hist, yahoo_like(base=17000.0))
    assert out.patched == 0 and out.still == ["2609"] and out.hist["2609"] is hist["2609"] and out.fixed == ""
    assert f"資料日期是 {stamp}，不是 {DAY}" in out.note and "2609" in out.note and "加權指數日線只到 2026-12-08" in out.note


def test_each_market_is_judged_by_its_own_date(monkeypatch):
    hist = {"2609": yahoo_like(), "6488": yahoo_like()}
    official(monkeypatch, table([("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6), ("6488", "otc", 592.0, 618.0, 569.0, 571.0, 1e6)],
                                dates={"tse": DAY, "otc": BEHIND}))          # 櫃買那邊還沒更新
    out = daybars.fill(NOW, hist, yahoo_like(base=17000.0))
    assert daybars.last_day(out.hist["2609"]) == DAY and daybars.last_day(out.hist["6488"]) == BEHIND
    assert out.patched == 1 and out.still == ["6488"] and "1 檔個股日線沒補到（6488）" in out.note and "個股 1 檔" in out.fixed


def test_rows_without_a_trade_are_not_made_into_bars(monkeypatch):
    nan = float("nan")
    hist = {c: yahoo_like() for c in ("1101", "1102", "1103", "1104")}
    official(monkeypatch, table([("1101", "tse", 10.0, 10.5, 9.9, 10.2, 5e5),          # 正常
                                 ("1102", "tse", nan, nan, nan, nan, 0.0),              # 暫停交易：價格是空的
                                 ("1103", "tse", 0.0, 0.0, 0.0, 0.0, 0.0),              # 沒成交：價格是 0
                                 ("1104", "tse", 10.0, 10.5, 9.9, 10.2, nan)],          # 量缺：價格有就補，量當 0
                                dates={"tse": DAY, "otc": DAY}))
    out = daybars.fill(NOW, hist, yahoo_like(base=17000.0))
    assert out.patched == 2 and sorted(out.still) == ["1102", "1103"] and out.hist["1102"] is hist["1102"]
    assert out.hist["1104"].iloc[-1]["volume"] == 0.0 and out.hist["1101"].iloc[-1]["close"] == 10.2
    assert "2 檔個股日線沒補到（1102、1103）" in out.note


def test_a_table_with_one_overall_date_is_understood_for_both_markets(monkeypatch):
    hist = {"2609": yahoo_like(), "6488": yahoo_like()}
    official(monkeypatch, table([("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6), ("6488", "otc", 592.0, 618.0, 569.0, 571.0, 1e6)], date=DAY))
    assert daybars.fill(NOW, hist, yahoo_like(base=17000.0)).patched == 2


def test_a_table_without_any_date_is_never_used(monkeypatch):
    hist = {"2609": yahoo_like()}
    official(monkeypatch, table([("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6)]))      # 不知道是哪一天的行情，補上去比沒補更糟
    out = daybars.fill(NOW, hist, yahoo_like(base=17000.0))
    assert out.patched == 0 and out.still == ["2609"] and "沒有日期" in out.note


def test_failures_are_reported_not_raised(monkeypatch):
    def down(*a):
        raise OSError("連不上")
    monkeypatch.setattr(daybars, "_fetch_stocks", down)
    monkeypatch.setattr(daybars, "_fetch_index", down)
    hist = {"2609": yahoo_like()}
    out = daybars.fill(NOW, hist, yahoo_like(base=17000.0))
    assert out.hist["2609"] is hist["2609"] and out.patched == 0 and not out.index_patched and out.fixed == ""
    assert out.still == ["2609"] and out.index_missing
    for part in ("日線沒補齊", "前一個交易日是 2026-12-09", "加權指數日線只到 2026-12-08", "1 檔個股日線沒補到（2609）",
                 "官方個股日行情抓不到", "官方加權指數日表抓不到", "颱風假"):
        assert part in out.note, part


def test_no_table_at_all_is_the_same_as_a_failure(monkeypatch):
    official(monkeypatch, None, bar=None)                      # conftest 的預設：官方資料抓不到
    out = daybars.fill(NOW, {"2609": yahoo_like()}, yahoo_like(base=17000.0))
    assert out.patched == 0 and "官方個股日行情抓不到" in out.note and "官方加權指數日表還沒有 2026-12-09" in out.note


def test_the_index_is_judged_separately_from_the_stocks(monkeypatch):
    rows = [("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6)]
    official(monkeypatch, table(rows, dates={"tse": DAY, "otc": DAY}), bar=None)          # 個股補到了、指數日表還沒有那天
    out = daybars.fill(NOW, {"2609": yahoo_like()}, yahoo_like(base=17000.0))
    assert out.patched == 1 and out.index_missing and "個股 1 檔" in out.fixed and "加權指數" not in out.fixed
    assert "官方加權指數日表還沒有 2026-12-09" in out.note and "檔個股日線沒補到" not in out.note
    official(monkeypatch, table([], dates={"tse": BEHIND, "otc": BEHIND}), bar=BAR)       # 反過來：指數補到、個股沒補到
    out = daybars.fill(NOW, {"2609": yahoo_like()}, yahoo_like(base=17000.0))
    assert out.index_patched and out.still == ["2609"] and "加權指數日線只到" not in out.note and "1 檔個股日線沒補到" in out.note


@pytest.mark.parametrize("now,expected", [
    (datetime(2027, 1, 4, 8, 20, tzinfo=TZ), "2026-12-31"),        # 1/1 開國紀念日休市：週一盤前要的是上週四
    (datetime(2026, 12, 28, 8, 20, tzinfo=TZ), "2026-12-24"),      # 12/25 行憲紀念日休市
    (datetime(2026, 12, 31, 8, 20, tzinfo=TZ), "2026-12-30"),
])
def test_the_expected_day_follows_the_holiday_calendar(monkeypatch, now, expected):
    prev = f"{pd.bdate_range(end=expected, periods=2)[0]:%Y-%m-%d}"
    official(monkeypatch, table([("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6)], dates={"tse": expected, "otc": expected}))
    current = daybars.fill(now, {"2609": yahoo_like(expected)}, yahoo_like(expected, base=17000.0))
    assert current.expected == expected and current.patched == 0 and current.fixed == current.note == ""      # 最後一根就是前一個交易日：什麼都不補
    behind = daybars.fill(now, {"2609": yahoo_like(prev)}, yahoo_like(prev, base=17000.0))
    assert behind.patched == 1 and daybars.last_day(behind.hist["2609"]) == expected and daybars.last_day(behind.index_df) == expected


def test_frames_without_a_timezone_get_a_plain_timestamp(monkeypatch):
    official(monkeypatch, table([("2609", "tse", 60.8, 62.5, 60.7, 62.5, 1e6)], dates={"tse": DAY, "otc": DAY}))
    out = daybars.fill(NOW, {"2609": bars(end=BEHIND)}, bars(end=BEHIND))
    assert out.hist["2609"].index.tz is None and out.hist["2609"].index[-1] == pd.Timestamp(DAY)
    assert out.index_df.index[-1] == pd.Timestamp(DAY)


def test_a_filled_frame_goes_through_the_rest_of_the_pipeline(monkeypatch):
    official(monkeypatch, table([("2609", "tse", 61.0, 63.0, 60.5, 62.5, 2e6)], dates={"tse": DAY, "otc": DAY}))
    out = daybars.fill(NOW, {"2609": yahoo_like(n=200)}, yahoo_like(base=17000.0, n=200))
    d = bt.prepare(out.hist["2609"], paper.PARAMS)
    assert daybars.last_day(d) == DAY and d["close"].iloc[-1] == 62.5 and not d["atr"].isna().iloc[-1] and not d["vr"].isna().iloc[-1]
    assert out.index_df["close"].iloc[-1] == BAR["close"] and bool(bt.market_ok(out.index_df).iloc[-1]) in (True, False)


def test_empty_frames_are_not_behind():
    out = daybars.fill(NOW, {"2609": pd.DataFrame(columns=COLS)}, None)
    assert out.patched == 0 and out.note == out.fixed == "" and out.index_df is None
    assert daybars.last_day(None) is None and daybars.last_day(pd.DataFrame(columns=COLS)) is None


def test_an_unexpected_error_inside_the_fill_never_breaks_the_caller(monkeypatch):
    broken = pd.DataFrame({"x": [1]})                                           # 沒有 market 欄：解析時會出 KeyError
    broken.attrs["dates"] = {"tse": DAY, "otc": DAY}
    official(monkeypatch, broken)
    hist, idx = {"2609": yahoo_like()}, yahoo_like(base=17000.0)
    out = daybars.fill(NOW, hist, idx)
    assert out.hist is hist and out.index_df is idx and out.patched == 0 and out.fixed == ""
    assert "日線補齊程式出錯（KeyError）" in out.note and "照實判斷" in out.note


def test_a_long_list_of_codes_is_cut_short_in_the_note(monkeypatch):
    codes = [f"{1100 + i}" for i in range(12)]
    official(monkeypatch, None, bar=BAR)
    out = daybars.fill(NOW, {c: yahoo_like() for c in codes}, yahoo_like(DAY, base=17000.0))
    assert "12 檔個股日線沒補到（1100、1101、1102、1103、1104、1105、1106、1107…等 12 檔）" in out.note


# ---------------------------------------------------------------- 決策包（cli._ai_slot_packet、_ai_heal）

def test_the_pre_packet_is_built_from_the_filled_bars(ai_on, monkeypatch):
    wire(monkeypatch, bars_end=BEHIND)                                       # Yahoo 的日線只到前一天的前一天
    seed(LAST_BAR, LAST_BAR, codes=("3000", "3004"))
    tbl = official_for(CODES)
    official(monkeypatch, tbl)
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["bar_date"] == DAY and pk["market"]["index_close"] == BAR["close"]
    assert "bars_note" not in pk and "個股 2 檔" in pk["bars_fixed"] and "加權指數" in pk["bars_fixed"]
    want = {r.code: r.close for r in tbl.itertuples()}
    assert {c["code"] for c in pk["candidates"]} == {"3000", "3004"}
    for c in pk["candidates"]:
        assert c["close"] == pytest.approx(want[c["code"]], abs=0.01)           # 決策包的收盤價是補上的那一天的，不是前一天的
    saved = json.loads((ai_judge.PACKET_DIR / "latest.json").read_text(encoding="utf-8"))
    assert saved["bars_fixed"] == pk["bars_fixed"] and saved["bar_date"] == DAY


def test_the_pre_packet_says_so_when_the_bars_cannot_be_filled(ai_on, monkeypatch):
    wire(monkeypatch, bars_end=BEHIND)
    seed(LAST_BAR, LAST_BAR, codes=("3000", "3004"))
    pk = cli._ai_slot_packet("pre", NOW)                                     # conftest：官方資料預設抓不到
    assert pk["bar_date"] == BEHIND and "bars_fixed" not in pk
    for part in ("日線沒補齊", "加權指數日線只到 2026-12-08", "2 檔個股日線沒補到（3000、3004）", "官方個股日行情抓不到"):
        assert part in pk["bars_note"], part
    assert json.loads((ai_judge.PACKET_DIR / "latest.json").read_text(encoding="utf-8"))["bars_note"] == pk["bars_note"]


def test_the_packet_is_still_built_when_the_fill_itself_breaks(ai_on, monkeypatch):
    wire(monkeypatch, bars_end=BEHIND)
    seed(LAST_BAR, LAST_BAR, codes=("3000", "3004"))
    broken = pd.DataFrame({"x": [1]})
    broken.attrs["dates"] = {"tse": DAY, "otc": DAY}
    official(monkeypatch, broken)
    pk = cli._ai_slot_packet("pre", NOW)                                       # 補齊出錯：決策包照樣產生，只是日線沒補、多一句說明
    assert pk["bar_date"] == BEHIND and "bars_fixed" not in pk and "日線補齊程式出錯" in pk["bars_note"]
    assert {c["code"] for c in pk["candidates"]} == {"3000", "3004"}


def test_the_mid_packet_is_filled_the_same_way(ai_on, monkeypatch):
    now = datetime(2026, 12, 10, 13, 5, tzinfo=TZ)
    wire(monkeypatch, now=now, bars_end=BEHIND)
    seed(LAST_BAR, LAST_BAR, codes=("3000", "3004"))
    monkeypatch.setattr(cli.tw_realtime, "fetch_quotes", lambda codes, listings: {})
    monkeypatch.setattr(cli, "_market_open_today", lambda n: True)
    official(monkeypatch, official_for(CODES))
    pk = cli._ai_slot_packet("mid", now)
    assert pk["bar_date"] == DAY and "bars_fixed" in pk and "bars_note" not in pk


def test_current_bars_leave_the_packet_without_either_field(ai_on, monkeypatch):
    wire(monkeypatch)
    seed(LAST_BAR, LAST_BAR, codes=("3000", "3004"))
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["bar_date"] == DAY and "bars_fixed" not in pk and "bars_note" not in pk


def test_the_rebuilt_pool_and_levels_are_dated_the_expected_day(ai_on, monkeypatch):
    wire(monkeypatch, bars_end=BEHIND)                                       # 冷啟動（沒有候選池與關卡）又碰上 Yahoo 缺前一天：全市場重建前先補
    official(monkeypatch, official_for(CODES))
    pk = cli._ai_slot_packet("pre", NOW)
    assert "當場重建" in pk["heal"] and f"（到 {DAY}）" in pk["heal"] and "已用證交所、櫃買的官方日行情補上：個股 60 檔、加權指數" in pk["heal"]
    assert json.loads(ai_judge.POOL_PATH.read_text(encoding="utf-8"))["asof"] == DAY
    assert json.loads(ai_judge.LEVELS_PATH.read_text(encoding="utf-8"))["asof"] == DAY
    assert pk["bar_date"] == DAY and "bars_note" not in pk


def test_packet_carries_the_fields_only_when_there_is_something_to_say():
    base = ai_judge.build_packet("pre", NOW, make_inp())
    assert "bars_fixed" not in base and "bars_note" not in base
    pk = ai_judge.build_packet("pre", NOW, make_inp(bars_fixed="補過", bars_note="沒補齊"))
    assert pk["bars_fixed"] == "補過" and pk["bars_note"] == "沒補齊"


def test_the_runbook_explains_both_fields():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "knowledge" / "trade_ai" / "RUNBOOK.md").read_text(encoding="utf-8")
    assert "**`bars_fixed`（有才有）**" in text and "**`bars_note`（有才有）**" in text and "數字可以直接用" in text
    assert "資料提醒：日線落後（見 bars_note）" in text and "不要把落後的收盤價當成昨天的收盤" in text


# ---------------------------------------------------------------- 官方資料的取得（tw_daily）

RWD = {"stat": "OK", "title": "115年12月 發行量加權股價指數歷史資料", "date": "20261201",
       "fields": ["日期", "開盤指數", "最高指數", "最低指數", "收盤指數"],
       "data": [["115/12/29", "38,230.33", "38,928.34", "38,116.57", "38,774.44"],
                ["115/12/30", "38,718.55", "39,122.56", "38,373.31", "39,075.91"]], "total": 2}
OPENAPI = [{"Date": "1151229", "OpeningIndex": "38230.33", "HighestIndex": "38928.34", "LowestIndex": "38116.57", "ClosingIndex": "38774.44"},
           {"Date": "1151230", "OpeningIndex": "38718.55", "HighestIndex": "39122.56", "LowestIndex": "38373.31", "ClosingIndex": "39075.91"}]
BAR_1230 = {"open": 38718.55, "high": 39122.56, "low": 38373.31, "close": 39075.91}


def fake_net(monkeypatch, rwd=RWD, openapi=OPENAPI):
    """證交所兩個指數來源的假回應（值是例外就丟出來）。回傳被呼叫的 (url, params) 清單。"""
    calls: list = []

    def get_json(url, params=None, **kw):
        calls.append((url, params))
        src = rwd if "/rwd/" in url else openapi
        if isinstance(src, Exception):
            raise src
        return src
    monkeypatch.setattr(tw_daily.net, "get_json", get_json)
    return calls


def test_taiex_bar_comes_from_the_rwd_month_table_with_the_exact_date(monkeypatch):
    calls = fake_net(monkeypatch)
    assert tw_daily.fetch_taiex_bar("2026-12-30") == BAR_1230
    assert tw_daily.fetch_taiex_bar(date(2026, 12, 30)) == BAR_1230                       # date 也行
    assert calls[0] == (f"{tw_daily.TWSE_RWD}/TAIEX/MI_5MINS_HIST", {"date": "20261230", "response": "json"})
    assert len(calls) == 2                                                                  # 兩次都只問了 rwd（抓到就不問 OpenAPI）


def test_taiex_bar_falls_back_to_the_openapi_table(monkeypatch):
    fake_net(monkeypatch, rwd=OSError("rwd 連不上"))
    assert tw_daily.fetch_taiex_bar("2026-12-30") == BAR_1230
    fake_net(monkeypatch, rwd={"stat": "很抱歉，沒有符合條件的資料!", "fields": [], "data": []})        # rwd 回「沒有資料」
    assert tw_daily.fetch_taiex_bar("2026-12-30") == BAR_1230
    fake_net(monkeypatch, rwd={**RWD, "data": RWD["data"][:1]})                             # rwd 月表還沒有那一天
    assert tw_daily.fetch_taiex_bar("2026-12-30") == BAR_1230


def test_taiex_bar_is_none_when_no_source_has_the_day(monkeypatch):
    fake_net(monkeypatch)
    assert tw_daily.fetch_taiex_bar("2026-12-31") is None                                    # 兩個來源都答了，只是還沒有那天
    fake_net(monkeypatch, rwd=OSError("連不上"))
    assert tw_daily.fetch_taiex_bar("2026-12-31") is None                                    # 一個答了「沒有」，不算連線失敗


def test_taiex_bar_raises_only_when_both_sources_are_down(monkeypatch):
    fake_net(monkeypatch, rwd=OSError("rwd 連不上"), openapi=OSError("openapi 連不上"))
    with pytest.raises(OSError):
        tw_daily.fetch_taiex_bar("2026-12-30")


def test_taiex_bar_with_missing_numbers(monkeypatch):
    partial = {**RWD, "data": [["115/12/30", "--", "--", "--", "39,075.91"]]}
    fake_net(monkeypatch, rwd=partial)
    assert tw_daily.fetch_taiex_bar("2026-12-30") == {"open": 39075.91, "high": 39075.91, "low": 39075.91, "close": 39075.91}     # 只剩收盤也能用
    nothing = {**RWD, "data": [["115/12/30", "1", "2", "3", "--"]]}
    fake_net(monkeypatch, rwd=nothing, openapi=[])
    assert tw_daily.fetch_taiex_bar("2026-12-30") is None                                    # 沒有收盤就不算一根


def test_taiex_month_boundary_asks_for_the_right_month(monkeypatch):
    dec = {**RWD, "data": RWD["data"] + [["115/12/31", "38,903.94", "39,000.00", "38,800.00", "38,880.62"]]}
    calls = fake_net(monkeypatch, rwd=dec, openapi=[{"Date": "1150104", "OpeningIndex": "1", "HighestIndex": "1", "LowestIndex": "1", "ClosingIndex": "1"}])
    assert tw_daily.fetch_taiex_bar("2026-12-31")["close"] == 38880.62                        # 1/4 早上要 12/31：rwd 用 12/31 當日期參數，抓到十二月那張表
    assert calls[0][1]["date"] == "20261231"


def test_fetch_day_all_remembers_each_markets_own_date(monkeypatch):
    twse = [{"Date": "1151230", "Code": "2330", "Name": "台積電", "TradeVolume": "1", "TradeValue": "1", "OpeningPrice": "1",
             "HighestPrice": "1", "LowestPrice": "1", "ClosingPrice": "1", "Change": "0"}]
    tpex = [{"Date": "1151229", "SecuritiesCompanyCode": "6488", "CompanyName": "環球晶", "Close": "571", "Change": "0", "Open": "571",
             "High": "571", "Low": "571", "TradingShares": "1", "TransactionAmount": "1"}]
    monkeypatch.setattr(tw_daily.net, "get_json", lambda url, **kw: twse if "twse" in url else tpex)
    df = tw_daily.fetch_day_all()
    assert df.attrs["dates"] == {"tse": "2026-12-30", "otc": "2026-12-29"} and df.attrs["date"] == "2026-12-30"

    def tpex_down(url, **kw):
        if "tpex" in url:
            raise OSError("櫃買連不上")
        return twse
    monkeypatch.setattr(tw_daily.net, "get_json", tpex_down)
    df = tw_daily.fetch_day_all()
    assert df.attrs["dates"] == {"tse": "2026-12-30"} and set(df["market"]) == {"tse"}      # 抓不到的那邊不假裝有日期
