"""流動性與強勢股交易員的研究回測（使用者 2026-12-31 的三個問題；只做報告，不接進任何實際流程）。

使用者看到模擬帳 B 在大盤空頭時放空了成交量很小的股票（南紡、潤泰全），同一天卻有很多強勢股可以做多，要求：
1. 不要做成交量太低的股票（流動性）；
2. 大盤下跌時，找「比大盤強、還在漲」的族群股票；
3. 再開一個 50 萬的「強勢股交易員」帳，做選股組強勢標的的股票期貨，要有加碼策略（突破追加或拉回加口數），風險可以放大一點、
   不要一下子就被停損洗掉。
這裡把三件事拆成可以用 5 年（或 10 年）日 K 檢查的問題，同一批標的、同一套引擎（trade/backtest.py）：

A 流動性門檻：現行規則（多空合計 3 檔、50 萬）加上「訊號日前 20 日平均成交值 ≥ X」，X 從 0 到 5 億；
  另外用「事件研究」看每個流動性分層的單筆平均 R（多單、空單分開）——低流動性的單子是不是本來就比較差、或比較好（比較好要小心：
  回測的成交價是理想價，越冷門的股票越高估）。
B 大盤不是多頭時（空頭或盤整）做多：事件研究看「大盤階段 × 相對強度分層」的單筆平均 R；再用投資組合比較
  「大盤不是多頭就不開多單（現行）」和「只收相對強勢的多單」。
C 強勢股交易員：停損寬度（1.5～3 ATR）× 出場方式（+2R 賣一半／不賣一半／10 日線出場／移動停損）的事件研究；
  再用投資組合比較每筆風險、準備金倍數、分批進場（突破加碼／拉回加碼）、名額與排序。

兩種做法的差別（怎麼看這份報告）：
- 「事件研究」（E 開頭）：不限名額、不限資金，每個訊號都做，每筆風險固定，用單筆的 R（賺賠相對於停損距離的倍數）比訊號本身的好壞。
  樣本多（數千筆），標準誤小，適合回答「這一類訊號有沒有優勢」；它不是帳戶績效。
- 「投資組合」：50 萬、最多 3 檔、每筆風險 2%（或表上的設定）、3 倍保證金準備金，看報酬、最大回撤。受名額和複利路徑影響很大，
  單一一次回測的差異常常小於雜訊——看平均 R 的標準誤、前半段／後半段是不是同方向，不要只看總報酬。
"""
from __future__ import annotations

import math
import multiprocessing as mp
import os

import numpy as np
import pandas as pd

from . import backtest as bt
from . import ls_backtest as ls

BIG = 500_000
BASE = {"capital": BIG, "exit_ma": "ma20", "ctx": True}
# 事件研究：不受名額、準備金限制，每筆風險固定（標的、停損相同時 R 才能直接比）；看的是「訊號本身有沒有優勢」
EV = {"capital": 1e9, "risk_pct": 1e-3, "margin_mult": 1e-6, "max_pos": 10_000, "exit_ma": "ma20", "ctx": True}
EV_LONG_ALL = {**EV, "bear_long": True, "rs_min": 0.0, "rel_min": -9.0, "rs_trend": False}   # 任何大盤階段、任何強弱都做多（再用 ctx 事後分層）
# 強勢股：領漲股（多頭排列、近 120 日漲幅前 20%、近 20 日贏大盤）、流動性 ≥ 1 億、一字漲停開盤買不到
STRONG = {"strong": True, "long_lock": True, "min_value": 1e8, "bear_long": True, "rs_all": True, "rs_min": 0.8, "rel_min": 0.0}
S_BASE = {**BASE, **STRONG, "half_out": False, "atr_mult": 2.5}    # 強勢股交易員的起點：2.5 ATR 停損、不賣一半、跌破 20 日線出
LIQ_STEPS = (0.0, 0.5e8, 1e8, 2e8, 3e8, 5e8)


def _liq_name(v: float) -> str:
    return "不限流動性" if not v else f"20日均成交值≥{v / 1e8:g}億"


