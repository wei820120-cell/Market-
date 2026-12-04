"""逆勢上漲／強於大盤的個股：第一時間找出原因（2026-12-02 使用者：逆勢上漲都要去找背後原因，是資金流入？國外新聞？還是公司出了什麼資訊）。

背景
- 系統原本只有兩個相關功能：盤後「大跌日逆勢榜」（加權指數跌幅 ≥ 2% 才出現，只列名單與營收類型，沒有原因）、
  盤中「🚀 大漲 7%」警示（只有漲幅，沒有原因）。強勢股為什麼漲，要使用者自己去查。
- 股癌自己的流程也是：九點半看成交值大的族群，有族群性就趕快問故事與題材（EP558）；EP717～719 他講低軌衛星、資安，
  都是先看盤面哪裡強、再找背後的新聞（NVIDIA Space Computing、FCC 批准 SpaceX…）。

做法
1. 挑人（pick）：漲幅 ≥ min_pct、相對大盤多漲 ≥ min_rel 個百分點（或漲停）、成交金額夠大。大盤跌幅 ≥ counter_idx 而個股收紅＝「逆勢」，
   漲停＝「漲停」，其餘＝「強於大盤」。每天不論大盤漲跌都做（不只大跌日）。
2. 找原因（explain），依序看、有的都列出來：
   公司公告（公開資訊觀測站重訊，略過背書保證這類例行公告）→ 個股新聞（標題點名這家公司；英文標題標「國外新聞」）→
   族群（成員有幾檔一起漲、資金流入、今天的重大事件、和族群關鍵字有關的新聞）→ 研究庫（以前研究過這個題材）→ 法人買超 →
   以上都沒有才主動搜尋（Google 新聞，用公司名；每輪最多 max_search 次）。
   只有「族群資金」、「法人」、「研究庫」沒有具體消息的，標「有線索、原因待查」。
3. 原因不明或只有線索 → 排入研究佇列，觸發文字寫明要查：國外新聞（美股、客戶、產品）、公司公告與法說、族群輪動、同業上下游。
4. 只列名單、只標原因與證據，不影響選股分數（要不要加分，先回測）。
5. 推到新聞機器人（settings outperform.push_to）：原因裡有新聞標題與連結，選股機器人只放選股名單與提醒，不放新聞。
"""
from __future__ import annotations

import re
from typing import Callable

from .. import config

DEFAULTS = {"enabled": True, "start": "09:20", "every_min": 5, "min_pct": 3.0, "min_rel": 4.0, "counter_idx": -0.3, "limit_up": 9.4,
            "min_value": 3e8, "top": 8, "max_per_day": 24, "max_search": 3, "queue_max_per_day": 3, "news_hours": 30, "daily_top": 12,
            "push_to": "news"}
CJK = re.compile(r"[㐀-鿿]")
KIND_RANK = {"逆勢": 0, "漲停": 1, "強於大盤": 2}
EXPLAINED = ("公司公告", "個股新聞", "國外新聞", "族群事件", "搜尋")     # 這幾種是具體消息；其餘只是線索
CLUES = ("族群資金", "法人", "研究庫")


def settings() -> dict:
    return {**DEFAULTS, **{k: v for k, v in ((config.settings().get("outperform") or {}).items()) if v is not None}}


def push_channel(cfg: dict | None = None) -> str:
    """原因裡有新聞標題與連結，不放選股機器人（使用者 2026-12-03：選股組不要放新聞，會很亂）；預設推新聞機器人，設定 push_to 可改。"""
    return str((cfg or settings()).get("push_to") or DEFAULTS["push_to"])


def _common_stock(code: str) -> bool:
    return len(code) == 4 and code.isdigit() and not code.startswith("0")


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


# ---------------------------------------------------------------- 挑人

def pick(rows, idx_pct, cfg: dict | None = None, frac: float = 1.0) -> list[dict]:
    """rows＝[{code, name, pct, value〔元〕, ratio?, themes?}]；frac＝盤中已經過的成交量比例（盤後用 1）：成交金額門檻跟著縮。
    回傳挑中的個股：{code, name, pct, rel, value, ratio, kind, themes}，逆勢優先，其次漲停，再依相對強度、成交金額排。"""
    cfg = cfg or settings()
    idx = _num(idx_pct)
    base = idx if idx is not None else 0.0
    floor = float(cfg["min_value"]) * max(float(frac), 0.1)
    out = []
    for r in rows:
        code = str(r.get("code", ""))
        pct, value = _num(r.get("pct")), _num(r.get("value"))
        if not _common_stock(code) or pct is None or value is None or value < floor or pct < float(cfg["min_pct"]):
            continue
        rel = pct - base
        limit_up = pct >= float(cfg["limit_up"])
        if not (rel >= float(cfg["min_rel"]) or limit_up):
            continue
        kind = "漲停" if limit_up else ("逆勢" if idx is not None and idx <= float(cfg["counter_idx"]) else "強於大盤")
        if limit_up and idx is not None and idx <= float(cfg["counter_idx"]):
            kind = "逆勢"                                  # 大盤下跌、個股漲停：逆勢的程度最重
        out.append({"code": code, "name": r.get("name") or code, "pct": round(pct, 2), "rel": round(rel, 2), "value": value,
                    "ratio": _num(r.get("ratio")), "kind": kind, "limit_up": limit_up, "themes": list(r.get("themes") or [])})
    out.sort(key=lambda c: (KIND_RANK[c["kind"]], -c["rel"], -c["value"]))
    return out[: int(cfg["top"])]


