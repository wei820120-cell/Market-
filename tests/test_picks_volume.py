"""2026-12-30 使用者（情報中心選股組截圖）：「可以加當日成交量進去嗎」。
盤後報告第 0 節（今日強勢標的）原本只有量比、沒有當天成交量；現在表尾多「成交量(張)」「成交(億)」兩欄。
只是顯示：不進分數、不影響排名，加在最後面所以既有欄位的位置不動（XQ 匯入檔、推播都是用欄名讀的）。"""
from __future__ import annotations

import pandas as pd

from market_intel import cli, config
from market_intel.analysis import picks
from market_intel.report import md_table


def _base():
    cands = [picks.Candidate("2330", "台積電", pct=1.3, ratio=2.0, inst=40),
             picks.Candidate("6690", "安碁資訊", pct=9.9, ratio=3.1, inst=1.2)]
    return picks.rank_picks(cands, {})


def test_volume_columns_come_from_the_official_day_table_and_sit_after_the_old_columns():
    base = _base()
    day = pd.DataFrame({"code": ["2330", "6690"], "volume": [23_456_789.0, 1_234_567.0], "value": [3.2e10, 4.5e8]})
    out = picks.add_volume_columns(base, day, {})
    assert list(out.columns) == list(base.columns) + ["成交量(張)", "成交(億)"]          # 加在最後面，既有欄位位置不動
    row = out.set_index("代號")
    assert row.at["2330", "成交量(張)"] == 23457 and row.at["2330", "成交(億)"] == 320.0   # 股數 ÷ 1000、金額 ÷ 1e8
    assert row.at["6690", "成交量(張)"] == 1235 and row.at["6690", "成交(億)"] == 4.5
    assert list(out["代號"]) == list(base["代號"]) and list(out["分數"]) == list(base["分數"])       # 排名與分數完全不變
    assert "成交量(張)" not in base.columns                                                          # 不改動傳進來的表


def test_falls_back_to_the_last_daily_bar_when_the_day_table_lacks_the_stock():
    base = _base()
    day = pd.DataFrame({"code": ["2330"], "volume": [20_000_000.0], "value": [2e10]})      # 例如上櫃行情抓失敗：6690 不在表裡
    hists = {"6690": pd.DataFrame({"close": [100.0, 110.0], "volume": [1e6, 2_500_000.0]})}
    row = picks.add_volume_columns(base, day, hists).set_index("代號")
    assert row.at["6690", "成交量(張)"] == 2500 and row.at["6690", "成交(億)"] == 2.75     # 110 元 × 2,500,000 股 ＝ 2.75 億
    assert row.at["2330", "成交量(張)"] == 20000 and row.at["2330", "成交(億)"] == 200.0   # 有官方資料的不被日 K 取代


def test_missing_volume_stays_empty_instead_of_guessing():
    base = _base()
    out = picks.add_volume_columns(base, pd.DataFrame({"code": ["2330"], "pct": [1.0]}), None)      # 行情表沒有成交欄位、也沒有日 K
    assert out["成交量(張)"].isna().all() and out["成交(億)"].isna().all()
    text = md_table(out, 20)
    assert "nan" not in text.lower() and "None" not in text
    cols = len(text.splitlines()[0].split("|"))
    assert all(len(line.split("|")) == cols for line in text.splitlines() if line.startswith("|"))   # 缺值也不會讓欄數錯位
    only_value = picks.add_volume_columns(base, pd.DataFrame({"code": ["2330"], "volume": [None], "value": [2e10]}), None).set_index("代號")
    assert pd.isna(only_value.at["2330", "成交量(張)"]) and only_value.at["2330", "成交(億)"] == 200.0   # 缺哪欄就空哪欄


def test_markdown_shows_whole_lots_without_a_decimal_point():
    day = pd.DataFrame({"code": ["2330", "6690"], "volume": [23_456_789.0, 1_234_567.0], "value": [3.2e10, 4.5e8]})
    text = md_table(picks.add_volume_columns(_base(), day, {}), 20)
    head, *lines = [x for x in text.splitlines() if x.startswith("|")]
    assert head.endswith("| 成交量(張) | 成交(億) |")
    assert any(x.startswith("| 2330 |") and x.endswith("| 23457 | 320.0 |") for x in lines)
    assert any(x.startswith("| 6690 |") and x.endswith("| 1235 | 4.5 |") for x in lines)


def test_empty_picks_stay_empty():
    empty = picks.rank_picks([], {})
    assert picks.add_volume_columns(empty, pd.DataFrame(), {}).empty and picks.add_volume_columns(None, None, None) is None


def _hist(prev, last, base_vol, last_vol):
    return pd.DataFrame({"close": [prev] * 6 + [last], "volume": [base_vol] * 6 + [last_vol]})


def test_daily_picks_adds_volume_columns_without_touching_scores(monkeypatch):
    from market_intel.fetchers import stock_futures
    monkeypatch.setattr(stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(config, "settings", lambda: {})
    monkeypatch.setattr(cli.tw_daily, "load_alerts", lambda: {})
    spec = {"6908": (100, 134, 1e6, 7.7e6), "2330": (1000, 1013, 1e6, 3e6)}        # 6908 量比 7.7、2330 量比 3
    hists = {c: _hist(*v) for c, v in spec.items()}
    listings = {c: {"name": f"股{c}"} for c in spec}
    theme_df = pd.DataFrame({"族群": [], "判讀": []})
    day = pd.DataFrame({"code": list(spec), "volume": [v[3] for v in spec.values()],         # 官方行情：成交股數、成交金額
                        "value": [v[1] * v[3] for v in spec.values()],
                        "pct": [(v[1] / v[0] - 1) * 100 for v in spec.values()]})
    with monkeypatch.context() as m:
        m.setattr(picks, "add_volume_columns", lambda df, d, h=None: df)                    # 舊行為：不加成交量兩欄
        old = cli.daily_picks(day, listings, hists, None, {}, theme_df, {}, [])
    new = cli.daily_picks(day, listings, hists, None, {}, theme_df, {}, [])
    pd.testing.assert_frame_equal(new.drop(columns=picks.VOLUME_COLUMNS), old)               # 名單、順序、分數與每個既有欄位都一樣
    assert list(new.columns)[-2:] == picks.VOLUME_COLUMNS
    row = new.set_index("代號")
    assert row.at["6908", "成交量(張)"] == 7700 and row.at["6908", "成交(億)"] == 10.32     # 134 元 × 7,700,000 股 ＝ 10.318 億
    assert row.at["2330", "成交量(張)"] == 3000 and row.at["2330", "成交(億)"] == 30.39
    fb = cli.daily_picks(day.drop(columns=["volume"]), listings, hists, None, {}, theme_df, {}, []).set_index("代號")
    assert fb.at["6908", "成交量(張)"] == 7700 and fb.at["6908", "成交(億)"] == 10.32       # 行情表沒有成交股數：量退到日 K 最後一根，同一個數字
