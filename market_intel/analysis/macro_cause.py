"""行情異動警報響了，就馬上去找原因（2026-12-31 使用者：機器人有發現銅行情異常就要趕快找）。

缺口（12/31 銅）：11:16 銅單日漲幅超過 3%，新聞機器人推了一則『📈 國際行情異動｜銅』就沒了；原因（川普拍板精煉銅關稅，2027/1/1 起課 15%、
2028/1/1 起課 30%）11:57 才進新聞庫，而且沒有任何東西把『銅異動』和『銅關稅』對起來——新聞評分沒有關稅、銅價字眼（22 則標題分數全是 0），
重大事件只認關稅＋半導體／晶片／電子／台灣／232。消息本身最早出現在推播是 15:13（供需偵測剛好命中其中一則『第一銅漲停』，送研究機器人），
晚了近 4 小時，而且是碰巧。這個模組做的事和 analysis/outperform.py 對個股做的一樣，對象換成國際行情。

做法
1. 警報響起（fetchers/macro.py 的 alerts → cli.cmd_macro）→ start：記一筆『待找原因』（state/macro_cause.json），當下先看暫存、不夠再主動搜一次（Google 新聞）。
2. 每輪新聞掃描（cli.push_news）→ check：新進的標題凡是『有這個品項的字眼』又像原因的，都先存進暫存（依品項、保留 12 小時），所以消息比價格警報早出現也找得到；
   然後替還在找的警報比對暫存；沒找到就隔 search_every_min 分鐘再主動搜一輪（最多 max_searches 輪），直到 window_hours。
3. 標題要同時有『品項的字眼』（assets.<代號>.cause.words，例如銅價、精煉銅、銅關稅）和『原因字眼』才算：
   強字眼（關稅、制裁、罷工、停產、拍板…）有一個就算；弱字眼（需求、供應、庫存、政策…）要 weak_min 個以上。只講『大漲』『暴衝』的行情報導不算原因。
4. 找到就回傳一則訊息（呼叫端推新聞機器人）：『🔎 銅 行情異動（單日 +3.4%，11:16 警報）可能的原因』＋最多 show 則標題、時間、連結；
   一則警報只推一次；window_hours 內沒找到就安靜結束（狀態檔留紀錄，不推『沒找到』）。
只比對標題字眼，不是理解內文、也不是驗證：標題相符不等於它就是原因。沒有 cause 區塊的品項不會找（目前只有銅；鋁、原油、人民幣的警報這幾天幾乎天天響，
開了會多很多推播，所以沒開）。設定在 config/macro_assets.yaml（top-level cause 與各品項的 cause）。
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime, timedelta
from typing import Callable

from .. import config
from ..fetchers import macro, news
from ..utils import ROOT, TW_TZ, now_tw

log = logging.getLogger(__name__)

STATE_PATH = ROOT / "state" / "macro_cause.json"
CJK = re.compile(r"[㐀-鿿]")
BUFFER_HOURS = 12         # 比對用的標題暫存保留幾小時（警報前才出現的消息，警報響起時也要找得到）
BUFFER_MAX = 40           # 每個品項最多存幾則
AHEAD_MIN = 10            # 發布時間比現在晚幾分鐘以內還算數（時鐘差）
_SKIP_SOURCES = ("MOPS", "SEC")      # 公司重大訊息不是行情原因

REPEAT_HOURS = 24         # 同一品項的前一則警報已經推過的標題，這段時間內不在下一則警報再推一次

DEFAULTS = {"enabled": True, "window_hours": 6, "lookback_hours": 6, "search_every_min": 10, "max_searches": 8, "show": 3, "keep_days": 3,
            "weak_min": 2, "stale_hours": 3, "cause_words": [], "weak_words": [], "exclude_words": []}

SearchFn = Callable[[str, str], list]
ASOF = re.compile(r"\s*(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})\s*")


def settings() -> dict:
    conf = config.load("macro_assets").get("cause") or {}
    return {**DEFAULTS, **{k: v for k, v in conf.items() if v is not None}}


def specs() -> dict[str, dict]:
    """有設定『找原因』的品項：{代號: {name, words, queries, ...}}。"""
    out = {}
    for sym, a in macro.assets().items():
        c = (a or {}).get("cause") or {}
        if c.get("words"):
            out[sym] = {**c, "name": (a or {}).get("name", sym)}
    return out


# ====================================================================== 標題比對

def _has(words, low: str) -> list[str]:
    return [w for w in dict.fromkeys(words or []) if str(w).lower() in low]


def score_title(title: str, spec: dict, cfg: dict) -> int:
    """0＝不算原因（沒有這個品項的字眼、有排除字眼、或沒有原因字眼）；數字越大越像原因（強字眼每個 3 分、弱字眼每個 1 分）。"""
    low = unicodedata.normalize("NFKC", title or "").lower()
    if not low or not _has(spec.get("words"), low):
        return 0
    if _has(list(cfg.get("exclude_words") or []) + list(spec.get("exclude") or []), low):
        return 0
    strong = _has(list(cfg.get("cause_words") or []) + list(spec.get("cause_words") or []), low)
    weak = _has(cfg.get("weak_words"), low)
    if strong:
        return 3 * len(strong) + len(weak)
    return len(weak) if len(weak) >= int(cfg.get("weak_min", 2)) else 0


def quote_time(asof: str, now: datetime) -> datetime | None:
    """macro 快照的報價時間是『月/日 時:分』（台灣時間、沒有年份）：補上年份；跨年（1/1 看 12/31 的報價）退回去年。看不懂就回 None。"""
    m = ASOF.fullmatch(asof or "")
    if not m:
        return None
    mo, d, h, mi = (int(x) for x in m.groups())
    try:
        t = datetime(now.year, mo, d, h, mi, tzinfo=TW_TZ)
    except ValueError:
        return None
    return t.replace(year=now.year - 1) if t - now > timedelta(days=1) else t


def is_stale(alert: dict, now: datetime, cfg: dict) -> bool:
    """警報當下的報價已經很舊＝休市或資料凍結。macro.alerts 的警報鍵含日期，休市日每次跳日都會『再響一次』同一個漲幅
    （2027/1/2 00:12 銅：報價停在 1/1 05:59、單日 +10.1% 還是 12/31 那一波），那不是新的異動，不該再去找原因、多推一則。報價時間看不懂時不擋。"""
    t = quote_time(str(alert.get("asof") or ""), now)
    return t is not None and now - t > timedelta(hours=float(cfg["stale_hours"]))


# ====================================================================== 狀態

def _parse_time(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=TW_TZ) if d.tzinfo is None else d.astimezone(TW_TZ)


def _iso(d: datetime | None) -> str:
    return d.astimezone(TW_TZ).isoformat(timespec="minutes") if d else ""


def _load() -> dict:
    try:
        d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(st: dict) -> None:
    text = json.dumps(st, ensure_ascii=False, indent=1)
    try:
        if STATE_PATH.read_text(encoding="utf-8") == text:
            return                                     # 沒變不寫檔（監看迴圈會把 state/ 自動 commit）
    except OSError:
        if not st.get("entries") and not st.get("recent"):
            return                                     # 還沒有任何警報、也沒有相關標題：不用為了一個空檔案多一個 commit
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(text, encoding="utf-8")


def _row_time(r: dict) -> datetime | None:
    return _parse_time(r.get("published", "")) or _parse_time(r.get("seen", ""))


def _prune(st: dict, now: datetime, cfg: dict) -> None:
    keep = now - timedelta(days=int(cfg["keep_days"]))
    ents = st.get("entries") or {}
    st["entries"] = {k: e for k, e in ents.items() if (_parse_time(e.get("fired", "")) or now) >= keep}
    cut = now - timedelta(hours=BUFFER_HOURS)
    buf = {}
    for sym, rows in (st.get("recent") or {}).items():
        kept = [r for r in rows if (_row_time(r) or now) >= cut][-BUFFER_MAX:]
        if kept:
            buf[sym] = kept
    st["recent"] = buf


# ====================================================================== 暫存與搜尋

def _remember(st: dict, sym: str, spec: dict, it, now: datetime, cfg: dict) -> int:
    """這則標題像這個品項的原因就存進暫存（同一則的轉載、改寫不重複）。回傳它的分數（0＝沒存）。"""
    if (it.source or "").startswith(_SKIP_SOURCES):
        return 0
    sc = score_title(it.title, spec, cfg)
    if not sc:
        return 0
    rows = st.setdefault("recent", {}).setdefault(sym, [])
    key, pub = news.title_key(it.title), _parse_time(it.published)
    for r in rows:
        if news.similar(key, news.title_key(r["title"])):
            old = _row_time(r)
            if pub and (old is None or pub > old):         # 同一則消息後來又有新的報導：以最新的發布時間為準（不被舊的那筆擋住）。沒有發布時間的不更新，免得每輪搜尋都讓舊聞變新聞
                r.update(published=_iso(pub), url=it.url or r.get("url", ""), source=it.source)
            return sc
    rows.append({"title": it.title, "url": it.url, "source": it.source, "published": _iso(_parse_time(it.published)),
                 "seen": _iso(now), "score": sc})
    return sc


def _candidates(st: dict, sym: str, fired: datetime, now: datetime, cfg: dict) -> list[dict]:
    """暫存裡、發布時間落在『警報前 lookback_hours 到現在』的標題。"""
    lo, hi = fired - timedelta(hours=float(cfg["lookback_hours"])), now + timedelta(minutes=AHEAD_MIN)
    return [r for r in (st.get("recent") or {}).get(sym, []) if (t := _row_time(r)) is not None and lo <= t <= hi]


def _shown_before(st: dict, sym: str, now: datetime) -> list[str]:
    """同一品項、前一則警報在 REPEAT_HOURS 內已經推過的標題（比對用的 key）。同一個消息不要因為下一個方向或隔天的警報又推一次。"""
    keys: list[str] = []
    for e in (st.get("entries") or {}).values():
        t = _parse_time(e.get("pushed", ""))
        if e.get("symbol") == sym and e.get("status") == "done" and t and now - t <= timedelta(hours=REPEAT_HOURS):
            keys += [news.title_key(f.get("title", "")) for f in e.get("found") or []]
    return keys


def _fresh_for(st: dict, sym: str, fired: datetime, now: datetime, cfg: dict) -> list[dict]:
    cands = _candidates(st, sym, fired, now, cfg)
    shown = _shown_before(st, sym, now)
    return [r for r in cands if not any(news.similar(news.title_key(r["title"]), k) for k in shown)] if shown else cands


def _search_due(e: dict, now: datetime, cfg: dict) -> bool:
    if int(e.get("searches", 0)) >= int(cfg["max_searches"]):
        return False
    last = _parse_time(e.get("last_search", ""))
    return last is None or now - last >= timedelta(minutes=float(cfg["search_every_min"]))


def _active_search(st: dict, e: dict, spec: dict, cfg: dict, now: datetime, search: SearchFn) -> None:
    """主動搜尋一輪：每個查詢字串搜一次（Google 新聞），像原因的存進暫存。搜尋失敗只記警告、照樣算一輪（不要一直重試）。"""
    e["searches"] = int(e.get("searches", 0)) + 1
    e["last_search"] = _iso(now)
    for q in (spec.get("queries") or [])[:3]:
        try:
            found = search(q, "zh-TW" if CJK.search(q) else "en") or []
        except Exception as ex:  # noqa: BLE001
            log.warning("行情異動找原因：搜尋 %s 失敗：%s", q, ex)
            continue
        for it in found:
            _remember(st, e["symbol"], spec, it, now, cfg)


# ====================================================================== 找到了 → 訊息

def _pick(cands: list[dict], show: int) -> list[dict]:
    """分數高的優先（同分取先發布的），同一則的改寫只留一則。"""
    out: list[dict] = []
    keys: list[str] = []
    for r in sorted(cands, key=lambda r: (-int(r.get("score", 0)), _row_time(r) or datetime.max.replace(tzinfo=TW_TZ))):
        k = news.title_key(r["title"])
        if any(news.similar(k, x) for x in keys):
            continue
        keys.append(k)
        out.append(r)
        if len(out) >= show:
            break
    return out


def message(e: dict, rows: list[dict], now: datetime) -> str:
    fired = _parse_time(e.get("fired", "")) or now
    lag = int((now - fired).total_seconds() // 60)
    lines = [f"🔎 {e['name']} 行情異動（{e.get('why', '')}，{fired:%H:%M} 警報）可能的原因" + (f"｜警報後 {lag} 分鐘找到" if lag >= 1 else "")]
    for r in rows:
        t = _row_time(r)
        title = re.sub(r"\s+", " ", r["title"]).strip()
        lines.append(f"・{title[:90]}" + (f"（{t:%m/%d %H:%M}）" if t and r.get("published") else ""))
        if r.get("url"):
            lines.append(f"  {r['url']}")
    lines.append("標題同時有這個品項的字眼和原因字眼，不等於已驗證的原因；細節請看原文。")
    return "\n".join(lines)


def _process(st: dict, now: datetime, cfg: dict, sp: dict, search: SearchFn, only: set[str] | None = None) -> list[str]:
    msgs = []
    for key, e in (st.get("entries") or {}).items():
        if e.get("status") != "searching" or (only is not None and key not in only):
            continue
        fired = _parse_time(e.get("fired", "")) or now
        if now - fired > timedelta(hours=float(cfg["window_hours"])):
            e["status"] = "expired"                   # 時間到還沒找到：安靜結束
            continue
        spec = sp.get(e["symbol"])
        if not spec:
            e["status"] = "no_spec"                   # 設定被拿掉了
            continue
        cands = _fresh_for(st, e["symbol"], fired, now, cfg)
        if not cands and _search_due(e, now, cfg):
            _active_search(st, e, spec, cfg, now, search)
            cands = _fresh_for(st, e["symbol"], fired, now, cfg)
        if not cands:
            continue
        top = _pick(cands, int(cfg["show"]))
        e["status"], e["pushed"] = "done", _iso(now)
        e["found"] = [{"title": r["title"], "url": r.get("url", ""), "published": r.get("published", ""), "score": r.get("score", 0)} for r in top]
        msgs.append(message(e, top, now))
    return msgs


def _default_search(query: str, lang: str = "zh-TW") -> list:
    return news.fetch_google_news(query, lang)


# ====================================================================== 給 cli 呼叫

def start(alerts: list[dict], now: datetime | None = None, search: SearchFn | None = None) -> list[str]:
    """行情異動警報響起時（cli.cmd_macro）：登記『待找原因』、當下先看暫存、不夠再主動搜一次。回傳要推的訊息（沒找到＝空）。
    alerts＝macro.LAST_ALERTS：[{key, symbol, name, direction, why, ...}]；沒有 cause 設定的品項略過、同一則警報不重複登記。"""
    cfg = settings()
    sp = specs()
    if not cfg["enabled"] or not alerts or not sp:
        return []
    now = now or now_tw()
    st = _load()
    _prune(st, now, cfg)
    ents = st.setdefault("entries", {})
    new: set[str] = set()
    for a in alerts:
        if a.get("symbol") in sp and a.get("key") and is_stale(a, now, cfg):
            log.info("行情異動找原因：%s 的報價時間 %s 已過時（休市或資料凍結），警報是日期跳日的重複，不找原因", a.get("name"), a.get("asof"))
            continue
        if a.get("symbol") in sp and a.get("key") and a["key"] not in ents:
            ents[a["key"]] = {"symbol": a["symbol"], "name": a.get("name") or sp[a["symbol"]]["name"], "direction": a.get("direction", ""),
                              "why": a.get("why", ""), "fired": _iso(now), "status": "searching", "searches": 0, "last_search": ""}
            new.add(a["key"])
    if not new:
        return []
    msgs = _process(st, now, cfg, sp, search or _default_search, only=new)
    _prune(st, now, cfg)
    _save(st)
    return msgs


def check(items: list | tuple = (), now: datetime | None = None, search: SearchFn | None = None) -> list[str]:
    """每輪新聞掃描（cli.push_news）：新進標題存進暫存，再替還在找的警報比對；找到就回傳要推的訊息。"""
    cfg = settings()
    sp = specs()
    if not cfg["enabled"] or not sp:
        return []
    now = now or now_tw()
    st = _load()
    _prune(st, now, cfg)
    for it in items:
        for sym, spec in sp.items():
            _remember(st, sym, spec, it, now, cfg)
    msgs = _process(st, now, cfg, sp, search or _default_search)
    _prune(st, now, cfg)
    _save(st)
    return msgs
