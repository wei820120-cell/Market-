"""過熱標示的回測：近 5 日漲幅 ≥30%、漲停鎖死的強勢股，之後是不是真的比沒標示的差？差多少？

背景（README「選股名單的隔天風險警示」，2026-12-03）：6908 宏碁遊戲-創 12/2 漲停鎖死、量比 7.7 倍、近 5 日漲逾 34%、被列注意股，
12/3 早上抓它，開低走低收跌停。現在只在選股訊息後面標 ⚠（注意股、處置股、近 5 日漲幅 ≥30%），不扣分、不排除，因為門檻沒回測過。
這支回測回答：被標示的強勢股，隔天開盤買進之後，和沒被標示的相比差多少？要不要扣分、排除，還是維持只標示？

做法（日 K、全市場）
- 母體＝每天選股機器人會看的範圍（cli.daily_picks）：成交值前 150 名＋手動題材成分股。事件＝這個範圍裡的「強勢日」
  （漲幅 ≥5% 且量比 ≥1.2，和 picks.reserve_strong 的『量價最強』同一個門檻；量比＝今天成交金額 ÷ 前 5 日平均）。
  另外看「漲停日」（漲幅 ≥9.4%，不看量比：一字鎖死的量很小），以及不限成交值排名的全市場強勢日（對照用）。
- 標示＝近 5 日漲幅 ≥30%（picks.OVERHEAT；今天收盤 ÷ 5 個交易日前收盤，包含今天這一根）。處置股、注意股的公告歷史日 K 沒有，
  只能用這條代替（證交所注意股的條件之一就是短期累積漲幅過大，所以大致重疊）。
- 一字鎖死＝漲停而且開＝高＝低＝收（日 K 看不到盤中有沒有鎖死，用這個近似）；漲停但有成交＝漲停收盤、不是一字。
- 進場假設隔天開盤買進（和 picks_backtest 一樣），持有 1／3／5 個交易日；隔天開盤就鎖在漲停（≥9.4%）的買不到，不算進報酬。
- 超額＝報酬 − 同一天全體股票（同樣隔天開盤進、第 h 天收盤出）的平均。差異＝標示組的超額 − 沒標示組的超額；
  標準誤與 95% 區間用分群處理（同一個持有期內的事件互相重疊：每 h 個交易日一群；區間用同樣分群的 bootstrap，種子固定）。

限制（報表裡也會寫）
- 標的是現在還在上市櫃的股票（下市的看不到）→ 倖存者偏差；對「會出事的股票」偏樂觀，標示組的真實表現可能比這裡更差。
- 候選池只還原得出成交值前 150 名＋手動題材成分股；實際選股還會加進有利多新聞的股票（歷史新聞沒有留存）。題材只用 config/themes.yaml 的手動族群，不含研究題材（避免後見之明）。
- Yahoo 日 K 的價格沒有除權息調整，除息日的漲幅會被低估；漲停用「漲幅 ≥9.4%」近似。
- 注意股／處置股公告歷史沒有，用近 5 日漲幅代替；日 K 看不到盤中順序，進場用隔天開盤價（實際是早上看到訊息才進，價位會有差）。
- 沒扣手續費、滑價；連續幾天的同一檔事件高度重疊，雖然分群處理，樣本仍比筆數少。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import picks
from . import weakness as wk

HORIZONS = (1, 3, 5)
STRONG_PCT = float(picks.STRONG_PCT)               # 強勢日：漲幅門檻（picks.reserve_strong 的『量價最強』）
MIN_RATIO = 1.2                                    # 強勢日：量比門檻（picks.rank_picks 的 min_ratio 預設）
LOCK_PCT = float(picks.GROUP_BOOST["lock_pct"])    # 漲停（近似）：漲幅 ≥ 此值；隔天開盤漲幅 ≥ 此值＝買不到
FLAG_PCT = float(picks.OVERHEAT["ret5_pct"])       # 現行標示門檻：近 5 日漲幅 ≥ 此值
TOP_VALUE = 150                                    # 候選池：成交值前幾名（cli.daily_picks 的 n_top_value）
WARMUP = 10                                        # 前幾個交易日不評（5 日量能基準、近 5 日漲幅都還沒有）
RECENT_DAYS = 730                                  # 「最近 2 年」
BANDS = ((-1e9, 10.0), (10.0, 20.0), (20.0, 30.0), (30.0, 40.0), (40.0, 1e9))
THRESHOLDS = (15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 50.0)
REGIMES = ("多頭", "空頭", "盤整")
N_BOOT = 400
SEED = 20261225


# ---------------------------------------------------------------- 資料

def _regime(index_df: pd.DataFrame, cal: pd.DatetimeIndex) -> pd.Series:
    """每天的大盤狀態（和模擬帳 B 同一套濾網）：多頭＝加權站上 60 日線且 20 日線在 60 日線上，空頭＝鏡像，其餘盤整。"""
    from ..trade import backtest as bt
    idx = wk.norm_index(index_df.index)
    reg = pd.DataFrame({"bull": bt.market_ok(index_df).to_numpy(), "bear": bt.market_ok_short(index_df).to_numpy()}, index=idx)
    reg = reg[~reg.index.duplicated()].sort_index()
    label = pd.Series(np.where(reg["bull"], "多頭", np.where(reg["bear"], "空頭", "盤整")), index=reg.index, dtype=object)
    label.iloc[:60] = np.nan                                  # 前 60 天算不出 60 日線，不分類（否則會全被當成盤整）
    return label.reindex(cal)


def panel(data: dict[str, pd.DataFrame], index_df: pd.DataFrame | None = None) -> dict:
    """寬表（日期 × 代號）：開高低收量。有加權指數就用它的交易日當日曆（並算每天的大盤狀態），沒有就用個股日期的聯集。"""
    cols: dict[str, dict] = {k: {} for k in ("open", "high", "low", "close", "volume")}
    for code, df in data.items():
        if df is None or len(df) < 30:
            continue
        d = df[["open", "high", "low", "close", "volume"]].astype(float).copy()
        d.index = wk.norm_index(d.index)
        d = d[~d.index.duplicated()]
        for k in cols:
            cols[k][str(code)] = d[k]
    if not cols["close"]:
        raise ValueError("沒有足夠的日 K 可以回測")
    codes = sorted(cols["close"])
    wide = {k: pd.DataFrame(v)[codes].sort_index() for k, v in cols.items()}
    cal = wide["close"].index
    regime = None
    if index_df is not None and len(index_df) > 100:
        cal = pd.DatetimeIndex(sorted(set(wk.norm_index(index_df.index))))
        wide = {k: v.reindex(cal) for k, v in wide.items()}
        regime = _regime(index_df, cal)
    return {**wide, "cal": cal, "regime": regime}


def events(pn: dict, theme_codes=(), top_value: int = TOP_VALUE) -> pd.DataFrame:
    """每一筆「強勢日或漲停日」一列：當天的特徵（漲幅、量比、近 5 日漲幅、漲停、一字鎖死、在不在候選池），
    加上隔天開盤進場後的跳空、1／3／5 日報酬（r）與超額（x＝報酬 − 同一天全體股票的平均）。最後幾天還沒有後續資料的留 NaN。"""
    O, H, L, C, V = (pn[k] for k in ("open", "high", "low", "close", "volume"))
    turn = C * V
    base = turn.shift(1).rolling(5).mean()
    ratio = turn / base.where(base > 0)
    pct = (C / C.shift(1) - 1) * 100
    ret5 = (C / C.shift(5) - 1) * 100
    limit_up = (pct >= LOCK_PCT).to_numpy()
    lock = limit_up & ((O == H) & (H == L) & (L == C)).to_numpy()
    strong = ((pct >= STRONG_PCT) & (ratio >= MIN_RATIO)).to_numpy()
    entry = O.shift(-1)
    gap = (entry / C - 1) * 100                            # 隔天開盤相對今天收盤
    nclose = (C.shift(-1) / C - 1) * 100                   # 隔天收盤相對今天收盤（收跌停就是 ≤ -9.4）
    fwd = {h: (C.shift(-h) / entry - 1) * 100 for h in HORIZONS}
    um = {h: fwd[h].mean(axis=1).to_numpy() for h in HORIZONS}      # 同一天全體股票的平均
    top = (turn.rank(axis=1, ascending=False, method="first") <= top_value).to_numpy()
    theme = np.isin(C.columns.to_numpy(), [str(c) for c in theme_codes])[None, :]
    pool = top | theme
    warm = (np.arange(len(C)) >= WARMUP)[:, None]
    pick = (strong | limit_up) & warm & entry.notna().to_numpy() & ret5.notna().to_numpy()
    di, ci = np.nonzero(pick)

    def at(frame: pd.DataFrame) -> np.ndarray:
        return frame.to_numpy()[di, ci]

    ev = pd.DataFrame({
        "d": di, "date": pn["cal"].to_numpy()[di], "code": C.columns.to_numpy()[ci],
        "pct": at(pct), "ratio": at(ratio), "ret5": at(ret5),
        "limit_up": limit_up[di, ci], "lock": lock[di, ci], "strong": strong[di, ci], "pool": pool[di, ci],
        "gap": at(gap), "nclose": at(nclose),
    })
    for h in HORIZONS:
        r = at(fwd[h])
        ev[f"r{h}"] = r
        ev[f"x{h}"] = r - um[h][di]
    ev["buyable"] = ev["gap"] < LOCK_PCT                    # 隔天開盤鎖在漲停的買不到
    r1, nc = ev["r1"].to_numpy(), ev["nclose"].to_numpy()
    ev["drop5"] = np.where(np.isnan(r1), np.nan, (r1 <= -5.0) * 100.0)          # 隔天（開盤進、收盤出）虧 5% 以上
    ev["limdn"] = np.where(np.isnan(nc), np.nan, (nc <= -LOCK_PCT) * 100.0)     # 隔天收在跌停（相對今天收盤）
    reg = pn.get("regime")
    ev["regime"] = reg.to_numpy()[di] if reg is not None else ""
    return ev


# ---------------------------------------------------------------- 統計

def _mean_se(x: np.ndarray, cl: np.ndarray) -> tuple[float | None, float | None]:
    """平均與分群穩健標準誤（同一群內的事件視為互相相關）；少於 5 筆只回平均。"""
    n = len(x)
    if n == 0:
        return None, None
    m = float(x.mean())
    if n < 5:
        return m, None
    dev = np.bincount(cl.astype(np.int64), weights=x - m)
    return m, float(math.sqrt(float((dev ** 2).sum())) / n)


def _diff(a: pd.DataFrame, b: pd.DataFrame, col: str, width: int, n_days: int, rng) -> tuple | None:
    """a 組平均 − b 組平均，以及 95% 區間（分群 bootstrap：每 width 個交易日一群，整群重抽）。樣本少於 3 筆回 None。"""
    a, b = a.dropna(subset=[col]), b.dropna(subset=[col])
    if len(a) < 3 or len(b) < 3:
        return None
    ncl = n_days // width + 2
    ca, cb = (a["d"].to_numpy() // width).astype(np.int64), (b["d"].to_numpy() // width).astype(np.int64)
    sa, na = np.bincount(ca, weights=a[col].to_numpy(), minlength=ncl), np.bincount(ca, minlength=ncl).astype(float)
    sb, nb = np.bincount(cb, weights=b[col].to_numpy(), minlength=ncl), np.bincount(cb, minlength=ncl).astype(float)
    d0 = float(sa.sum() / na.sum() - sb.sum() / nb.sum())
    w = rng.multinomial(ncl, np.full(ncl, 1.0 / ncl), size=N_BOOT).astype(float)
    da, db = w @ na, w @ nb
    ok = (da > 0) & (db > 0)
    if int(ok.sum()) < N_BOOT // 2:
        return d0, None, None
    diffs = (w @ sa)[ok] / da[ok] - (w @ sb)[ok] / db[ok]
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return d0, float(lo), float(hi)


def _cell(r: tuple | None, bad_if_positive: bool = False) -> str:
    """差異的一格：『差 [95% 區間] 記號』。✗＝標示組顯著較差（報酬差的區間整段 <0；風險機率差的區間整段 >0），✓＝顯著較好。"""
    if r is None:
        return "樣本不足"
    d, lo, hi = r
    if lo is None:
        return f"{d:+.2f}"
    bad = (lo > 0) if bad_if_positive else (hi < 0)
    good = (hi < 0) if bad_if_positive else (lo > 0)
    return f"{d:+.2f} [{lo:+.2f}, {hi:+.2f}]" + (" ✗" if bad else (" ✓" if good else ""))


def _round(v, nd: int = 2):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), nd)


def stat_row(ev: pd.DataFrame, mask: pd.Series, label: str) -> dict:
    """一組事件的成績（報酬只算隔天開盤買得到的）：筆數、買得到比例、開盤跳空、1／3／5 日報酬與超額（t＝超額 ÷ 分群標準誤）、
    5 日勝率、隔天虧 ≥5% 的比例、隔天收跌停的比例。"""
    sub = ev[mask]
    buy = sub[sub["buyable"]]
    row = {"組別": label, "筆數": int(len(sub)),
           "買得到%": None if sub.empty else round(100 * len(buy) / len(sub), 1),
           "開盤跳空%": None if sub.empty else _round(sub["gap"].mean())}
    for h in HORIZONS:
        b = buy.dropna(subset=[f"r{h}", f"x{h}"])
        m_x, se = _mean_se(b[f"x{h}"].to_numpy(), (b["d"] // h).to_numpy())
        row[f"{h}日%"] = None if b.empty else _round(b[f"r{h}"].mean())
        row[f"{h}日超額%"] = _round(m_x)
        row[f"{h}日t"] = None if m_x is None or not se else _round(m_x / se)
    b5, b1, nc = buy["r5"].dropna(), buy["drop5"].dropna(), buy["limdn"].dropna()
    row["5日勝率%"] = None if b5.empty else round(100 * float((b5 > 0).mean()), 1)
    row["隔天虧≥5%的比例%"] = None if b1.empty else round(float(b1.mean()), 1)
    row["隔天收跌停的比例%"] = None if nc.empty else round(float(nc.mean()), 1)
    return row


def contrast_row(ev: pd.DataFrame, ma: pd.Series, mb: pd.Series, label: str, n_days: int, rng) -> dict:
    """標示組（ma）− 沒標示組（mb），只算隔天開盤買得到的：1／3／5 日超額差，以及隔天虧 ≥5%、收跌停的機率差（百分點）。"""
    a, b = ev[ma & ev["buyable"]], ev[mb & ev["buyable"]]
    row = {"對照": label, "標示（買得到）": int(len(a)), "沒標示（買得到）": int(len(b))}
    for h in HORIZONS:
        row[f"{h}日超額差(pp)"] = _cell(_diff(a, b, f"x{h}", h, n_days, rng))
    row["隔天虧≥5%機率差(pp)"] = _cell(_diff(a, b, "drop5", 1, n_days, rng), bad_if_positive=True)
    row["隔天收跌停機率差(pp)"] = _cell(_diff(a, b, "limdn", 1, n_days, rng), bad_if_positive=True)
    return row


def _split(ev: pd.DataFrame, base: pd.Series, flag: float) -> dict[str, pd.Series]:
    """母體 base 依「標示（近 5 日 ≥ flag）」「漲停」「一字鎖死」拆開。"""
    fl, lu, lk = ev["ret5"] >= flag, ev["limit_up"], ev["lock"]
    return {"all": base, "no": base & ~fl, "flag": base & fl,
            "flag_lu": base & fl & lu, "flag_lk": base & fl & lk, "flag_lu_open": base & fl & lu & ~lk, "flag_nolu": base & fl & ~lu,
            "no_lu": base & ~fl & lu, "no_lk": base & ~fl & lk, "no_lu_open": base & ~fl & lu & ~lk, "no_nolu": base & ~fl & ~lu}


def tables(ev: pd.DataFrame, n_days: int, rng, with_regimes: bool = False) -> dict:
    s_pool, l_pool, s_all = ev["strong"] & ev["pool"], ev["limit_up"] & ev["pool"], ev["strong"]
    S, L, A = (_split(ev, m, FLAG_PCT) for m in (s_pool, l_pool, s_all))
    f = f"{FLAG_PCT:g}"
    main = [stat_row(ev, S[k], label) for k, label in (
        ("all", "強勢日（全部）"), ("no", f"沒標示（近 5 日 <{f}%）"), ("flag", f"標示（近 5 日 ≥{f}%）"),
        ("flag_lu", "標示＋漲停"), ("flag_lk", "　其中一字鎖死"), ("flag_lu_open", "　其中漲停但有成交"), ("flag_nolu", "標示＋沒漲停"),
        ("no_lu", "對照：沒標示＋漲停"), ("no_lk", "對照：沒標示＋一字鎖死"), ("no_nolu", "對照：沒標示＋沒漲停"))]
    limit = [stat_row(ev, L[k], label) for k, label in (
        ("all", "漲停日（全部）"), ("no", f"沒標示（近 5 日 <{f}%）"), ("flag", f"標示（近 5 日 ≥{f}%）"),
        ("flag_lk", "標示＋一字鎖死"), ("flag_lu_open", "標示＋漲停但有成交"),
        ("no_lk", "對照：沒標示＋一字鎖死"), ("no_lu_open", "對照：沒標示＋漲停但有成交"))]
    contrasts = []
    for pop, M, pairs in (
            ("強勢日（候選池）", S, (("flag", "no", "標示 vs 沒標示"), ("flag_lu", "no_lu", "漲停：標示 vs 沒標示"),
                                 ("flag_lk", "no_lk", "一字鎖死：標示 vs 沒標示"), ("flag_nolu", "no_nolu", "沒漲停：標示 vs 沒標示"))),
            ("漲停日（候選池）", L, (("flag", "no", "標示 vs 沒標示"), ("flag_lk", "no_lk", "一字鎖死：標示 vs 沒標示"),
                                 ("flag_lu_open", "no_lu_open", "漲停但有成交：標示 vs 沒標示"))),
            ("強勢日（全市場，不限成交值排名）", A, (("flag", "no", "標示 vs 沒標示"),))):
        for ka, kb, what in pairs:
            contrasts.append(contrast_row(ev, M[ka], M[kb], f"{pop}｜{what}", n_days, rng))
    bands = []
    for lo, hi in BANDS:
        label = f"近 5 日 <{hi:g}%" if lo < -1e8 else (f"近 5 日 ≥{lo:g}%" if hi > 1e8 else f"近 5 日 {lo:g}～{hi:g}%")
        bands.append(stat_row(ev, s_pool & (ev["ret5"] >= lo) & (ev["ret5"] < hi), label))
    thresholds = []
    for thr in THRESHOLDS:
        sp = _split(ev, s_pool, thr)
        thresholds.append(contrast_row(ev, sp["flag"], sp["no"], f"標示門檻 近 5 日 ≥{thr:g}%{'（現行）' if thr == FLAG_PCT else ''}", n_days, rng))
    regimes = []
    if with_regimes and ev["regime"].astype(str).isin(REGIMES).any():
        for reg in REGIMES:
            sp = _split(ev, s_pool & (ev["regime"] == reg), FLAG_PCT)
            regimes.append(contrast_row(ev, sp["flag"], sp["no"], f"強勢日（候選池）｜大盤{reg}｜標示 vs 沒標示", n_days, rng))
    return {"main": main, "limit": limit, "contrasts": contrasts, "bands": bands, "thresholds": thresholds, "regimes": regimes}


def run(data: dict[str, pd.DataFrame], index_df: pd.DataFrame | None = None, theme_codes=(), requested: int | None = None,
        top_value: int = TOP_VALUE) -> dict:
    """整套回測。data＝{代號: 日 K}（open/high/low/close/volume）；theme_codes＝手動題材成分股（和選股一樣一律進候選池）；
    requested＝本來要抓幾檔（報表寫涵蓋率用）。回傳 {meta, windows: {全期間／最近 2 年: 各張表}}。"""
    pn = panel(data, index_df)
    ev = events(pn, theme_codes, top_value)
    cal = pn["cal"]
    n_days = len(cal)
    rng = np.random.default_rng(SEED)
    last = cal[-1]
    windows = {"全期間": ev}
    if (last - cal[0]).days > RECENT_DAYS + 120:                # 資料夠長才另外切「最近 2 年」
        windows["最近 2 年"] = ev[ev["date"] >= last - pd.Timedelta(days=RECENT_DAYS)]
    meta = {"stocks": int(pn["close"].shape[1]), "requested": requested, "first": f"{cal[0]:%Y-%m-%d}", "last": f"{last:%Y-%m-%d}",
            "days": int(n_days), "top_value": top_value, "regime": pn["regime"] is not None,
            "events": {"強勢日（候選池）": int((ev["strong"] & ev["pool"]).sum()), "漲停日（候選池）": int((ev["limit_up"] & ev["pool"]).sum()),
                       "強勢日（全市場）": int(ev["strong"].sum())}}
    return {"meta": meta, "windows": {name: tables(e, n_days, rng, with_regimes=(name == "全期間")) for name, e in windows.items()}}


# ---------------------------------------------------------------- 報表

def markdown(res: dict, range_: str, stamp: str, md_table) -> str:
    m = res["meta"]
    cover = f"{m['stocks']} 檔" + (f"（本來要抓 {m['requested']} 檔）" if m.get("requested") else "")
    ev_text = "、".join(f"{k} {v} 筆" for k, v in m["events"].items())
    f = f"{FLAG_PCT:g}"
    lines = [f"# 過熱標示回測（近 5 日漲幅 ≥{f}%、漲停鎖死）｜資料範圍 {range_}", "",
             f"_產生時間 {stamp}｜日 K {cover}｜{m['first']}～{m['last']}（{m['days']} 個交易日）｜事件：{ev_text}_", "",
             "## 讀法", "",
             "- 起因：6908 宏碁遊戲-創 12/2 漲停鎖死、量比 7.7 倍、近 5 日漲逾 34%、被列注意股，12/3 早上抓它，開低走低收跌停。"
             "選股訊息現在只在這類股票後面標 ⚠（注意股、處置股、近 5 日漲幅 ≥" + f + "%），不扣分、不排除，因為門檻沒回測過。"
             "這份回答：被標示的強勢股，隔天開盤買進之後，和沒被標示的相比差多少？",
             f"- **母體（候選池）**＝選股每天會看的範圍：成交值前 {m['top_value']} 名＋手動題材成分股。**強勢日**＝漲幅 ≥{STRONG_PCT:g}% 且量比 ≥{MIN_RATIO:g}"
             f"（量比＝今天成交金額 ÷ 前 5 日平均）；**漲停日**＝漲幅 ≥{LOCK_PCT:g}%（不看量比）。**標示**＝近 5 日漲幅 ≥{f}%（今天收盤 ÷ 5 個交易日前收盤，含今天）。"
             "**一字鎖死**＝漲停而且開＝高＝低＝收；**漲停但有成交**＝漲停收盤、不是一字。",
             "- 進場＝隔天開盤買進，持有 1／3／5 個交易日（第 h 個交易日收盤出）。隔天開盤就鎖在漲停（≥" + f"{LOCK_PCT:g}" + "%）的買不到，不算進報酬（『買得到%』是比例）。"
             "『開盤跳空%』＝隔天開盤相對今天收盤的平均。**超額**＝報酬 − 同一天全體股票用同樣方式算的平均；**t**＝超額 ÷ 分群標準誤。",
             "- 『隔天虧≥5%』＝開盤進、當天收盤出虧 5% 以上；『隔天收跌停』＝隔天收盤相對今天收盤 ≤ -" + f"{LOCK_PCT:g}" + "%（6908 那天的情形）。",
             "- **差異**＝標示組的超額 − 沒標示組的超額（只算買得到的），單位百分點（pp）；方括號是 95% 區間（分群 bootstrap）。"
             "**✗＝標示組顯著較差**（報酬差的區間整段 <0，或風險機率差的區間整段 >0），**✓＝顯著較好**，沒記號＝看不出差別。",
             "- 限制：標的是現在還在上市櫃的股票（下市的看不到）→ 倖存者偏差，對「會出事的股票」偏樂觀，標示組的真實表現可能比這裡更差；"
             "候選池只有成交值前 " + str(m['top_value']) + " 名＋手動題材成分股（config/themes.yaml；不含研究題材，避免後見之明），實際選股還會加進有利多新聞的股票，那部分還原不出來；"
             "Yahoo 日 K 沒有除權息調整；注意股、處置股公告的歷史沒有，用近 5 日漲幅代替；進場用隔天開盤價（實際是早上看到訊息才進）；沒扣成本；"
             "同一檔連續幾天的事件高度重疊，雖然分群處理，樣本仍比筆數少。", ""]
    for name, t in res["windows"].items():
        lines += [f"# {name}", ""]
        sections = [("1. 強勢日（候選池）：沒標示 vs 標示", "main"), ("2. 漲停日（候選池，不看量比）", "limit"),
                    ("3. 差異：標示 − 沒標示（只算買得到的）", "contrasts"), ("4. 強勢日依近 5 日漲幅分級（候選池）", "bands"),
                    ("5. 標示門檻掃描：門檻訂多少，標示組和沒標示組差多少（強勢日，候選池）", "thresholds"),
                    ("6. 依大盤狀態（強勢日，候選池）", "regimes")]
        if name != "全期間":
            sections = [s for s in sections if s[1] in ("main", "contrasts")]
        for title, key in sections:
            rows = t.get(key) or []
            lines += [f"## {name}｜{title}", "", md_table(pd.DataFrame(rows)) if rows else "沒有資料。", ""]
    return "\n".join(lines)


def jsonable(res: dict) -> dict:
    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        if isinstance(v, np.integer):
            return int(v)
        if isinstance(v, (float, np.floating)):
            return None if math.isnan(v) else float(v)
        return v
    return clean(res)
