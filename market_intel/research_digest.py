"""研究日報：把研究組一天幾十份研究的個別推播，濃縮成定時彙整的幾則。

為什麼
- 每份研究完成原本會推：文字摘要 1 則＋資訊圖相簿（約 6 張圖）＋題材卡文字 1～2 則。一天發布十幾份，研究組就是上百則訊息，讀不完。

做法（設定在 config/settings.yaml 的 research.digest）
- 研究完成時只記進 state/research_digest.json，不推播。
- 每天固定幾個時間（times，台北時間）把這段時間的新研究合併成一則「研究日報」：每份 3～4 行（題材、證據狀態、一句話、受惠／受傷個股、連結），
  有台股標的的排前面、沒有台股名單的事件／背景收在後面。那段時間沒有新研究就不推。
- 想看完整圖卡：回覆研究機器人「題材 名稱」（原本就有）；想立刻看日報：回覆「日報」。
- 即時警報（供需失衡、早期訊號、量增價未漲…）每天有上限、本來就不多，不在這裡處理。
- 進出場機器人的「研究完成可卡位標的」照舊（cli._push_done_candidates）。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

from . import config, notify, research
from .utils import ROOT, TW_TZ, now_tw

log = logging.getLogger(__name__)

STATE_PATH = ROOT / "state" / "research_digest.json"
DEFAULTS = {"enabled": False, "times": ["08:05", "12:10", "17:10", "22:10"], "brief_chars": 90, "max_gain": 6, "max_hurt": 3,
            "max_neutral": 4, "max_pending": 80, "message_chars": 3600}
STATUS_ICON = {"已證實": "✅", "混合": "🟡", "傳聞": "❓"}
STATUS_RANK = {"已證實": 0, "混合": 1, "傳聞": 2}
LEGEND = "✅已證實 🟡混合 ❓傳聞　▲受惠 ▼受傷 ●中性"
HINT = "💬 回覆「題材 名稱」看圖卡與完整供應鏈；回覆「日報」立刻補發"
NO_FUTURES = ("", "無", "未知")
SEC_STOCKS, SEC_BACKGROUND = "■ 有明確受惠／受傷的台股", "■ 事件／背景（沒有明確受惠或受傷的台股）"


def settings() -> dict:
    conf = ((config.settings().get("research") or {}).get("digest") or {})
    return {**DEFAULTS, **{k: v for k, v in conf.items() if v is not None}}


def enabled() -> bool:
    return bool(settings().get("enabled"))


# ---------------------------------------------------------------- 存檔

def load() -> dict:
    try:
        d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("pending"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"pending": []}


def save(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- 一句話

_OPEN, _CLOSE = "（(【[「『", "）)】]」』"


def brief(text: str, n: int = 90) -> str:
    """一句話：取第一個完整句子（括號裡的句點、分號不算），太長就在 n 字內最後一個頂層逗號切掉，再不行就硬切（不留半個括號）。"""
    t = re.sub(r"\s+", " ", text or "").strip()
    depth, end = 0, None
    for i, ch in enumerate(t):
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "。；;！？!?":
            end = i
            break
    s = t[:end] if end is not None else t
    if len(s) <= n:
        return s
    depth, last_comma, opener = 0, None, []
    for i, ch in enumerate(s[:n]):
        if ch in _OPEN:
            depth += 1
            opener.append(i)
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
            if opener:
                opener.pop()
        elif depth == 0 and ch in "，,、":
            last_comma = i
    if last_comma is not None and last_comma >= n * 0.4:
        return s[:last_comma] + "…"
    cut = opener[0] if opener and opener[0] >= 20 else n          # 硬切時不要留下沒關的括號
    return s[:cut].rstrip("，,、：: ") + "…"


def _one_liner(data: dict, n: int) -> str:
    """模型寫的 one_line 本來就是一句話（夠短就直接用）；太長（把整段結論塞進去）就改用結論第一點。"""
    one = (data.get("one_line") or "").strip()
    concl = [c for c in (data.get("conclusion") or []) if isinstance(c, str) and c.strip()]
    if one and len(one) <= n * 1.2:
        return one
    return brief(concl[0] if concl else one, n)


# ---------------------------------------------------------------- 加入日報

def _stocks(layers: list[dict], impact: str, limit: int, skip: set[str] | None = None) -> tuple[list[dict], int]:
    """某個影響（受惠／受傷／中性）的個股，同一檔只算一次；skip＝已經在別的影響裡列過的代號（同一檔常在好幾層出現）。"""
    seen, out = set(skip or ()), []
    for layer in layers or []:
        for s in layer.get("tw_stocks") or []:
            code = str(s.get("code") or "")
            if s.get("impact") != impact or not code or code in seen:
                continue
            seen.add(code)
            out.append({"code": code, "name": s.get("name") or "", "fut": (s.get("futures") or "") not in NO_FUTURES})
    return out[:limit], max(0, len(out) - limit)


def make_entry(out: dict, now: datetime | None = None, conf: dict | None = None) -> dict:
    """一份研究（research.publish_pending／research_topic 的回傳）→ 日報裡的一筆。缺欄位不報錯。"""
    conf = conf or settings()
    data = out.get("data") or {}
    layers = out.get("layers") or data.get("layers") or []
    if research.is_bearish(data.get("topic")):      # 利空題材：受傷的是主角（用 max_gain 的名額、同一檔兩種影響都有時算受傷），相對受惠的用 max_hurt 的名額
        hurt, more_hurt = _stocks(layers, "受傷", int(conf["max_gain"]))
        gain, more_gain = _stocks(layers, "受惠", int(conf["max_hurt"]), skip={h["code"] for h in hurt})
    else:
        gain, more_gain = _stocks(layers, "受惠", int(conf["max_gain"]))
        hurt, more_hurt = _stocks(layers, "受傷", int(conf["max_hurt"]), skip={g["code"] for g in gain})
    flat, more_flat = _stocks(layers, "中性", int(conf["max_neutral"]), skip={x["code"] for x in gain + hurt})
    fname = out.get("file") or ""
    return {"topic": data.get("topic") or "", "status": data.get("status") or "", "horizon": data.get("horizon") or "",
            "brief": _one_liner(data, int(conf["brief_chars"])), "gain": gain, "more_gain": more_gain,
            "hurt": hurt, "more_hurt": more_hurt, "flat": flat, "more_flat": more_flat,
            "url": research.report_url(fname) if fname else "", "added": (now or now_tw()).isoformat(timespec="seconds")}


def add(out: dict, now: datetime | None = None) -> dict:
    """研究完成：記進日報等定時彙整。同一個題材再研究一次就取代舊的一筆。"""
    conf = settings()
    entry = make_entry(out, now, conf)
    state = load()
    state["pending"] = [e for e in state["pending"] if e.get("topic") != entry["topic"]] + [entry]
    state["pending"] = state["pending"][-int(conf["max_pending"]):]
    save(state)
    return entry


# ---------------------------------------------------------------- 排版

def _horizon(h: str) -> str:
    return re.split(r"[（(]", h or "")[0]


def _topic(t: str, n: int = 44) -> str:
    t = re.sub(r"\s+", " ", t or "").strip().rstrip("-、，, ")        # 題材名稱常是被截斷的新聞標題，結尾會留著「、」「-」
    return t if len(t) <= n else t[:n - 1].rstrip("-、，, ") + "…"


def _has_stocks(e: dict) -> bool:
    """有明確受惠或受傷的台股（只有「中性」股的研究放到事件／背景那一段）。"""
    return bool(e.get("gain") or e.get("hurt"))


def _stock_line(e: dict) -> str:
    def part(mark: str, rows: list[dict], more: int) -> str:
        if not rows:
            return ""
        names = "、".join(f"{r['code']} {r['name']}" + ("（股期）" if r["fut"] else "") for r in rows)
        return f"{mark} {names}" + (f" 等 {len(rows) + more} 檔" if more else "")
    return "　".join(p for p in (part("▲", e.get("gain") or [], e.get("more_gain", 0)),
                                part("▼", e.get("hurt") or [], e.get("more_hurt", 0)),
                                part("●", e.get("flat") or [], e.get("more_flat", 0))) if p)


def _sort_key(e: dict):
    # 證據狀態好的在前；同狀態裡有股票期貨的受惠股多的在前、受惠股多的在前；最後依加入時間
    return (STATUS_RANK.get(e.get("status"), 3), -sum(1 for g in e.get("gain") or [] if g.get("fut")),
            -len(e.get("gain") or []), e.get("added", ""))


def render_entry(e: dict, n: int) -> str:
    icon = STATUS_ICON.get(e.get("status"), "▫️")
    tail = "・".join(x for x in (e.get("status"), _horizon(e.get("horizon"))) if x)
    lines = [f"{n}. {_topic(e.get('topic'))}｜{icon}{tail}"]
    if e.get("brief"):
        lines.append(f"   {e['brief']}")
    sl = _stock_line(e)
    if sl:
        lines.append(f"   {sl}")
    if e.get("url"):
        lines.append(f"   {e['url']}")
    return "\n".join(lines)


def render_background(e: dict) -> str:
    icon = STATUS_ICON.get(e.get("status"), "▫️")
    lines = [f"・{icon}{_topic(e.get('topic'))}"]
    if e.get("brief"):
        lines.append(f"  {e['brief']}")
    sl = _stock_line(e)                                 # 沒有受惠／受傷股時，只可能有「中性」股
    if sl:
        lines.append(f"  {sl}")
    if e.get("url"):
        lines.append(f"  {e['url']}")
    return "\n".join(lines)


def build_messages(entries: list[dict], now: datetime | None = None, queue: list[str] | None = None,
                   limit: int | None = None) -> list[tuple[str, list[dict]]]:
    """日報分成幾則訊息（每則不超過 limit 字、從完整的一筆開始）：[(文字, 這則包含的筆)]。entries 為空回 []。"""
    if not entries:
        return []
    limit = limit or int(settings()["message_chars"])
    now = now or now_tw()
    withs = sorted([e for e in entries if _has_stocks(e)], key=_sort_key)
    backs = sorted([e for e in entries if not _has_stocks(e)], key=_sort_key)
    counts = "、".join(x for x in (f"有受惠／受傷股 {len(withs)}" if withs else "", f"事件／背景 {len(backs)}" if backs else "") if x)
    head = f"📚 研究日報｜{now:%m/%d %H:%M}（新增 {len(entries)} 份：{counts}）\n{LEGEND}"
    units = [(SEC_STOCKS, render_entry(e, i), e) for i, e in enumerate(withs, 1)] + \
            [(SEC_BACKGROUND, render_background(e), e) for e in backs]
    tail = [HINT]
    if queue:
        tail.insert(0, f"⏳ 佇列還有 {len(queue)} 題：" + "、".join(_topic(q, 20) for q in queue[:5]) + ("…" if len(queue) > 5 else ""))
    messages: list[tuple[str, list[dict]]] = []
    cur, cur_entries, cur_sec = head, [], None
    for sec, text, e in units:
        add_title = sec != cur_sec
        piece = (f"\n\n{sec}\n" if add_title else "\n\n") + text
        if cur_entries and len(cur) + len(piece) > limit:
            messages.append((cur, cur_entries))
            cur, cur_entries, cur_sec = f"📚 研究日報（續）\n{LEGEND}", [], None
            piece = f"\n\n{sec}\n" + text
        cur += piece
        cur_entries.append(e)
        cur_sec = sec
    messages.append((cur + "\n\n" + "\n".join(tail), cur_entries))
    return messages


def build(entries: list[dict], now: datetime | None = None, queue: list[str] | None = None,
          limit: int | None = None) -> list[str]:
    return [t for t, _ in build_messages(entries, now, queue, limit)]


# ---------------------------------------------------------------- 彙整時間

def _slots(now: datetime, times: list[str]) -> list[datetime]:
    out = []
    for day in (now.date() - timedelta(days=1), now.date()):
        for t in times:
            try:
                hh, mm = (int(x) for x in str(t).split(":"))
                out.append(datetime(day.year, day.month, day.day, hh, mm, tzinfo=TW_TZ))
            except ValueError:
                continue
    return sorted(s for s in out if s <= now)


def due(state: dict, now: datetime, times: list[str]) -> bool:
    """有新的彙整時間到了嗎？每次呼叫都把游標（cursor）推到最近一個已過的時間：
    第一次呼叫只設游標、不補發；之後游標落後（剛過彙整時間、或監看中斷過）才回 True。
    游標不論要不要發都會更新，所以彙整時間過了之後才加進來的研究，會等下一個時間，不會馬上被推出去。"""
    passed = _slots(now, times)
    if not passed:
        return False
    latest = passed[-1].isoformat(timespec="minutes")
    behind = state.get("cursor") is not None and state["cursor"] < latest
    state["cursor"] = max(state.get("cursor") or "", latest)
    return behind


def flush(now: datetime | None = None, *, force: bool = False, sender=None, channel: str = "research",
          queue: list[str] | None = None) -> list[str]:
    """到了彙整時間（或 force＝使用者回覆「日報」）就把累積的研究推成日報。回傳實際推出的訊息文字。
    推播失敗就從失敗的那則起留著（下一輪再試）；已經推成功的不會重送。"""
    now = now or now_tw()
    conf = settings()
    state = load()
    retry = bool(state.pop("retry", False))
    go = due(state, now, list(conf["times"])) or force or retry
    if not go or not state["pending"]:
        save(state)
        return []
    send = sender or notify.send
    entries = sorted(state["pending"], key=lambda e: e.get("added", ""))
    sent: list[str] = []
    messages = build_messages(entries, now, queue)
    for i, (text, es) in enumerate(messages):
        if send(text, channel=channel) is False:
            left = [e for _, rest in messages[i:] for e in rest]
            state["pending"], state["retry"] = left, True
            save(state)
            log.warning("研究日報推播失敗，下一輪再試（已送 %d／%d 則）", len(sent), len(messages))
            return sent
        sent.append(text)
    state["pending"] = []
    state["last_flush"] = now.isoformat(timespec="seconds")
    save(state)
    return sent