def build_scenarios() -> dict[str, tuple[str, dict]]:
    """{代號: (說明, Params 參數)}。E 開頭＝事件研究，其餘＝投資組合（50 萬）。"""
    sc: dict[str, tuple[str, dict]] = {}
    for i, v in enumerate(LIQ_STEPS):                                                   # A 流動性門檻（現行規則：多空合計 3 檔）
        sc[f"A{i}"] = (f"現行多空合計 3 檔 50 萬｜{_liq_name(v)}", {**BASE, "shorts": True, "min_value": v})
    sc["E1"] = ("事件研究：現行多空規則、不限流動性", {**EV, "shorts": True})
    sc["E2"] = ("事件研究：多單任何大盤階段、不限流動性", {**EV_LONG_ALL})
    sc["E3"] = ("事件研究：多單任何大盤階段、20日均成交值≥1億", {**EV_LONG_ALL, "min_value": 1e8})
    sc["R0"] = ("只做多（大盤多頭才做，現行）｜≥1億", {**BASE, "min_value": 1e8})   # B 大盤不是多頭時的相對強勢多單
    sc["R1"] = ("同上＋大盤不是多頭時收領漲股（RS≥80%、贏大盤）", {**BASE, "min_value": 1e8, "bear_long": True, "rs_min": 0.8, "rel_min": 0.0})
    sc["R2"] = ("同上＋更嚴（RS≥90%、贏大盤 5 個百分點）", {**BASE, "min_value": 1e8, "bear_long": True, "rs_min": 0.9, "rel_min": 0.05})
    sc["R3"] = ("現行多空＋大盤不是多頭時收領漲股｜≥1億", {**BASE, "min_value": 1e8, "shorts": True, "bear_long": True, "rs_min": 0.8, "rel_min": 0.0})
    for w in (1.5, 2.0, 2.5, 3.0):                                                      # C 強勢股的停損寬度 × 出場方式（事件研究）
        ev = {**EV, **STRONG, "atr_mult": w}
        sc[f"XA{w:g}"] = (f"事件研究：停損 {w:g} ATR、+2R 賣一半、跌破20日線出", {**ev})
        sc[f"XB{w:g}"] = (f"事件研究：停損 {w:g} ATR、不賣一半、跌破20日線出", {**ev, "half_out": False})
        sc[f"XC{w:g}"] = (f"事件研究：停損 {w:g} ATR、不賣一半、跌破10日線出", {**ev, "half_out": False, "exit_ma": "ma10"})
        sc[f"XD{w:g}"] = (f"事件研究：停損 {w:g} ATR、不賣一半、移動停損 3 ATR＋跌破20日線出", {**ev, "half_out": False, "trail_atr": 3.0})
    ev = {**EV, **STRONG, "atr_mult": 2.5, "half_out": False}                            # 分批進場（滿額口數＝照風險算出的口數；第一批一半）
    sc["XS0"] = ("事件研究：一次進滿（2.5 ATR、不賣一半）", ev)
    sc["XS1"] = ("事件研究：試單一半，漲到 +1R 補另一半（突破加碼）", {**ev, "scale": "breakout", "add_r": 1.0})
    sc["XS2"] = ("事件研究：試單一半，漲到 +0.5R 補另一半（早一點追）", {**ev, "scale": "breakout", "add_r": 0.5})
    sc["XS3"] = ("事件研究：試單一半，漲過 +1R 後拉回 10 日線收回再補（拉回加碼）", {**ev, "scale": "pullback", "pb_ma": "ma10", "pb_min_r": 1.0})
    sc["XS4"] = ("事件研究：試單一半，漲過 +1R 後拉回 20 日線收回再補", {**ev, "scale": "pullback", "pb_ma": "ma20", "pb_min_r": 1.0})
    sc["XS5"] = ("事件研究：試單一半，漲過 +0.5R 後拉回 10 日線收回再補", {**ev, "scale": "pullback", "pb_ma": "ma10", "pb_min_r": 0.5})
    sc["S0"] = ("現行出場（1.5 ATR、+2R 賣一半）＋流動性＋領漲股", {**S_BASE, "half_out": True, "atr_mult": 1.5})   # 強勢股交易員（投資組合，50 萬）
    sc["S1"] = ("2.5 ATR 停損、不賣一半、跌破 20 日線出（每筆風險 2%）", {**S_BASE})
    sc["S2"] = ("S1＋移動停損 3 ATR", {**S_BASE, "trail_atr": 3.0})
    sc["S3"] = ("S1＋突破加碼（試單一半，+1R 補另一半）", {**S_BASE, "scale": "breakout", "add_r": 1.0})
    sc["S4"] = ("S1＋拉回加碼（試單一半，漲過 +1R 後拉回 10 日線再補）", {**S_BASE, "scale": "pullback", "pb_ma": "ma10", "pb_min_r": 1.0})
    sc["S5"] = ("S1，每筆風險放大到 3%", {**S_BASE, "risk_pct": 0.03})
    sc["S6"] = ("S3 突破加碼，每筆風險 3%", {**S_BASE, "scale": "breakout", "add_r": 1.0, "risk_pct": 0.03})
    sc["S7"] = ("S4 拉回加碼，每筆風險 3%", {**S_BASE, "scale": "pullback", "pb_ma": "ma10", "pb_min_r": 1.0, "risk_pct": 0.03})
    sc["S8"] = ("S1，每筆風險 3%、準備金 2 倍保證金", {**S_BASE, "risk_pct": 0.03, "margin_mult": 2.0})
    sc["S9"] = ("S1 改 2 ATR 停損", {**S_BASE, "atr_mult": 2.0})
    sc["S10"] = ("S1 改 3 ATR 停損", {**S_BASE, "atr_mult": 3.0})
    sc["S11"] = ("S1，訊號多過名額時領漲股優先（RS 排序）", {**S_BASE, "rank_by": "rs"})
    sc["S12"] = ("S1，最多 4 檔", {**S_BASE, "max_pos": 4})
    sc["S13"] = ("S1，大盤多頭時不限領漲股（空頭、盤整才限）", {**S_BASE, "rs_all": False})
    return sc


