"""每天賺賠逐筆檢討（2026-12-10 使用者：每天賺賠都要細細檢討）。

盤後報告附一段「今日賺賠檢討」。數字全部由程式算（可驗證、不靠猜）；Claude 的文字檢討另外由盤後工作階段寫
（ai_judge 的決策檔 review 欄，隔天盤前結論開頭附上）。這個模組只讀、不下單：
  今天平倉的每一筆：進出場價、口數、損益（已扣費用）、R、出場原因、持有天數、持有期間最高／最深（R）、抓到幾成漲幅、有沒有照計劃；
  持倉：今天賺賠、浮動損益、離停損與 +2R 還有多遠；
  當日合計（和前一個交易日的快照比）、累計成績（勝率、平均賺／賠 R、期望值、獲利因子、最大回落、各出場原因的合計）。
實單與 AI 模擬帳分開算。每日快照存 state/trade/review_log.json：只有常駐監看（watch.yml）盤後那一步會寫（單一寫入者）。

「今天平倉」＝上次檢討之後才平倉、還沒列過的：盤後之後才回報的賣出（exit_date 是回報那天），隔天的檢討照樣會列到，不會漏掉也不會重複。
"""
from __future__ import annotations

import json
import logging
import math

import pandas as pd

from .. import config
from ..utils import ROOT
from . import backtest as bt
from . import paper

log = logging.getLogger(__name__)

LOG_PATH = ROOT / "state" / "trade" / "review_log.json"
KEEP_SNAPSHOTS = 400
DEFAULTS = {"enabled": True, "max_rows": 6}
ACCOUNTS = (("real", "實單"), ("ai", "AI 模擬帳（試行）"))
REASON_NOTE = {
    "停損": "碰到停損",
    "保本出場": "保本出場（+2R 先出一半、停損移到成本後被碰到）",
    "跌破20日線": "收盤跌破 20 日線，隔天開盤出場",
    "時間停損": "10 天沒到 +1R，時間停損",
    "停利": "到 +2R 停利",
    "自行出場": "自行出場（不是停損價、也沒到 +2R）",
}


# ---------------------------------------------------------------- 設定

def settings() -> dict:
    over = config.settings().get("trade_review") or {}
    out = dict(DEFAULTS)
    for k, v in DEFAULTS.items():
        if over.get(k) is None:
            continue
        out[k] = bool(over[k]) if isinstance(v, bool) else type(v)(over[k])
    return out


def enabled() -> bool:
    return bool(settings()["enabled"])


def _n(x, nd: int = 2):
    """JSON 友善的數字：NaN／無限大／缺值一律 None。"""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if math.isfinite(v) else None


# ---------------------------------------------------------------- 單筆

def exit_reason(x: dict, p: bt.Params) -> str:
    """出場原因。模擬帳（B、AI）結算時有記；實單只有成交價，只能用價位推斷：
    停損價附近或更差＝停損；已出過一半、出在成本附近＝保本；到 +2R＝停利；其他＝自行出場。"""
    if x.get("reason"):
        return str(x["reason"])
    try:
        entry, r0, ex = float(x["entry"]), float(x["r0"]), float(x["exit"])
    except (KeyError, TypeError, ValueError):
        return "出場"
    if r0 <= 0:
        return "出場"
    if ex <= entry - r0 + 0.1 * r0:
        return "停損"
    if x.get("half_done") and abs(ex - entry) <= 0.15 * r0:
        return "保本出場"
    if ex >= entry + p.take_r * r0 * 0.95:
        return "停利"
    return "自行出場"


def r_multiple(x: dict) -> float | None:
    """這一筆賺賠幾 R（損益 ÷ 原始風險 × 原始口數）。模擬帳平倉時已算好；實單用損益回推（要有原始口數）。"""
    if x.get("r") is not None:
        return _n(x["r"])
    try:
        qty0, r0 = int(x.get("qty0") or 0), float(x.get("r0") or 0)
        if qty0 > 0 and r0 > 0 and x.get("pnl") is not None:
            return _n(float(x["pnl"]) / (r0 * x["mult"] * qty0))
    except (TypeError, ValueError, KeyError):
        pass
    return None