# ---------------------------------------------------------------- 找原因

def routine_mops(title: str, patterns: list[str] | None) -> bool:
    """例行重訊（背書保證、資金貸與、代子公司公告…）不是漲價、擴產那種「事件」，不當成原因。"""
    subject = (title or "").split("：", 1)[-1]
    return any(re.search(p, subject) for p in (patterns or []))


def _short(text: str, n: int = 60) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _src(item: dict) -> str:
    s = re.sub(r"^Google新聞\[.*?\]$", "Google新聞", str(item.get("source") or ""))
    return f"（{s}）" if s and not s.startswith("MOPS") else ""


def explain(c: dict, ctx: dict, cfg: dict | None = None) -> dict:
    """c＝pick 的一筆；ctx 的欄位（都可省略）：
      mops {代號: [{title, summary, url}]}、news {代號: [{title, url, source, score?}]}、themes {代號: [族群]}、
      theme_flow {族群: {n_up, n, pace, pct, verdict}}、events {族群: [事件名稱]}、theme_news {族群: [{title, url, source}]}、
      studied {代號: {topic, date, one_line}}、inst {代號: 買超億元}、skip_mops [正規表示式]、
      search 函式（c → [{title, url, source}]；沒有或回空就當搜不到；呼叫次數由呼叫端限制）。
    回傳 {type, explained, partial, lines, urls, foreign, searched}。"""
    cfg = cfg or settings()
    code = c["code"]
    lines: list[str] = []
    urls: list[str] = []
    types: list[str] = []
    foreign = False

    def add(t: str, line: str, url: str = "") -> None:
        if t not in types:
            types.append(t)
        lines.append(line)
        if url and url not in urls:
            urls.append(url)

    for m in [x for x in (ctx.get("mops") or {}).get(code, []) if not routine_mops(x.get("title", ""), ctx.get("skip_mops"))][:2]:
        add("公司公告", f"公司公告：{_short(m['title'].split('：', 1)[-1], 70)}", m.get("url", ""))
    news_items = sorted((ctx.get("news") or {}).get(code, []), key=lambda x: -(_num(x.get("score")) or 0))[:2]
    for n in news_items:
        is_foreign = not CJK.search(n.get("title", ""))
        foreign = foreign or is_foreign
        add("國外新聞" if is_foreign else "個股新聞", f"{'國外新聞' if is_foreign else '新聞'}：{_short(n['title'], 70)}{_src(n)}", n.get("url", ""))
    themes = list(c.get("themes") or (ctx.get("themes") or {}).get(code, []))
    shown = 0
    for th in sorted(themes, key=lambda t: t.startswith("研究:")):          # 策展族群優先
        fl = (ctx.get("theme_flow") or {}).get(th)
        evs = (ctx.get("events") or {}).get(th) or []
        tnews = (ctx.get("theme_news") or {}).get(th) or []
        if shown >= 2:
            break
        hot = fl and (("資金流入" in str(fl.get("verdict", ""))) or (fl.get("n_up") or 0) >= 3 or (_num(fl.get("pace")) or 0) >= 2)
        if not (hot or evs or tnews):
            continue
        shown += 1
        label = th.replace("研究:", "")[:16]
        if hot:
            extra = f"、量能步調 {fl['pace']:.1f} 倍" if _num(fl.get("pace")) else ""
            add("族群資金", f"族群【{label}】資金流入：{fl.get('n_up', '?')}/{fl.get('n', '?')} 檔上漲{extra}")
        for e in evs[:2]:
            add("族群事件", f"族群【{label}】今天的事件：{_short(e, 50)}")
        for n in tnews[:2]:
            is_foreign = not CJK.search(n.get("title", ""))
            foreign = foreign or is_foreign
            add("族群事件", f"族群【{label}】{'國外新聞' if is_foreign else '新聞'}：{_short(n['title'], 60)}{_src(n)}", n.get("url", ""))
    st = (ctx.get("studied") or {}).get(code)
    if st:
        add("研究庫", f"研究庫：《{_short(st.get('topic', ''), 24)}》{st.get('date', '')}" + (f"｜{_short(st['one_line'], 50)}" if st.get("one_line") else ""))
    inst = _num((ctx.get("inst") or {}).get(code))
    if inst is not None and inst >= 1:
        add("法人", f"外資＋投信買超 {inst:.1f} 億")
    searched = False
    if not any(t in EXPLAINED for t in types) and callable(ctx.get("search")):
        found = ctx["search"](c) or []
        searched = True
        for n in found[:2]:
            is_foreign = not CJK.search(n.get("title", ""))
            foreign = foreign or is_foreign
            add("搜尋", f"搜尋到{'（國外）' if is_foreign else ''}：{_short(n['title'], 70)}{_src(n)}", n.get("url", ""))
    primary = next((t for t in EXPLAINED + CLUES if t in types), "不明")
    if primary == "個股新聞" and foreign and "國外新聞" in types:
        primary = "國外新聞"
    return {"type": primary, "explained": primary in EXPLAINED, "partial": primary in CLUES, "lines": lines, "urls": urls,
            "foreign": foreign, "searched": searched}


