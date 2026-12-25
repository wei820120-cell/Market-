"""過熱標示回測（analysis/overheat_backtest.py）：事件定義、隔天開盤進場、買不到的處理、超額、差異與區間、報表、CLI 串接。
合成資料全部手算得出來：8 檔平盤股（價 100、量固定）當全體基準，另外放三檔事件股（A 標示＋一字鎖死、B 沒標示的強勢日、C 標示＋漲停但隔天買不到）。"""
import json
import os
import time

import numpy as np
import pandas as pd
import pytest

from market_intel.analysis import overheat_backtest as ob
from market_intel.report import md_table

N = 45
IDX = pd.date_range("2026-01-05", periods=N, freq="B")
FLATS = [f"20{i:02d}" for i in range(8)]


def _frame(close, volume=None, open_=None, high=None, low=None) -> pd.DataFrame:
    c = np.asarray(close, dtype=float)
    o = np.r_[c[0], c[:-1]] if open_ is None else np.asarray(open_, dtype=float)
    h = np.maximum(o, c) if high is None else np.asarray(high, dtype=float)
    lo = np.minimum(o, c) if low is None else np.asarray(low, dtype=float)
    v = np.full(len(c), 1000.0) if volume is None else np.asarray(volume, dtype=float)
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=IDX[:len(c)])


def _flat() -> pd.DataFrame:
    return _frame(np.full(N, 100.0))


def _set(arr: np.ndarray, start: int, values) -> np.ndarray:
    arr = arr.copy()
    arr[start:start + len(values)] = values
    return arr


def _stock_a() -> pd.DataFrame:
    """標示＋一字鎖死：d=16..19 每天漲 5～6% 但量沒放大（不算事件），d=20 漲停鎖死 137.5（近 5 日 +37.5%、量 5 倍），
    隔天開 135、收跌停 123.75，之後一路跌。"""
    c = np.full(N, 100.0)
    c = _set(c, 16, [106, 112, 118, 125, 137.5, 123.75, 120, 118.8, 117, 108])   # d=16..25
    c[26:] = 108
    o = np.r_[c[0], c[:-1]]
    o[20] = 137.5            # 開＝高＝低＝收（一字鎖死）
    o[21] = 135.0            # 隔天開盤（相對 137.5 跳空 -1.82%）
    h, lo = np.maximum(o, c), np.minimum(o, c)
    v = np.full(N, 1000.0)
    v[20] = 5000.0
    return _frame(c, v, o, h, lo)


def _stock_b() -> pd.DataFrame:
    """沒標示的強勢日：d=30 漲 7%、量放大 5 倍（近 5 日只 +7%），隔天平開、之後緩漲（每天都不到 5%）。"""
    c = np.full(N, 100.0)
    c = _set(c, 30, [107, 109.14, 110, 112.35, 114, 117.7])                     # d=30..35
    c[36:] = 117.7
    v = np.full(N, 1000.0)
    v[30] = 5000.0
    return _frame(c, v)


def _stock_c() -> pd.DataFrame:
    """標示＋漲停（有成交、不是一字），隔天開盤就跳空到漲停價（買不到）：d=21..24 每天漲不到 5%（不算事件）累積到 119，
    d=25 漲停 130.9（近 5 日 +30.9%、量 6 倍），d=26 開 143.99（相對 130.9 是 +10%）再回落收 134。"""
    c = np.full(N, 100.0)
    c = _set(c, 21, [104, 108.5, 113.5, 119, 130.9, 134])                       # d=21..26
    c[27:] = 134
    o = np.r_[c[0], c[:-1]]
    o[25] = 128.0
    o[26] = 143.99
    h, lo = np.maximum(o, c), np.minimum(o, c)
    lo[25] = 127.0
    v = np.full(N, 1000.0)
    v[25] = 6000.0
    return _frame(c, v, o, h, lo)