SCENARIOS = build_scenarios()
EVENT_PREFIXES = ("E", "X")          # 事件研究的代號開頭（其餘是投資組合）


def is_event(key: str) -> bool:
    return key.startswith(EVENT_PREFIXES)


# ---------------------------------------------------------------- 跑回測

KEEP = ("code", "setup", "side", "entry_date", "exit_date", "days", "r", "pnl", "reason", "adds", "ctx")
SUMMARY_KEYS = ("期間", "起始資金", "期末權益", "報酬率%", "年化%", "最大回撤%", "交易筆數", "勝率%", "平均R", "平均持有天數")
_G: dict = {}


def _work(item: tuple[str, dict]) -> tuple[str, dict]:
    key, kw = item
    res = bt.run(_G["data"], _G["futures"], _G["index"], bt.Params(**kw), _G["rates"])
    summary = {k: res[k] for k in SUMMARY_KEYS if k in res}
    summary.update(ls.windows(res["curve"]))
    return key, {"summary": summary, "trades": [{k: t.get(k) for k in KEEP} for t in res["trades"]]}


def run_all(data: dict, futures: dict, index_df: pd.DataFrame, rates: dict | None = None, workers: int | None = None,
            scenarios: dict[str, tuple[str, dict]] | None = None) -> dict:
    """逐個情境回測，回傳 {代號: {"summary": {...}, "trades": [精簡的逐筆]}}（順序同情境表）。workers＞1 用 fork 平行（Linux）。"""
    sc = scenarios or SCENARIOS
    _G.update(data=data, futures=futures, index=index_df, rates=rates or {})
    items = [(k, v[1]) for k, v in sc.items()]
    workers = workers if workers is not None else min(4, os.cpu_count() or 1)
    if workers > 1 and len(items) > 1:
        with mp.get_context("fork").Pool(workers) as pool:
            out = dict(pool.imap_unordered(_work, items))
    else:
        out = dict(map(_work, items))
    return {k: out[k] for k, _ in items}


# ---------------------------------------------------------------- 統計

