"""成交明細（2026-12-24 使用者：交給你下單並記錄，到時候我要看明細）：模擬帳逐筆列出每一次成交與損益。

給誰看：模擬帳 B（50 萬）與 AI 模擬帳（trade_ai 開著才有）。機器人只提醒、不下單，這裡的「下單」是模擬帳依規則在開盤、停損價、+2R 目標價成交。
資料來源：帳戶檔（paper.load）的 closed／positions／plan。每筆持倉的 fills（paper.fill_rec）記每一次成交：進場、+2R 先出一半、最後出場，
各自的成交價、口數、手續費、期交稅、滑價；進場那筆另有 why（型態、量比、題材、計劃當時的大盤；AI 帳是 Claude 寫的理由）。
舊持倉沒有 fills（這個功能上線前進場的）就用進場價、出場價與口數補，成本標「未記錄」。

出口兩個：
  ・write(name, st, closes)：盤後結算完把完整明細寫成 state/trade/statement_<帳>.md（常駐監看會跟著 state/ 一起提交，在 GitHub 上直接看）
  ・reply(which)：進出場機器人收到「明細」（明細 AI＝AI 帳）時回的文字：總覽、持倉、等開盤的計劃、最近幾筆。
這兩個只讀帳戶檔、不改它；失敗不能影響結算（呼叫端都包了 try）。
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from ..utils import ROOT
from . import backtest as bt
from . import paper

log = logging.getLogger(__name__)

DIR = ROOT / "state" / "trade"
TITLES = {"B": "模擬帳 B", "AI": "AI 模擬帳", "S": "強勢股交易員 S"}
LAST_IN_REPLY = 6            # 「明細」指令回最近幾筆已平倉（完整的在檔案裡）
SIDE_WORD = {1: ("做多", "進場", "出場"), -1: ("放空", "放空", "回補")}


def title_of(name: str) -> str:
    return TITLES.get(name, f"模擬帳 {name}")


def path_of(name: str) -> Path:
    return DIR / f"statement_{name}.md"


def url_of(name: str) -> str:
    """明細檔在 GitHub 上的網址（沒有 GITHUB_REPOSITORY 就回本機路徑）。"""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return str(path_of(name))
    return f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/blob/main/state/trade/statement_{name}.md"


# ---------------------------------------------------------------- 整理

def _fills(x: dict, closed: bool) -> list[dict]:
    """這筆持倉的成交紀錄；舊的（沒有 fills）用進場價、出場價補，補的那幾筆成本是 None（未記錄）。"""
    fills = [dict(f) for f in (x.get("fills") or [])]
    if not any(f.get("k") == "in" for f in fills):
        fills.insert(0, {"k": "in", "d": x.get("entry_date"), "px": x.get("entry"), "q": int(x.get("qty0") or x.get("qty") or 0),
                         "fee": None, "tax": None, "slip": None})
    if closed and not any(f.get("k") == "out" for f in fills):
        half = int(x.get("qty0") or 0) - int(x.get("qty") or 0)
        if x.get("half_done") and half > 0 and not any(f.get("k") == "half" for f in fills):
            fills.append({"k": "half", "d": None, "px": None, "q": half, "fee": None, "tax": None, "slip": None})
        fills.append({"k": "out", "d": x.get("exit_date"), "px": x.get("exit"), "q": int(x.get("qty") or 0),
                      "fee": None, "tax": None, "slip": None})
    return fills


def trade(x: dict, closed: bool, close: float | None = None) -> dict:
    """持倉或已平倉紀錄 → 明細要用的欄位。close＝最新收盤價（只有持倉用，算浮動損益）。"""
    side = int(x.get("side", 1))
    fills = _fills(x, closed)
    known = all(f.get("fee") is not None for f in fills)
    fee = sum(float(f["fee"]) for f in fills if f.get("fee") is not None)
    tax = sum(float(f["tax"]) for f in fills if f.get("tax") is not None)
    slip = sum(float(f["slip"]) for f in fills if f.get("slip") is not None)
    entry, r0, mult = float(x["entry"]), float(x.get("r0") or 0), int(x["mult"])
    first = next((f for f in fills if f.get("k") == "in"), {})
    t = {"code": x["code"], "name": bt.label(x["name"], mult), "contract": x.get("contract", ""), "side": side, "setup": x.get("setup") or "",
         "why": str(first.get("why") or x.get("entry_reason") or "").strip(), "fills": fills, "entry": entry, "entry_date": x.get("entry_date"),
         "stop0": entry - side * r0 if r0 else None, "qty0": int(x.get("qty0") or x.get("qty") or 0), "days": int(x.get("days") or 0),
         "bought": int(x.get("bought") or 0),
         "fee": fee, "tax": tax, "slip": slip, "cost": fee + tax + slip, "cost_known": known, "closed": closed,
         "skipped": bool(x.get("user_skipped")), "half_done": bool(x.get("half_done"))}
    if closed:
        pnl = float(x.get("pnl") or 0)
        t.update(pnl=pnl, r=x.get("r"), reason=x.get("reason") or "", exit_date=x.get("exit_date"), exit=x.get("exit"),
                 gross=(pnl + t["cost"]) if known else None)
    else:
        qty = int(x["qty"])
        px = entry if close is None else float(close)
        u = side * (px - entry) * mult * qty + float(x.get("realized") or 0)
        t.update(qty=qty, stop=float(x["stop"]), close=px, unreal=u, has_close=close is not None,
                 r_now=(side * (px - entry) / r0) if r0 > 0 else None)
    return t


def summary(st: dict, closes: dict | None = None) -> dict:
    """帳戶總覽：權益、勝率、平均 R、多空各自成績、成本合計。closes＝{代號: 最新收盤}，有給才算持倉的浮動損益。"""
    closed = [trade(x, True) for x in st.get("closed", [])]
    opened = [trade(x, False, (closes or {}).get(x["code"])) for x in st.get("positions", [])]
    eq = float(st["equity"])
    float_pnl = sum(t["unreal"] for t in opened) if closes is not None else None
    wins = [t for t in closed if t["pnl"] > 0]
    gain, loss = sum(t["pnl"] for t in wins), -sum(t["pnl"] for t in closed if t["pnl"] < 0)

    def side_stat(s: int) -> dict:
        ts = [t for t in closed if t["side"] == s]
        rs = [float(t["r"]) for t in ts if t.get("r") is not None]
        return {"n": len(ts), "pnl": sum(t["pnl"] for t in ts), "avg_r": (sum(rs) / len(rs)) if rs else None,
                "win": (sum(t["pnl"] > 0 for t in ts) / len(ts)) if ts else None}

    rs_all = [float(t["r"]) for t in closed if t.get("r") is not None]
    return {"capital": float(st["capital"]), "equity": eq, "float": float_pnl,
            "total": eq + (float_pnl or 0.0), "n": len(closed), "wins": len(wins),
            "win_rate": (len(wins) / len(closed)) if closed else None, "avg_r": (sum(rs_all) / len(rs_all)) if rs_all else None,
            "pf": (gain / loss) if loss > 0 else None, "long": side_stat(1), "short": side_stat(-1),
            "fee": sum(t["fee"] for t in closed + opened), "tax": sum(t["tax"] for t in closed + opened),
            "slip": sum(t["slip"] for t in closed + opened), "closed": closed, "open": opened,
            "unknown_cost": any(not t["cost_known"] for t in closed + opened)}


# ---------------------------------------------------------------- 文字

def _md(d) -> str:
    d = str(d or "")
    return f"{d[5:7]}/{d[8:10]}" if len(d) >= 10 else "—"


def _px(v) -> str:
    return "—" if v is None else f"{float(v):,.2f}"


def _money(v, sign: bool = False) -> str:
    return "—" if v is None else (f"{float(v):+,.0f}" if sign else f"{float(v):,.0f}")


def _cost_text(t: dict) -> str:
    if not t["cost_known"] and not t["cost"]:
        return "成本未記錄"
    parts = f"手續費 {t['fee']:,.0f}／期交稅 {t['tax']:,.0f}／滑價 {t['slip']:,.0f}"
    return f"成本 {t['cost']:,.0f}（{parts}）" + ("，部分成交未記錄" if not t["cost_known"] else "")


def _fill_line(t: dict, f: dict) -> str:
    side_word, in_word, out_word = SIDE_WORD[t["side"]]
    kind = f.get("k")
    if kind == "in":
        label = in_word
    elif kind == "half":
        label = "+2R 先" + ("補" if t["side"] < 0 else "出") + "一半"
    elif kind == "add":
        label = "補碼"
    else:
        label = out_word + (f"（{t['reason']}）" if t.get("reason") else "")
    c = None if f.get("fee") is None else float(f["fee"]) + float(f.get("tax") or 0) + float(f.get("slip") or 0)
    return f"{label} {_md(f.get('d'))} @{_px(f.get('px'))} ×{f.get('q')}口" + (f"｜成本 {c:,.0f}" if c is not None else "")


def trade_text(t: dict, no: int | None = None, md: bool = False) -> str:
    """一筆交易的明細（已平倉或持倉）。"""
    side_word = SIDE_WORD[t["side"]][0]
    if t["closed"]:
        mark = "✅" if t["pnl"] > 0 else "🔻"
    else:
        mark = "📌"
    lots = f"{t['bought']} 口（計劃滿額 {t['qty0']}）" if t.get("bought") and t["bought"] != t["qty0"] else f"{t['qty0']} 口"   # 強勢股交易員分批進場：顯示實際買進的
    head = (f"{no}. " if no else "") + f"{mark} {t['name']}（{t['code']}）{side_word}｜{t['setup'] or '—'}｜{t['contract']} {lots}"
    if t["skipped"]:
        head += "｜⏭ 你沒進場（AI 帳照記）"
    lines = [("### " if md else "") + head]
    bullet = "- " if md else "　"
    if t["why"]:
        lines.append(f"{bullet}理由：{t['why']}")
    lines += [bullet + _fill_line(t, f) for f in t["fills"]]
    if t["stop0"] is not None:
        lines.append(f"{bullet}原停損 {_px(t['stop0'])}（進場價{'上' if t['side'] < 0 else '下'}方 {abs(t['entry'] - t['stop0']):,.2f}）")
    if t["closed"]:
        r = "—" if t.get("r") is None else f"{float(t['r']):+.1f}R"
        gross = "" if t["gross"] is None else f"｜毛損益 {t['gross']:+,.0f}"
        lines.append(f"{bullet}損益 {t['pnl']:+,.0f}（{r}）{gross}｜{_cost_text(t)}｜持有 {t['days']} 天")
    else:
        now = (f"現價 {_px(t['close'])}｜浮動 {t['unreal']:+,.0f}" + ("" if t["r_now"] is None else f"（{t['r_now']:+.1f}R）")
               if t["has_close"] else "浮動損益見盤後報告")
        lines.append(f"{bullet}持倉 {t['qty']} 口｜{now}｜停損{'（上方）' if t['side'] < 0 else ''} {_px(t['stop'])}"
                     + ("，已移到成本" if t["half_done"] else "") + f"｜第 {t['days']} 天｜{_cost_text(t)}")
    return "\n".join(lines)


def _side_line(label: str, s: dict) -> str:
    if not s["n"]:
        return f"{label}：0 筆"
    r = "" if s["avg_r"] is None else f"，平均 {s['avg_r']:+.2f}R"
    return f"{label}：{s['n']} 筆 {s['pnl']:+,.0f}{r}，勝率 {s['win']:.0%}"


def _plan_lines(st: dict) -> list[str]:
    rows = [c for c in st.get("plan", []) if not c.get("user_skipped") and c.get("qty")]
    if not rows:
        return []
    out = ["", "【等開盤的計劃（模擬委託，還沒成交）】"]
    for c in rows:
        act = "放空" if c.get("side", 1) < 0 else "做多"
        stop = c.get("stop_est")
        out.append(f"・{c['code']} {bt.label(c['name'], c['mult'])} {act}｜{c.get('setup') or '—'}｜{c['contract']} {c['qty']} 口"
                   f"｜參考價 {_px(c.get('close') or c.get('ref'))}｜停損約 {_px(stop)}｜最大虧損約 {_money(c.get('risk_est'))}"
                   + (f"｜{c['reason']}" if c.get("reason") else ""))
    return out


def render(st: dict, name: str, closes: dict | None = None, last: int | None = None, md: bool = False) -> str:
    """完整明細。last＝只列最近幾筆已平倉（None＝全部）；md＝檔案用的 Markdown 版型。"""
    sm = summary(st, closes)
    start, upto = st.get("start") or "—", st.get("last_date") or "—"
    h = "## " if md else ""
    lines = [f"{'# ' if md else ''}📒 成交明細｜{title_of(name)}｜{start} ～ {upto}"]
    ret = sm["total"] / sm["capital"] - 1 if sm["capital"] else 0.0
    eq_label = "權益" if sm["float"] is not None else "權益（只含已實現）"
    lines.append(f"{eq_label} {sm['total']:,.0f}（{ret:+.1%}）｜已實現 {sm['equity']:,.0f}｜起始 {sm['capital']:,.0f}"
                 + ("" if sm["float"] is None else f"｜持倉浮動 {sm['float']:+,.0f}"))
    if sm["n"]:
        pf = "—" if sm["pf"] is None else f"{sm['pf']:.2f}"
        ar = "—" if sm["avg_r"] is None else f"{sm['avg_r']:+.2f}R"
        lines.append(f"已平倉 {sm['n']} 筆（賺 {sm['wins']}／賠 {sm['n'] - sm['wins']}，勝率 {sm['win_rate']:.0%}）｜平均 {ar}｜獲利因子 {pf}")
        lines.append(_side_line("做多", sm["long"]))
        lines.append(_side_line("放空", sm["short"]))
    else:
        lines.append("還沒有平倉的交易")
    total_cost = sm["fee"] + sm["tax"] + sm["slip"]
    lines.append(f"成本合計 {total_cost:,.0f}（手續費 {sm['fee']:,.0f}／期交稅 {sm['tax']:,.0f}／滑價 {sm['slip']:,.0f}）"
                 + ("，有些舊成交沒記成本" if sm["unknown_cost"] else ""))
    if sm["open"]:
        lines += ["", f"{h}【持倉】"]
        for t in sm["open"]:
            lines.append(trade_text(t, None, md))
    lines += _plan_lines(st)
    closed = sm["closed"]
    shown = closed if last is None else closed[-last:]
    if shown:
        more = "" if last is None or len(shown) >= len(closed) else f"，最近 {len(shown)} 筆；完整的在明細檔"
        lines += ["", f"{h}【已平倉（新的在前{more}）】"]
        base = len(closed) - len(shown)
        for i, t in reversed(list(enumerate(shown))):
            lines.append(trade_text(t, base + i + 1, md))
    lines += ["", "※ 模擬成交：依日 K 的開盤價、停損價、+2R 目標價成交（跳空用開盤價），實際以期貨成交為準；機器人只提醒、不會下單。"]
    return "\n".join(lines)


# ---------------------------------------------------------------- 出口

def closes_of(st: dict, day, prepped: dict) -> dict:
    """持倉最新收盤價 {代號: 價}（拿不到的略過）。"""
    out = {}
    for x in st.get("positions", []):
        d = prepped.get(x["code"])
        if d is not None and day in d.index:
            out[x["code"]] = float(d.loc[day, "close"])
    return out


def write(name: str, st: dict, closes: dict | None = None, path: Path | None = None) -> Path:
    """盤後把完整明細寫成檔案（Markdown）。"""
    path = path or path_of(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(st, name, closes, None, md=True) + "\n", encoding="utf-8")
    return path


def reply(which: str | None = None, loader=None, ai_on: bool = False) -> str:
    """「明細」指令的回覆。which＝B／AI／全部（沒給：B；AI 判斷開著就 B 加 AI）。"""
    loader = loader or paper.load
    w = (which or "").strip().upper()
    names = ["B", "AI", "S"] if w in ("ALL", "全部") else (["AI"] if w == "AI" else (["S"] if w == "S" else (["B"] if w in ("B", "模擬") or not ai_on else ["B", "AI"])))
    parts = []
    for n in names:
        try:
            st = loader(n)
        except Exception as e:  # noqa: BLE001
            log.warning("讀 %s 帳失敗：%s", n, e)
            parts.append(f"{title_of(n)}：讀不到帳戶檔")
            continue
        if n == "AI" and not st.get("closed") and not st.get("positions") and not st.get("plan"):
            parts.append("AI 模擬帳：還沒有任何成交（AI 進出場判斷沒開，或還沒有進場）")
            continue
        if n == "S" and not st.get("closed") and not st.get("positions") and not st.get("plan") and not st.get("last_date"):
            parts.append("強勢股交易員 S：還沒有開始（trade_strong 沒開，或還沒結算過）")
            continue
        parts.append(render(st, n, None, LAST_IN_REPLY) + f"\n🔗 完整明細：{url_of(n)}")
    return "\n\n".join(parts)