# ---------------------------------------------------------------- 文字

def _label(r: dict) -> str:
    return {"公司公告": "公司公告", "個股新聞": "新聞", "國外新聞": "國外新聞", "族群事件": "族群事件", "搜尋": "搜尋到",
            "族群資金": "有線索・原因待查", "法人": "有線索・原因待查", "研究庫": "有線索・原因待查", "不明": "原因待查"}[r["type"]]


def message(items: list[tuple[dict, dict]], idx_pct, now, title: str | None = None, fut: dict | None = None,
            queued: set[str] | None = None) -> str:
    """items＝[(pick 的一筆, explain 的結果)]。fut＝{代號: 股票期貨文字}；queued＝已排入研究的代號。"""
    idx = _num(idx_pct)
    head = title or f"🔎 {now:%H:%M} 強勢股找原因" + (f"（加權 {idx:+.2f}%）" if idx is not None else "")
    lines = [head]
    for c, r in items:
        ratio = f" 量{c['ratio']:.1f}倍" if c.get("ratio") else ""
        tag = f"｜{c['kind']}" if c["kind"] != "強於大盤" else ""
        f = (fut or {}).get(c["code"])
        lines.append(f"・{c['code']} {c['name']} {c['pct']:+.2f}%（相對大盤 {c['rel']:+.1f}pp）{ratio} 成交 {c['value'] / 1e8:.1f} 億{tag}"
                     + (f"｜股期 {f}" if f and f not in ("無", "未知") else ""))
        shown = r["lines"][:3] or []
        lines.append(f"   【{_label(r)}】" + (shown[0] if shown else "沒有查到公告、新聞或族群消息"))
        lines += [f"   {x}" for x in shown[1:]]
        if r["urls"]:
            lines.append(f"   {r['urls'][0]}")
        if not r["explained"] and queued and c["code"] in queued:
            lines.append("   → 已排入研究，研究員會查國外新聞、公司公告與族群輪動")
    lines.append("只列名單與原因，不是買進建議，也不影響選股分數。")
    return "\n".join(lines)


def trigger_text(c: dict, r: dict, idx_pct, today: str) -> str:
    """排入研究佇列的觸發文字：寫明要查什麼、已經查到什麼。"""
    idx = _num(idx_pct)
    head = f"{today} 逆勢強勢找原因：{c['code']} {c['name']} {c['pct']:+.2f}%" + (
        f"（加權 {idx:+.2f}%，相對 {c['rel']:+.1f}pp）" if idx is not None else "") + f"｜{c['kind']}｜成交 {c['value'] / 1e8:.1f} 億"
    got = "；".join(r["lines"][:4]) or "沒有查到公告、新聞或族群消息"
    ask = ("請查：①國外新聞（美股同業、客戶、產品、法規；英文來源要附連結）②公司公告與法說、營收、處置／注意狀態 "
           "③族群資金輪動（同族群誰先動、是不是資金換位）④上下游與同業。結論要寫：原因是什麼、證據等級（官方公告／媒體報導／傳聞）、能不能持續。")
    return f"{head}\n已查到：{got}\n{ask}"


def to_rows(day, themes_of: dict | None = None, ratio: dict | None = None) -> list[dict]:
    """全市場日行情 DataFrame（code、name、pct、value）→ pick 用的列。"""
    rows = []
    if day is None or getattr(day, "empty", True):
        return rows
    for r in day.itertuples():
        code = str(r.code)
        rows.append({"code": code, "name": getattr(r, "name", "") or code, "pct": getattr(r, "pct", None), "value": getattr(r, "value", None),
                     "ratio": (ratio or {}).get(code), "themes": (themes_of or {}).get(code, [])})
    return rows


SearchFn = Callable[[dict], list]
