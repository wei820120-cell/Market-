"""央行官方公告監看：聯準會 FOMC 聲明、台灣央行理監事會決議新聞稿——一出來就判讀，不等媒體標題。

為什麼不靠新聞標題（2026-12-17，使用者：央行的部分是要抓即時發出來的訊息）：
  標題要等媒體報、鉅亨／Google 收錄，還要靠樣式猜『是不是決議已出』。12/17 台灣央行官網 16:48 掛出決議新聞稿，
  我們 16:59 才讀到第一則標題（晚 11 分鐘）。官方公告本身就有決議、幅度與新利率，每一輪監看（約 3～5 分鐘）直接讀官網，
  一出來就判讀、推新聞機器人（cli.central_bank_watch → major_events 的『…（官方公告）』事件，格式與族群推論沿用）。

來源（2026-12-17 實測都讀得到；範本存在 tests/fixtures/central_bank/）：
  聯準會  https://www.federalreserve.gov/feeds/press_monetary.xml
          RSS 2.0（約 10 KB）。標題剛好是 "Federal Reserve issues FOMC statement" 的項目就是利率決議，連結是聲明全文頁；
          聲明有一句 "The Committee decided to raise|lower|maintain the target range for the federal funds rate
          [by 1/4 percentage point] to|at 4 to 4-1/4 percent"，還有 "approved the following statement for release by a 12-0 vote"。
  台灣央行 https://www.cbc.gov.tw/tw/lp-357-1.html（理監事聯席會議決議列表，約 45 KB）
          標題『中央銀行理監事聯席會議決議新聞稿』的項目是決議；每一季同名，所以用連結裡的編號判斷新舊。內文有
          『三、本行理事一致同意調升政策利率0.125個百分點』與『本行重貼現率、擔保放款融通利率及短期融通利率各調升0.125個百分點，
          分別由年息2%、2.375%及4.25%調整為2.125%、2.5%及4.375%，自本年12月18日起實施。』
          （央行另有 RSS：https://www.cbc.gov.tw/tw/rss-302-1.xml，但一份 3 MB、含 500 則全文，每輪抓太重，所以讀列表頁。）

做法：
  ‧ 第一次執行只記錄現有公告、不推播（今天之前的決議不補推）；之後出現新編號／新連結才算新決議。
  ‧ 每輪結果（連不連得到、最近一次讀到的決議長怎樣）寫進 state/central_bank.json：上線後看這個檔就知道 GitHub 機房讀不讀得到官網、
    解析對不對，不用等下一次決議。連不到、對方改版都只記警告，不影響其他新聞推播（標題那條路照舊）。
  ‧ 讀得到頁面卻判讀不出決議句，照樣推一則『已發布、未能自動判讀，請看原文』，不會靜悄悄漏掉。
  ‧ 推過的銀行記在 state（pushed），之後 36 小時內同一家央行的新聞標題不再重複推（major_events 的 official_dedupe）。
"""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from . import config, net
from .fetchers.news import NewsItem
from .utils import ROOT, TW_TZ, now_tw

log = logging.getLogger(__name__)

STATE_PATH = ROOT / "state" / "central_bank.json"
FED, CBC, OTHER = "聯準會", "台灣央行", "其他央行"
FED_FEED = "https://www.federalreserve.gov/feeds/press_monetary.xml"
CBC_LIST = "https://www.cbc.gov.tw/tw/lp-357-1.html"
FED_STATEMENT_TITLE = "federal reserve issues fomc statement"     # 利率決議；其他貨幣政策新聞稿（會議紀要、經濟預測…）不是
CBC_DECISION_TITLE = "決議新聞稿"                                    # 『中央銀行理監事聯席會議決議新聞稿』；記者會簡報、議事錄摘要都不是
KEEP_SEEN = 40
GIVE_UP_AFTER = 3                                                    # 公告頁連續讀不到幾輪，就改推『已發布、請看原文』