def stats(ts: list[dict]) -> dict:
    """一組單子的成績：筆數、勝率、平均 R 與標準誤、中位 R、平均持有天數。"""
    rs = [float(t["r"]) for t in ts]
    n = len(rs)
    if not n:
        return {"筆數": 0, "勝率%": None, "平均R": None, "標準誤": None, "中位R": None, "平均天數": None}
    se = float(np.std(rs, ddof=1) / math.sqrt(n)) if n > 1 else None
    return {"筆數": n, "勝率%": round(sum(r > 0 for r in rs) / n * 100, 1), "平均R": round(float(np.mean(rs)), 2),
            "標準誤": round(se, 2) if se is not None else None, "中位R": round(float(np.median(rs)), 2),
            "平均天數": round(float(np.mean([t["days"] for t in ts])), 1)}


def ctx_of(t: dict, key: str):
    v = (t.get("ctx") or {}).get(key)
    return None if v is None or (isinstance(v, float) and v != v) else v


def bucket(x, edges: list[float], labels: list[str]) -> str | None:
    if x is None or x != x:
        return None
    for lo, hi, lab in zip(edges[:-1], edges[1:], labels):
        if lo <= x < hi:
            return lab
    return None


LIQ = ([0, 0.5, 1, 2, 5, math.inf], ["<0.5億", "0.5～1億", "1～2億", "2～5億", "≥5億"])
RS = ([0, 0.5, 0.8, 0.9, 1.0001], ["RS<50%", "RS 50～80%", "RS 80～90%", "RS≥90%"])
REL = ([-math.inf, 0, 0.05, 0.10, math.inf], ["輸大盤", "贏 0～5 個百分點", "贏 5～10 個百分點", "贏≥10 個百分點"])
EXT = ([-math.inf, 0.05, 0.10, 0.15, math.inf], ["離20日線<5%", "5～10%", "10～15%", "≥15%"])
GAP = ([-math.inf, 0, 0.02, 0.05, 0.09, math.inf], ["開低", "開高 0～2%", "2～5%", "5～9%", "≥9%"])
REGIMES = ("多頭", "盤整", "空頭")


def by_bucket(trades: list[dict], key: str, spec: tuple, name: str, min_n: int = 30) -> pd.DataFrame:
    """依 ctx[key] 分層的成績表；樣本少於 min_n 的列在最後一欄標「樣本少」（平均 R 的誤差大，別當真）。"""
    edges, labels = spec
    rows = []
    for lab in labels:
        g = [t for t in trades if bucket(ctx_of(t, key), edges, labels) == lab]
        s = stats(g)
        rows.append({name: lab, **s, "備註": "樣本少" if 0 < s["筆數"] < min_n else ""})
    return pd.DataFrame(rows)


def side_trades(trades: list[dict], side: int) -> list[dict]:
    return [t for t in trades if int(t.get("side", 1)) == side]


def liquidity_table(trades: list[dict]) -> pd.DataFrame:
    """依 20 日均成交值分層、多單空單分開。"""
    rows = []
    for side, label in ((1, "多單"), (-1, "空單")):
        b = by_bucket(side_trades(trades, side), "val20", LIQ, "20日均成交值")
        b.insert(0, "方向", label)
        rows.append(b)
    return pd.concat(rows, ignore_index=True)


def regime_rs_table(trades: list[dict]) -> pd.DataFrame:
    """大盤階段 × 相對強度分層（多單）。"""
    rows = []
    for reg in REGIMES:
        g = [t for t in trades if ctx_of(t, "regime") == reg]
        rows.append({"大盤階段": reg, "分層": "全部", **stats(g), "備註": ""})
        for lab in RS[1]:
            gg = [t for t in g if bucket(ctx_of(t, "rs"), *RS) == lab]
            s = stats(gg)
            rows.append({"大盤階段": reg, "分層": lab, **s, "備註": "樣本少" if 0 < s["筆數"] < 30 else ""})
        gg = [t for t in g if (ctx_of(t, "rs") or 0) >= 0.8 and (ctx_of(t, "rel20") is not None and ctx_of(t, "rel20") >= 0)
              and ctx_of(t, "trend")]
        s = stats(gg)
        rows.append({"大盤階段": reg, "分層": "領漲股（RS≥80%＋贏大盤＋多頭排列）", **s, "備註": "樣本少" if 0 < s["筆數"] < 30 else ""})
    return pd.DataFrame(rows)