def _data() -> dict:
    data = {c: _flat() for c in FLATS}
    data["3001"], data["3002"], data["3003"] = _stock_a(), _stock_b(), _stock_c()
    return data


def _um(data: dict, d: int, h: int) -> float:
    """同一天全體股票（隔天開盤進、第 h 天收盤出）的平均報酬（%），獨立用逐檔計算驗證。"""
    vals = [(df["close"].iloc[d + h] / df["open"].iloc[d + 1] - 1) * 100 for df in data.values()]
    return float(np.mean(vals))


def _ev(data=None, **kw) -> pd.DataFrame:
    data = data or _data()
    return ob.events(ob.panel(data), **kw)


def _one(ev: pd.DataFrame, code: str, d: int) -> pd.Series:
    sub = ev[(ev["code"] == code) & (ev["d"] == d)]
    assert len(sub) == 1, f"{code} d={d} 應該剛好一筆事件，實際 {len(sub)}"
    return sub.iloc[0]


# ---------------------------------------------------------------- 事件與特徵

def test_flagged_one_lock_event_is_found_with_hand_computed_values():
    a = _one(_ev(), "3001", 20)
    assert a["limit_up"] and a["lock"] and a["strong"] and a["pool"]
    assert a["pct"] == pytest.approx(10.0)                      # 137.5 / 125 - 1
    assert a["ret5"] == pytest.approx(37.5)                     # 137.5 / 100（d=15）- 1：標示（≥30）
    assert a["ratio"] == pytest.approx(5000 * 137.5 / (1000 * np.mean([100, 106, 112, 118, 125])))
    assert a["gap"] == pytest.approx((135 / 137.5 - 1) * 100)   # 隔天開盤相對今天收盤
    assert a["nclose"] == pytest.approx(-10.0)                  # 隔天收在跌停（123.75 / 137.5 - 1）
    assert a["r1"] == pytest.approx((123.75 / 135 - 1) * 100)
    assert a["r3"] == pytest.approx((118.8 / 135 - 1) * 100)    # d=23
    assert a["r5"] == pytest.approx((108 / 135 - 1) * 100)      # d=25
    assert a["drop5"] == 100.0 and a["limdn"] == 100.0
    assert bool(a["buyable"])


def test_excess_is_return_minus_same_day_universe_mean():
    data = _data()
    ev = _ev(data)
    for code, d in (("3001", 20), ("3002", 30)):
        row = _one(ev, code, d)
        for h in (1, 3, 5):
            assert row[f"x{h}"] == pytest.approx(row[f"r{h}"] - _um(data, d, h))


def test_unflagged_strong_day_is_not_limit_up_and_not_flagged():
    b = _one(_ev(), "3002", 30)
    assert b["strong"] and not b["limit_up"] and not b["lock"]
    assert b["pct"] == pytest.approx(7.0) and b["ret5"] == pytest.approx(7.0)
    assert b["gap"] == pytest.approx(0.0)                       # 隔天平開
    assert b["r1"] == pytest.approx((109.14 / 107 - 1) * 100)
    assert b["r3"] == pytest.approx(5.0) and b["r5"] == pytest.approx(10.0)
    assert b["drop5"] == 0.0 and b["limdn"] == 0.0


def test_gap_up_at_limit_is_unbuyable_but_still_counted_as_event():
    ev = _ev()
    c = _one(ev, "3003", 25)
    assert c["limit_up"] and not c["lock"] and c["ret5"] >= ob.FLAG_PCT
    assert c["gap"] == pytest.approx(10.0) and not bool(c["buyable"])
    row = ob.stat_row(ev, (ev["code"] == "3003") & (ev["d"] == 25), "買不到")
    assert row["筆數"] == 1 and row["買得到%"] == 0.0           # 算筆數，但不進報酬
    assert row["1日%"] is None and row["5日勝率%"] is None