def _segment(d: pd.DataFrame | None, start, end) -> pd.DataFrame | None:
    """進場日～出場日（含）的日 K。沒有資料或日期不對回 None。"""
    if d is None or not len(d) or not start or not end:
        return None
    try:
        seg = d.loc[pd.Timestamp(start):pd.Timestamp(end)]
    except (KeyError, TypeError, ValueError):
        return None
    return seg if len(seg) else None


def closed_row(x: dict, d: pd.DataFrame | None, p: bt.Params, src: str) -> dict:
    """一筆平倉的檢討資料。d＝這檔的日 K（要有 high／low）；沒有就只給價格、損益與原因，不給最高／最深。"""
    entry, r0, mult = float(x["entry"]), float(x["r0"]), x["mult"]
    side = int(x.get("side", 1))          # 1＝做多（實單、舊的紀錄都沒有這個欄位）、-1＝放空（AI 帳的空單）
    qty0 = int(x.get("qty0") or 0) or None
    stop0 = entry - side * r0
    reason = exit_reason(x, p)
    ex = _n(x.get("exit"), 4)
    pnl = _n(x.get("pnl"), 0)
    row = {"src": src, "code": x["code"], "name": x["name"], "label": bt.label(x["name"], mult), "contract": x["contract"],
           "setup": x.get("setup") or "", "qty": qty0, "entry_date": x.get("entry_date"), "entry": _n(entry, 4),
           "exit_date": x.get("exit_date"), "exit": ex, "pnl": pnl, "r": r_multiple(x), "reason": reason,
           "half_done": bool(x.get("half_done")), "stop0": _n(stop0, 4), "target": _n(entry + side * p.take_r * r0, 4),
           "days": x.get("days"), "counter": bool(x.get("counter")), "skipped": bool(x.get("user_skipped")),
           "entry_reason": str(x.get("entry_reason") or "")[:120], "flags": [], **({"side": -1} if side < 0 else {})}
    flags = row["flags"]
    seg = _segment(d, x.get("entry_date"), x.get("exit_date"))
    if seg is not None and r0 > 0:
        hi, lo = float(seg["high"].max()), float(seg["low"].min())
        fav = hi - entry if side > 0 else entry - lo                          # 持有期間最有利的價差（做多＝最高點漲幅、放空＝最低點跌幅）
        adv = lo - entry if side > 0 else entry - hi                          # 最不利的價差（負數）
        mfe, mae = fav / r0, adv / r0
        row.update(days=len(seg), mfe_r=_n(mfe), mae_r=_n(mae))
        if qty0 and pnl is not None and fav > 0 and mfe >= 1.0 and pnl > 0:
            cap = pnl / (mult * qty0) / fav                                   # 每口平均賺到的，佔持有期間最有利價差的幾成
            if cap <= 1.05:                                                   # 超過 100% 代表回報的價位在當天 K 棒範圍外（打錯價）：不顯示，免得誤導
                row["capture"] = _n(min(cap, 1.0), 2)
        if src == "real" and not row["half_done"]:
            hit = seg.iloc[1:-1]                                              # 進場日（可能早於成交）與出場日（可能就是出場那天）不算
            hit = hit[hit["low"] <= stop0]
            if len(hit):
                first = hit.index[0]
                flags.append(f"{first:%m/%d} 盤中就碰到停損價 {stop0:,.2f}（最低 {float(hit.loc[first, 'low']):,.2f}），"
                             f"到 {str(x.get('exit_date'))[5:].replace('-', '/')} 才出場，停損沒有照計劃執行")
    if ex is not None and r0 > 0:
        ref = {"停損": stop0, "保本出場": entry}.get(reason)
        if ref is not None and side * (ex - ref) / r0 < -0.15:
            flags.append(f"出場價 {ex:,.2f} 比{'停損價' if reason == '停損' else '成本'} {ref:,.2f} 差 {side * (ex - ref) / r0:+.1f}R（跳空或成交滑價）")
        if src == "real" and reason == "自行出場" and pnl is not None and pnl < 0 and ex > stop0 + 0.1 * r0:
            flags.append(f"還沒碰到停損價 {stop0:,.2f} 就先出場（提早認賠）")
    return row