def regime_rel_table(trades: list[dict]) -> pd.DataFrame:
    """大盤不是多頭時，近 20 日贏大盤多少的分層（多單）。"""
    rows = []
    for reg in ("盤整", "空頭"):
        g = [t for t in trades if ctx_of(t, "regime") == reg]
        b = by_bucket(g, "rel20", REL, "近20日相對大盤")
        b.insert(0, "大盤階段", reg)
        rows.append(b)
    return pd.concat(rows, ignore_index=True)


def gap_table(trades: list[dict]) -> pd.DataFrame:
    """隔天開盤跳空幅度（相對訊號日收盤）分層；另外一列是開盤一字漲停鎖死（日 K 近似）、實際買不到的那些。"""
    free = [t for t in trades if not ctx_of(t, "locked")]
    b = by_bucket(free, "gap", GAP, "隔天開盤跳空")
    lock = [t for t in trades if ctx_of(t, "locked")]
    s = stats(lock)
    extra = pd.DataFrame([{"隔天開盤跳空": "一字漲停鎖死（實際買不到，理想價成交的假想成績）", **s, "備註": "樣本少" if 0 < s["筆數"] < 30 else ""}])
    return pd.concat([b, extra], ignore_index=True)


def ext_table(trades: list[dict]) -> pd.DataFrame:
    return by_bucket([t for t in trades if not ctx_of(t, "locked")], "ext20", EXT, "訊號日離20日線")


def grid_table(out: dict) -> pd.DataFrame:
    """停損寬度 × 出場方式（事件研究）：每格的筆數、平均 R、標準誤、勝率、平均持有、3 天內被停損的比例、賺 3R 以上的比例。"""
    styles = {"A": "+2R 賣一半、破20日線出", "B": "不賣一半、破20日線出", "C": "不賣一半、破10日線出", "D": "不賣一半、移動停損3ATR＋破20日線出"}
    rows = []
    for w in (1.5, 2.0, 2.5, 3.0):
        for k, lab in styles.items():
            res = out.get(f"X{k}{w:g}")
            if not res:
                continue
            ts = res["trades"]
            s = stats(ts)
            n = max(len(ts), 1)
            rows.append({"停損": f"{w:g} ATR", "出場方式": lab, **{k2: s[k2] for k2 in ("筆數", "平均R", "標準誤", "勝率%", "平均天數")},
                         "3天內停損%": round(sum(1 for t in ts if t["reason"] in ("停損", "移動停損") and t["days"] <= 3) / n * 100, 1),
                         "賺≥3R%": round(sum(1 for t in ts if t["r"] >= 3) / n * 100, 1)})
    return pd.DataFrame(rows)


def scale_table(out: dict) -> pd.DataFrame:
    rows = []
    for k in ("XS0", "XS1", "XS2", "XS3", "XS4", "XS5"):
        res = out.get(k)
        if not res:
            continue
        ts = res["trades"]
        s = stats(ts)
        n = max(len(ts), 1)
        rows.append({"方式": SCENARIOS[k][0].replace("事件研究：", ""), **{k2: s[k2] for k2 in ("筆數", "平均R", "標準誤", "勝率%", "平均天數")},
                     "有補碼的比例%": round(sum(1 for t in ts if t.get("adds")) / n * 100, 1),
                     "賺≥3R%": round(sum(1 for t in ts if t["r"] >= 3) / n * 100, 1)})
    return pd.DataFrame(rows)


def portfolio_table(out: dict, keys: list[str]) -> pd.DataFrame:
    rows = []
    for k in keys:
        res = out.get(k)
        if not res:
            continue
        sm = res["summary"]
        ts = res["trades"]
        s = stats(ts)
        longs, shorts = side_trades(ts, 1), side_trades(ts, -1)
        rows.append({"代號": k, "情境": SCENARIOS[k][0], "報酬%": sm.get("報酬率%"), "年化%": sm.get("年化%"), "最大回撤%": sm.get("最大回撤%"),
                     "筆數": s["筆數"], "多": len(longs), "空": len(shorts), "勝率%": s["勝率%"], "平均R": s["平均R"], "標準誤": s["標準誤"],
                     "平均天數": s["平均天數"], "前半段%": sm.get("前半段%"), "後半段%": sm.get("後半段%")})
    return pd.DataFrame(rows)


