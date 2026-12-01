"""選股族群加權（A＋B）回測：用日 K 重現「盤後強勢標的」排名，比較加權前後的名單，以及被加進來／被換掉的股票隔天開盤買進後的報酬。

規則本身在 picks.py（score／rank_picks／reserve_strong）：
  A. 同族群 ≥3 檔漲 ≥5% 時，漲 ≥5% 的成員加分、前 5 名保留 2 個給最強族群的領漲股；
  B. 族群內漲停（漲幅 ≥9.4%）的成員量比至少當 2.5 算，不被量比門檻篩掉。

限制（寫進報告）：日 K 沒有新聞、法人、漲價資料，所以只重現「量能＋族群資金流入＋族群加權」這幾項，不是完整的選股分數；
名單是用現在的成分股清單回頭套（存活者偏差）；進場假設隔天開盤買進，日 K 看不到盤中順序；沒扣成本；
隔天開盤就鎖在漲停的買不到（另外列出『買得到的』）；同一個族群連續幾天拉升的事件高度重疊，樣本數比看起來少。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import group_surge, picks, sector_flow

HORIZONS = (1, 3, 5)
TOP_NS = (5, 10)
VARIANTS = {
    "現行（價量確認，沒有族群加權）": {"enabled": False},
    "A：族群加分＋領漲股保留名額": {"enabled": True, "lock_keep": False},
    "B：族群內漲停不被量比篩掉": {"enabled": True, "group_bonus": False},
    "A＋B": {"enabled": True},
}
BASE = "現行（價量確認，沒有族群加權）"


def _theme_inflow(close, turnover, base, pct, themes: dict) -> dict:
    """每個族群每天是不是『資金流入』（量比對 5 日均 ≥1.3 且成交金額加權漲幅 >0.3%，和 sector_flow.label 同一套）。"""
    out = {}
    for theme, codes in themes.items():
        cols = [c for c in map(str, codes) if c in close.columns]
        if len(cols) < 2:
            continue
        tv, bv = turnover[cols].sum(axis=1), base[cols].sum(axis=1)
        ratio = tv / bv.replace(0, np.nan)
        wchg = (pct[cols] * turnover[cols]).sum(axis=1) / tv.replace(0, np.nan)
        out[theme] = ratio.combine(wchg, lambda r, w: sector_flow.label(None if pd.isna(r) else r, None if pd.isna(w) else w).startswith("資金流入"))
    return out


def run(frames: dict[str, pd.DataFrame], themes: dict[str, list], variants: dict | None = None, min_ratio: float = 1.2,
        top_ns: tuple = TOP_NS, horizons: tuple = HORIZONS) -> dict:
    """frames＝{open, close, volume: 日期×代號 寬表}；themes＝{族群: [代號]}。回傳 {summary, delta, wave, lock, days, picks}（DataFrame）。"""
    variants = variants or VARIANTS
    close, open_, volume = frames["close"].sort_index(), frames["open"].sort_index(), frames["volume"].sort_index()
    turnover = close * volume
    pct = close.pct_change() * 100
    base = turnover.shift(1).rolling(5).mean()
    ratio = turnover / base.replace(0, np.nan)
    entry = open_.shift(-1)
    fwd = {h: close.shift(-h) / entry - 1 for h in horizons}
    gap_next = (entry / close - 1) * 100                      # 隔天開盤相對今天收盤；≥ lock_pct 視為開盤就鎖在漲停、買不到
    inflow = _theme_inflow(close, turnover, base, pct, themes)
    theme_of: dict[str, list[str]] = {}
    for t, codes in themes.items():
        for c in map(str, codes):
            theme_of.setdefault(c, []).append(t)
    lock_pct = picks.GROUP_BOOST["lock_pct"]
    rows, streak, days = [], {}, []
    dates = list(close.index)
    for i, d in enumerate(dates):
        if i < 6 or i + max(horizons) >= len(dates):
            continue
        p_row, r_row = pct.loc[d], ratio.loc[d]
        valid = [c for c in close.columns if pd.notna(p_row.get(c)) and pd.notna(r_row.get(c))]
        if len(valid) < 20:
            continue
        pmap = {c: float(p_row[c]) for c in valid}
        groups = group_surge.detect_pcts(pmap, themes)
        today = {g["theme"] for g in groups}
        streak = {t: streak.get(t, 0) + 1 for t in today}      # 族群連續拉升第幾天（沒拉升就歸零）
        if groups:
            days.append({"日期": d, "拉升族群數": len(groups), "最強族群": groups[0]["theme"], "拉升檔數": groups[0]["n_up"]})
        picked: dict[str, dict[int, list[tuple]]] = {}
        for name, conf in variants.items():
            cands = [picks.Candidate(c, c, pct=pmap[c], ratio=float(r_row[c]), themes=theme_of.get(c, []),
                                     theme_inflow=any(bool(inflow[t].get(d, False)) for t in theme_of.get(c, []) if t in inflow),
                                     limit_up=pmap[c] >= lock_pct) for c in valid]
            leaders = picks.apply_group_surge(cands, groups, conf)
            by_code = {c.code: c for c in cands}
            df = picks.rank_picks(cands, {}, min_ratio=min_ratio, group_leaders=leaders, conf=conf)
            codes = list(df["代號"]) if not df.empty else []       # 整天沒有任何候選時 rank_picks 回傳沒有欄位的空表
            picked[name] = {n: [(code, by_code[code].surge_theme) for code in codes[:n]] for n in top_ns}
        for name, by_n in picked.items():
            for n, lst in by_n.items():
                base_set = {c for c, _ in picked[BASE][n]} if BASE in picked else set()
                for rank, (code, theme) in enumerate(lst, 1):
                    rows.append({"variant": name, "n": n, "date": d, "code": code, "rank": rank,
                                 "added": code not in base_set, "in_surge": bool(theme),
                                 "wave_day": streak.get(theme, 0) if theme else 0,
                                 "limit_up": pmap.get(code, 0) >= lock_pct,
                                 "buyable": bool(gap_next.at[d, code] < lock_pct) if pd.notna(gap_next.at[d, code]) else False,
                                 **{f"r{h}": float(fwd[h].at[d, code]) * 100 if pd.notna(fwd[h].at[d, code]) else np.nan for h in horizons},
                                 "next_close": float(close.shift(-1).at[d, code] / close.at[d, code] - 1) * 100
                                 if pd.notna(close.shift(-1).at[d, code]) else np.nan})
    pk = pd.DataFrame(rows)
    # 基準：全部股票（有資料的）隔天開盤買進後的平均報酬
    bench = {f"r{h}": float((fwd[h] * 100).stack().mean()) for h in horizons}
    return {"picks": pk, "days": pd.DataFrame(days), "bench": bench, **_tables(pk, variants, top_ns, horizons, bench)}


def _mean_cols(df: pd.DataFrame, horizons) -> dict:
    return {f"{h}日%": (round(float(df[f"r{h}"].mean()), 2) if len(df) and df[f"r{h}"].notna().any() else None) for h in horizons}


def _tables(pk: pd.DataFrame, variants: dict, top_ns, horizons, bench: dict) -> dict:
    if pk.empty:
        empty = pd.DataFrame()
        return {"summary": empty, "delta": empty, "wave": empty, "lock": empty}
    summary, delta = [], []
    for name in variants:
        for n in top_ns:
            s = pk[(pk["variant"] == name) & (pk["n"] == n)]
            bt = s[s["buyable"]]
            summary.append({"名單": name, "前幾名": n, "選出筆數": len(s), "買得到的比例%": round(100 * len(bt) / len(s), 1) if len(s) else None,
                            **_mean_cols(s, horizons), "5日勝率%": round(100 * float((s["r5"] > 0).mean()), 1) if len(s) else None,
                            **{f"買得到｜{h}日%": v for h, v in zip(horizons, _mean_cols(bt, horizons).values())}})
            if name == BASE:
                continue
            added = s[s["added"]]
            ba = pk[(pk["variant"] == BASE) & (pk["n"] == n)]
            keys = set(zip(s["date"], s["code"]))
            gone = pd.Series([(d, c) not in keys for d, c in zip(ba["date"], ba["code"])], index=ba.index, dtype=bool)
            dropped = ba[gone]                       # 不能用 list 當篩選：ba 是空表時 ba[[]] 會變成「選 0 個欄位」
            ab, db = added[added["buyable"]], dropped[dropped["buyable"]]
            delta.append({"名單": name, "前幾名": n, "加進來的筆數": len(added), "被換掉的筆數": len(dropped),
                          **{f"加進來｜買得到｜{h}日%": v for h, v in zip(horizons, _mean_cols(ab, horizons).values())},
                          **{f"被換掉｜買得到｜{h}日%": v for h, v in zip(horizons, _mean_cols(db, horizons).values())}})
    wave = []
    ab = pk[(pk["variant"] == "A＋B") & (pk["n"] == top_ns[0]) & pk["added"] & pk["buyable"]]
    for label, lo, hi in (("族群拉升第 1 天", 1, 1), ("第 2～3 天", 2, 3), ("第 4 天以後", 4, 99)):
        w = ab[(ab["wave_day"] >= lo) & (ab["wave_day"] <= hi)]
        wave.append({"A＋B 加進前 %d 名的買得到標的" % top_ns[0]: label, "筆數": len(w), **_mean_cols(w, horizons)})
    lock = []
    for name in variants:
        if name == BASE:
            continue
        s = pk[(pk["variant"] == name) & (pk["n"] == top_ns[-1]) & pk["added"] & pk["limit_up"]]
        lock.append({"名單": name, "前幾名": top_ns[-1], "加進來的漲停筆數": len(s),
                     "隔天開盤買得到的比例%": round(100 * float(s["buyable"].mean()), 1) if len(s) else None,
                     "隔天收盤相對今天收盤%": round(float(s["next_close"].mean()), 2) if len(s) and s["next_close"].notna().any() else None,
                     **{f"買得到｜{h}日%": v for h, v in zip(horizons, _mean_cols(s[s["buyable"]], horizons).values())}})
    return {"summary": pd.DataFrame(summary), "delta": pd.DataFrame(delta), "wave": pd.DataFrame(wave), "lock": pd.DataFrame(lock)}


def markdown(res: dict, range_: str, now_text: str, md_table) -> str:
    pk, days = res["picks"], res["days"]
    n_days = int(pk["date"].nunique()) if not pk.empty else 0
    b = res["bench"]
    lines = [f"# 選股族群加權（A＋B）回測（{now_text}，資料範圍 {range_}）", "",
             "規則（analysis/picks.py）：A＝同族群 ≥3 檔漲 ≥5% 時，漲 ≥5% 的成員加 2～4 分、前 5 名保留 2 個給最強族群的領漲股；"
             "B＝族群內漲停（≥9.4%）的成員量比至少當 2.5 算、不被量比門檻篩掉。每天用日 K 重現盤後排名，進場假設隔天開盤，持有 1／3／5 個交易日。", "",
             "限制：日 K 沒有新聞、法人、漲價資料，只重現『量能＋族群資金流入＋族群加權』，不是完整選股分數；成分股用現在的清單回頭套（存活者偏差）；"
             "沒扣成本；隔天開盤就鎖在漲停的買不到，所以另外列『買得到的』；同一族群連續幾天拉升的事件高度重疊，有效樣本比筆數少很多。", "",
             f"評估天數 {n_days}；有族群拉升的天數 {len(days)}；基準（全部股票隔天開盤買進）1／3／5 日平均 {b.get('r1', float('nan')):+.2f}%／"
             f"{b.get('r3', float('nan')):+.2f}%／{b.get('r5', float('nan')):+.2f}%。", ""]
    for title, key in (("名單比較（每天前 5、前 10 名）", "summary"), ("A／B 加進來的 vs 被換掉的（只看買得到的）", "delta"),
                       ("A＋B 加進前 5 名的標的：族群拉升到第幾天", "wave"), ("B 的對象：加進來的漲停股買不買得到", "lock")):
        t = res[key]
        lines += [f"## {title}", "", md_table(t) if not t.empty else "沒有資料。", ""]
    return "\n".join(lines)