def open_row(x: dict, d: pd.DataFrame | None, day: pd.Timestamp, p: bt.Params, src: str) -> dict:
    """一筆持倉的檢討資料：今天賺賠（昨天收盤到今天收盤；今天才進場的從成本算）、浮動損益、離停損與 +2R 多遠。"""
    entry, r0, mult, qty = float(x["entry"]), float(x["r0"]), x["mult"], int(x["qty"])
    side = int(x.get("side", 1))
    stop = float(x["stop"])
    target = entry + side * p.take_r * r0
    close = prev = None
    if d is not None and day in d.index:
        close = float(d.loc[day, "close"])
        i = d.index.get_loc(day)
        if isinstance(i, int) and i > 0:
            prev = float(d["close"].iloc[i - 1])
    row = {"src": src, "code": x["code"], "name": x["name"], "label": bt.label(x["name"], mult), "contract": x["contract"],
           "setup": x.get("setup") or "", "qty": qty, "entry_date": x.get("entry_date"), "entry": _n(entry, 4), "stop": _n(stop, 4),
           "target": _n(target, 4), "close": _n(close, 4), "days": x.get("days"), "half_done": bool(x.get("half_done")),
           "counter": bool(x.get("counter")), "skipped": bool(x.get("user_skipped")),
           "entry_reason": str(x.get("entry_reason") or "")[:120], **({"side": -1} if side < 0 else {})}
    if close is not None:
        held_before = str(x.get("entry_date") or "") < f"{day:%Y-%m-%d}"
        ref = prev if (held_before and prev is not None) else entry
        row["today_pnl"] = _n(side * (close - ref) * mult * qty, 0)
        row["unreal"] = _n(side * (close - entry) * mult * qty, 0)
        if r0 > 0:
            row["r_now"] = _n(side * (close - entry) / r0)
            row["to_stop_r"] = _n(side * (close - stop) / r0)
            row["to_target_r"] = None if row["half_done"] else _n(side * (target - close) / r0)
    return row


# ---------------------------------------------------------------- 累計成績

def stats(rows: list[dict]) -> dict:
    """累計成績。rows＝closed_row() 的結果（全部平倉記錄）。"""
    n = len(rows)
    if not n:
        return {"n": 0}
    pnl = [float(r["pnl"] or 0) for r in rows]
    wins = [r for r in rows if (r["pnl"] or 0) > 0]
    losses = [r for r in rows if (r["pnl"] or 0) <= 0]

    def avg(xs):
        v = [r["r"] for r in xs if r.get("r") is not None]
        return _n(sum(v) / len(v)) if v else None
    gross_win, gross_loss = sum(v for v in pnl if v > 0), -sum(v for v in pnl if v <= 0)
    by_reason: dict[str, dict] = {}
    for r, v in zip(rows, pnl):
        b = by_reason.setdefault(r["reason"], {"n": 0, "pnl": 0.0})
        b["n"] += 1
        b["pnl"] += v
    streak = 0
    for v in reversed(pnl):
        if streak == 0:
            streak = 1 if v > 0 else -1
        elif (v > 0) == (streak > 0):
            streak += 1 if streak > 0 else -1
        else:
            break
    all_r = [r["r"] for r in rows if r.get("r") is not None]
    return {"n": n, "wins": len(wins), "win_rate": _n(len(wins) / n, 3), "avg_win_r": avg(wins), "avg_loss_r": avg(losses),
            "expectancy_r": _n(sum(all_r) / len(all_r), 3) if all_r else None,
            "profit_factor": _n(gross_win / gross_loss) if gross_loss > 0 else None, "no_loss": gross_loss <= 0,
            "total_pnl": _n(sum(pnl), 0), "best": _n(max(pnl), 0), "worst": _n(min(pnl), 0), "streak": streak,
            "by_reason": {k: {"n": v["n"], "pnl": _n(v["pnl"], 0)} for k, v in sorted(by_reason.items(), key=lambda kv: -kv[1]["n"])}}