def regime_result_table(out: dict, keys: list[str]) -> pd.DataFrame:
    """投資組合各情境：依進場時的大盤階段拆開，筆數、平均 R、總損益。"""
    rows = []
    for k in keys:
        res = out.get(k)
        if not res:
            continue
        for reg in REGIMES:
            g = [t for t in res["trades"] if ctx_of(t, "regime") == reg]
            if g:
                s = stats(g)
                rows.append({"代號": k, "大盤階段": reg, "筆數": s["筆數"], "平均R": s["平均R"], "標準誤": s["標準誤"], "勝率%": s["勝率%"],
                             "總損益": round(sum(t["pnl"] for t in g))})
    return pd.DataFrame(rows)


def year_table(out: dict, keys: list[str]) -> pd.DataFrame:
    """各情境依進場年度：筆數、平均 R、總損益（看每一年是不是同方向，不要只看總數）。"""
    years = sorted({str(t["entry_date"])[:4] for k in keys if out.get(k) for t in out[k]["trades"]})
    rows = []
    for y in years:
        row = {"年度": y}
        for k in keys:
            res = out.get(k)
            if not res:
                continue
            g = [t for t in res["trades"] if str(t["entry_date"])[:4] == y]
            row[k] = f"{len(g)}筆 {np.mean([t['r'] for t in g]):+.2f}R {sum(t['pnl'] for t in g):+,.0f}" if g else "—"
        rows.append(row)
    return pd.DataFrame(rows)


def locked_share(trades: list[dict]) -> tuple[int, int]:
    """突破訊號的隔天開盤，一字漲停鎖死（買不到）的筆數／突破總筆數。"""
    bo = [t for t in trades if t["setup"] == "突破" and int(t.get("side", 1)) == 1]
    return sum(1 for t in bo if ctx_of(t, "locked")), len(bo)


# ---------------------------------------------------------------- 報告

NOTES = [
    "流動性用「現貨」的 20 日平均成交值（收盤價 × 成交股數，訊號日當天以前 20 個交易日）：股票期貨本身的成交量、未平倉量、買賣價差這裡看不到，"
    "期貨比現貨更冷門，所以現貨成交值低的標的，期貨一定更差；現貨成交值夠大，不保證期貨好成交。回測成交價是理想價（隔天開盤價加 0.1% 滑價），"
    "越冷門的股票這個假設越樂觀，所以低流動性分層的成績偏高不能當成可以做的理由。",
    "事件研究（E／X 開頭）：每個訊號都做、不限名額與資金、每筆風險固定，R＝損益 ÷ 計劃的滿額風險；分批進場的試單只下一半，被停損時只虧 0.5R。"
    "同一檔股票持倉期間不重複進場。樣本是數千筆，標準誤小很多，但仍然是事後分層，只能看哪裡賺賠、不能拿來挑參數。",
    "「領漲股」＝收盤 > 20 日線 > 60 日線（多頭排列）、近 120 日漲幅在全體標的前 20%、近 20 日漲幅贏過加權指數；訊號本身仍是現行的突破（創 20 日新高、"
    "量比 ≥ 1.5、收在 60 日線上）或拉回（回測 20 日線不破）。這是選股組強勢標的的「價量近似」：選股組的名單還看法人、題材、新聞，回測看不到。",
    "漲停鎖死：隔天開盤一字漲停（開＝高＝低且漲 ≥ 9.4%）時買不到。舊回測沒處理，會高估突破單；強勢股情境（S、X 開頭）有處理，E2／E3 沒處理（用來量化這件事）。",
    "存活者偏差：標的是『現在有股票期貨』的名單回頭套，會下市、被剔除的股票不在裡面；10 年期間偏差更大。價格用現貨代替期貨價，忽略正逆價差與轉倉。",
    "投資組合的報酬受名額與複利路徑影響很大：前面賺賠不同，後面每筆的口數和能做的標的就跟著不同，兩個情境差 10～20 個百分點常常只是雜訊。"
    "看『平均 R ± 標準誤』和『前半段／後半段』是不是同方向。風險放大（3%）只在準備金還有空間時才會真的多買，準備金倍數是更緊的限制。",
]