@dataclass
class Decision:
    bank: str                  # 聯準會／台灣央行
    action: str                # 升息／降息／維持／未判讀
    url: str
    uid: str                   # 去重用：聯準會＝聲明頁網址、央行＝新聞稿編號
    released: str = ""         # 官網發布時間（顯示用；聯準會換算成台灣時間，央行只有日期）
    step: str = ""             # 半碼／1碼／2碼…（升降息才有）
    short: str = ""            # 一句話（推播標題）：『理監事會升息半碼，重貼現率 2% → 2.125%』
    lines: list[str] = field(default_factory=list)       # 官方原文重點，一行一項（推播內文與研究觸發都用）
    # 以下給事件日記錄（expectations.py）用的結構化欄位（2026-12-31 加；推播不用）
    at: str = ""               # 官網發布時間 ISO（台灣時區）：聯準會到分鐘（'2026-12-10T03:00+08:00'）、央行只有日期（'2026-12-17'）
    bp: float | None = None    # 實際調整幅度（基點，升息正、降息負、維持 0；沒讀懂回 None）
    rate_old: str = ""         # 調整前：聯準會＝目標區間 '4%–4.25%'，央行＝重貼現率 '2%'
    rate_new: str = ""         # 調整後
    vote: str = ""             # 聯準會表決 '12–0'

    @property
    def changed(self) -> bool:
        return self.action in ("升息", "降息")

    def headline(self) -> str:
        return f"【{'聯準會' if self.bank == FED else '央行'}官網公告】{self.short}"


# ---------- 共用小工具 ----------