def max_drawdown(curve: list[float]) -> tuple[float, float]:
    """權益曲線的最大回落（金額、佔高點的比例），都是 ≤ 0。"""
    peak, worst, worst_pct = -math.inf, 0.0, 0.0
    for v in curve:
        peak = max(peak, v)
        dd = v - peak
        if dd < worst:
            worst, worst_pct = dd, (dd / peak if peak > 0 else 0.0)
    return worst, worst_pct


# ---------------------------------------------------------------- 帳戶

def account_total(kind: str, st: dict, closes: dict) -> tuple[float, float, float]:
    """（已實現權益, 未實現, 合計）。算法和各帳戶現有報告一致：
    實單：sell() 當下就把賣掉那部分的損益加進權益，持倉只剩「現價 − 成本」的未實現；
    模擬帳（AI）：權益在整筆平倉時才加，持倉的未實現要連同進場成本、已出一半的已實現一起算（paper.report 同樣算法）。"""
    eq = float(st.get("equity") or 0)
    floating = 0.0
    for x in st.get("positions", []):
        if x["qty"] <= 0:
            continue
        c = closes.get(x["code"])
        c = x["entry"] if c is None else c
        floating += x.get("side", 1) * (c - x["entry"]) * x["mult"] * x["qty"] + (float(x.get("realized") or 0) if kind == "ai" else 0.0)
    return eq, floating, eq + floating