def test_only_the_three_planted_events_exist():
    """平盤股沒有事件；事件股的緩步上漲日（量比 <1.2、或漲幅 <5%）不算。"""
    ev = _ev()
    assert not ev["code"].isin(FLATS).any()
    assert {(r.code, int(r.d)) for r in ev.itertuples()} == {("3001", 20), ("3002", 30), ("3003", 25)}


def test_events_in_warmup_days_are_skipped():
    """前 WARMUP 天算不出 5 日量能基準／近 5 日漲幅，就算長得像事件也不評。"""
    c = np.full(N, 100.0)
    c[5] = 112.0
    c[6:] = 112.0
    v = np.full(N, 1000.0)
    v[5] = 9000.0
    data = {code: _flat() for code in FLATS}
    data["3009"] = _frame(c, v)
    assert ob.events(ob.panel(data)).empty


def test_last_day_event_has_no_followup_and_is_dropped():
    """最後一天沒有隔天開盤可進場，不能出現在事件裡（避免用不存在的價格）。"""
    c = np.full(N, 100.0)
    c[-1] = 111.0
    v = np.full(N, 1000.0)
    v[-1] = 9000.0
    data = {code: _flat() for code in FLATS}
    data["3009"] = _frame(c, v)
    assert ob.events(ob.panel(data)).empty


def test_pool_is_top_value_or_theme_codes():
    data = _data()
    data["3004"] = _frame(np.full(N, 100.0), volume=np.full(N, 1e6))     # 每天成交值遠大於其他檔：永遠第 1 名
    assert not _ev(data, top_value=1)["pool"].any()                     # 事件股當天都是第 2 名，排不進前 1
    assert _ev(data, top_value=2)["pool"].all()
    ev = _ev(data, theme_codes=("3002",), top_value=1)                  # 題材股一律進候選池
    assert {(r.code, bool(r.pool)) for r in ev.itertuples()} == {("3001", False), ("3002", True), ("3003", False)}


# ---------------------------------------------------------------- 分組成績

def test_group_rows_split_flagged_unflagged_and_lock_types():
    ev = _ev()
    t = ob.tables(ev, N, np.random.default_rng(1))
    main = {r["組別"]: r for r in t["main"]}
    assert main["強勢日（全部）"]["筆數"] == 3
    assert main["沒標示（近 5 日 <30%）"]["筆數"] == 1                  # B
    assert main["標示（近 5 日 ≥30%）"]["筆數"] == 2                    # A、C
    assert main["標示＋漲停"]["筆數"] == 2
    assert main["　其中一字鎖死"]["筆數"] == 1                          # A
    assert main["　其中漲停但有成交"]["筆數"] == 1                      # C
    assert main["標示＋沒漲停"]["筆數"] == 0
    flag = main["標示（近 5 日 ≥30%）"]
    assert flag["買得到%"] == 50.0                                      # C 隔天開在漲停，買不到
    assert flag["1日%"] == pytest.approx(-8.33, abs=0.005)              # 只算 A：123.75 / 135 - 1
    assert flag["5日%"] == pytest.approx(-20.0)
    assert flag["5日勝率%"] == 0.0
    assert flag["隔天虧≥5%的比例%"] == 100.0 and flag["隔天收跌停的比例%"] == 100.0
    no = main["沒標示（近 5 日 <30%）"]
    assert no["買得到%"] == 100.0 and no["5日%"] == pytest.approx(10.0) and no["5日勝率%"] == 100.0
    assert no["隔天虧≥5%的比例%"] == 0.0
    assert main["標示＋沒漲停"]["1日%"] is None                          # 空組不能出數字