def ledger_parity(data: dict, futures: dict, index_df: pd.DataFrame, rates: dict | None = None, over: dict | None = None) -> dict:
    """真實資料上的對照：強勢股交易員 S 帳本逐日重播（trade/strong.py 的 settle＋make_plan，和盤後一天做的事一樣）和回測引擎強勢股模式，
    是不是每一筆的進出場日、價位、口數、損益、原因都一樣（合成資料的測試守得住邏輯，這裡守真實資料的各種髒東西：缺日、停牌、NaN、新上市）。
    over＝覆蓋 S 的設定（預設就是上線的預設值、流動性下限照設定）。回傳 {筆數, 一致, 差異（最多 5 筆）, 引擎期末權益, 帳本期末權益}。"""
    from . import paper, strong
    p = strong.params({**strong.DEFAULTS, "enabled": True, **(over or {})})
    rates = rates or {}
    res = bt.run(data, futures, index_df, p, rates)
    prepped = {c: bt.prepare(df, p) for c, df in data.items() if len(df) > 80}
    mkt = bt.market_ok(index_df)
    dates = sorted(set().union(*[set(d.index) for d in prepped.values()]) & set(mkt.index))
    st = paper.new_ledger("S")
    st["capital"] = st["equity"] = float(p.capital)
    names = {c: c for c in data}
    for i, day in enumerate(dates):
        if i:
            strong.settle(st, day, prepped, rates, p)
        st["plan"] = strong.make_plan(st, day, prepped, futures, names, rates, {}, index_df, p)
    key = ("code", "setup", "entry_date", "exit_date", "entry", "exit", "reason", "qty0", "pnl")

    def row(t: dict) -> tuple:
        return (t["code"], t["setup"], t["entry_date"], t["exit_date"], round(float(t["entry"]), 4), round(float(t["exit"]), 4),
                t["reason"], int(t["qty0"]), round(float(t["pnl"])))
    eng = sorted(row(t) for t in res["trades"])
    led = sorted(row(c) for c in st["closed"])
    diff = [(e, l) for e, l in zip(eng, led) if e != l][:5]
    mtm = sum((float(prepped[x["code"]]["close"].iloc[-1]) - x["entry"]) * x["mult"] * x["qty"] + x["realized"] for x in st["positions"])
    return {"筆數": len(eng), "帳本筆數": len(led), "一致": eng == led, "差異": diff, "引擎期末權益": res.get("期末權益"),
            "帳本期末權益": st["equity"] + mtm, "補碼筆數": sum(int(c.get("adds", 0)) > 0 for c in st["closed"]), "欄位": key}