def _read_log() -> dict:
    try:
        d = json.loads(LOG_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_log(d: dict) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _used(st: dict) -> bool:
    return bool(st.get("positions") or st.get("closed") or st.get("plan") or st.get("decisions"))


def _key(x: dict) -> str:
    """一筆平倉記錄的識別（快照裡記「這天列過哪幾筆」，隔天不重複列）。"""
    return f"{x.get('code')}|{x.get('entry_date')}|{x.get('exit_date')}|{x.get('exit')}|{x.get('pnl')}"


def _account(key: str, label: str, st: dict, data: dict, day: pd.Timestamp, p: bt.Params, store: dict) -> dict:
    dstr = f"{day:%Y-%m-%d}"
    closes = {}
    for x in st.get("positions", []):
        d = data.get(x["code"])
        if d is not None and day in d.index:
            closes[x["code"]] = float(d.loc[day, "close"])
    eq, floating, total = account_total(key, st, closes)
    snaps = store.setdefault(key, {})
    prev_date = max((k for k in snaps if k < dstr), default=None)
    prev = snaps.get(prev_date) if prev_date else None
    day_pnl = total - prev["total"] if prev else None
    seen = set((prev or {}).get("listed", []))
    closed = st.get("closed", [])

    def fresh(x: dict) -> bool:
        """上次檢討之後才平倉、還沒列過的。盤後之後才回報的賣出，exit_date 是回報那天（＝上次快照的日期）：要靠「列過的清單」去重，不能只比日期。"""
        ed = str(x.get("exit_date") or "")
        if ed > dstr:
            return False
        return ed == dstr if prev_date is None else (ed >= prev_date and _key(x) not in seen)
    new = [x for x in closed if fresh(x)]
    snaps[dstr] = {"equity": round(eq), "floating": round(floating), "total": round(total), "listed": [_key(x) for x in new]}
    for k in sorted(snaps)[:-KEEP_SNAPSHOTS]:
        del snaps[k]
    capital = float(st.get("capital") or p.capital)
    curve = [capital] + [snaps[k]["total"] for k in sorted(snaps)]
    dd, dd_pct = max_drawdown(curve)
    return {"key": key, "label": label, "equity": _n(eq, 0), "floating": _n(floating, 0), "total": _n(total, 0),
            "capital": _n(capital, 0), "cum": _n(total - capital, 0), "cum_pct": _n((total - capital) / capital, 4) if capital else None,
            "day_pnl": _n(day_pnl, 0), "prev_date": prev_date,
            "closed_new": [closed_row(x, data.get(x["code"]), p, key) for x in new],
            "positions": [open_row(x, data.get(x["code"]), day, p, key) for x in st.get("positions", []) if x["qty"] > 0],
            "stats": stats([closed_row(x, None, p, key) for x in closed]),
            "drawdown": {"amount": _n(dd, 0), "pct": _n(dd_pct, 4)}}


def build(day: pd.Timestamp, real_st: dict, ai_st: dict | None, data: dict, p: bt.Params | None = None) -> dict:
    """某個交易日的賺賠檢討資料；順便把當天的快照寫進 review_log.json（重跑同一天會覆蓋同一筆，不會重複）。
    data＝{代號: 日 K（要有 high／low／close）}；ai_st＝None（AI 判斷沒開）或 AI 帳還沒有任何記錄時不列 AI 那一段。"""
    p = p or paper.PARAMS
    store = _read_log()
    accounts = {}
    for key, label in ACCOUNTS:
        st = real_st if key == "real" else ai_st
        if st is None or (key == "ai" and not _used(st)):
            continue
        accounts[key] = _account(key, label, st, data, day, p, store)
    _write_log(store)
    return {"date": f"{day:%Y-%m-%d}", "accounts": accounts}


# ---------------------------------------------------------------- 文字

def _money(v) -> str:
    return "—" if v is None else f"{v:+,.0f}"


def _px(v) -> str:
    return "—" if v is None else f"{v:,.2f}"


def _md(date: str | None) -> str:
    return f"{date[5:7]}/{date[8:10]}" if date and len(date) >= 10 else "—"


def _closed_lines(r: dict) -> list[str]:
    win = (r.get("pnl") or 0) > 0
    qty = f" {r['qty']} 口" if r.get("qty") else ""
    tag = "（逆大盤）" if r.get("counter") else ""
    short = r.get("side", 1) < 0
    head = (f"{'✅' if win else '🔴'} {'回補（放空單）' if short else '平倉'} {r['label']}（{r['code']}）{r['contract']}{qty}{tag}｜"
            f"{_md(r.get('entry_date'))} @{_px(r.get('entry'))} → {_md(r.get('exit_date'))} @{_px(r.get('exit'))}"
            + (f"｜持有 {r['days']} 個交易日" if r.get("days") else ""))
    parts = [f"損益 {_money(r.get('pnl'))}" + (f"（{r['r']:+.1f}R）" if r.get("r") is not None else ""),
             REASON_NOTE.get(r["reason"], r["reason"])]
    if r.get("mfe_r") is not None:
        parts.append(f"持有期間最高 {r['mfe_r']:+.1f}R、最深 {r['mae_r']:+.1f}R")
    if r.get("capture") is not None:
        parts.append(f"抓到最高點漲幅的 {r['capture']:.0%}")
    lines = [head, "　" + "｜".join(parts)]
    if r.get("entry_reason"):
        lines.append(f"　當初進場理由：{r['entry_reason']}")
    lines += [f"　⚠️ {f}" for f in r.get("flags", [])]
    return lines


def _open_line(r: dict) -> str:
    tag = ("（逆大盤）" if r.get("counter") else "") + ("（你沒進場）" if r.get("skipped") else "")
    short = r.get("side", 1) < 0
    head = (f"📌 持倉 {r['label']}（{r['code']}）{r['contract']} {r['qty']} 口{'（空單）' if short else ''}{tag}"
            f"｜{'放空價' if short else '成本'} {_px(r.get('entry'))}")
    if r.get("close") is None:
        return head + "｜今天沒有收盤資料"
    s = (f"{head} → 收 {_px(r['close'])}｜今天 {_money(r.get('today_pnl'))}｜浮動 {_money(r.get('unreal'))}"
         + (f"（{r['r_now']:+.1f}R）" if r.get("r_now") is not None else ""))
    far = []
    if r.get("to_stop_r") is not None:
        far.append(f"離{'保本價' if r['half_done'] else '停損'} {r['to_stop_r']:.1f}R")
    if r.get("to_target_r") is not None and r["to_target_r"] > 0:
        far.append(f"離 +2R 還差 {r['to_target_r']:.1f}R")
    if far:
        s += "｜" + "、".join(far)
    return s + (f"｜第 {r['days']} 天" if r.get("days") else "") + ("｜已出一半、停損在成本" if r.get("half_done") else "")


def _stats_lines(s: dict) -> list[str]:
    if not s.get("n"):
        return []
    bits = [f"累計已平倉 {s['n']} 筆", f"勝率 {s['win_rate']:.0%}（{s['wins']}/{s['n']}）"]
    if s.get("avg_win_r") is not None:
        bits.append(f"平均賺 {s['avg_win_r']:+.1f}R")
    if s.get("avg_loss_r") is not None:
        bits.append(f"平均賠 {s['avg_loss_r']:+.1f}R")
    if s.get("expectancy_r") is not None:
        bits.append(f"期望值 {s['expectancy_r']:+.2f}R")
    bits.append("獲利因子 " + (f"{s['profit_factor']:.1f}" if s.get("profit_factor") is not None else "—（沒有虧損單）" if s.get("no_loss") else "—"))
    bits.append(f"合計 {_money(s.get('total_pnl'))}")
    if abs(s.get("streak", 0)) >= 2:
        bits.append(f"目前{'連勝' if s['streak'] > 0 else '連敗'} {abs(s['streak'])} 筆")
    lines = ["｜".join(bits)]
    if s.get("by_reason"):
        lines.append("出場原因：" + "、".join(f"{k} {v['n']} 筆（{_money(v['pnl'])}）" for k, v in list(s["by_reason"].items())[:6]))
    return lines


def account_text(a: dict, max_rows: int) -> list[str]:
    if a.get("day_pnl") is None:
        day = "今天損益：這是第一天記錄，明天起會和前一天比"
    else:
        since = a.get("prev_date")
        stale = bool(since and a.get("date") and (pd.Timestamp(a["date"]) - pd.Timestamp(since)).days > 4)   # 中間隔了連假或好幾天沒記錄
        day = f"今天 {_money(a['day_pnl'])}" + (f"（和 {_md(since)} 比）" if stale else "")
    cum = a.get("cum_pct")
    lines = [f"【{a['label']}】{day}｜含未實現權益 {a['total']:,.0f}" + (f"（累計 {a['cum']:+,.0f}，{cum:+.1%}）" if cum is not None else "")]
    rows = a["closed_new"]
    for r in rows[:max_rows]:
        lines += _closed_lines(r)
    if len(rows) > max_rows:
        lines.append(f"　另有 {len(rows) - max_rows} 筆平倉未列出")
    lines += [_open_line(r) for r in a["positions"][:max_rows]]
    if not rows and not a["positions"]:
        lines.append("今天沒有平倉、也沒有持倉")
    lines += _stats_lines(a["stats"])
    dd = a.get("drawdown") or {}
    if dd.get("amount") and dd["amount"] < 0:
        lines.append(f"最大回落 {dd['pct']:.1%}（{_money(dd['amount'])}，從歷史高點起算）")
    return lines


def text(rv: dict | None, max_rows: int | None = None) -> str:
    """盤後報告附的「今日賺賠檢討」。沒資料回空字串。"""
    if not rv or not rv.get("accounts"):
        return ""
    max_rows = max_rows or int(settings()["max_rows"])
    d = rv["date"]
    lines = [f"📊 今日賺賠檢討 {d[5:7]}/{d[8:]}"]
    for key, _ in ACCOUNTS:
        a = rv["accounts"].get(key)
        if a:
            lines += [""] + account_text({**a, "date": d}, max_rows)
    return "\n".join(lines)