def test_tiny_samples_are_reported_as_insufficient_not_crash():
    ev = _ev()
    t = ob.tables(ev, N, np.random.default_rng(1))
    row = {r["對照"]: r for r in t["contrasts"]}["強勢日（候選池）｜標示 vs 沒標示"]
    assert row["標示（買得到）"] == 1 and row["沒標示（買得到）"] == 1
    assert row["1日超額差(pp)"] == "樣本不足" and row["隔天收跌停機率差(pp)"] == "樣本不足"
    assert [b["組別"] for b in t["bands"]][0] == "近 5 日 <10%"
    assert sum(b["筆數"] for b in t["bands"]) == 3                      # 分級不重不漏
    assert [r["對照"] for r in t["thresholds"]][3].endswith("（現行）")


def test_window_with_no_events_still_produces_tables():
    data = {code: _flat() for code in FLATS}
    res = ob.run(data)
    t = res["windows"]["全期間"]
    assert all(r["筆數"] == 0 for r in t["main"] + t["limit"])
    md = ob.markdown(res, "5y", "2026-12-25 20:00", md_table)
    assert "# 過熱標示回測" in md and "# 全期間" in md


# ---------------------------------------------------------------- 統計：標準誤、差異與區間

def test_mean_se_is_cluster_robust():
    m, se = ob._mean_se(np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]), np.arange(6))
    assert m == pytest.approx(3.5) and se == pytest.approx(np.sqrt(17.5) / 6)      # 每筆各一群＝一般的標準誤
    m, se = ob._mean_se(np.array([1.0, 1.0, 3.0, 3.0, 2.0]), np.array([0, 0, 1, 1, 2]))
    assert m == pytest.approx(2.0)
    assert se == pytest.approx(np.sqrt(8.0) / 5)                                  # 群內的偏差先加總再平方（群 0＝-2、群 1＝+2、群 2＝0）
    assert ob._mean_se(np.array([1.0, 2.0]), np.array([0, 1])) == (1.5, None)     # <5 筆不給標準誤
    assert ob._mean_se(np.array([]), np.array([], dtype=int)) == (None, None)


def _sample(mean: float, n: int, seed: int, spread: float = 4.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"d": np.sort(rng.integers(0, 400, n)), "x1": rng.normal(mean, spread, n)})


def test_diff_bootstrap_interval_marks_a_real_gap_and_not_noise():
    a, b = _sample(-3.0, 300, 1), _sample(0.0, 300, 2)
    d, lo, hi = ob._diff(a, b, "x1", 1, 400, np.random.default_rng(5))
    assert d == pytest.approx(a["x1"].mean() - b["x1"].mean())
    assert d < -2 and lo < d < hi and hi < 0                                      # 差 -3pp、區間整段 <0
    assert ob._cell((d, lo, hi)).endswith("✗")                                    # 標示組顯著較差
    assert ob._cell((d, lo, hi), bad_if_positive=True).endswith("✓")              # 同一組數字若是『風險機率』就是顯著較低（好）
    same = ob._diff(_sample(0.0, 300, 3), _sample(0.0, 300, 4), "x1", 1, 400, np.random.default_rng(5))
    assert same[1] < 0 < same[2] and not ob._cell(same).endswith(("✗", "✓"))      # 沒差別：區間跨 0、沒記號


def test_diff_is_deterministic_and_handles_small_or_missing_samples():
    a, b = _sample(-1.0, 120, 11), _sample(0.5, 120, 12)
    r1 = ob._diff(a, b, "x1", 3, 400, np.random.default_rng(9))
    r2 = ob._diff(a, b, "x1", 3, 400, np.random.default_rng(9))
    assert r1 == r2
    assert ob._diff(a.head(2), b, "x1", 1, 400, np.random.default_rng(9)) is None
    assert ob._diff(a, b.assign(x1=np.nan), "x1", 1, 400, np.random.default_rng(9)) is None   # 全是 NaN＝沒有可算的
    assert ob._cell(None) == "樣本不足"
    assert ob._cell((1.0, None, None)) == "+1.00"


# ---------------------------------------------------------------- 大盤狀態