def markdown(out: dict, range_: str, stamp: str, md_table) -> str:
    """報告全文。md_table＝DataFrame → Markdown 表格的函式（cli._md_table）。"""
    def sec(title: str, intro: str, df: pd.DataFrame | None) -> list[str]:
        body = md_table(df) if df is not None and not df.empty else "（沒有資料）"
        return [f"## {title}", "", intro, "", body, ""]

    lines = [f"# 流動性與強勢股交易員研究回測（{stamp}，資料範圍 {range_}）", "",
             "使用者 2026-12-31 要求：不要做成交量太低的股票；大盤下跌時找比大盤強的股票；再開一個 50 萬的強勢股交易員帳（有加碼、風險可以放大）。"
             "上線前先回測（本檔只是回測，**沒有接進任何實際流程**）。", ""]
    first = next(iter(out.values()), None)
    if first:
        lines += [f"回測期間 {first['summary'].get('期間', '')}。", ""]
    lines += ["規則與限制：", ""] + [f"- {n}" for n in NOTES] + [""]

    e1 = out.get("E1")
    lines += sec("A1 流動性分層：單筆成績（事件研究，現行多空規則、不限名額）",
                 "20 日均成交值分層；多單＝突破／拉回、空單＝跌破／反彈。標『樣本少』的格子誤差大。", liquidity_table(e1["trades"]) if e1 else None)
    lines += sec("A2 流動性門檻對整體成績的影響（現行多空規則、50 萬、最多 3 檔）",
                 "門檻越高，能做的標的越少、筆數越少；看報酬、最大回撤、平均 R 有沒有因為擋掉冷門股而變差（變差代表冷門股本來有『理想價』的好成績）。",
                 portfolio_table(out, [f"A{i}" for i in range(len(LIQ_STEPS))]))
    e2, e3 = out.get("E2"), out.get("E3")
    if e2:
        lk, nb = locked_share(e2["trades"])
        lines += [f"突破訊號的隔天開盤一字漲停鎖死（實際買不到）：{lk} / {nb} 筆（{lk / nb * 100:.1f}%）。" if nb else "", ""]
    lines += sec("B1 大盤階段 × 相對強度（事件研究，多單，20 日均成交值 ≥ 1 億）",
                 "多頭／盤整／空頭＝訊號日的大盤階段（多頭：收盤>60日線且20日線>60日線；空頭：鏡像；其餘盤整）。"
                 "看大盤不是多頭時，領漲股的平均 R 是不是仍然為正、比其他分層好。", regime_rs_table(e3["trades"]) if e3 else None)
    lines += sec("B2 大盤不是多頭時：近 20 日贏大盤多少（事件研究，多單，≥ 1 億）", "", regime_rel_table(e3["trades"]) if e3 else None)
    lines += sec("B3 大盤不是多頭時要不要收領漲股（投資組合，50 萬、最多 3 檔、≥ 1 億）",
                 "R0＝現行（大盤不是多頭就不開多單）；R1／R2＝大盤不是多頭時只收領漲股；R3＝再加上現行的空頭放空。",
                 portfolio_table(out, ["R0", "R1", "R2", "R3"]))
    lines += sec("B4 同上，依進場時的大盤階段拆開", "", regime_result_table(out, ["R0", "R1", "R2", "R3"]))
    lines += sec("C1 隔天開盤跳空幅度（事件研究，多單，≥ 1 億、任何大盤階段）",
                 "突破單是『訊號日收盤確認、隔天開盤買』，跳空太高時還要不要買？最後一列是開盤一字漲停買不到的那些單的假想成績。",
                 gap_table(e3["trades"]) if e3 else None)
    lines += sec("C2 訊號日離 20 日線多遠（事件研究，多單，≥ 1 億）", "離均線越遠＝越『追高』。", ext_table(e3["trades"]) if e3 else None)
    lines += sec("C3 停損寬度 × 出場方式（事件研究，領漲股、≥ 1 億、一字漲停不買）",
                 "R 是相對各自停損距離的倍數；每筆風險固定，所以平均 R 可以直接比（寬停損口數少、但不容易被洗掉）。『3天內停損%』＝被洗掉的比例。",
                 grid_table(out))
    lines += sec("C4 分批進場（事件研究，2.5 ATR 停損、不賣一半）",
                 "滿額口數＝照風險算出的口數；分批＝第一批一半、條件到了補另一半。R 以滿額風險為分母，所以分批的平均 R 會比較小（部位小），"
                 "要看它有沒有把『被洗掉時的虧損』縮小得比『少賺的』多。", scale_table(out))
    lines += sec("C5 強勢股交易員候選（投資組合，50 萬，領漲股、≥ 1 億、一字漲停不買）",
                 "S0 是『現行出場』加上流動性與領漲股的對照；S1 起放寬停損、不賣一半、移動停損、分批進場、放大風險。",
                 portfolio_table(out, [f"S{i}" for i in range(14)]))
    lines += sec("C6 候選依進場時的大盤階段拆開", "", regime_result_table(out, ["S0", "S1", "S3", "S4", "S5", "S6", "S7"]))
    lines += sec("C7 候選依進場年度（筆數、平均 R、總損益）", "每一年是不是同方向，比總數重要。", year_table(out, ["R0", "R1", "S0", "S1", "S3", "S4"]))
    return "\n".join(lines)


def jsonable(out: dict) -> dict:
    """存成 JSON 的內容（只有摘要，不含逐筆，檔案才不會太大）。"""
    return {k: {"說明": SCENARIOS[k][0] if k in SCENARIOS else k, "summary": v["summary"], "筆數": len(v["trades"])} for k, v in out.items()}