_DASHES = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-", "\xa0": " "})
_FRACTIONS = {"¼": "1/4", "½": "1/2", "¾": "3/4", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8"}


def _num(s: str) -> float | None:
    """'4-1/4' → 4.25、'3-3/4' → 3.75、'1/4' → 0.25、'4' → 4.0、'0.125' → 0.125；看不懂回 None。"""
    s = (s or "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:-(\d+)/(\d+))?", s)
    if m:
        v = float(m.group(1))
        if m.group(2):
            v += int(m.group(2)) / int(m.group(3))
        return v
    m = re.fullmatch(r"(\d+)/(\d+)", s)
    return int(m.group(1)) / int(m.group(2)) if m else None


def _step(pp: float) -> str:
    """0.125 個百分點＝半碼、0.25＝1 碼（台灣媒體的說法）。"""
    n = round(pp / 0.25, 3)
    return "半碼" if n == 0.5 else f"{n:g}碼"


def _pct(x: float) -> str:
    return f"{x:g}%"


def _plain(html_text: str) -> str:
    """HTML → 一行純文字（標籤換成空白；全形／特殊破折號、分數符號統一）。"""
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", body)).translate(_DASHES)
    text = re.sub(r"(\d)\s*([¼½¾⅛⅜⅝⅞])", lambda m: f"{m.group(1)}-{_FRACTIONS[m.group(2)]}", text)
    text = re.sub(r"[¼½¾⅛⅜⅝⅞]", lambda m: _FRACTIONS[m.group(0)], text)
    return re.sub(r"\s+", " ", text)


def _get(url: str) -> bytes:
    """唯一碰網路的地方（測試改它）。官網都是 UTF-8；用 bytes 自己解碼，免得 requests 把沒標 charset 的 text/xml 猜成 Latin-1。"""
    return net.get(url, timeout=12, retries=1).content


# ---------- 聯準會 ----------

def parse_fed_feed(xml: bytes | str) -> list[dict]:
    """RSS → [{title, link, pub}]（pub 是帶時區的時間）。一個 item 都讀不到就丟錯，讓狀態檔記下來（可能是對方改版）。"""
    if isinstance(xml, str):
        xml = xml.lstrip("\ufeff").encode("utf-8")
    root = ET.fromstring(xml)
    out = []
    for it in root.iter("item"):
        try:
            pub = parsedate_to_datetime((it.findtext("pubDate") or "").strip())
        except (TypeError, ValueError):
            pub = None
        out.append({"title": htmllib.unescape((it.findtext("title") or "").strip()), "link": (it.findtext("link") or "").strip(), "pub": pub})
    if not out:
        raise ValueError("聯準會 RSS 沒有任何項目")
    return out


_FED_DECISION = re.compile(
    r"decided to (raise|lower|maintain|keep|reduce|increase) the target range for the federal funds rate"
    r"(?: by ([\d\-/.]+) percentage points?)?"
    r" (?:to|at) ([\d\-/.]+) to ([\d\-/.]+) percent", re.I)
_FED_VOTE = re.compile(r"by a (\d+) ?- ?(\d+) vote", re.I)
_FED_DISSENT = re.compile(r"Voting against.{0,400}?preferred to (raise|lower|maintain|keep)\b(?:[^.]{0,80}?by ([\d\-/.]+) percentage points?)?", re.I)
_FED_VERB = {"raise": "升息", "increase": "升息", "lower": "降息", "reduce": "降息", "maintain": "維持", "keep": "維持"}


def parse_fomc(html_text: str, url: str, released: str = "") -> Decision | None:
    """FOMC 聲明頁 → Decision；找不到決議句回 None（呼叫端改推『請看原文』）。"""
    text = _plain(html_text)
    m = _FED_DECISION.search(text)
    if not m:
        return None
    action = _FED_VERB[m.group(1).lower()]
    by, lo, hi = (_num(m.group(2)) if m.group(2) else None), _num(m.group(3)), _num(m.group(4))
    if lo is None or hi is None:
        return None
    now_rng = f"{_pct(lo)}–{_pct(hi)}"
    step = _step(by) if by and action != "維持" else ""
    lines = []
    if action == "維持":
        short = f"FOMC維持利率不變，聯邦基金利率目標區間 {now_rng}"
        lines.append(f"決議維持聯邦基金利率目標區間 {now_rng}")
    else:
        sign = 1 if action == "升息" else -1
        old_rng = f" ← 原 {_pct(lo - sign * by)}–{_pct(hi - sign * by)}" if by else ""
        short = f"FOMC{action}{step}，聯邦基金利率目標區間 {now_rng}"
        lines.append(f"決議{action}{f' {by:g} 個百分點（{step}）' if by else ''}，聯邦基金利率目標區間 {now_rng}{old_rng}")
    v = _FED_VOTE.search(text)
    if v:
        against = int(v.group(2))
        pref = ""
        d = _FED_DISSENT.search(text) if against else None
        if d:
            pref_act = _FED_VERB[d.group(1).lower()]
            pref_by = _num(d.group(2)) if d.group(2) else None
            pref = f"，反對者主張{pref_act}{_step(pref_by) if pref_by and pref_act != '維持' else ''}"
        lines.append(f"表決 {v.group(1)}–{v.group(2)}" + (f"（{against} 票反對{pref}）" if against else "（全票通過）"))
    lines.insert(0, f"聯準會官網 {released} 發布（FOMC 聲明）" if released else "聯準會官網 FOMC 聲明")
    sign = {"升息": 1, "降息": -1}.get(action, 0)
    bp = 0.0 if action == "維持" else (round(sign * by * 100, 3) if by else None)
    old = f"{_pct(lo - sign * by)}–{_pct(hi - sign * by)}" if by and sign else (now_rng if action == "維持" else "")
    return Decision(bank=FED, action=action, url=url, uid=url, released=released, step=step, short=short, lines=lines,
                    bp=bp, rate_old=old, rate_new=now_rng, vote=f"{v.group(1)}–{v.group(2)}" if v else "")


# ---------- 台灣央行 ----------

def parse_cbc_list(html_text: str, base: str = CBC_LIST) -> list[dict]:
    """決議列表頁 → [{id, date, title, url}]（新到舊）。讀不到任何一列就丟錯（可能是對方改版）。"""
    rows = []
    for m in re.finditer(r'<li>\s*<span class="num">\d+</span>\s*<time>([\d-]+)</time>\s*<a href="([^"]+)" title="([^"]*)"', html_text):
        idm = re.search(r"cp-\d+-(\d+)-", m.group(2))
        if idm:
            rows.append({"id": idm.group(1), "date": m.group(1), "title": htmllib.unescape(m.group(3)).strip(), "url": urljoin(base, m.group(2))})
    if not rows:
        raise ValueError("央行決議列表頁讀不到任何項目")
    rows.sort(key=lambda r: int(r["id"]), reverse=True)
    return rows


def _cbc_lines(html_text: str) -> list[str]:
    m = re.search(r'<section class="cp">(.*?)</section>', html_text, re.S)
    seg = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", m.group(1) if m else html_text, flags=re.S | re.I)
    seg = re.sub(r"<(?:br|/p|/div|/tr|/li|/h\d)[^>]*>", "\n", seg, flags=re.I)         # 段落結尾換行；行內標籤（粗體）直接拿掉
    lines = [re.sub(r"[\s\u3000]+", " ", x).strip() for x in htmllib.unescape(re.sub(r"<[^>]+>", "", seg)).splitlines()]
    return [x for x in lines if x]


_RATE_NAMES = ("重貼現率", "擔保放款融通利率", "短期融通利率")
_NUM = r"(\d+(?:\.\d+)?)"


def parse_cbc_release(html_text: str, url: str, uid: str, released: str = "") -> Decision | None:
    """央行『理監事聯席會議決議新聞稿』→ Decision；找不到『…政策利率』決議標題回 None。"""
    lines = _cbc_lines(html_text)
    head = next((x for x in lines if re.match(r"^[一二三四五六七八九十]+、", x) and "政策利率" in x
                 and re.search(r"調升|調高|上調|調降|調低|下調|維持", x)), None)
    if not head:
        return None
    heading = re.sub(r"^[一二三四五六七八九十]+、", "", head).strip()
    action = "升息" if re.search(r"調升|調高|上調", heading) else "降息" if re.search(r"調降|調低|下調", heading) else "維持"
    rate_line = next((x for x in lines if "重貼現率" in x and ("擔保放款融通利率" in x or "短期融通利率" in x)), "")
    pp_m = re.search(rf"{_NUM}\s*個百分點", heading) or re.search(rf"{_NUM}\s*個百分點", rate_line)
    pp = float(pp_m.group(1)) if pp_m else None
    step = _step(pp) if pp and action != "維持" else ""
    chg = re.search(rf"由年息\s*{_NUM}%、{_NUM}%及{_NUM}%\s*調整為\s*{_NUM}%、{_NUM}%及{_NUM}%", rate_line)
    keep = re.search(rf"維持年息\s*{_NUM}%、{_NUM}%及{_NUM}%", rate_line)
    eff = re.search(r"自(?:本年|\d+年)?\s*(\d{1,2})月(\d{1,2})日起(?:實施|生效)", rate_line)
    lines_out = [f"央行官網新聞稿{(' ' + released) if released else ''}：{heading}"]
    if chg and action != "維持":
        pairs = [f"{n} {chg.group(i + 1)}% → {chg.group(i + 4)}%" for i, n in enumerate(_RATE_NAMES)]
        short = f"理監事會{action}{step}，重貼現率 {chg.group(1)}% → {chg.group(4)}%"
        lines_out.append("｜".join(pairs) + (f"｜{int(eff.group(1))}/{int(eff.group(2))} 起實施" if eff else ""))
    elif keep:
        pairs = [f"{n} {keep.group(i + 1)}%" for i, n in enumerate(_RATE_NAMES)]
        short = f"理監事會{'維持利率不變' if action == '維持' else action + step}，重貼現率 {keep.group(1)}%"
        lines_out.append("｜".join(pairs))
    else:
        short = f"理監事會{'維持利率不變' if action == '維持' else action + step}"
        if rate_line:
            lines_out.append(rate_line[:200])        # 句型和預期不同：原句照放，不硬拆數字
    note = next((x for x in lines if re.match(r"^[一二三四五六七八九十]+、.*選擇性信用管制", x) and len(x) <= 40), "")     # 標題句才算（2025/12 那份的第四點是一長段說明，不是）
    if note:
        lines_out.append("另：" + re.sub(r"^[一二三四五六七八九十]+、", "", note)[:80])
    sign = {"升息": 1, "降息": -1}.get(action, 0)
    bp = 0.0 if action == "維持" else (round(sign * pp * 100, 3) if pp else None)
    old, new = (f"{chg.group(1)}%", f"{chg.group(4)}%") if chg and action != "維持" else ((f"{keep.group(1)}%",) * 2 if keep else ("", ""))
    return Decision(bank=CBC, action=action, url=url, uid=uid, released=released, step=step, short=short, lines=lines_out,
                    bp=bp, rate_old=old, rate_new=new)


# ---------- 狀態與每輪檢查 ----------

def _load() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(st: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def _fallback(bank: str, uid: str, url: str, released: str, why: str, at: str = "") -> Decision:
    """頁面讀不到或看不懂：仍然通知『已發布』，不要靜悄悄漏掉。"""
    who = "FOMC 聲明" if bank == FED else "理監事會決議新聞稿"
    return Decision(bank=bank, action="未判讀", url=url, uid=uid, released=released, at=at,
                    short=f"{who}已發布（{why}，請看原文）",
                    lines=[f"{'聯準會' if bank == FED else '央行'}官網剛發布{who}；{why}，請直接看原文。"])


def _try(b: dict, uid: str) -> int:
    tries = b.setdefault("tries", {})
    tries[uid] = int(tries.get(uid, 0)) + 1
    return tries[uid]


def _remember(b: dict, uids: list[str]) -> None:
    b["seen"] = list(dict.fromkeys(list(b.get("seen", [])) + uids))[-KEEP_SEEN:]
    b["tries"] = {k: v for k, v in (b.get("tries") or {}).items() if k not in b["seen"]}


def _check_fed(b: dict, first: bool, conf: dict) -> list[Decision]:
    items = parse_fed_feed(_get(conf.get("fed_feed") or FED_FEED))
    stmts = sorted((i for i in items if i["title"].strip().lower() == FED_STATEMENT_TITLE and i["link"]),
                   key=lambda i: i["pub"] or datetime.min.replace(tzinfo=TW_TZ), reverse=True)

    def shown(i):
        return i["pub"].astimezone(TW_TZ).strftime("%m/%d %H:%M") if i["pub"] else ""

    def iso(i):
        return i["pub"].astimezone(TW_TZ).isoformat(timespec="minutes") if i["pub"] else ""

    def read(i) -> Decision | None:
        d = parse_fomc(_get(i["link"]).decode("utf-8", errors="replace"), i["link"], shown(i))
        if d:
            d.at = iso(i)
        return d

    if first:
        _remember(b, [i["link"] for i in stmts])
        if stmts:                      # 順便讀最近一次，記在狀態檔：上線後一看就知道解析對不對
            try:
                d = read(stmts[0])
                b["latest"] = asdict(d) if d else {"error": "找不到決議句", "url": stmts[0]["link"]}
            except Exception as e:  # noqa: BLE001
                b["latest"] = {"error": f"{type(e).__name__}: {e}"[:120], "url": stmts[0]["link"]}
        log.info("聯準會官方公告：第一次讀取，記錄 %d 則 FOMC 聲明，之後只推新的", len(stmts))
        return []
    seen = set(b.get("seen", []))
    out, done = [], []
    for i in reversed([s for s in stmts if s["link"] not in seen]):         # 舊的先處理
        try:
            d = read(i)
            why = "頁面上找不到決議句"
        except Exception as e:  # noqa: BLE001
            d, why = None, "公告頁暫時讀不到"
            log.warning("聯準會 FOMC 聲明頁讀取失敗（%s）：%s", i["link"], e)
            if _try(b, i["link"]) < GIVE_UP_AFTER:
                continue                                            # 下一輪再試；試太多次才改推『請看原文』
        out.append(d or _fallback(FED, i["link"], i["link"], shown(i), why, iso(i)))
        done.append(i["link"])
    if out:
        b["latest"] = asdict(out[-1])
    _remember(b, done)
    return out


def _check_cbc(b: dict, first: bool, conf: dict) -> list[Decision]:
    rows = [r for r in parse_cbc_list(_get(conf.get("cbc_list") or CBC_LIST).decode("utf-8", errors="replace"))
            if CBC_DECISION_TITLE in r["title"]]

    def shown(r):
        return r["date"][5:].replace("-", "/")

    def read(r) -> Decision | None:
        d = parse_cbc_release(_get(r["url"]).decode("utf-8", errors="replace"), r["url"], r["id"], shown(r))
        if d:
            d.at = r["date"]                      # 央行官網只有日期（沒有時分）
        return d

    if first:
        _remember(b, [r["id"] for r in rows])
        if rows:
            try:
                d = read(rows[0])
                b["latest"] = asdict(d) if d else {"error": "找不到政策利率決議標題", "url": rows[0]["url"]}
            except Exception as e:  # noqa: BLE001
                b["latest"] = {"error": f"{type(e).__name__}: {e}"[:120], "url": rows[0]["url"]}
        log.info("台灣央行官方公告：第一次讀取，記錄 %d 則決議新聞稿，之後只推新的", len(rows))
        return []
    seen = set(b.get("seen", []))
    out, done = [], []
    for r in reversed([x for x in rows if x["id"] not in seen]):
        try:
            d = read(r)
            why = "頁面上找不到政策利率決議"
        except Exception as e:  # noqa: BLE001
            d, why = None, "公告頁暫時讀不到"
            log.warning("央行決議新聞稿讀取失敗（%s）：%s", r["url"], e)
            if _try(b, r["id"]) < GIVE_UP_AFTER:
                continue
        out.append(d or _fallback(CBC, r["id"], r["url"], shown(r), why, r["date"]))
        done.append(r["id"])
    if out:
        b["latest"] = asdict(out[-1])
    _remember(b, done)
    return out


def check(now: datetime | None = None) -> list[Decision]:
    """每輪監看呼叫一次：回傳這一輪新出現的官方決議（舊的先）。第一次執行只記錄、回空。

    連不到、改版、解析失敗都不會丟錯：記在 state/central_bank.json 的 error／errors，下一輪再試。"""
    conf = config.load("central_bank")
    if conf.get("enabled", True) is False:
        return []
    now = now or now_tw()
    st = _load()
    out: list[Decision] = []
    for bank, fn in ((FED, _check_fed), (CBC, _check_cbc)):
        b = st.setdefault(bank, {})
        first = "seen" not in b
        stamp = now.strftime("%m-%d %H:%M")
        b["checked"] = stamp
        try:
            found = fn(b, first, conf)
            b["ok"], b["error"], b["errors"] = stamp, "", 0
        except Exception as e:  # noqa: BLE001  網路、對方改版都不能讓新聞推播中斷
            found = []
            b["error"] = f"{type(e).__name__}: {e}"[:160]
            b["errors"] = int(b.get("errors", 0)) + 1
            log.warning("%s官方公告讀取失敗（第 %d 輪）：%s", bank, b["errors"], b["error"])
        for d in found:
            st.setdefault("pushed", {})[bank] = now.isoformat(timespec="minutes")
        out += found
    _save(st)
    return out


# ---------- 推播接口（cli.central_bank_watch / cli.major_events 用） ----------

def event_name(d: Decision) -> str:
    """config/major_events.yaml 的事件名：升降息＝完整事件（族群推論＋排研究），維持／未判讀＝輕量快訊（不排 AI 研究）。"""
    return {(FED, True): "聯準會利率決策（官方公告）", (FED, False): "聯準會決議（官方公告）",
            (CBC, True): "台灣央行利率決策（官方公告）", (CBC, False): "台灣央行決議（官方公告）"}[(d.bank, d.changed)]


def to_item(d: Decision) -> NewsItem:
    return NewsItem(source=("聯準會官網" if d.bank == FED else "央行官網"), title=d.headline(), url=d.url,
                    published=d.released, summary="\n".join(d.lines))


_FED_NAMES = re.compile(r"(?<![A-Za-z])(?:Fed|FOMC)(?![A-Za-z])|聯準會|聯邦準備|美聯儲", re.I)
_OTHER_NAMES = re.compile(r"歐洲央行|歐央行|(?<![A-Za-z])ECB(?![A-Za-z])|日本央行|日銀|(?<![A-Za-z])BoJ(?![A-Za-z])|英國央行|英格蘭銀行|(?<![A-Za-z])BoE(?![A-Za-z])", re.I)
_CBC_NAMES = re.compile(r"央行|理監事")


def bank_of(title: str) -> str | None:
    """新聞標題在講哪家央行（誰先出現算誰：『央行升息半碼 跟進Fed』是台灣央行、『Fed升息1碼 央行…』是聯準會）。"""
    cands = [(m.start(), bank) for bank, rx in ((FED, _FED_NAMES), (OTHER, _OTHER_NAMES), (CBC, _CBC_NAMES)) if (m := rx.search(title))]
    return min(cands)[1] if cands else None


def recent_banks(now: datetime | None = None, hours: int = 36) -> set[str]:
    """最近 N 小時內已經用官方公告推過的銀行：同一家的新聞標題不再重複推。"""
    now = now or now_tw()
    out = set()
    for bank, ts in (_load().get("pushed") or {}).items():
        try:
            t = datetime.fromisoformat(ts)
        except (TypeError, ValueError):
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=TW_TZ)
        if timedelta(0) <= now - t <= timedelta(hours=hours):
            out.add(bank)
    return out