def test_regime_labels_follow_index_trend_and_skip_first_60_days():
    n = 240
    close = np.r_[np.linspace(100, 200, 120), np.linspace(200, 100, 120)]
    idx = pd.date_range("2025-01-06", periods=n, freq="B", tz="UTC") + pd.Timedelta(hours=1)   # Yahoo 日 K：UTC 01:00＝台北 09:00
    index_df = pd.DataFrame({"close": close}, index=idx)
    cal = pd.DatetimeIndex(pd.date_range("2025-01-06", periods=n, freq="B"))
    lab = ob._regime(index_df, cal)
    assert lab.iloc[:59].isna().all()
    assert lab.iloc[100] == "多頭" and lab.iloc[-1] == "空頭"
    assert set(lab.dropna()) == {"多頭", "空頭", "盤整"}


# ---------------------------------------------------------------- 整套（隨機合成市場）

def _market(n: int = 720, n_stocks: int = 40, seed: int = 3):
    idx = pd.date_range("2022-01-03", periods=n, freq="B")
    rng = np.random.default_rng(seed)
    data = {}
    for k in range(n_stocks):
        r = rng.normal(0.0005, 0.015, n)
        v = rng.integers(800, 1200, n).astype(float)
        for d in rng.choice(np.arange(20, n - 10), size=6, replace=False):         # 一般強勢日
            r[d] += rng.choice([0.07, 0.10])
            v[d] *= 6
        for s in rng.choice(np.arange(20, n - 12), size=2, replace=False):         # 連漲 4 天（每天 +6%）後漲停：近 5 日 >30%
            r[s:s + 4] = 0.06
            r[s + 4] = 0.10
            v[s + 4] *= 6
        c = 100 * np.cumprod(1 + r)
        o = np.r_[c[0], c[:-1]]
        data[f"{1100 + k}"] = pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.003, "low": np.minimum(o, c) * 0.997, "close": c, "volume": v}, index=idx)
    ic = 10000 * np.cumprod(1 + rng.normal(0.0006, 0.009, n))
    index_df = pd.DataFrame({"open": ic, "high": ic, "low": ic, "close": ic, "volume": 1.0}, index=idx)
    return data, index_df


def test_run_on_random_market_has_all_sections_windows_and_regimes():
    data, index_df = _market()
    res = ob.run(data, index_df, theme_codes=("1100",), requested=45)
    assert set(res["windows"]) == {"全期間", "最近 2 年"}                     # 資料夠長才另外切最近 2 年
    full = res["windows"]["全期間"]
    assert res["meta"]["stocks"] == 40 and res["meta"]["requested"] == 45 and res["meta"]["regime"]
    main = {r["組別"]: r for r in full["main"]}
    assert main["標示（近 5 日 ≥30%）"]["筆數"] > 0 and main["沒標示（近 5 日 <30%）"]["筆數"] > 0
    assert main["標示（近 5 日 ≥30%）"]["筆數"] + main["沒標示（近 5 日 <30%）"]["筆數"] == main["強勢日（全部）"]["筆數"]
    assert len(full["bands"]) == 5 and len(full["thresholds"]) == len(ob.THRESHOLDS) and len(full["contrasts"]) == 8
    assert {r["對照"].split("｜")[1] for r in full["regimes"]} == {f"大盤{x}" for x in ob.REGIMES}
    assert res["windows"]["最近 2 年"]["regimes"] == []                      # 大盤狀態只在全期間看
    assert res["windows"]["最近 2 年"]["main"][0]["筆數"] <= main["強勢日（全部）"]["筆數"]
    again = ob.run(data, index_df, theme_codes=("1100",), requested=45)
    assert json.dumps(ob.jsonable(res), ensure_ascii=False) == json.dumps(ob.jsonable(again), ensure_ascii=False)   # 種子固定，結果可重現


