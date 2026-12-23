"""弱勢標的評分（analysis/weakness.py）價量部分的回測（使用者 2026-12-23：選股組要弱勢股評分，先回測再說）。

只回測有歷史日 K 的那幾項（跌破 20 日低、均線、下跌放量、相對大盤）；法人賣超、利空新聞、族群放量下跌沒有歷史資料，
只能前瞻追蹤（weakness.forward_summary）。回答的問題：「分數高的股票，之後是不是真的比全體弱？」，不是「照這個放空賺不賺錢」
（賺不賺錢要看模擬帳 B 的放空，另有 longshort-backtest）。

做法：每個交易日收盤算每檔的價量分數；分數 ≥ min_score 的取前 k 名（k＝5、10），隔天開盤進、第 h 個交易日收盤出（h＝1、5、10、20），
和「同一天全體標的的平均報酬」比，差額叫超額報酬（放空的優勢＝超額為負）。另外：
- 依分數區間看（5～8、8～11、11 以上）：分數越高是不是越弱（單調性）；
- 對照 B 帳放空現行的訊號 sig_a_s（跌破 20 日低＋放量＋60 日線下）：新分數有沒有比現行訊號多一點什麼。
每個結果都依當天的大盤狀態（多頭／空頭／盤整，和模擬帳 B 同一套濾網）分開看，因為放空只在空頭才做。

限制（報表裡也會寫）：
- 標的是現在有股票期貨的股票（已下市的不在裡面）→ 有倖存者偏差，對放空不利（跌到下市的股票看不到）；
- 連續幾天的前 k 名高度重疊、h 天的報酬互相重疊，所以標準誤只用「每隔 h 天取一天」的樣本算，仍然偏樂觀；
- 沒扣交易成本、滑價、期交稅（這是看分數有沒有預測力，不是損益）；
- 沒處理漲跌停鎖死（放空遇到跌停放不到）。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..trade import backtest as bt
from . import weakness as wk

HORIZONS = (1, 5, 10, 20)
KS = (5, 10)
BANDS = ((5.0, 8.0), (8.0, 11.0), (11.0, 99.0))
BAND_HORIZONS = (5, 10)
REGIMES = ("全部", "多頭", "空頭", "盤整")
WARMUP = 70                    # 前 70 個交易日不評（60 日線、大盤濾網都還沒穩）


def panel(data: dict[str, pd.DataFrame], index_df: pd.DataFrame, horizons=HORIZONS) -> dict:
    """寬表（日期 × 代號）：價量分數、sig_a_s、各 h 的報酬（隔天開盤進、第 h 天收盤出），加上每天的大盤狀態。以加權指數的交易日當日曆。"""
    idx = wk.norm_index(index_df.index)
    ic = pd.Series(index_df["close"].to_numpy(dtype=float), index=idx)
    ic = ic[~ic.index.duplicated()]
    cal = ic.index
    mkt = pd.Series(bt.market_ok(index_df).to_numpy(), index=idx)
    mkt_s = pd.Series(bt.market_ok_short(index_df).to_numpy(), index=idx)
    mkt, mkt_s = mkt[~mkt.index.duplicated()], mkt_s[~mkt_s.index.duplicated()]
    regime = pd.Series(np.where(mkt, "多頭", np.where(mkt_s, "空頭", "盤整")), index=cal)
    scores, sigs, fwds = {}, {}, {h: {} for h in horizons}
    for code, df in data.items():
        if df is None or len(df) < wk.MIN_BARS + 5:
            continue
        d = df[["open", "high", "low", "close", "volume"]].astype(float).copy()
        d.index = wk.norm_index(d.index)
        d = d[~d.index.duplicated()]
        f = wk.features(d, ic)
        scores[code] = wk.price_score(f)
        sigs[code] = f["sig_a_s"]
        nxt = d["open"].shift(-1)
        for h in horizons:
            fwds[h][code] = d["close"].shift(-h) / nxt - 1
    if not scores:
        raise ValueError("沒有足夠的日 K 可以回測")
    cols = sorted(scores)                                                       # 分數同分時照代號排（結果才可重現）
    return {"score": pd.DataFrame(scores)[cols].reindex(cal), "sig": pd.DataFrame(sigs)[cols].reindex(cal).fillna(False).astype(bool),
            "fwd": {h: pd.DataFrame(v)[cols].reindex(cal) for h, v in fwds.items()}, "regime": regime,
            "warm": pd.Series(np.arange(len(cal)) >= WARMUP, index=cal)}


def _se(x: pd.Series, h: int) -> float | None:
    """平均的標準誤；h 天的報酬互相重疊，只取每隔 h 天的一個樣本來算（仍偏樂觀）。"""
    s = x.dropna().iloc[::max(h, 1)]
    return float(s.std(ddof=1) / math.sqrt(len(s))) if len(s) >= 5 else None


def _row(label: dict, day_ret: pd.Series, day_uni: pd.Series, picks: int, hits: int, h: int) -> dict:
    """day_ret＝每天（榜單／該分數區間）的平均報酬，day_uni＝同一天全體標的的平均報酬（同一批天數、都有資料）。
    平均報酬％、全體平均％、超額％都是「每天一筆、再對天數平均」，所以 超額＝平均報酬−全體平均；
    樣本＝總筆數；比全體弱％＝每一筆報酬比當天全體平均低的比例。"""
    ex = day_ret - day_uni
    n = len(ex)
    e = float(ex.mean()) if n else None
    se = _se(ex, h)
    return {**label, "交易日": int(n), "樣本": int(picks),
            "平均報酬%": None if not n else round(100 * float(day_ret.mean()), 2),
            "全體平均%": None if not n else round(100 * float(day_uni.mean()), 2),
            "超額%": None if e is None else round(100 * e, 2), "標準誤%": None if se is None else round(100 * se, 2),
            "t": None if e is None or not se else round(e / se, 2),
            "比全體弱%": None if not picks else round(100 * hits / picks, 1)}


def topk_rows(pn: dict, min_score: float, ks=KS, horizons=HORIZONS) -> list[dict]:
    """分數 ≥ min_score 的前 k 名（同分照代號），各大盤狀態、各 h 的報酬與超額。"""
    out = []
    S = pn["score"].where(pn["score"] >= min_score)
    rank = S.rank(axis=1, ascending=False, method="first")
    for h in horizons:
        F = pn["fwd"][h]
        um = F.mean(axis=1)
        for k in ks:
            pick = (rank <= k) & F.notna()
            pr = F.where(pick)
            day_mean = pr.mean(axis=1)
            n_pick = pick.sum(axis=1)
            hit = (pr.sub(um, axis=0) < 0).sum(axis=1)
            ok = pn["warm"] & day_mean.notna() & um.notna()
            for reg in REGIMES:
                sel = ok if reg == "全部" else ok & (pn["regime"] == reg)
                out.append(_row({"大盤": reg, "持有天數": h, "取前": k}, day_mean[sel], um[sel], int(n_pick[sel].sum()), int(hit[sel].sum()), h))
    return out


def _pooled(F: pd.DataFrame, mask: pd.DataFrame, pn: dict, reg: str, h: int, label: dict) -> dict:
    """mask 為真的（日期, 股票）格子：每天取這些格子的平均報酬，和同一天全體平均比（和前 k 名一樣以天數等權）。樣本＝格子數。"""
    um = F.mean(axis=1)
    rows = pn["warm"] & um.notna()
    if reg != "全部":
        rows = rows & (pn["regime"] == reg)
    m = (mask & F.notna()).copy()
    m.loc[~rows.to_numpy(), :] = False
    cell = F.where(m)
    day_ret = cell.mean(axis=1)
    has = day_ret.notna()
    return _row(label, day_ret[has], um[has], int(m.sum().sum()), int((cell.sub(um, axis=0) < 0).sum().sum()), h)


def band_rows(pn: dict, horizons=BAND_HORIZONS) -> list[dict]:
    out = []
    for h in horizons:
        F = pn["fwd"][h]
        for lo, hi in BANDS:
            band = (pn["score"] >= lo) & (pn["score"] < hi)
            for reg in REGIMES:
                out.append(_pooled(F, band, pn, reg, h, {"分數": f"{lo:g}～{hi:g}" if hi < 99 else f"{lo:g} 以上", "大盤": reg, "持有天數": h}))
    return out


def baseline_rows(pn: dict, horizons=BAND_HORIZONS) -> list[dict]:
    """對照：現行 B 帳放空的訊號 sig_a_s（跌破前 20 日低、放量、收在 60 日線下）。"""
    out = []
    for h in horizons:
        for reg in REGIMES:
            out.append(_pooled(pn["fwd"][h], pn["sig"], pn, reg, h, {"訊號": "sig_a_s 跌破", "大盤": reg, "持有天數": h}))
    return out


def run(data: dict[str, pd.DataFrame], index_df: pd.DataFrame, min_score: float | None = None) -> dict:
    """整套回測。回傳 {topk, bands, baseline, meta}。"""
    ms = wk.DEFAULTS["min_score"] if min_score is None else float(min_score)
    pn = panel(data, index_df)
    cal = pn["score"].index
    days = pn["warm"][pn["warm"]].index
    reg_days = {r: int((pn["regime"][days] == r).sum()) for r in REGIMES[1:]}
    return {"topk": topk_rows(pn, ms), "bands": band_rows(pn), "baseline": baseline_rows(pn),
            "meta": {"stocks": int(pn["score"].shape[1]), "days": int(len(days)), "first": f"{days[0]:%Y-%m-%d}" if len(days) else "",
                     "last": f"{cal[-1]:%Y-%m-%d}", "min_score": ms, "regime_days": reg_days}}


def markdown(res: dict, range_: str, stamp: str, md_table) -> str:
    m = res["meta"]
    lines = [f"# 弱勢標的評分回測（價量部分）｜資料範圍 {range_}", "",
             f"_產生時間 {stamp}｜標的 {m['stocks']} 檔（現在有股票期貨的股票）｜評估 {m['days']} 個交易日（{m['first']}～{m['last']}）｜"
             f"大盤狀態天數：" + "、".join(f"{k} {v}" for k, v in m["regime_days"].items()) + "_", "",
             "## 讀法", "",
             "- 每天收盤算分數；分數 ≥ " + f"{m['min_score']:g} 的取前 k 名，**隔天開盤進、第 h 個交易日收盤出**，和「同一天全體標的的平均報酬」比，差額＝超額報酬。",
             "- **超額為負、『比全體弱%』高於 50% ＝ 分數有預測力（放空有優勢）**；超額接近 0 或為正＝沒有。『t』＝超額 ÷ 標準誤。",
             "- 『平均報酬%』＝每天（前 k 名）的平均再對天數平均；『全體平均%』＝同一批天數的全體平均；『超額%』＝兩者相減；"
             "『比全體弱%』＝每一筆報酬比當天全體平均低的比例；『樣本』＝總筆數、『交易日』＝有榜單的天數。",
             "- 這是看「分數有沒有預測力」，不是損益：沒扣手續費、期交稅、滑價，也沒處理跌停鎖死。",
             "- 只回測價量那幾項（跌破 20 日低、均線、下跌放量、相對大盤）；法人賣超、利空新聞、族群放量下跌沒有歷史資料，只能前瞻追蹤。",
             "- 限制：標的是現在有股期的股票（下市的看不到，對放空不利的倖存者偏差）；連續幾天的名單高度重疊、持有期重疊，"
             "標準誤只用每隔 h 天一個樣本算，仍然偏樂觀；『盤整』＝大盤既不是多頭也不是空頭。", "",
             "## 分數 ≥ " + f"{m['min_score']:g} 的前 k 名", "",
             md_table(pd.DataFrame(res["topk"])), "",
             "## 依分數區間（每天取落在該區間的股票平均，再對天數平均；分數越高是不是越弱）", "",
             md_table(pd.DataFrame(res["bands"])), "",
             "## 對照：現行 B 帳放空的訊號（sig_a_s：跌破 20 日低＋放量＋60 日線下）", "",
             md_table(pd.DataFrame(res["baseline"])), ""]
    return "\n".join(lines)


def jsonable(res: dict) -> dict:
    def clean(v):
        if isinstance(v, (np.integer,)):
            return int(v)
        if isinstance(v, (float, np.floating)):
            return None if math.isnan(v) else float(v)
        return v
    return {k: ([{kk: clean(vv) for kk, vv in r.items()} for r in v] if isinstance(v, list) else v) for k, v in res.items()}
