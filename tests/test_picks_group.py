"""2026-12-01 選股加權 A＋B（使用者要求）：強勢族群成員加分、領漲股保留名額、族群內漲停不被量比篩掉。

起因：11/26～11/30 低軌衛星整組漲停，選股名單卻被量大的其他漲停股與題材標籤占滿（11/30 盤後報告前 5 名只有 1 檔低軌）；
一字鎖死的成交量小、量比低，連名單都進不去（萊德光電 +9.9% 不在前 20 名）。"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from market_intel import cli, config
from market_intel.analysis import group_surge, picks
from market_intel.fetchers.tw_realtime import Quote

LEO_CODES = ["2313", "3491", "6285", "3105", "7717", "5243", "6190", "3138"]      # config/themes.yaml 的低軌衛星
THEMES = {"低軌衛星": LEO_CODES}


def q(code, name, price, prev, ask="auto", volume=1000.0):
    return Quote(code=code, name=name, market="tse", price=price, prev_close=prev, open=prev, high=price, low=prev,
                 volume_lots=volume, time="10:00:00", bid=price, ask=(price if ask == "auto" else ask))


# ---------------------------------------------------------------- 族群偵測（只有漲幅）

def test_detect_pcts_matches_detect_on_the_same_moves():
    quotes = {"2313": q("2313", "華通", 220.0, 200.0), "3491": q("3491", "昇達科", 1075.0, 1000.0),
              "6190": q("6190", "萬泰科", 66.0, 60.0), "3138": q("3138", "耀登", 88.0, 80.0),
              "3105": q("3105", "穩懋", 440.0, 440.0), "6285": q("6285", "啟碁", 175.0, 175.0)}
    pcts = {c: x.change_pct for c, x in quotes.items()}
    a = group_surge.detect(quotes, THEMES)
    b = group_surge.detect_pcts(pcts, THEMES, {"2313": "華通"})
    assert [(g["theme"], g["n"], g["n_up"], g["up_codes"]) for g in a] == [(g["theme"], g["n"], g["n_up"], g["up_codes"]) for g in b]
    assert b[0]["members"][0]["limit_up"] is True            # 沒有報價時漲停用漲幅 ≥9.4% 近似
    assert b[0]["members"][0]["locked"] is False             # 沒有賣單資訊，不判鎖死
    assert group_surge.detect_pcts({"2313": 9.9, "3491": float("nan"), "6190": None}, THEMES) == []   # NaN／缺資料不算、不夠 3 檔


# ---------------------------------------------------------------- 加分與保留

def test_group_bonus_scales_with_rising_count_and_caps():
    assert picks.group_bonus(2) == 0.0
    assert picks.group_bonus(3) == 2.0 and picks.group_bonus(4) == 2.5 and picks.group_bonus(5) == 3.0
    assert picks.group_bonus(8) == 4.0 and picks.group_bonus(20) == 4.0       # 2.0＋0.5×5＝4.5 → 上限 4.0
    assert picks.boost_conf({"base": 1.0, "nonsense": 9})["base"] == 1.0 and "nonsense" not in picks.boost_conf({"nonsense": 9})


def test_score_adds_group_bonus_and_lock_floor_only_inside_a_surging_group():
    rising = picks.Candidate("1", "族群內", pct=7.0, ratio=2.0, surge_n=5)
    alone = picks.Candidate("2", "單獨", pct=7.0, ratio=2.0)
    assert picks.score(rising)[0] == 4 + 3.0 and picks.score(alone)[0] == 4.0
    assert "族群拉升5檔" in picks.score(rising)[1] and not picks.score(alone)[1] or "族群拉升5檔" not in picks.score(alone)[1]
    lock = picks.Candidate("3", "鎖死", pct=9.9, ratio=0.3, surge_n=5, limit_up=True)
    s, why = picks.score(lock)
    assert s == 5.0 + 3.0 and "族群內漲停（量比不計）" in why and "族群拉升5檔" in why      # 量比當 2.5 算＝5 分
    assert picks.score(picks.Candidate("4", "不在族群的漲停", pct=9.9, ratio=0.3, limit_up=True))[0] == 0.6
    assert picks.score(picks.Candidate("5", "族群內但沒漲停", pct=9.0, ratio=0.3, surge_n=5))[0] == 0.6 + 3.0
    off = {"enabled": False}
    assert picks.score(lock, off)[0] == 0.6 and picks.score(rising, off)[0] == 4.0
    assert picks.score(lock, {"lock_keep": False})[0] == 0.6 + 3.0              # 只開 A
    assert picks.score(lock, {"group_bonus": False})[0] == 5.0                   # 只開 B
    # 跌的股票照舊打五折，族群沒拉升（surge_n 不到 3）不加分
    assert picks.score(picks.Candidate("6", "跌", pct=-2.0, ratio=2.0, surge_n=5))[0] == 2.0
    assert picks.score(picks.Candidate("7", "兩檔", pct=7.0, ratio=2.0, surge_n=2))[0] == 4.0


def test_apply_group_surge_marks_rising_members_and_returns_leaders():
    cands = [picks.Candidate(c, c, pct=p, ratio=r) for c, p, r in
             [("2313", 9.8, 2.5), ("3138", 9.9, 4.1), ("6190", 9.9, 2.5), ("3491", 7.2, 2.0), ("6285", 4.2, 3.5), ("1111", 9.0, 9.0)]]
    pcts = {c.code: c.pct for c in cands}
    groups = group_surge.detect_pcts(pcts, THEMES)
    leaders = picks.apply_group_surge(cands, groups)
    assert leaders == ["3138", "6190", "2313", "3491"]                    # 漲幅高的在前，同漲幅量比高的在前
    marked = {c.code: (c.surge_n, c.surge_theme) for c in cands}
    assert marked["3138"] == (4, "低軌衛星") and marked["3491"] == (4, "低軌衛星")
    assert marked["6285"] == (0, "") and marked["1111"] == (0, "")       # 沒漲到 5% 的成員、不在族群裡的都不標
    assert picks.apply_group_surge(cands, groups, {"enabled": False}) == [] and picks.apply_group_surge(cands, []) == []


def test_rank_picks_keeps_group_limit_up_that_the_ratio_gate_would_drop():
    lock = picks.Candidate("7717", "萊德光電", pct=9.9, ratio=0.3, surge_n=5, limit_up=True)     # 鎖死漲停，量很小，沒有題材
    plain = picks.Candidate("2000", "一般量大", pct=3.0, ratio=3.0)
    df = picks.rank_picks([lock, plain], {}, min_ratio=1.2)
    assert "7717" in list(df["代號"]) and "族群內漲停（量比不計）" in df.set_index("代號").at["7717", "理由"]
    off = picks.rank_picks([lock, plain], {}, min_ratio=1.2, conf={"enabled": False})
    assert list(off["代號"]) == ["2000"]                                                           # 關掉＝舊規則，量比不夠被篩掉
    solo = picks.Candidate("7718", "不在族群的漲停", pct=9.9, ratio=0.3, limit_up=True)
    assert "7718" not in list(picks.rank_picks([solo, plain], {}, min_ratio=1.2)["代號"])        # 不在拉升族群裡，照舊要有資金


def test_group_leaders_take_reserved_slots_even_when_their_scores_are_low():
    story = [picks.Candidate(f"{i:04d}", f"題材{i}", pct=3.0, ratio=4.0, news_score=8, price_hike=True) for i in range(1, 9)]
    lead_a = picks.Candidate("3138", "領漲甲", pct=9.9, ratio=0.3, surge_n=5, limit_up=True)
    lead_b = picks.Candidate("7717", "領漲乙", pct=9.8, ratio=0.3, surge_n=5, limit_up=True)
    no_bonus = {"base": 0.0, "step": 0.0, "max": 0.0, "lock_keep": True, "reserve": 2}      # 不靠加分，只看保留名額
    plain = picks.rank_picks(story + [lead_a, lead_b], {}, min_ratio=1.2, conf=no_bonus)
    assert not {"3138", "7717"} & set(plain["代號"].head(5))                                    # 沒有領漲名單時被題材股擠到後面
    df = picks.rank_picks(story + [lead_a, lead_b], {}, min_ratio=1.2, group_leaders=["3138", "7717"], conf=no_bonus)
    assert {"3138", "7717"} <= set(df["代號"].head(5))
    assert df.set_index("代號").at["3138", "理由"].endswith("族群領漲")
    # 領漲股已經在前 5 名就不動
    strong = [picks.Candidate("3138", "領漲甲", pct=9.9, ratio=5.0, news_score=8, price_hike=True, surge_n=5)] + story
    a = picks.rank_picks(strong, {}, min_ratio=1.2, group_leaders=["3138"])
    b = picks.rank_picks(strong, {}, min_ratio=1.2)
    assert list(a["代號"]) == list(b["代號"])
    # 總開關關掉：領漲名單與加分都不生效
    off = picks.rank_picks(story + [lead_a, lead_b], {}, min_ratio=1.2, group_leaders=["3138", "7717"], conf={"enabled": False})
    assert not {"3138", "7717"} & set(off["代號"].head(5))


def test_reserve_does_nothing_when_no_stock_is_price_volume_strong():
    """沒有任何一檔「漲幅 ≥5% 且量比達標」時，保留名額不能動任何人（舊寫法在這時會把漲幅最高的兩檔當成量價最強換進來：
    df[條件].assign(...) 遇到空表會接上整條 Series 的索引）。"""
    cands = [picks.Candidate(f"{i:04d}", f"股{i}", pct=1.0, ratio=4.0, news_score=8, price_hike=True) for i in range(1, 8)]
    cands += [picks.Candidate("9001", "漲幅高但量小", pct=9.0, ratio=0.5, news_score=1.0),
              picks.Candidate("9002", "漲幅次高但量小", pct=8.0, ratio=0.5, news_score=1.0)]
    with_reserve = picks.rank_picks(cands, {}, min_ratio=1.2, reserve=2)
    without = picks.rank_picks(cands, {}, min_ratio=1.2, reserve=0)
    assert list(with_reserve["代號"]) == list(without["代號"]) and "量價最強" not in "".join(with_reserve["理由"])
    assert not {"9001", "9002"} & set(with_reserve["代號"].head(5))


def test_disabled_config_reproduces_the_old_ranking():
    base = [picks.Candidate(f"{i:04d}", f"股{i}", pct=1.0 + i, ratio=1.0 + i * 0.5, news_score=float(i % 3) * 3) for i in range(1, 12)]
    marked = [picks.Candidate(c.code, c.name, c.pct, c.ratio, c.inst, c.news_score, surge_n=5, limit_up=c.pct > 8) for c in base]
    old = picks.rank_picks(base, {}, min_ratio=1.2)
    off = picks.rank_picks(marked, {}, min_ratio=1.2, group_leaders=["0005", "0004"], conf={"enabled": False})
    assert list(old["代號"]) == list(off["代號"]) and list(old["分數"]) == list(off["分數"])


# ---------------------------------------------------------------- 11/30 盤後報告的回歸（欄位由報告表格還原）

# (代號, 名稱, 漲跌%, 量比, 法人億, 新聞分, 漲價, 漲價信, 族群漲價, 族群資金流入)
REPORT_1130 = [
    ("5283", "禾聯碩", 0.8, 0.71, -0.0, 8.0, True, True, False, False), ("2413", "環科", 9.98, 7.47, 0.4, 0.0, False, False, False, True),
    ("6908", "宏碁遊戲-創", 9.8, 6.17, 0.0, 0.0, False, False, False, True), ("2313", "華通", 9.82, 2.54, 2.0, 4.0, False, False, False, True),
    ("2330", "台積電", 1.63, 0.72, 108.1, 4.0, False, False, False, False), ("3491", "昇達科", 7.25, 2.03, None, 5.0, False, False, False, True),
    ("3138", "耀登", 9.99, 4.13, -0.2, 0.0, False, False, False, True), ("2367", "燿華", 0.44, 4.83, 1.1, 0.0, False, False, False, False),
    ("3701", "大眾控", 9.83, 3.9, -1.3, 0.0, False, False, False, True), ("3105", "穩懋", 0.0, 3.16, None, 1.0, False, False, False, True),
    ("6285", "啟碁", 4.15, 3.54, -0.1, 0.0, False, False, False, True), ("6426", "統新", 1.27, 3.4, -0.0, 0.0, False, False, False, True),
    ("2492", "華新科", -0.71, 1.54, 5.6, 8.0, True, False, False, False), ("2408", "南亞科", 0.65, 0.82, 20.8, 0.0, False, False, True, False),
    ("6190", "萬泰科", 9.85, 2.5, None, 0.0, False, False, False, True), ("2316", "楠梓電", 9.87, 3.36, -0.1, 0.0, False, False, False, False),
    ("6841", "長佳智能", 8.36, 1.94, None, 2.0, False, False, False, False), ("3037", "欣興", 0.47, 1.25, 2.2, 1.0, False, False, True, False),
    ("1519", "華城", 1.68, 1.78, 1.5, 0.0, False, False, False, True), ("2327", "國巨*", 1.33, 1.06, 8.5, 0.0, False, False, True, False),
    # 報告上沒有、但當天領漲的低軌成員：萊德光電-KY +9.9%（鎖死漲停，量比低、沒有題材新聞），乙盛-KY 沒動
    ("7717", "萊德光電-KY", 9.9, 0.4, None, 0.0, False, False, False, True), ("5243", "乙盛-KY", 0.0, 1.0, None, 0.0, False, False, False, True),
]


def report_1130_candidates():
    return [picks.Candidate(code, name, pct=pct, ratio=ratio, inst=inst, news_score=news, price_hike=hike, price_letter=letter,
                            theme_hike=th, theme_inflow=inflow, limit_up=pct >= 9.4)
            for code, name, pct, ratio, inst, news, hike, letter, th, inflow in REPORT_1130]


def test_leo_day_1130_gets_more_leo_names_and_keeps_the_locked_leader():
    leo = set(LEO_CODES)
    # 現行規則（價量確認、沒有族群加權）：萊德光電被量比門檻篩掉
    off = picks.rank_picks(report_1130_candidates(), {}, conf={"enabled": False})
    assert "7717" not in set(off["代號"]) and "5283" not in list(off["代號"].head(10))          # 價量確認後，沒價量的漲價標籤股掉出前 10
    assert len(leo & set(off["代號"].head(5))) == 3 and len(leo & set(off["代號"].head(10))) == 5
    # 族群加權後
    cands = report_1130_candidates()
    groups = group_surge.detect_pcts({c.code: c.pct for c in cands}, THEMES)
    assert groups and groups[0]["theme"] == "低軌衛星" and groups[0]["n_up"] == 5
    leaders = picks.apply_group_surge(cands, groups)
    df = picks.rank_picks(cands, {}, group_leaders=leaders)
    assert len(leo & set(df["代號"].head(5))) >= 4                                          # 前 5 名低軌至少 4 檔（原本 1 檔，價量確認後 3 檔）
    assert "7717" in set(df["代號"].head(10))
    assert len(leo & set(df["代號"].head(10))) >= 6
    assert {"2413", "6908"} & set(df["代號"].head(10))                                       # 其他量大的漲停股沒有被擠掉


# ---------------------------------------------------------------- 接到盤中與盤後選股

def leo_quotes():
    quotes = {
        "2313": q("2313", "華通", 220.0, 200.0, ask=None, volume=300),       # 鎖死漲停、量小
        "3138": q("3138", "耀登", 88.0, 80.0, ask=None, volume=400),
        "7717": q("7717", "萊德光電-KY", 110.0, 100.0, ask=None, volume=200),
        "6190": q("6190", "萬泰科", 66.0, 60.0, volume=9000),                 # 漲停但有賣盤、量大
        "3491": q("3491", "昇達科", 1075.0, 1000.0, volume=900),
        "6285": q("6285", "啟碁", 182.0, 175.0, volume=3000),
        "3105": q("3105", "穩懋", 440.0, 440.0, volume=500),
        "5243": q("5243", "乙盛-KY", 50.0, 50.0, volume=100),
    }
    for i in range(1, 11):       # 量大的一般股：量比 4～5、漲 2～3%
        quotes[f"20{i:02d}"] = q(f"20{i:02d}", f"一般{i}", 102.5, 100.0, volume=20000 + i * 500)
    return quotes


def test_intraday_picks_catches_the_leading_group_and_its_locked_names(monkeypatch):
    quotes = leo_quotes()
    listings = {c: {"prev_value": 1e9 if c in LEO_CODES else 2.5e9, "name": quotes[c].name} for c in quotes}
    theme_map = picks.themes_of(THEMES)
    now = datetime(2026, 12, 1, 10, 0)
    monkeypatch.setattr(config, "settings", lambda: {"picks": {"group_boost": {"enabled": False}}})
    off = cli.intraday_picks(quotes, listings, pd.DataFrame(), theme_map, {}, {}, now, themes_tw=THEMES)
    assert "7717" not in set(off["代號"]) and not {"2313", "3138"} & set(off["代號"])           # 舊規則：鎖死漲停量比太低，連名單都進不去
    monkeypatch.setattr(config, "settings", lambda: {})
    df = cli.intraday_picks(quotes, listings, pd.DataFrame(), theme_map, {}, {}, now, themes_tw=THEMES)
    leo = set(LEO_CODES)
    assert {"2313", "3138", "7717"} <= set(df["代號"])                                          # 族群內漲停都進名單
    assert len(leo & set(df["代號"].head(5))) >= 3
    why = df.set_index("代號").at["7717", "理由"]
    assert "族群內漲停（量比不計）" in why and "族群拉升5檔" in why
    # 沒給 themes_tw（舊呼叫方式）就不做族群加權
    legacy = cli.intraday_picks(quotes, listings, pd.DataFrame(), theme_map, {}, {}, now)
    assert "7717" not in set(legacy["代號"])


def hist(prev, last, base_vol, last_vol):
    return pd.DataFrame({"close": [prev] * 6 + [last], "volume": [base_vol] * 6 + [last_vol]})


def test_daily_picks_catches_the_leading_group_and_its_locked_names(monkeypatch):
    from market_intel.fetchers import stock_futures
    monkeypatch.setattr(stock_futures, "load_stock_futures", lambda: {})
    spec = {"2313": (200, 220, 1e6, 3e5), "3138": (80, 88, 1e6, 3e5), "7717": (100, 110, 1e6, 2e5), "6190": (60, 66, 1e6, 2.2e6),
            "3491": (1000, 1075, 1e5, 1.7e5), "6285": (175, 182, 1e6, 3.5e6), "3105": (440, 440, 1e5, 3.2e5), "5243": (50, 50, 1e6, 1e6)}
    for i in range(1, 11):
        spec[f"20{i:02d}"] = (100, 102.5, 1e6, 4.5e6)
    hists = {c: hist(*v) for c, v in spec.items()}
    listings = {c: {"name": f"股{c}"} for c in spec}
    day = pd.DataFrame({"code": list(spec), "value": [v[1] * v[3] for v in spec.values()],
                        "pct": [(v[1] / v[0] - 1) * 100 for v in spec.values()]})
    theme_df = pd.DataFrame({"族群": ["低軌衛星"], "判讀": ["資金流入🔥"]})
    args = (day, listings, hists, None, {}, theme_df, THEMES, [])
    monkeypatch.setattr(config, "settings", lambda: {"picks": {"group_boost": {"enabled": False}}})
    off = cli.daily_picks(*args)
    assert not {"2313", "3138", "7717"} & set(off["代號"])
    monkeypatch.setattr(config, "settings", lambda: {})
    df = cli.daily_picks(*args)
    leo = set(LEO_CODES)
    assert {"2313", "3138", "7717"} <= set(df["代號"]) and len(leo & set(df["代號"].head(5))) >= 3


def test_real_settings_group_boost_matches_the_code_defaults():
    cfg = config.settings()["picks"]["group_boost"]
    assert picks.boost_conf(cfg) == picks.GROUP_BOOST and set(cfg) == set(picks.GROUP_BOOST)


# ---------------------------------------------------------------- 回測（合成資料）

def synthetic_frames(n=140, seed=3, jumps=True):
    import numpy as np
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n, freq="B")
    codes = LEO_CODES + [f"20{i:02d}" for i in range(1, 25)]
    jump_days = (60, 61, 100) if jumps else ()  # 族群整組拉升的日子（連續兩天＋單獨一天）
    close, open_, vol = {}, {}, {}
    for k, c in enumerate(codes):
        r = rng.normal(0.0005, 0.01, n)
        v = rng.integers(2_000_000, 4_000_000, n).astype(float)
        if c in LEO_CODES[:6]:
            for d in jump_days:
                r[d] = 0.099                   # 漲停
                v[d] = 400_000.0 if c in LEO_CODES[:3] else 9_000_000.0     # 前 3 檔鎖死（量小），其餘量大
        cl = 100 * np.cumprod(1 + r)
        close[c] = pd.Series(cl, index=idx)
        open_[c] = pd.Series(np.r_[cl[0], cl[:-1]], index=idx)
        vol[c] = pd.Series(v, index=idx)
    return {"close": pd.DataFrame(close), "open": pd.DataFrame(open_), "volume": pd.DataFrame(vol)}


def test_picks_group_backtest_adds_locked_group_names_and_reports_tables():
    from market_intel.analysis import picks_backtest
    res = picks_backtest.run(synthetic_frames(), THEMES)
    pk = res["picks"]
    base, ab = picks_backtest.BASE, "A＋B"
    assert set(pk["variant"]) == set(picks_backtest.VARIANTS)
    jump = pd.Timestamp("2025-01-01") + pd.offsets.BDay(60)
    day = pk[pk["date"] == jump]
    locked = set(LEO_CODES[:3])
    assert not locked & set(day[(day["variant"] == base) & (day["n"] == 10)]["code"])           # 現行規則：鎖死漲停量比低，進不了名單
    assert locked & set(day[(day["variant"] == ab) & (day["n"] == 10)]["code"])                  # A＋B：族群內漲停進得來
    assert pk[(pk["variant"] == ab) & pk["added"]]["in_surge"].all()                             # 加進來的都在拉升族群裡
    assert not pk[(pk["variant"] == base) & pk["added"]].shape[0]                                # 基準自己沒有「加進來」
    s, d, w, lk = res["summary"], res["delta"], res["wave"], res["lock"]
    assert {"名單", "前幾名", "選出筆數", "1日%", "3日%", "5日%", "5日勝率%"} <= set(s.columns) and len(s) == len(picks_backtest.VARIANTS) * 2
    assert {"加進來的筆數", "被換掉的筆數"} <= set(d.columns) and len(d) == (len(picks_backtest.VARIANTS) - 1) * 2
    assert len(w) == 3 and w["筆數"].sum() >= 1                                                  # 第 1 天、第 2～3 天、第 4 天以後
    assert int(lk[lk["名單"] == ab]["加進來的漲停筆數"].iloc[0]) >= 1
    # 第二天連續拉升：wave_day 會是 2
    assert 2 in set(pk[(pk["variant"] == ab) & pk["added"]]["wave_day"])
    md = picks_backtest.markdown(res, "2y", "2026-12-01 12:00", cli._md_table)
    for needle in ("# 選股族群加權（A＋B）回測", "## 名單比較", "## A／B 加進來的 vs 被換掉的", "族群拉升到第幾天", "買不買得到", "限制："):
        assert needle in md


def test_backtest_picksgroup_command_writes_report_and_json(tmp_path, monkeypatch):
    from market_intel import research
    fr = synthetic_frames()
    data = {c: pd.DataFrame({k: fr[k][c] for k in ("open", "close", "volume")}) for c in fr["close"].columns}
    monkeypatch.setattr(cli.config, "load", lambda name: {"tw": THEMES} if name == "themes" else {})
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    (tmp_path / "research").mkdir()
    cli._backtest_picksgroup(data, "2y")
    assert "# 選股族群加權（A＋B）回測" in (tmp_path / "research" / "picks_group_backtest.md").read_text(encoding="utf-8")
    assert (tmp_path / "research" / "backtest" / "picks_group.json").exists()
    got = []
    monkeypatch.setattr(cli, "_backtest_picksgroup", lambda d, r: got.append(r))
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "_yahoo_histories", lambda codes, listings, range_="3mo": {})
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda *a, **k: (pd.DataFrame(), None))
    cli.main(["backtest", "--picksgroup", "--range", "1y"])
    assert got == ["1y"]


def test_picks_group_backtest_survives_days_without_any_candidate():
    """量能都沒放大的日子 rank_picks 回傳沒有欄位的空表（GitHub 上第一次跑就是這樣掛掉的：KeyError '代號'）；
    現行規則整段期間都沒有候選時，『被換掉的』比較也不能因為空表而出錯。"""
    from market_intel.analysis import picks_backtest
    fr = synthetic_frames()
    fr["volume"] = fr["volume"] * 0 + 3_000_000.0          # 全部股票每天成交量一樣 → 量比＝1 <1.2，現行規則沒有任何候選
    res = picks_backtest.run(fr, THEMES)
    pk = res["picks"]
    assert not (pk["variant"] == picks_backtest.BASE).any()                              # 現行規則一檔都沒選
    assert set(pk["variant"]) == {"B：族群內漲停不被量比篩掉", "A＋B"}                      # 只有 B 能在量比不夠時把族群內漲停放進來
    assert res["days"].shape[0] >= 1 and not res["summary"].empty and not res["delta"].empty
    md = picks_backtest.markdown(res, "2y", "2026-12-01 12:00", cli._md_table)
    assert "## 名單比較" in md
    quiet = picks_backtest.run(synthetic_frames(jumps=False) | {"volume": synthetic_frames(jumps=False)["volume"] * 0 + 3_000_000.0}, THEMES)
    assert quiet["picks"].empty and quiet["summary"].empty and quiet["days"].empty         # 完全沒有候選、也沒有族群拉升
    md = picks_backtest.markdown(quiet, "2y", "2026-12-01 12:00", cli._md_table)
    assert "沒有資料。" in md and "評估天數 0" in md


# ---------------------------------------------------------------- 隔天風險警示（2026-12-03 使用者：早上抓 6908 結果跌停）
# 6908 宏碁遊戲-創：12/2 漲停鎖死（量比 7.7 倍）、近 5 日漲逾 34%、被列注意股，12/3 開低走低收跌停（大盤 +791 點）。
# 選股分數只看量比、法人、題材、族群，沒有「過熱」與「注意／處置」的概念；這裡只標示、不扣分、不排除。

def test_risk_notes_marks_disposition_attention_and_overheated_runs():
    assert picks.risk_notes(34.4, ["注意股"]) == ["注意股", "近5日+34%"]
    assert picks.risk_notes(None, ["處置 12/03~12/16（每 5 分鐘撮合）", "注意股"]) == ["處置股", "注意股"]
    assert picks.risk_notes(5, ["注意累計將達處置"]) == ["注意累計將達處置"]
    assert picks.risk_notes(29.9, []) == [] and picks.risk_notes(30.0, None) == ["近5日+30%"]
    assert picks.risk_notes(float("nan"), None) == [] and picks.risk_notes("x", None) == [] and picks.risk_notes(None, None) == []
    assert picks.risk_notes(50, ["注意股"], {"enabled": False}) == ["注意股"]            # 過熱關掉：注意股照標
    assert picks.risk_notes(26, None, {"ret5_pct": 25}) == ["近5日+26%"]                 # 門檻可以調


def test_6908_case_is_flagged_but_its_score_and_rank_are_not_touched():
    c6908 = picks.Candidate("6908", "宏碁遊戲-創", pct=9.85, ratio=7.71, themes=["研究:宏碁遊戲-創（6908）題材與產業"], theme_inflow=True,
                            limit_up=True, ret5=34.4)
    calm = picks.Candidate("2330", "台積電", pct=1.3, ratio=2.0, inst=40, ret5=2.0)
    cands = [c6908, calm]
    plain = picks.rank_picks(cands, {})
    flagged = picks.rank_picks(cands, {}, alerts={"6908": ["注意股"]})
    assert list(plain["代號"]) == list(flagged["代號"]) and list(plain["分數"]) == list(flagged["分數"])      # 不扣分、不排除、排名不變
    row = flagged.set_index("代號").loc["6908"]
    assert row["警示"] == "注意股、近5日+34%" and row["近5日%"] == 34.4
    assert flagged.set_index("代號").at["2330", "警示"] == ""
    msg = picks.picks_message(flagged, "🎯")
    line = next(x for x in msg.splitlines() if "6908" in x)
    assert line.endswith(" ⚠注意股、近5日+34%")
    assert "⚠" not in next(x for x in msg.splitlines() if "2330" in x)


def test_daily_picks_computes_five_day_run_and_marks_attention_stocks(monkeypatch):
    from market_intel.fetchers import stock_futures
    monkeypatch.setattr(stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(config, "settings", lambda: {})
    monkeypatch.setattr(cli.tw_daily, "load_alerts", lambda: {"6908": ["注意股"]})
    spec = {"6908": (100, 134, 1e6, 7.7e6), "2330": (1000, 1013, 1e6, 3e6)}        # 6908 近 5 日 +34%、量比 7.7
    hists = {c: hist(*v) for c, v in spec.items()}
    listings = {c: {"name": f"股{c}"} for c in spec}
    day = pd.DataFrame({"code": list(spec), "value": [v[1] * v[3] for v in spec.values()],
                        "pct": [(v[1] / v[0] - 1) * 100 for v in spec.values()]})
    theme_df = pd.DataFrame({"族群": [], "判讀": []})
    df = cli.daily_picks(day, listings, hists, None, {}, theme_df, {}, []).set_index("代號")
    assert df.at["6908", "警示"] == "注意股、近5日+34%" and df.at["6908", "近5日%"] == 34.0 and df.at["2330", "警示"] == ""
    monkeypatch.setattr(cli.tw_daily, "load_alerts", lambda: (_ for _ in ()).throw(RuntimeError("網路掛了")))
    df2 = cli.daily_picks(day, listings, hists, None, {}, theme_df, {}, []).set_index("代號")      # 清單抓不到：不標注意股、但過熱照標，也不能讓選股失敗
    assert df2.at["6908", "警示"].startswith("近5日+")
