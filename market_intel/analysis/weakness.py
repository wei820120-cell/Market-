"""弱勢標的評分（試行）：選股組「強勢標的」分數的鏡像，找「資金流出、價格轉弱」的股票。

2026-12-23 使用者要「選股組：弱勢股評分」。這是新的評分規則，**還沒回測就不上線**：
- 只出現在盤後報告的一節（「弱勢標的（試行）」），不推播、不影響任何下單（模擬帳 B、AI 判斷都不看它）。
- 價量那幾項（跌破、均線、下跌放量、相對大盤）有歷史日 K，另外在雲端回測（analysis/weakness_backtest.py、weakness-backtest 工作流程）；
  法人賣超、利空新聞、族群放量下跌沒有歷史資料可回測，只能前瞻追蹤：每天把榜單記進 state/weakness_log.json，
  之後用實際走勢對照（forward_summary），結果附在同一節報告後面。

分數（越高越弱，每一項都列在理由裡）：
  跌破 20 日低       收盤跌破前 20 日最低 +3
  均線               收在 20 日線下 +1、收在 60 日線下 +1、20 日線在 60 日線下且向下 +1
  下跌放量           當天下跌時 min(量比, 5) × 2（量比＝今日成交量 ÷ 前 20 日均量；上漲不算）
  相對大盤           近 5 日報酬比加權指數弱 5 個百分點以上 +2
  法人               外資＋投信賣超金額每 5 億 1 分（-3 ~ +6；買超扣分）
  利空新聞           負分新聞分數絕對值加總（最多 6），要價量確認才給足（同強勢標的的故事分：兩項×1.0、一項×0.6、都沒有×0.3；
                     價格確認＝當天跌幅 ≥ 2%，量能確認＝量比 ≥ 1.5）
  族群               所屬族群今天判讀為「放量下跌」+2
  當天上漲時總分打五折（強勢標的是當天下跌打五折）。

價量定義和 trade/backtest.py 的 prepare 一致（ll＝前 20 日最低、量比用前 20 日均量），tests 對照過。
只評有股票期貨的標的：放空要用股期（小型／一般），沒有股期的跌再多也做不了。
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .. import config
from ..utils import ROOT

log = logging.getLogger(__name__)

LOG_PATH = ROOT / "state" / "weakness_log.json"
LOG_KEEP_DAYS = 90            # 榜單記錄保留幾個交易日
LOG_TOP = 20                  # 每天記前幾名
VOL_RATIO = 1.5               # 和 trade/backtest.Params.vol_ratio 一致（放量門檻）
MIN_BARS = 61                 # 至少幾根日 K 才評（60 日線要 60 根，加上前一天算漲跌幅）
CONFIRM_PCT = -2.0            # 價格確認：當天跌幅達這個值
CONFIRM_RATIO = 1.5           # 量能確認：量比達這個值
STORY_FACTOR = {2: 1.0, 1: 0.6, 0: 0.3}
DEFAULTS = {"enabled": True, "top": 15, "min_score": 5.0}


def settings() -> dict:
    """設定檔 weakness 區塊加上預設值（壞值回預設；關掉＝整段不動作）。"""
    cfg = config.settings().get("weakness") or {}
    out = dict(DEFAULTS)
    v = cfg.get("enabled")
    if isinstance(v, str):
        out["enabled"] = v.strip().lower() in ("1", "true", "yes", "on", "y")
    elif isinstance(v, (bool, int, float)):
        out["enabled"] = bool(v)
    for k, cast in (("top", int), ("min_score", float)):
        try:
            if cfg.get(k) is not None:
                out[k] = cast(cfg[k])
        except (TypeError, ValueError):
            pass
    return out


# ---------------------------------------------------------------- 價量特徵與價量分數（回測與報告共用）

def norm_index(idx) -> pd.DatetimeIndex:
    """K 棒時間 → 台北時間的那一天（無時區、午夜）。Yahoo 的日 K 是 UTC 時間，加權指數和個股要用同一種日期才對得上。"""
    idx = pd.DatetimeIndex(idx)
    if idx.tz is not None:
        idx = idx.tz_convert("Asia/Taipei").tz_localize(None)
    return idx.normalize()


def features(df: pd.DataFrame, index_close: pd.Series | None = None) -> pd.DataFrame:
    """每一天的價量特徵（向量化；每一列只用到當天以前的資料）。df 要有 close／low／volume，index 是日期。
    index_close＝加權指數收盤（同樣用日期當 index）；給了才有 rel5（相對大盤）。"""
    c, lo, v = df["close"].astype(float), df["low"].astype(float), df["volume"].astype(float)
    ma20, ma60 = c.rolling(20).mean(), c.rolling(60).mean()
    ll = lo.shift(1).rolling(20).min()
    base = v.shift(1).rolling(20).mean()
    vr = (v / base).where(base > 0)
    below_ll, below_ma60 = c < ll, c < ma60
    f = pd.DataFrame({
        "pct": c.pct_change() * 100, "vr": vr, "ret5": (c / c.shift(5) - 1) * 100,
        "below_ll": below_ll, "below_ma20": c < ma20, "below_ma60": below_ma60,
        "ma20_down": (ma20 < ma60) & (ma20 < ma20.shift(5)),
        # 和 trade/backtest.prepare 的 sig_a_s 一樣：跌破前 20 日低、放量、收在 60 日線下（回測拿它當對照）
        "sig_a_s": below_ll & (vr >= VOL_RATIO) & below_ma60,
    }, index=df.index)
    if index_close is not None:
        # 兩邊都先換成「台北時間的那一天」再對齊（日 K 的時間可能帶時區、指數的可能不帶；對不上整欄會變 NaN＝悄悄少算一項）
        ic = pd.Series(index_close.astype(float).to_numpy(), index=norm_index(index_close.index))
        ic = ic[~ic.index.duplicated()].reindex(norm_index(df.index)).ffill()
        ic.index = df.index
        f["rel5"] = f["ret5"] - (ic / ic.shift(5) - 1) * 100
    else:
        f["rel5"] = float("nan")
    return f


def price_score(f: pd.DataFrame) -> pd.Series:
    """價量分數（向量化）：跌破 20 日低 3、20 日線下 1、60 日線下 1、20 日線在 60 日線下且向下 1、弱於大盤 2、
    當天下跌放量 min(量比,5)×2；當天上漲打五折。特徵缺資料（剛上市、不到 60 天）的那幾項不給分。"""
    vr = f["vr"].fillna(0).clip(upper=5)
    s = (3.0 * f["below_ll"].fillna(False).astype(bool) + 1.0 * f["below_ma20"].fillna(False).astype(bool)
         + 1.0 * f["below_ma60"].fillna(False).astype(bool) + 1.0 * f["ma20_down"].fillna(False).astype(bool)
         + 2.0 * (f["rel5"] <= -5.0).fillna(False).astype(bool)
         + (vr * 2.0).where(f["pct"] < 0, 0.0))
    return (s * (f["pct"] > 0).map({True: 0.5, False: 1.0})).round(2)


# ---------------------------------------------------------------- 推播／報告用：加上法人、新聞、族群，排名

@dataclass
class Weak:
    code: str
    name: str
    pct: float | None = None
    vr: float | None = None
    price: float = 0.0                 # 價量分數（price_score 最後一天；已含上漲打五折前的各項）
    inst: float | None = None          # 外資＋投信買超（億）；負數＝賣超
    news: float = 0.0                  # 利空新聞分數絕對值加總
    theme_out: bool = False
    flags: dict = field(default_factory=dict)      # 價量特徵的布林旗標，產生理由用


def news_by_code(ranked: list) -> dict[str, float]:
    """負分新聞依個股彙總（絕對值加總；一篇列了很多檔的盤勢整理分數平均分攤，和強勢標的的 news_by_code 同一個做法）。"""
    out: dict[str, float] = {}
    for it in ranked:
        if it.score >= 0:
            continue
        codes = [c for c in it.codes if c[:1].isdigit()]
        weight = 3 / len(codes) if len(codes) > 3 else 1.0
        for c in codes:
            out[c] = out.get(c, 0.0) + abs(it.score) * weight
    return out


def score(w: Weak) -> tuple[float, list[str]]:
    """總分與理由。價量分數已在 w.price；這裡加法人、利空新聞（價量確認打折）、族群，最後當天上漲打五折（價量分數內已含，不重複）。"""
    s, why = w.price, []
    fl = w.flags
    if fl.get("below_ll"):
        why.append("跌破20日低")
    if fl.get("below_ma60"):
        why.append("收60日線下")
    elif fl.get("below_ma20"):
        why.append("收20日線下")
    if fl.get("ma20_down"):
        why.append("20日線在季線下且向下")
    if w.pct is not None and w.pct < 0 and w.vr is not None and w.vr >= CONFIRM_RATIO:
        why.append(f"下跌放量{w.vr:.1f}倍")
    if fl.get("weak_rel"):
        why.append("弱於大盤")
    half = 0.5 if (w.pct is not None and w.pct > 0) else 1.0
    if w.inst is not None:
        s += min(max(-w.inst / 5, -3), 6) * half
        if w.inst <= -1:
            why.append(f"法人賣{-w.inst:.0f}億")
    if w.news > 0:
        k = int(w.pct is not None and w.pct <= CONFIRM_PCT) + int(w.vr is not None and w.vr >= CONFIRM_RATIO)
        story = min(w.news, 6) * STORY_FACTOR[k] * half
        s += story
        why.append("利空新聞" + ("" if k else "（未價量確認）"))
    if w.theme_out:
        s += 2 * half
        why.append("族群放量下跌")
    return round(s, 1), why


def candidates(data: dict[str, pd.DataFrame], index_close: pd.Series | None, names: dict, inst: dict | None = None,
               news: dict | None = None, theme_out: set | None = None, theme_of: dict | None = None,
               asof: pd.Timestamp | None = None) -> list[Weak]:
    """每檔的最後一天（盤後＝今天）算價量特徵，包成 Weak。data＝{代號: 日 K}；不到 MIN_BARS 根的略過（60 日線算不出來）。
    index_close＝加權指數收盤（日期當 index，要用 norm_index 處理過）；asof＝要評的那一天，個股最後一根 K 不是這一天的略過
    （資料沒更新到，拿前一天的 K 當今天算會誤判）；不給就用各自的最後一根。"""
    out = []
    for code, df in data.items():
        if df is None:
            continue
        d = df[["open", "high", "low", "close", "volume"]].astype(float).copy()
        d.index = norm_index(d.index)
        d = d[~d.index.duplicated()]
        if len(d) < MIN_BARS or (asof is not None and d.index[-1] != pd.Timestamp(asof)):
            continue
        f = features(d, index_close)
        last = f.iloc[-1]
        if pd.isna(last["pct"]):
            continue
        ps = float(price_score(f.iloc[[-1]]).iloc[0])
        themes = (theme_of or {}).get(code, [])
        amt = (inst or {}).get(code)
        out.append(Weak(code=code, name=names.get(code, code), pct=float(last["pct"]),
                        vr=None if pd.isna(last["vr"]) else float(last["vr"]), price=ps,
                        inst=None if amt is None or pd.isna(amt) else float(amt), news=(news or {}).get(code, 0.0),
                        theme_out=any(t in (theme_out or set()) for t in themes),
                        flags={"below_ll": bool(last["below_ll"]), "below_ma20": bool(last["below_ma20"]),
                               "below_ma60": bool(last["below_ma60"]), "ma20_down": bool(last["ma20_down"]),
                               "weak_rel": bool(not pd.isna(last["rel5"]) and last["rel5"] <= -5.0)}))
    return out


def rank_weak(cands: list[Weak], futures: dict, top: int = 15, min_score: float = 5.0, alerts: dict | None = None) -> pd.DataFrame:
    """依總分由高到低（同分比量比、代號），分數 ≥ min_score 的前 top 名。欄位：代號、名稱、漲跌%、量比、分數、理由、股票期貨、警示。"""
    from ..fetchers.stock_futures import label as futures_label
    rows = []
    for w in cands:
        s, why = score(w)
        if s < min_score:
            continue
        al = [str(a) for a in (alerts or {}).get(w.code, [])]
        rows.append({"代號": w.code, "名稱": w.name, "漲跌%": round(w.pct, 2) if w.pct is not None else None,
                     "量比": round(w.vr, 1) if w.vr is not None else None, "分數": s, "理由": "、".join(why),
                     "股票期貨": futures_label(futures.get(w.code)), "警示": "、".join(al)})
    rows.sort(key=lambda r: (-r["分數"], -(r["量比"] or 0), r["代號"]))
    return pd.DataFrame(rows[:top], columns=["代號", "名稱", "漲跌%", "量比", "分數", "理由", "股票期貨", "警示"])


# ---------------------------------------------------------------- 前瞻追蹤：榜單記下來，之後用實際走勢對照

def load_log(path: Path | None = None) -> dict:
    try:
        d = json.loads((path or LOG_PATH).read_text(encoding="utf-8"))
        return d if isinstance(d.get("days"), dict) else {"days": {}}
    except (OSError, ValueError, AttributeError):
        return {"days": {}}


def save_log(log_: dict, path: Path | None = None) -> None:
    p = path or LOG_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(log_, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def record(log_: dict, day: str, table: pd.DataFrame) -> dict:
    """把這一天的榜單（前 LOG_TOP 名）記進 log_；同一天重跑就覆蓋；只留最近 LOG_KEEP_DAYS 天。"""
    days = dict(log_.get("days", {}))
    days[day] = [{"code": str(r["代號"]), "score": float(r["分數"])} for r in table.head(LOG_TOP).to_dict("records")]
    for d in sorted(days)[:-LOG_KEEP_DAYS]:
        days.pop(d)
    return {"days": days}


def _fwd(df: pd.DataFrame, pos: int, h: int) -> float | None:
    """第 pos 根收盤出訊號 → 隔天開盤（pos+1）進、第 pos+h 根收盤出的報酬；資料不夠回 None。"""
    if pos + h >= len(df):
        return None
    o, c = float(df["open"].iloc[pos + 1]), float(df["close"].iloc[pos + h])
    return c / o - 1 if o and not math.isnan(o) and not math.isnan(c) else None


def forward_summary(log_: dict, data: dict[str, pd.DataFrame], horizons=(1, 5, 10), top: int = 10) -> list[dict]:
    """榜單前 top 名之後的實際表現（放空的角度：報酬越負越好）。每個 horizon 一列：
    樣本數、平均報酬、同期全體平均（每一筆榜單各配它那天的全體平均）、超額（＝平均報酬 − 同期全體平均）、比全體弱的比例。
    進場價＝出訊號隔天開盤，出場＝第 h 個交易日收盤（和回測、模擬帳的成交方式一致）；同一天的全體平均用同一個算法。"""
    cal = {code: {t: n for n, t in enumerate(norm_index(df.index))} for code, df in data.items() if df is not None and len(df)}
    out = []
    for h in horizons:
        picks, excess, uni, hits = [], [], [], 0                  # uni＝每一筆榜單那天的全體平均
        for day, rows in sorted(log_.get("days", {}).items()):
            t = pd.Timestamp(day)
            rets = {}
            for code, pos in ((c, m[t]) for c, m in cal.items() if t in m):
                r = _fwd(data[code], pos, h)
                if r is not None:
                    rets[code] = r
            if not rets:
                continue
            um = sum(rets.values()) / len(rets)
            for row in rows[:top]:
                r = rets.get(str(row["code"]))
                if r is not None:
                    picks.append(r)
                    uni.append(um)
                    excess.append(r - um)
                    hits += r < um
        if picks:
            out.append({"天數": h, "樣本": len(picks), "平均報酬%": round(100 * sum(picks) / len(picks), 2),
                        "同期全體平均%": round(100 * sum(uni) / len(uni), 2),
                        "超額%": round(100 * sum(excess) / len(excess), 2), "比全體弱的比例%": round(100 * hits / len(picks), 1)})
    return out


# ---------------------------------------------------------------- 盤後報告的一節

# 價量部分的雲端回測結果（research/weakness_backtest_5y.md、…_2y.md；analysis/weakness_backtest.py）。重跑回測、數字變了要一起改。
BACKTEST_NOTE = ("價量部分的回測（2026-12-24，5 年、250 檔、1,140 個交易日）：分數 ≥ 5 的前 5～10 名，之後 5～20 個交易日"
                 "**沒有可靠地比同期全體弱**（超額報酬的 t 值絕對值都小於 1.5）；放空只在大盤空頭時做，而空頭那 287 天，"
                 "分數高的並沒有更弱（超額 −0.05%～+0.28%、比全體弱的比例 51%～55%）。所以目前只當觀察名單，不當放空依據。")

SCORE_RULE = ("跌破前 20 日低 +3｜收 20 日線下 +1｜收 60 日線下 +1｜20 日線在 60 日線下且向下 +1｜下跌放量 min(量比,5)×2｜"
              "近 5 日比大盤弱 5 個百分點以上 +2｜法人賣超每 5 億 +1（買超扣分，−3～+6）｜利空新聞（價量沒確認打折，最多 6）｜族群放量下跌 +2；"
              "當天上漲打五折")


def section_markdown(table: pd.DataFrame, fwd: list[dict], asof, n_scored: int, md_table, top: int, min_score: float) -> str:
    """報告「弱勢標的（試行）」一節。md_table＝報告用的表格函式（df, 列數上限）→ 文字。"""
    lines = ["\n## 9. 弱勢標的（試行：只列名單，不推播、不影響任何下單）\n",
             f"_資料日 {pd.Timestamp(asof):%Y-%m-%d}｜評了 {n_scored} 檔有股票期貨的標的，分數 ≥ {min_score:g} 的前 {top} 名。"
             f"分數越高越弱，**這是新規則，還沒有足夠驗證，不要直接照著做**。{BACKTEST_NOTE}"
             f"回測細節在 research/weakness_backtest_*.md；法人賣超、利空新聞、族群放量下跌沒有歷史資料可回測，"
             f"只能從開始那天起逐日記錄、之後用實際走勢對照（下方「前瞻追蹤」）。\n評分：{SCORE_RULE}。_\n"]
    lines.append(md_table(table, top) + "\n" if not table.empty else f"_今天沒有分數 ≥ {min_score:g} 的標的。_\n")
    lines.append("\n### 前瞻追蹤（榜單前 10 名之後的實際表現）\n")
    if fwd:
        lines.append("_進場＝出現在榜單隔天開盤，出場＝第 N 個交易日收盤；『超額』＝榜單平均 − 同一天全體有股期標的的平均（**放空要的是超額為負**、"
                     "『比全體弱』高於 50%）。沒扣成本，樣本少時差異多半只是雜訊。_\n")
        lines.append(md_table(pd.DataFrame(fwd), 10) + "\n")
    else:
        lines.append("_榜單才剛開始記錄，還沒有走完 1 個交易日的資料；累積幾週後這裡會出現各持有天數的實際表現。_\n")
    return "\n".join(lines)
