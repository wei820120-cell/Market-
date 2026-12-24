"""弱勢標的評分（試行；analysis/weakness.py、weakness_backtest.py、cli 的報告一節與 backtest --weakness）。

使用者 2026-12-23 要「選股組：弱勢股評分」；這是新規則、還沒回測，所以只做成報告的一節（不推播、不影響下單），
價量部分另外回測、其他項目前瞻追蹤。這裡守幾件事：
1. 價量特徵和回測引擎（trade/backtest.prepare）的定義一模一樣，而且每一列只用到當天以前的資料（不偷看未來）。
2. 分數、排名、前瞻追蹤的每個數字都用手算的例子驗證（不是拿程式自己的輸出當答案）。
3. 回測的彙總（前 k 名、分數區間、對照訊號）用 3 檔 × 6 天的小面板手算驗證；合成資料埋入「跌破後繼續跌／反彈」的訊號，方向要抓對。
4. 報告那一節：關掉就不碰網路、不寫檔；不推播；失敗不影響其他步驟。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

from market_intel import cli, config, research
from market_intel.analysis import weakness as wk
from market_intel.analysis import weakness_backtest as wb
from market_intel.trade import backtest as bt
from test_trade_lists_short import LISTINGS, _wire_picks, lists_on  # noqa: F401  （lists_on 是 fixture）
from test_trade_ai import bars, index_frame
from test_trade_ai_short import down_bars
from test_trade_short import make_data

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def wk_on(monkeypatch):
    """弱勢標的評分開著（預設值），其他設定維持原本。"""
    real = config.settings
    monkeypatch.setattr(config, "settings", lambda: {**real(), "weakness": {"enabled": True, "top": 15, "min_score": 5.0}})


def frame(n=70, crash=False, tail=None, start="2025-01-02", base=100.0):
    """平盤的合成日 K（收 100、最高 101、最低 99、量 1000）。crash＝最後一天跳空大跌 10%、量放大 4 倍：
    收 90、最低 89、量 4000。tail＝收盤之後再接的幾天（每天 (開, 收)，開收之外的欄位跟著開收走）。"""
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC") + pd.Timedelta(hours=1)
    close, open_ = np.full(n, base), np.full(n, base)
    high, low, vol = np.full(n, base + 1), np.full(n, base - 1), np.full(n, 1000.0)
    if crash:
        open_[-1], close[-1], high[-1], low[-1], vol[-1] = base - 1, base - 10, base - 1, base - 11, 4000.0
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)
    if tail:
        more = pd.date_range(idx[-1] + pd.Timedelta(days=1), periods=len(tail), freq="B", tz="UTC") + pd.Timedelta(hours=1)
        extra = pd.DataFrame({"open": [o for o, _ in tail], "close": [c for _, c in tail]}, index=more)
        extra["high"], extra["low"] = extra[["open", "close"]].max(axis=1), extra[["open", "close"]].min(axis=1)
        extra["volume"] = 1000.0
        df = pd.concat([df, extra[df.columns]])
    return df


def flat_index(n=70, tail=0, start="2025-01-02"):
    idx = pd.date_range(start, periods=n + tail, freq="B", tz="UTC") + pd.Timedelta(hours=1)
    return pd.DataFrame({"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1e9}, index=idx)


def ic_of(index_df):
    ic = pd.Series(index_df["close"].to_numpy(dtype=float), index=wk.norm_index(index_df.index))
    return ic[~ic.index.duplicated()]


# ---------------------------------------------------------------- 1. 價量特徵

def test_features_use_the_same_definitions_as_the_backtest_engine():
    """量比、跌破前 20 日低、60 日線、20 日線向下、sig_a_s（B 帳放空的跌破訊號）逐日和 trade/backtest.prepare 一致。"""
    data, _, _ = make_data(n_stocks=4, n=300)
    for code, d in data.items():
        f, p = wk.features(d), bt.prepare(d, bt.Params())
        assert f["vr"].fillna(-1).equals(p["vr"].fillna(-1)), code
        assert f["sig_a_s"].equals(p["sig_a_s"].astype(bool)), code
        assert f["below_ll"].equals(p["close"] < p["ll"]), code
        assert f["below_ma60"].equals(p["close"] < p["ma60"]) and f["below_ma20"].equals(p["close"] < p["ma20"])
        assert f["ma20_down"].equals((p["ma20"] < p["ma60"]) & (p["ma20"] < p["ma20"].shift(5)))
        assert int(f["sig_a_s"].sum()) > 0                                    # 資料裡真的有跌破訊號，不是兩邊都空
        assert wk.VOL_RATIO == bt.Params().vol_ratio and bt.Params().breakout_n == 20


def test_sig_a_s_needs_the_volume_ratio_to_reach_the_threshold_exactly():
    """跌破前 20 日低、收在 60 日線下，量比剛好 1.5 倍就算訊號（和引擎的 >= 一樣），差一點點不算。"""
    for last_volume, expect in ((1500.0, True), (1499.0, False)):
        d = frame(crash=True)
        d.iloc[-1, d.columns.get_loc("volume")] = last_volume
        f = wk.features(d)
        assert bool(f["sig_a_s"].iloc[-1]) is expect and bool(f["below_ll"].iloc[-1]) and bool(f["below_ma60"].iloc[-1])
        assert bool(bt.prepare(d, bt.Params())["sig_a_s"].iloc[-1]) is expect              # 引擎對同一根 K 的答案一樣


def test_features_never_look_at_the_future():
    """把某一天之後的 K 棒全部換掉，那一天（含）以前的每一列特徵與分數都不能變。"""
    data, _, index_df = make_data(n_stocks=3, n=300)
    ic = ic_of(index_df)
    d = next(iter(data.values()))
    cut = 150
    rng = np.random.RandomState(3)
    d2 = d.copy()
    for col in ("open", "high", "low", "close"):
        d2.iloc[cut + 1:, d2.columns.get_loc(col)] = rng.uniform(5, 500, len(d2) - cut - 1)
    d2.iloc[cut + 1:, d2.columns.get_loc("volume")] = rng.uniform(1, 1e7, len(d2) - cut - 1)
    ic2 = ic.copy()
    ic2.iloc[cut + 1:] = rng.uniform(50, 500, len(ic2) - cut - 1)
    f1, f2 = wk.features(d, ic), wk.features(d2, ic2)
    pd.testing.assert_frame_equal(f1.iloc[:cut + 1], f2.iloc[:cut + 1])
    pd.testing.assert_series_equal(wk.price_score(f1).iloc[:cut + 1], wk.price_score(f2).iloc[:cut + 1])
    assert not f1.iloc[cut + 1:].equals(f2.iloc[cut + 1:])                    # 反過來：換掉的部分真的有影響到後面（測試本身沒失效）


def test_price_score_hand_computed():
    base = {"pct": -4.0, "vr": 3.0, "below_ll": True, "below_ma20": True, "below_ma60": True, "ma20_down": True, "rel5": -6.0}

    def ps(**over):
        row = {**base, **over}
        return float(wk.price_score(pd.DataFrame([row])).iloc[0])
    assert ps() == 3 + 1 + 1 + 1 + 2 + 3.0 * 2                                # 14：全部條件都成立，下跌放量 3 倍
    assert ps(vr=8.0) == 8 + 5 * 2                                           # 量比最多算 5
    assert ps(pct=1.0) == (3 + 1 + 1 + 1 + 2) * 0.5                          # 當天上漲：沒有放量項、其餘打五折
    assert ps(pct=0.0) == 3 + 1 + 1 + 1 + 2                                  # 平盤不打折（只有上漲才打折），也不算下跌放量
    assert ps(pct=-4.0, rel5=-4.9) == 3 + 1 + 1 + 1 + 6                      # 比大盤弱不到 5 個百分點不給分
    assert ps(rel5=-5.0) == 14                                               # 剛好 5 個百分點算
    assert ps(below_ll=False, below_ma60=False, ma20_down=False) == 1 + 2 + 6
    assert ps(vr=float("nan"), rel5=float("nan")) == 3 + 1 + 1 + 1           # 沒有量比、沒有大盤資料：這兩項不給分
    assert ps(below_ll=False, below_ma20=False, below_ma60=False, ma20_down=False, rel5=0.0, vr=1.0) == 2.0   # 只剩下跌放量（量比 1 倍）
    s = wk.price_score(pd.DataFrame([base, {**base, "pct": 2.0}]))
    assert list(s) == [14.0, 4.0]


def test_norm_index_is_the_taipei_calendar_day_whatever_the_timezone():
    utc = pd.DatetimeIndex(["2025-01-02 01:00", "2025-01-02 17:00", "2025-01-03 00:00"], tz="UTC")     # 台北 09:00、隔天 01:00、隔天 08:00
    assert list(wk.norm_index(utc)) == list(pd.to_datetime(["2025-01-02", "2025-01-03", "2025-01-03"]))
    naive = pd.DatetimeIndex(["2025-01-02 09:30", "2025-01-03 00:00"])
    assert list(wk.norm_index(naive)) == list(pd.to_datetime(["2025-01-02", "2025-01-03"])) and wk.norm_index(naive).tz is None
    assert wk.norm_index(wk.norm_index(utc)).equals(wk.norm_index(utc))                                # 已經處理過的再處理一次不變


def test_features_relative_strength_uses_the_index_five_day_return():
    d = frame(n=70)
    d.iloc[-1, d.columns.get_loc("close")] = 90.0                           # 個股近 5 日 −10%
    ic = pd.Series(100.0, index=wk.norm_index(d.index))
    ic.iloc[-1] = 97.0                                                       # 大盤近 5 日 −3%
    f = wk.features(d, ic)
    assert f["rel5"].iloc[-1] == pytest.approx(-10.0 - (-3.0))
    assert wk.features(d, None)["rel5"].isna().all()
    dup = pd.concat([ic, ic.iloc[-1:]])                                      # 指數日期重複不會讓 reindex 當掉
    assert wk.features(d, dup)["rel5"].iloc[-1] == pytest.approx(-10.0 - (-3.0))


# ---------------------------------------------------------------- 2. 分數（含法人、新聞、族群）

def weak(**over):
    base = dict(code="1101", name="台泥", pct=-10.0, vr=4.0, price=16.0, inst=None, news=0.0, theme_out=False,
                flags={"below_ll": True, "below_ma20": True, "below_ma60": True, "ma20_down": True, "weak_rel": True})
    return wk.Weak(**{**base, **over})


def test_score_adds_institution_news_and_theme_with_hand_numbers():
    assert wk.score(weak()) == (16.0, ["跌破20日低", "收60日線下", "20日線在季線下且向下", "下跌放量4.0倍", "弱於大盤"])
    assert wk.score(weak(inst=-10.0))[0] == 18.0                              # 外資＋投信賣超 10 億 → +2
    assert wk.score(weak(inst=-100.0))[0] == 22.0                             # 賣超最多加 6 分
    assert wk.score(weak(inst=20.0))[0] == 13.0                               # 買超 20 億 → 扣 3 分（最多扣 3）
    assert wk.score(weak(inst=-0.5)) == (16.1, wk.score(weak())[1])           # 賣 0.5 億只加 0.1 分，不列進理由
    assert wk.score(weak(inst=-1.0))[1][-1] == "法人賣1億" and "法人賣1億" not in wk.score(weak(inst=-0.99))[1]     # 賣超滿 1 億才列進理由
    s, why = wk.score(weak(inst=-10.0, news=4.0, theme_out=True))
    assert s == 16 + 2 + 4 + 2 and why[-3:] == ["法人賣10億", "利空新聞", "族群放量下跌"]
    assert wk.score(weak(news=10.0))[0] == 16 + 6                             # 新聞分數最多算 6
    # 利空新聞要價量確認：當天跌幅 ≥ 2%、量比 ≥ 1.5 各算一項；兩項 ×1.0、一項 ×0.6、都沒有 ×0.3
    assert wk.score(weak(news=5.0, pct=-3.0, vr=2.0, price=0.0))[0] == 5.0
    assert wk.score(weak(news=5.0, pct=-3.0, vr=1.0, price=0.0))[0] == 3.0
    assert wk.score(weak(news=5.0, pct=-1.0, vr=2.0, price=0.0))[0] == 3.0
    assert wk.score(weak(news=5.0, pct=-2.0, vr=1.0, price=0.0))[0] == 3.0       # 剛好跌 2% 算價格確認
    assert wk.score(weak(news=5.0, pct=-1.99, vr=1.0, price=0.0))[0] == 1.5
    assert wk.score(weak(news=5.0, pct=-1.0, vr=1.5, price=0.0))[0] == 3.0       # 量比剛好 1.5 倍算量能確認
    assert wk.score(weak(news=5.0, pct=-1.0, vr=1.49, price=0.0))[0] == 1.5
    s, why = wk.score(weak(news=5.0, pct=-1.0, vr=1.0, price=0.0, flags={}))
    assert s == 1.5 and why == ["利空新聞（未價量確認）"]
    # 當天上漲：法人、新聞、族群全部打五折（價量分數在 price_score 裡已經打過）
    s, _ = wk.score(weak(pct=3.0, vr=2.0, price=6.0, inst=-10.0, news=4.0, theme_out=True))
    assert s == 6 + 1 + 4 * 0.6 * 0.5 + 1                                    # 新聞：量比確認一項（×0.6）再打五折
    assert wk.score(weak(pct=None, vr=None, price=2.0))[0] == 2.0              # 沒有漲跌幅（資料缺）不會當掉


def test_news_by_code_sums_negative_scores_only_and_shares_broad_articles():
    n = lambda score, *codes: SimpleNamespace(score=score, codes=list(codes))      # noqa: E731
    got = wk.news_by_code([n(-3.0, "2330"), n(-2.0, "2330", "2317"), n(1.5, "2330"), n(-4.0, "1101", "1102", "1103", "1104", "1105", "1106"),
                           n(-2.0, "AAPL", "2454"), n(0.0, "9999")])
    assert got["2330"] == 5.0 and got["2317"] == 2.0                          # 正分的不算
    assert got["1101"] == pytest.approx(2.0) and got["1106"] == pytest.approx(2.0)       # 6 檔平分：每檔 4 × 3/6
    assert got["2454"] == 2.0 and "AAPL" not in got and "9999" not in got
    assert wk.news_by_code([]) == {}


def test_candidates_need_exactly_min_bars_daily_bars():
    """60 日線要 60 根、算當天漲跌幅還要多 1 根：剛好 61 根可以評，60 根不行（兩檔最後一天都和指數同一天）。"""
    ic = ic_of(flat_index())
    asof = ic.index[-1]
    ref = frame()

    def ending_like_ref(n):
        return frame(n=n, crash=True, start=str((ref.index[-n] - pd.Timedelta(hours=1)).date()))

    d61, d60 = ending_like_ref(61), ending_like_ref(60)
    assert wk.MIN_BARS == 61 and len(d61) == 61 and len(d60) == 60
    assert d61.index[-1] == ref.index[-1] == d60.index[-1]
    assert [w.code for w in wk.candidates({"A": d61, "B": d60}, ic, {}, asof=asof)] == ["A"]


def test_candidates_builds_from_daily_bars_and_skips_unscorable_stocks():
    idx_df = flat_index()
    ic = ic_of(idx_df)
    asof = ic.index[-1]
    data = {"1101": frame(crash=True), "2330": frame(), "3008": frame(n=40, crash=True),          # 不到 61 根
            "4000": frame(n=69, crash=True)}                                                     # 最後一根不是 asof（資料沒更新到）
    names = {"1101": "台泥", "2330": "台積電"}
    got = {w.code: w for w in wk.candidates(data, ic, names, inst={"1101": float("nan")}, news={"1101": 4.0},
                                            theme_out={"半導體"}, theme_of={"1101": ["半導體"]}, asof=asof)}
    assert set(got) == {"1101", "2330"}
    c, calm = got["1101"], got["2330"]
    assert (c.name, round(c.pct, 6), round(c.vr, 6), c.price) == ("台泥", -10.0, 4.0, 16.0)
    assert c.inst is None and c.news == 4.0 and c.theme_out and calm.theme_out is False        # 缺值的法人當沒資料
    assert c.flags == {"below_ll": True, "below_ma20": True, "below_ma60": True, "ma20_down": True, "weak_rel": True}
    assert (calm.pct, calm.price) == (0.0, 0.0) and not any(calm.flags.values())
    for last, weak_rel in ((96.0, False), (95.0, True)):                                         # 近 5 日比大盤弱 5 個百分點才算（指數平盤）
        d = frame()
        d.iloc[-1, d.columns.get_loc("close")] = last
        assert wk.candidates({"1101": d}, ic, names, asof=asof)[0].flags["weak_rel"] is weak_rel
    assert wk.score(c)[0] == 16 + 4 + 2                                                          # 價量 16＋新聞 4（價量都確認）＋族群 2
    assert {w.code for w in wk.candidates(data, ic, names, asof=None)} == {"1101", "2330", "4000"}   # 不指定日期＝各用各的最後一根
    assert wk.candidates({}, ic, names) == []


def test_rank_weak_orders_filters_and_labels():
    ws = [weak(code="1101", price=9.0, vr=2.0, pct=-1.0), weak(code="1102", price=9.0, vr=3.0, pct=-1.0),
          weak(code="1103", price=4.9, pct=-1.0, flags={}), weak(code="1104", price=12.0, pct=-1.0, flags={}),
          weak(code="1105", price=5.0, pct=-1.0, flags={})]
    fut = {"1104": {"std": "XXF", "mini": "YYF"}, "1101": {"mini": "ZZF"}}
    t = wk.rank_weak(ws, fut, top=10, min_score=5.0, alerts={"1101": ["注意股"], "1105": ["處置股", "注意股"]})
    assert list(t["代號"]) == ["1104", "1102", "1101", "1105"]                # 分數高→同分量比大→剩下的；低於門檻的不列
    assert list(t.columns) == ["代號", "名稱", "漲跌%", "量比", "分數", "理由", "股票期貨", "警示"]
    assert list(t["股票期貨"]) == ["XXF／小型YYF", "無", "小型ZZF", "無"]
    assert list(t["警示"]) == ["", "", "注意股", "處置股、注意股"]
    assert list(wk.rank_weak(ws, fut, top=2, min_score=5.0)["代號"]) == ["1104", "1102"]
    assert wk.rank_weak(ws, fut, top=10, min_score=50.0).empty and wk.rank_weak([], fut).empty


@pytest.mark.parametrize("cfg, expect", [
    (None, {"enabled": True, "top": 15, "min_score": 5.0}),
    ({}, {"enabled": True, "top": 15, "min_score": 5.0}),
    ({"enabled": False, "top": 5, "min_score": 8}, {"enabled": False, "top": 5, "min_score": 8.0}),
    ({"enabled": "false"}, {"enabled": False, "top": 15, "min_score": 5.0}),
    ({"enabled": "off"}, {"enabled": False, "top": 15, "min_score": 5.0}),
    ({"enabled": "yes", "top": "20"}, {"enabled": True, "top": 20, "min_score": 5.0}),
    ({"enabled": 0}, {"enabled": False, "top": 15, "min_score": 5.0}),
    ({"top": "很多", "min_score": None}, {"enabled": True, "top": 15, "min_score": 5.0}),            # 壞值回預設
])
def test_settings_defaults_and_overrides(monkeypatch, cfg, expect):
    monkeypatch.setattr(config, "settings", lambda: {"weakness": cfg} if cfg is not None else {})
    assert wk.settings() == expect


def test_repo_settings_have_the_weakness_block_on_with_documented_defaults():
    d = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))
    assert d["weakness"] == {"enabled": True, "top": 15, "min_score": 5.0}
    assert wk.settings() == {"enabled": True, "top": 15, "min_score": 5.0}


# ---------------------------------------------------------------- 3. 榜單記錄與前瞻追蹤

def test_record_keeps_top_twenty_per_day_and_ninety_days(tmp_path):
    table = pd.DataFrame({"代號": [f"{1000 + i}" for i in range(25)], "分數": [30.0 - i for i in range(25)]})
    log_ = {"days": {}}
    for k in range(95):
        log_ = wk.record(log_, f"2025-{1 + k // 28:02d}-{1 + k % 28:02d}", table)
    assert len(log_["days"]) == wk.LOG_KEEP_DAYS == 90
    first = sorted(log_["days"])[0]
    assert first == "2025-01-06"                                              # 最舊的 5 天被丟掉
    assert log_["days"][first][0] == {"code": "1000", "score": 30.0} and len(log_["days"][first]) == wk.LOG_TOP == 20
    again = wk.record(log_, "2025-04-27", table.head(2))                      # 同一天重跑：覆蓋，不是新增
    assert len(again["days"]) == 90 and len(again["days"]["2025-04-27"]) == 2
    assert wk.record({"days": {}}, "2025-01-02", table.iloc[0:0])["days"] == {"2025-01-02": []}   # 沒有標的的日子也記一筆（看得出有跑）


def test_log_roundtrip_and_bad_files(tmp_path):
    p = tmp_path / "state" / "w.json"
    assert wk.load_log(p) == {"days": {}}                                    # 沒檔
    wk.save_log({"days": {"2025-01-02": [{"code": "1101", "score": 9.5}]}}, p)
    assert wk.load_log(p) == {"days": {"2025-01-02": [{"code": "1101", "score": 9.5}]}}
    assert json.loads(p.read_text(encoding="utf-8"))["days"]["2025-01-02"][0]["code"] == "1101"
    for bad in ("", "{", "[]", '{"days": 5}', "null"):
        p.write_text(bad, encoding="utf-8")
        assert wk.load_log(p) == {"days": {}}                                # 壞檔當沒有，不當掉


def fwd_frames():
    """A 一路跌、B 小漲、C 一路漲；開盤都 100（手算用）。收盤 A＝100−i、B＝101、C＝100+i，i＝第幾根（0～11）。"""
    idx = pd.date_range("2025-03-03", periods=12, freq="B", tz="UTC") + pd.Timedelta(hours=1)
    i = np.arange(12)
    def mk(close):  # noqa: E306
        return pd.DataFrame({"open": 100.0, "high": 110.0, "low": 90.0, "close": close, "volume": 1000.0}, index=idx)
    return {"A": mk(100.0 - i), "B": mk(np.full(12, 101.0)), "C": mk(100.0 + i)}, idx


def test_forward_summary_hand_computed():
    data, idx = fwd_frames()
    day = f"{idx[5]:%Y-%m-%d}"                                               # 第 5 根收盤出現在榜單
    log_ = {"days": {day: [{"code": "A", "score": 9.0}, {"code": "B", "score": 7.0}], "2025-01-01": [{"code": "A", "score": 9.0}],
                     f"{idx[11]:%Y-%m-%d}": [{"code": "A", "score": 9.0}]}}      # 沒有這一天的資料、最後一天沒有後續：都不產生樣本
    rows = wk.forward_summary(log_, data, horizons=(1, 5, 10))
    assert [r["天數"] for r in rows] == [1, 5]                               # 10 天的後續資料不夠
    h1, h5 = rows
    # 隔天（第 6 根）開盤 100 進：1 天後收盤 A 94、B 101、C 106；5 天後（第 10 根）A 90、B 101、C 110
    # 全體平均 1 天＝(−6＋1＋6)/3＝0.33%、5 天＝(−10＋1＋10)/3＝0.33%；榜單 A、B 的平均 1 天＝−2.5%、5 天＝−4.5%；A 比全體弱、B 不是
    assert h1 == {"天數": 1, "樣本": 2, "平均報酬%": -2.5, "同期全體平均%": 0.33, "超額%": -2.83, "比全體弱的比例%": 50.0}
    assert h5 == {"天數": 5, "樣本": 2, "平均報酬%": -4.5, "同期全體平均%": 0.33, "超額%": -4.83, "比全體弱的比例%": 50.0}
    for r in rows:
        assert abs(r["平均報酬%"] - r["同期全體平均%"] - r["超額%"]) <= 0.011       # 超額＝平均報酬−同期全體平均
    top1 = wk.forward_summary(log_, data, horizons=(1,), top=1)[0]
    assert (top1["樣本"], top1["平均報酬%"], top1["比全體弱的比例%"]) == (1, -6.0, 100.0)
    assert wk.forward_summary({"days": {}}, data) == [] and wk.forward_summary(log_, {}) == []
    assert wk.forward_summary({"days": {"2025-03-10": [{"code": "ZZZZ", "score": 9.0}]}}, data) == []        # 榜單上的股票這裡沒有資料


# ---------------------------------------------------------------- 4. 回測：面板、彙總（手算）、方向

def tiny_panel():
    """3 檔 × 6 天；每天都已暖機；大盤 多頭、多頭、空頭、空頭、盤整、盤整。"""
    days = pd.bdate_range("2025-01-06", periods=6)
    sc = pd.DataFrame({"A": [9, 9, 9, 9, 4, 9], "B": [6, 6, 6, 6, 6, 4], "C": [2, 2, 2, 2, 2, 2]}, index=days, dtype=float)
    f1 = pd.DataFrame({"A": [-0.10, -0.02, 0.04, -0.06, 0.00, 0.03], "B": [-0.04, 0.02, 0.03, -0.02, 0.01, 0.01], "C": [0.0] * 6}, index=days)
    sig = pd.DataFrame({"A": [True, True, False, True, False, False], "B": False, "C": False}, index=days)
    return {"score": sc, "fwd": {1: f1}, "sig": sig, "warm": pd.Series(True, index=days),
            "regime": pd.Series(["多頭", "多頭", "空頭", "空頭", "盤整", "盤整"], index=days)}


def pick(rows, **kw):
    hit = [r for r in rows if all(r[k] == v for k, v in kw.items())]
    assert len(hit) == 1, kw
    return hit[0]


def test_topk_rows_hand_computed():
    rows = wb.topk_rows(tiny_panel(), 5.0, ks=(1, 2), horizons=(1,))
    assert len(rows) == 2 * 4                                               # k 兩種 × 大盤四種
    a = pick(rows, 大盤="全部", 取前=1)
    assert (a["交易日"], a["樣本"], a["平均報酬%"], a["全體平均%"], a["超額%"], a["比全體弱%"]) == (6, 6, -1.67, -0.56, -1.11, 50.0)
    assert a["標準誤%"] == 1.19 and a["t"] == pytest.approx(-0.94, abs=0.01)
    bull, bear, chop = (pick(rows, 大盤=r, 取前=1) for r in ("多頭", "空頭", "盤整"))
    assert (bull["樣本"], bull["平均報酬%"], bull["全體平均%"], bull["超額%"], bull["比全體弱%"]) == (2, -6.0, -2.33, -3.67, 100.0)
    assert (bear["樣本"], bear["平均報酬%"], bear["全體平均%"], bear["超額%"], bear["比全體弱%"]) == (2, -1.0, -0.17, -0.83, 50.0)
    assert (chop["樣本"], chop["平均報酬%"], chop["全體平均%"], chop["超額%"], chop["比全體弱%"]) == (2, 2.0, 0.83, 1.17, 0.0)
    assert bull["標準誤%"] is None and bull["t"] is None                      # 樣本不到 5 天不算標準誤
    k2 = pick(rows, 大盤="全部", 取前=2)                                       # 第 4 天只有 B 合格、第 5 天只有 A 合格
    assert (k2["樣本"], k2["平均報酬%"], k2["全體平均%"], k2["超額%"], k2["比全體弱%"]) == (10, -0.58, -0.56, -0.03, 30.0)   # 每天一筆再平均
    assert pick(rows, 大盤="多頭", 取前=2)["超額%"] == -1.17 and pick(rows, 大盤="空頭", 取前=2)["比全體弱%"] == 25.0
    assert {r["持有天數"] for r in rows} == {1}


def test_standard_error_uses_every_hth_day_and_needs_five_samples():
    x = pd.Series(np.arange(40, dtype=float) ** 1.5)
    for h in (1, 5):
        picked = x.iloc[::h]
        assert wb._se(x, h) == pytest.approx(picked.std(ddof=1) / np.sqrt(len(picked)))
    assert wb._se(x, 10) is None                                                      # 40 天每隔 10 天只剩 4 個樣本
    assert wb._se(x.iloc[:4], 1) is None and wb._se(x.iloc[:8], 2) is None          # 取樣後不到 5 個
    assert wb._se(pd.Series([1.0, np.nan, 2.0, 3.0, 4.0, 5.0, 6.0]), 1) == pytest.approx(pd.Series([1.0, 2, 3, 4, 5, 6]).std(ddof=1) / np.sqrt(6))   # 缺值先去掉


def test_topk_rows_respects_min_score_and_warmup():
    pn = tiny_panel()
    none = wb.topk_rows(pn, 50.0, ks=(1,), horizons=(1,))                    # 沒有人達到門檻
    assert all(r["樣本"] == 0 and r["超額%"] is None and r["平均報酬%"] is None for r in none)
    pn["warm"] = pd.Series([False, False, True, True, True, True], index=pn["warm"].index)         # 前兩天還沒暖機：不評
    r = pick(wb.topk_rows(pn, 5.0, ks=(1,), horizons=(1,)), 大盤="全部", 取前=1)
    assert r["交易日"] == 4 and pick(wb.topk_rows(pn, 5.0, ks=(1,), horizons=(1,)), 大盤="多頭", 取前=1)["樣本"] == 0
    pn = tiny_panel()
    pn["fwd"][1].iloc[5] = np.nan                                            # 最後一天沒有後續報酬：那一天不算
    assert pick(wb.topk_rows(pn, 5.0, ks=(1,), horizons=(1,)), 大盤="全部", 取前=1)["樣本"] == 5


def test_topk_rows_skip_picks_without_a_forward_return():
    pn = tiny_panel()
    pn["fwd"][1].iloc[0, 0] = np.nan                                         # 第 0 天 A（排第一）沒有後續報酬：只剩 B 一檔
    rows = wb.topk_rows(pn, 5.0, ks=(2,), horizons=(1,))
    assert pick(rows, 大盤="全部")["樣本"] == 9
    bull = pick(rows, 大盤="多頭")
    # 第 0 天只有 B（−4%），全體平均（A 缺值不算）＝(−4＋0)/2＝−2%；第 1 天 A、B 平均 0、全體平均 0；比全體弱：B、A 兩筆（3 筆裡 2 筆）
    assert (bull["樣本"], bull["平均報酬%"], bull["全體平均%"], bull["超額%"], bull["比全體弱%"]) == (3, -2.0, -1.0, -1.0, 66.7)


def test_band_edges_belong_to_the_upper_band():
    pn = tiny_panel()
    pn["score"].iloc[0, 0] = 8.0                                             # A 第 0 天剛好 8 分：算 8～11，不算 5～8
    bands = wb.band_rows(pn, horizons=(1,))
    assert pick(bands, 分數="5～8", 大盤="全部")["樣本"] == 5 and pick(bands, 分數="8～11", 大盤="全部")["樣本"] == 5
    pn["score"].iloc[0, 0] = 11.0                                            # 剛好 11 分：算 11 以上
    bands = wb.band_rows(pn, horizons=(1,))
    assert pick(bands, 分數="11 以上", 大盤="全部")["樣本"] == 1 and pick(bands, 分數="8～11", 大盤="全部")["樣本"] == 4


def test_band_and_baseline_rows_hand_computed():
    pn = tiny_panel()
    bands = wb.band_rows(pn, horizons=(1,))
    assert len(bands) == 3 * 4
    low = pick(bands, 分數="5～8", 大盤="全部")
    assert (low["交易日"], low["樣本"], low["全體平均%"], low["超額%"], low["比全體弱%"]) == (5, 5, -0.93, 0.93, 0.0)
    assert low["平均報酬%"] == pytest.approx(0.0, abs=0.01)
    mid = pick(bands, 分數="8～11", 大盤="全部")
    assert (mid["樣本"], mid["平均報酬%"], mid["全體平均%"], mid["超額%"], mid["比全體弱%"]) == (5, -2.2, -0.73, -1.47, 60.0)
    assert pick(bands, 分數="8～11", 大盤="多頭")["超額%"] == -3.67 and pick(bands, 分數="5～8", 大盤="盤整")["樣本"] == 1
    empty = pick(bands, 分數="11 以上", 大盤="全部")
    assert empty["樣本"] == 0 and empty["超額%"] is None and empty["比全體弱%"] is None
    base = wb.baseline_rows(pn, horizons=(1,))
    assert len(base) == 4
    allr = pick(base, 大盤="全部")
    assert (allr["樣本"], allr["平均報酬%"], allr["全體平均%"], allr["超額%"], allr["比全體弱%"]) == (3, -6.0, -2.44, -3.56, 100.0)
    assert pick(base, 大盤="多頭")["樣本"] == 2 and pick(base, 大盤="空頭")["樣本"] == 1 and pick(base, 大盤="盤整")["樣本"] == 0
    assert pick(base, 大盤="空頭")["超額%"] == -3.33 and pick(base, 大盤="空頭")["訊號"] == "sig_a_s 跌破"


def test_panel_aligns_scores_forward_returns_and_regimes_with_the_raw_data():
    data, _, index_df = make_data(n_stocks=5, n=300)
    shuffled = {c: data[c] for c in (sorted(data)[i] for i in (2, 0, 4, 1, 3))}                           # 故意不照代號排的輸入
    pn = wb.panel(shuffled, index_df, horizons=(1, 5))
    assert list(pn["score"].columns) == sorted(data) == list(pn["fwd"][1].columns) == list(pn["sig"].columns)   # 欄位照代號排：同分時誰先誰後可重現
    code = sorted(data)[2]
    d = data[code]
    t = 180
    day = pd.Timestamp(d.index[t]).tz_convert("Asia/Taipei").tz_localize(None).normalize()
    f = wk.features(d.assign(), ic_of(index_df))
    assert pn["score"].loc[day, code] == wk.price_score(f).iloc[t]
    assert bool(pn["sig"].loc[day, code]) == bool(f["sig_a_s"].iloc[t])
    assert pn["fwd"][1].loc[day, code] == pytest.approx(d["close"].iloc[t + 1] / d["open"].iloc[t + 1] - 1)      # 隔天開盤進、隔天收盤出
    assert pn["fwd"][5].loc[day, code] == pytest.approx(d["close"].iloc[t + 5] / d["open"].iloc[t + 1] - 1)      # 隔天開盤進、第 5 天收盤出
    assert np.isnan(pn["fwd"][5].iloc[-1].dropna().to_numpy()).all() or pn["fwd"][5].iloc[-5:].isna().all().all()    # 最後幾天沒有後續
    up, down = bt.market_ok(index_df).to_numpy(), bt.market_ok_short(index_df).to_numpy()
    want = np.where(up, "多頭", np.where(down, "空頭", "盤整"))
    assert list(pn["regime"]) == list(want) and {"多頭", "空頭", "盤整"} <= set(want)
    assert not pn["warm"].iloc[:wb.WARMUP].any() and pn["warm"].iloc[wb.WARMUP:].all()
    with pytest.raises(ValueError):
        wb.panel({"x": frame(n=30)}, index_df)                                # 日 K 太短：直接說沒資料，不是回一份空報告


def test_panel_needs_min_bars_plus_5_daily_bars_per_stock():
    """回測的面板：日 K 少於 MIN_BARS + 5 根（算得出分數、又有幾天可以看後續報酬的最低根數）的股票不進面板。"""
    index_df = flat_index()
    with pytest.raises(ValueError):
        wb.panel({"x": frame(n=wk.MIN_BARS + 4)}, index_df)
    pn = wb.panel({"x": frame(n=wk.MIN_BARS + 5), "y": frame(n=wk.MIN_BARS + 4)}, index_df, horizons=(1,))
    assert list(pn["score"].columns) == ["x"]


def planted(plant: int, seed: int, n=320, n_stocks=24):
    """合成資料：大跌（−3.5% 以上）的隔天起 5 天，每天額外 plant×0.6%（−1＝跌破後繼續跌，+1＝跌破後反彈）；大跌日放量 3 倍。"""
    rng = np.random.RandomState(seed)
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC") + pd.Timedelta(hours=1)
    mk = 17000 * np.cumprod(1 + rng.normal(0.0002, 0.01, n))
    index_df = pd.DataFrame({"close": mk}, index=idx)
    data = {}
    for i in range(n_stocks):
        r = rng.normal(0.0003, 0.02, n)
        v = rng.lognormal(13, 0.4, n)
        if plant:
            for t in range(25, n - 7):
                if r[t] < -0.035:
                    v[t] *= 3
                    r[t + 1:t + 6] += plant * 0.006
        c = 50 * np.cumprod(1 + r)
        o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, 0.003, n))
        data[f"{2000 + i}"] = pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.01, "low": np.minimum(o, c) * 0.99, "close": c, "volume": v}, index=idx)
    return data, index_df


def test_backtest_detects_planted_follow_through_and_reversal_in_the_right_direction():
    def excess(plant):
        data, index_df = planted(plant, seed=4)
        res = wb.run(data, index_df)
        return pick(res["topk"], 大盤="全部", 持有天數=5, 取前=5)
    down, null, up = excess(-1), excess(0), excess(+1)
    assert down["超額%"] < -0.8 and down["比全體弱%"] > 55.0                  # 跌破後繼續跌：分數高的真的比較弱
    assert up["超額%"] > 0.3 and up["比全體弱%"] < 50.0                       # 跌破後反彈：超額為正、比全體弱的比例低於一半
    assert abs(null["超額%"]) < 0.6 and 40.0 < null["比全體弱%"] < 60.0       # 沒有訊號：接近 0、約一半（沒有偷看未來造成的假優勢）
    assert down["超額%"] < null["超額%"] < up["超額%"]


def test_run_returns_every_table_with_meta_and_markdown_readable():
    data, _, index_df = make_data(n_stocks=6, n=320)
    res = wb.run(data, index_df)
    assert len(res["topk"]) == 4 * 2 * 4 and len(res["bands"]) == 2 * 3 * 4 and len(res["baseline"]) == 2 * 4
    m = res["meta"]
    assert m["stocks"] == 6 and m["min_score"] == wk.DEFAULTS["min_score"] == 5.0
    assert m["days"] == 320 - wb.WARMUP and m["last"] == f"{pd.Timestamp(index_df.index[-1]):%Y-%m-%d}"
    assert sum(m["regime_days"].values()) == m["days"] and m["regime_days"]["空頭"] > 0
    assert wb.run(data, index_df, min_score=8.0)["meta"]["min_score"] == 8.0
    md = wb.markdown(res, "5y", "2026-12-23 20:00", cli._md_table)
    for needle in ("# 弱勢標的評分回測（價量部分）｜資料範圍 5y", "## 讀法", "超額為負", "## 分數 ≥ 5 的前 k 名", "## 依分數區間",
                   "## 對照：現行 B 帳放空的訊號", "倖存者偏差", "沒扣手續費", "法人賣超、利空新聞、族群放量下跌沒有歷史資料", "| 大盤 | 持有天數 | 取前 |"):
        assert needle in md, needle
    for table in ("topk", "bands", "baseline"):                              # 超額＝平均報酬−全體平均（都是每天一筆再平均），四捨五入內一致
        for r in res[table]:
            if r["超額%"] is not None:
                assert abs(r["平均報酬%"] - r["全體平均%"] - r["超額%"]) <= 0.011, r
    out = wb.jsonable(res)
    json.dumps(out)                                                           # NaN／numpy 型別都轉成 JSON 能存的
    assert all(r["超額%"] is None or isinstance(r["超額%"], float) for r in out["topk"])


# ---------------------------------------------------------------- 5. 報告那一節（cli）

THEMES = {"半導體": ["1101", "2330"], "航運": ["2603"]}
LIST_W = {"1101": {"name": "台泥", "market": "tse"}, "2330": {"name": "台積電", "market": "tse"}, "2603": {"name": "長榮", "market": "tse"}}
FUT_W = {"1101": {"std": "CDF", "mini": "CDFS"}, "2330": {"std": "CDF2"}}


def daily_wiring(monkeypatch, tmp_path=None):
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: FUT_W)
    monkeypatch.setattr(cli, "_risk_alerts", lambda: {})
    sent = []
    monkeypatch.setattr(cli.notify, "send", lambda *a, **k: sent.append((a, k)))
    monkeypatch.setattr(cli.notify, "send_document", lambda *a, **k: sent.append((a, k)))
    return sent


def test_weakness_markdown_section_log_and_no_push(monkeypatch, wk_on):
    sent = daily_wiring(monkeypatch)
    idx_df = flat_index()
    data = {"1101": frame(crash=True), "2330": frame(), "2603": frame(crash=True)}
    theme_df = pd.DataFrame({"族群": ["半導體", "航運"], "判讀": ["放量下跌⚠️", "放量平盤"]})
    ranked = [SimpleNamespace(score=-3.0, codes=["1101"])]
    md = cli._weakness_markdown(LIST_W, ranked, theme_df, THEMES, {"1101": -10.0}, lambda: idx_df, lambda: data)
    assert md.startswith("\n## 9. 弱勢標的（試行：只列名單，不推播、不影響任何下單）")
    assert f"資料日 {ic_of(idx_df).index[-1]:%Y-%m-%d}｜評了 3 檔有股票期貨的標的，分數 ≥ 5 的前 15 名" in md
    assert wk.SCORE_RULE in md and "還沒有足夠驗證，不要直接照著做" in md
    assert wk.BACKTEST_NOTE in md and "不當放空依據" in md                       # 回測結論寫在報告裡，讀的人不會誤以為分數有效
    # 價量 16＋法人賣 10 億 2＋利空新聞 3（價量都確認）＋族群放量下跌 2＝23
    row = next(line for line in md.splitlines() if line.startswith("| 1101 |"))
    assert row == "| 1101 | 台泥 | -10.0 | 4.0 | 23.0 | 跌破20日低、收60日線下、20日線在季線下且向下、下跌放量4.0倍、弱於大盤、法人賣10億、利空新聞、族群放量下跌 | CDF／小型CDFS |  |"
    assert "| 2330 |" not in md                                                # 沒有轉弱的不列
    assert "| 2603 | 長榮 | -10.0 | 4.0 | 16.0 | 跌破20日低、收60日線下、20日線在季線下且向下、下跌放量4.0倍、弱於大盤 | 無 |  |" in md   # 族群只是放量平盤、沒有股期：不加分、標「無」
    assert "榜單才剛開始記錄" in md
    log_ = wk.load_log()
    assert log_["days"] == {f"{ic_of(idx_df).index[-1]:%Y-%m-%d}": [{"code": "1101", "score": 23.0}, {"code": "2603", "score": 16.0}]}
    assert sent == []                                                         # 只寫報告，不推播


def test_weakness_markdown_forward_table_appears_after_the_next_day(monkeypatch, wk_on):
    daily_wiring(monkeypatch)
    cli._weakness_markdown(LIST_W, [], None, {}, {}, lambda: flat_index(), lambda: {"1101": frame(crash=True), "2330": frame(), "2603": frame()})
    tail = [(90.0, 81.0), (81.0, 81.0), (81.0, 81.0), (81.0, 81.0), (81.0, 72.0)]                 # 隔天開 90 收 81，第 5 天收 72
    idx2 = flat_index(tail=5)
    data2 = {"1101": frame(crash=True, tail=tail), "2330": frame(tail=[(100.0, 100.0)] * 5), "2603": frame(tail=[(100.0, 100.0)] * 5)}
    md = cli._weakness_markdown(LIST_W, [], None, {}, {}, lambda: idx2, lambda: data2)
    assert "榜單才剛開始記錄" not in md and "### 前瞻追蹤" in md and "放空要的是超額為負" in md
    rows = [line for line in md.splitlines() if line.startswith("| ") and "平均報酬%" not in line and "---" not in line and line.split("|")[1].strip() in ("1", "5")]
    assert len(rows) == 2                                                      # 1 天、5 天各一列；10 天資料不夠
    h1 = [c.strip() for c in rows[0].split("|")[1:-1]]
    h5 = [c.strip() for c in rows[1].split("|")[1:-1]]
    # 榜單只有 1101（其他兩檔沒轉弱）：隔天開盤 90 進。1 天後收 81 → −10%；5 天後收 72 → −20%；同期全體平均＝(個股＋兩檔平盤)/3
    assert h1[:6] == ["1", "1", "-10.0", "-3.33", "-6.67", "100.0"] and h5[:6] == ["5", "1", "-20.0", "-6.67", "-13.33", "100.0"]
    log_ = wk.load_log()
    assert sorted(log_["days"]) == [f"{ic_of(flat_index()).index[-1]:%Y-%m-%d}", f"{ic_of(idx2).index[-1]:%Y-%m-%d}"]


def test_weakness_markdown_skips_stale_stocks_and_missing_data_and_off_switch(monkeypatch, wk_on):
    sent = daily_wiring(monkeypatch)
    idx_df = flat_index()
    stale = {"1101": frame(n=69, crash=True), "2330": frame()}                # 1101 的資料停在前一天
    md = cli._weakness_markdown(LIST_W, [], None, {}, {}, lambda: idx_df, lambda: stale)
    assert "評了 1 檔" in md and "| 1101 |" not in md and "今天沒有分數 ≥ 5 的標的" in md
    assert list(wk.load_log()["days"].values()) == [[]]                      # 沒有標的也留一筆記錄
    for index_df, data in ((idx_df, {}), (None, {"1101": frame()}), (idx_df.iloc[:3], {"1101": frame()})):      # 抓不到：整段略過、不記錄
        wk.save_log({"days": {}})
        assert cli._weakness_markdown(LIST_W, [], None, {}, {}, lambda i=index_df: i, lambda d=data: d) == ""
        assert wk.load_log() == {"days": {}}
    monkeypatch.setattr(config, "settings", lambda: {"weakness": {"enabled": False}})
    boom = lambda: (_ for _ in ()).throw(AssertionError("關掉時不該去抓日 K"))   # noqa: E731
    assert cli._weakness_markdown(LIST_W, [], None, {}, {}, boom, boom) == ""
    assert wk.load_log() == {"days": {}} and sent == []


def test_append_weakness_report_adds_the_section_to_every_report_file_and_only_then(monkeypatch, tmp_path, wk_on):
    daily_wiring(monkeypatch)
    a, b = tmp_path / "2026-12-23.md", tmp_path / "latest.md"
    for f in (a, b):
        f.write_text("# 報告\n## 0. 今日強勢標的\n| 代號 |\n", encoding="utf-8")
    ok = cli._append_weakness_report([a, b], LIST_W, [], None, {}, {}, lambda: flat_index(), lambda: {"1101": frame(crash=True)})
    assert ok
    for f in (a, b):
        text = f.read_text(encoding="utf-8")
        assert text.startswith("# 報告\n## 0. 今日強勢標的\n| 代號 |\n\n\n## 9. 弱勢標的（試行") and "| 1101 | 台泥 |" in text
        assert text.count("## 9. 弱勢標的") == 1
    before = a.read_text(encoding="utf-8")
    monkeypatch.setattr(config, "settings", lambda: {"weakness": {"enabled": False}})
    assert cli._append_weakness_report([a, b], LIST_W, [], None, {}, {}, lambda: flat_index(), lambda: {"1101": frame(crash=True)}) is False
    assert a.read_text(encoding="utf-8") == before


def test_cmd_daily_runs_the_weakness_step_last_and_fetches_once():
    """推播都送完才算弱勢標的（要多抓一年日 K，不能拖慢既有推播）；放空候選與弱勢標的共用同一次抓取。"""
    import inspect
    src = inspect.getsource(cli.cmd_daily)
    assert src.index("_append_weakness_report") > max(src.index(k) for k in ("_send_picks_close", "notify.send(build_summary", "push_theme_cards"))
    assert src.count("_append_weakness_report") == 1 and src.count("_yahoo_histories") == 2      # 日 K 只在 get_hist 與原本的題材抓取各出現一次
    assert "get_index, get_hist" in src


def test_shared_fetchers_are_used_instead_of_fetching_again(monkeypatch, lists_on):
    """_picks_short_section 拿到共用的指數與日 K 就不再自己抓（盤後流程裡這份日 K 已經為弱勢標的抓過）。"""
    _wire_picks(monkeypatch, index_frame(False), {"8046": down_bars(), "2368": bars()})
    fetched = []
    index_df, hist = index_frame(False), {"8046": down_bars(), "2368": bars()}
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: fetched.append("index") or (_ for _ in ()).throw(AssertionError("不該自己抓指數")))
    monkeypatch.setattr(cli, "_yahoo_histories", lambda *a, **k: fetched.append("hist") or (_ for _ in ()).throw(AssertionError("不該自己抓日 K")))
    text, codes = cli._picks_short_section(LISTINGS, lambda: index_df, lambda: hist)
    assert codes == ["8046"] and "🔻跌破 8046 南電" in text and fetched == []
    # 沒有放空訊號（多頭）就不會去要日 K：共用的抓取是 lazy 的，多頭時整個不執行
    asked = []
    assert cli._picks_short_section(LISTINGS, lambda: index_frame(True), lambda: asked.append(1) or hist) == ("", []) and asked == []


def test_lazy_runs_once_and_helpers():
    calls = []
    get = cli._lazy(lambda: calls.append(1) or {"x": len(calls)})
    assert get() == {"x": 1} and get() == {"x": 1} and calls == [1]
    inst = pd.DataFrame({"code": ["1101", "1102", "1103", "1104"], "foreign": [-8_000_000, None, float("nan"), 1_000_000],
                         "trust": [-2_000_000, 5, 1, float("nan")]})
    got = cli.inst_amounts(inst, {"1101": 100.0, "1102": 50.0, "1103": 10.0, "1104": 10.0, "9999": 1.0})
    assert got == {"1101": pytest.approx(-10.0)}                              # (−800 萬−200 萬股)×100 元＝−10 億；缺值或缺收盤價的略過
    assert cli.inst_amounts(None, {}) == {} and cli.inst_amounts(inst.iloc[0:0], {}) == {}
    monkeypatch_free = cli._futures_universe
    assert callable(monkeypatch_free)


def test_futures_universe_excludes_etfs_and_unlisted(monkeypatch):
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {"1101": {"std": "CDF"}, "0050": {"std": "NYF"}, "2330": {"mini": "QFF"},
                                                                          "9999": {"std": "ZZF"}, "2317": {}})
    assert sorted(cli._futures_universe({"1101": {}, "0050": {}, "2330": {}, "2317": {}})) == ["1101", "2330"]


# ---------------------------------------------------------------- 6. backtest --weakness 與雲端 workflow

def test_backtest_weakness_command_writes_one_report_per_range(tmp_path, monkeypatch):
    data, _, index_df = make_data(n_stocks=6, n=320)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    cli._backtest_weakness(data, index_df, "5y")
    cli._backtest_weakness(data, index_df, "2y")
    for tag in ("5y", "2y"):
        md = (tmp_path / "research" / f"weakness_backtest_{tag}.md").read_text(encoding="utf-8")
        assert f"資料範圍 {tag}" in md
        saved = json.loads((tmp_path / "research" / "backtest" / f"weakness_{tag}.json").read_text(encoding="utf-8"))
        assert len(saved["topk"]) == 32 and saved["meta"]["stocks"] == 6
    cli._backtest_weakness(data, index_df, "../x y")                          # 資料範圍的字串只留英數字當檔名
    assert (tmp_path / "research" / "weakness_backtest_xy.md").exists()
    got = []
    monkeypatch.setattr(cli, "_backtest_weakness", lambda d, i, rng: got.append(rng))
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="3mo": {})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: (pd.DataFrame(), None))
    monkeypatch.setattr(cli.net, "get_json", lambda *a, **k: [])
    cli.main(["backtest", "--weakness", "--range", "1y"])
    assert got == ["1y"]


def test_weakness_backtest_uses_the_configured_min_score(tmp_path, monkeypatch):
    data, _, index_df = make_data(n_stocks=5, n=320)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    monkeypatch.setattr(config, "settings", lambda: {"weakness": {"min_score": 9}})
    cli._backtest_weakness(data, index_df, "3y")
    saved = json.loads((tmp_path / "research" / "backtest" / "weakness_3y.json").read_text(encoding="utf-8"))
    assert saved["meta"]["min_score"] == 9.0


def test_weakness_workflow_runs_only_the_backtest_and_only_commits_its_reports():
    path = ROOT / ".github" / "workflows" / "weakness-backtest.yml"
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    trig = wf.get("on") or wf.get(True)
    assert trig["push"]["branches"] == ["claude/trade-short-support"]
    assert trig["push"]["paths"] == [".github/workflows/weakness-backtest.yml"]       # 只有改這個檔才會自動跑
    assert "workflow_dispatch" in trig and wf["permissions"] == {"contents": "write"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    steps = wf["jobs"]["run"]["steps"]
    run = next(s for s in steps if "回測" in (s.get("name") or ""))
    assert "--weakness" in run["run"] and "set -o pipefail" in run["run"]
    assert run["env"]["RANGES"] == "${{ inputs.ranges || '5y 2y' }}" and "${{" not in run["run"]       # 輸入走環境變數，不直接塞進指令
    save = next(s for s in steps if "存檔" in (s.get("name") or ""))["run"]
    assert "git add research/weakness_backtest_*.md research/backtest/weakness_*.json" in save
    assert "git add -A" not in save and "git add ." not in save
    assert "secrets." not in path.read_text(encoding="utf-8")                                         # 不需要任何機密