def test_markdown_has_headings_and_explains_flags():
    data, index_df = _market()
    res = ob.run(data, index_df, requested=40)
    md = ob.markdown(res, "5y", "2026-12-25 20:00", md_table)
    for needle in ("# 過熱標示回測", "資料範圍 5y", "## 讀法", "# 全期間", "# 最近 2 年", "## 全期間｜1. 強勢日（候選池）：沒標示 vs 標示",
                   "## 全期間｜2. 漲停日", "## 全期間｜3. 差異：標示 − 沒標示", "## 全期間｜4. 強勢日依近 5 日漲幅分級", "## 全期間｜5. 標示門檻掃描",
                   "## 全期間｜6. 依大盤狀態", "## 最近 2 年｜1.", "## 最近 2 年｜3.", "倖存者偏差", "✗＝標示組顯著較差", "6908"):
        assert needle in md, needle
    assert "## 最近 2 年｜4." not in md                                       # 最近 2 年只放主表與差異


def test_jsonable_turns_nan_and_numpy_into_plain_json():
    out = ob.jsonable({"a": np.int64(3), "b": float("nan"), "c": [np.float64(1.5), {"d": np.nan}], "e": "x"})
    assert out == {"a": 3, "b": None, "c": [1.5, {"d": None}], "e": "x"}
    json.dumps(out)


# ---------------------------------------------------------------- CLI 串接

def test_backtest_overheat_runs_end_to_end_on_synthetic_data(tmp_path, monkeypatch):
    from market_intel import cli, research
    data, index_df = _market()
    monkeypatch.setattr(cli.config, "load", lambda name: {"tw": {"測試題材": ["1100", "1101"]}} if name == "themes" else {})
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    cli._backtest_overheat(data, index_df, "5y", requested=45)
    md = (tmp_path / "research" / "overheat_backtest_5y.md").read_text(encoding="utf-8")
    assert "# 過熱標示回測" in md and "## 全期間｜3. 差異" in md and "日 K 40 檔（本來要抓 45 檔）" in md
    js = json.loads((tmp_path / "research" / "backtest" / "overheat_5y.json").read_text(encoding="utf-8"))
    assert js["meta"]["stocks"] == 40 and "全期間" in js["windows"]


def test_backtest_overheat_flag_uses_full_market_codes_and_the_cached_fetch(monkeypatch):
    """cli.main(["backtest","--overheat"]) 的串接：標的＝全市場 4 碼個股（不含 ETF、特別股、權證），走快取版的抓取，再轉給 _backtest_overheat。"""
    from market_intel import cli
    seen = {}
    listings = {"2330": {}, "6908": {}, "0050": {}, "00878": {}, "2882A": {}, "030001": {}, "1101": {}}
    monkeypatch.setattr(cli, "_listings", lambda: listings)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {"2330": {"std": "CDF"}})   # 有股期的那檔不該影響全市場清單
    monkeypatch.setattr(cli, "_cached_histories", lambda codes, lst, rng, tag: seen.update(codes=list(codes), range=rng, tag=tag) or {"x": 1})
    monkeypatch.setattr(cli, "_yahoo_histories", lambda *a, **k: pytest.fail("全市場回測不該走沒有快取的抓取"))
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: (pd.DataFrame({"close": [1.0]}), None))
    monkeypatch.setattr(cli.net, "get_json", lambda *a, **k: [])
    got = {}
    monkeypatch.setattr(cli, "_backtest_overheat", lambda d, i, rng, requested=None: got.update(data=d, range=rng, requested=requested))
    cli.main(["backtest", "--overheat", "--range", "5y"])
    assert seen == {"codes": ["1101", "2330", "6908"], "range": "5y", "tag": "overheat"}
    assert got == {"data": {"x": 1}, "range": "5y", "requested": 3}


def test_cached_histories_reuses_fresh_cache_and_refetches_when_stale_or_different(tmp_path, monkeypatch):
    from market_intel import cli
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path)
    calls = []

    def fake(codes, listings, range_="2y"):
        calls.append((tuple(codes), range_))
        return {c: _flat() for c in codes}

    monkeypatch.setattr(cli, "_yahoo_histories", fake)
    got = cli._cached_histories(["1101", "1102"], {}, "5y", "overheat")
    assert set(got) == {"1101", "1102"} and len(calls) == 1
    path = tmp_path / "overheat_hist_5y.pkl"
    assert path.exists()
    cli._cached_histories(["1102", "1101"], {}, "5y", "overheat")                # 同一批標的（順序不同）＋沒過期 → 讀快取
    assert len(calls) == 1
    cli._cached_histories(["1101", "1102", "1103"], {}, "5y", "overheat")        # 標的變了 → 重抓
    assert len(calls) == 2
    old = time.time() - 3 * 24 * 3600
    os.utime(path, (old, old))
    cli._cached_histories(["1101", "1102", "1103"], {}, "5y", "overheat")        # 過期 → 重抓
    assert len(calls) == 3
    path.write_bytes(b"not a pickle")
    cli._cached_histories(["1101", "1102", "1103"], {}, "5y", "overheat")        # 壞檔 → 只記警告、重抓
    assert len(calls) == 4


def test_cached_histories_does_not_save_an_incomplete_download(tmp_path, monkeypatch):
    """Yahoo 限流、只抓到一半：回傳抓到的（照樣可以分析），但不存快取，免得重跑時直接讀到殘缺的資料。"""
    from market_intel import cli
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path)
    codes = [f"{1100 + i}" for i in range(20)]
    monkeypatch.setattr(cli, "_yahoo_histories", lambda c, l, range_="2y": {x: _flat() for x in c[:12]})
    assert len(cli._cached_histories(codes, {}, "5y", "overheat")) == 12
    assert not (tmp_path / "overheat_hist_5y.pkl").exists()
    monkeypatch.setattr(cli, "_yahoo_histories", lambda c, l, range_="2y": {x: _flat() for x in c[:19]})   # 19/20＝95%，算抓全
    assert len(cli._cached_histories(codes, {}, "5y", "overheat")) == 19
    assert (tmp_path / "overheat_hist_5y.pkl").exists()


# ---------------------------------------------------------------- 雲端 workflow

def test_overheat_workflow_only_runs_the_backtest_and_only_commits_its_reports():
    import subprocess
    from pathlib import Path

    import yaml
    path = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "overheat-backtest.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    trig = wf.get("on") or wf.get(True)
    assert trig["push"]["branches"] == ["claude/overheat-backtest"]
    assert trig["push"]["paths"] == [".github/workflows/overheat-backtest.yml"]       # 只有改這個檔才會自動跑
    assert "workflow_dispatch" in trig and wf["permissions"] == {"contents": "write"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    steps = wf["jobs"]["run"]["steps"]
    run = next(s for s in steps if s.get("name") == "回測")
    assert "--overheat" in run["run"] and "set -o pipefail" in run["run"]
    save = next(s for s in steps if s.get("name") == "存檔")["run"]
    assert "git add research/overheat_backtest_*.md research/backtest/overheat_*.json" in save   # 只存這支回測的報表
    assert "git add -A" not in save and "state" not in save                                       # 不碰 state／其他檔
    restore = next(s for s in steps if s.get("name") == "還原日 K 快取")
    saver = next(s for s in steps if s.get("name") == "存日 K 快取")
    assert restore["uses"].startswith("actions/cache/restore@") and saver["uses"].startswith("actions/cache/save@")
    assert saver["if"] == "always()"                                                               # 回測失敗也要把抓好的日 K 存起來
    assert restore["with"]["path"] == saver["with"]["path"] == "data/cache/overheat_hist_*.pkl"
    for s in steps:                                                                                # 每一段 shell 語法都要對
        if "run" in s and s["run"].strip().count("\n"):
            r = subprocess.run(["bash", "-n"], input=s["run"], text=True, capture_output=True)
            assert r.returncode == 0, r.stderr
