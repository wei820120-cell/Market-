"""央行／Fed 會前預期紀錄與事件日記錄（2026-12-31，使用者：做預期紀錄，先從央行和 Fed 開始）。

為什麼做：事件交易看的是『預期與事實的差別』，不是升息降息本身——12/17 台灣央行升息半碼，標題在會前一週就大量寫
『高機率升息半碼』，結果出來幾乎沒反應；12/10 Fed 則是會後記者會才把行情推開。要檢驗這件事，得先有『會前市場預期了什麼』
和『實際發生了什麼』兩欄對得起來的紀錄，而且要往前累積。這個模組只做這兩欄；公布前後的價格由台海期權組用期交所逐筆檔另外補。

兩件事，都只用已經抓進來的新聞標題與已有的官方公告——不新增資料來源、不推播、不影響新聞評分與推播：
  1. observe(items)         每輪從新聞標題挑出『會前預期』：哪家央行（聯準會／台灣央行）、預期升息／降息／維持、幾碼、機率，
                            存到 state/expectations.json（滾動保留 keep_days 天）。
  2. log_decisions(decisions) 官方公告出來時（central_bank.check 讀到新決議），把公布前那段時間的預期稿整理成『會前預期摘要』，
                            連同實際結果存成一筆事件（state/event_log.json，可讀版 state/event_log.md）。
     refresh_events()       公布後 refresh_hours 小時內每輪重算一次，接住『公布前發出、公布後才被抓到』的標題；過了就定案（status=final）。

限制（寫在這裡，免得之後誤用）：
  ‧ 預期來自標題文字，不是市場共識值（沒有彭博／路透的共識、沒有選擇權隱含機率）；只抓得到大方向與標題寫出來的幾碼／機率。
  ‧ 精準度優先、寧可漏掉：標題是問句（是否／嗎）、假設（若）、建議（呼籲／主張）、已公布後的報導（符合預期、首度、會後…）、
    同時提到兩家以上央行（『歐日台央行接力升息』分不清在講誰），一律不記。
  ‧ 規則凍結在 RULES_VERSION；要改規則就改版本號。紀錄保留原標題與命中的用語，可以離線重判。
  ‧ 台灣央行官網只有日期、沒有時分：預期稿的截止時間用 config/expectations.yaml 的 cutoff_hm（預設當天 16:00）與『我們讀到公告的時間』取較早者。
  ‧ 事件 id 用台灣日期：聯準會的決議在台北是隔天凌晨（12/9 美東下午 → 12/10 03:00），id 就是 '聯準會|2026-12-10'。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .central_bank import CBC, FED, OTHER, Decision
from .fetchers.news import title_key
from .utils import ROOT, TW_TZ, now_tw

log = logging.getLogger(__name__)

RULES_VERSION = "2026-12-31"
STATE_PATH = ROOT / "state" / "expectations.json"
EVENT_PATH = ROOT / "state" / "event_log.json"
EVENT_MD_PATH = ROOT / "state" / "event_log.md"

DEFAULTS = {
    "enabled": True,
    "keep_days": 45,                 # 預期紀錄滾動保留天數（事件日記錄會把當時用到的預期稿複製進去，永久保存）
    "max_records": 600,
    "window_days": 8,                # 公布前幾天內的預期稿才算這一次的『會前預期』
    "refresh_hours": 3,              # 公布後幾小時內每輪重算（接住晚到的標題）
    "min_consensus_share": 0.6,      # 最多人預期的那個方向要占幾成以上才算有共識
    "cutoff_hm": {CBC: "16:00"},     # 官網只有日期的央行：當天這個時間之後發出的稿子不算『會前』
    "evidence_limit": 40,            # 每筆事件最多附幾則預期稿（原標題、時間、媒體）
}
_SKIP_SOURCES = ("MOPS", "SEC", "央行官網", "聯準會官網")


def _conf() -> dict:
    c = {**DEFAULTS}
    for k, v in (config.load("expectations") or {}).items():
        if k in DEFAULTS:
            c[k] = {**DEFAULTS[k], **(v or {})} if isinstance(DEFAULTS[k], dict) else v
    return c


# ====================================================================== 標題解析

_FED = re.compile(r"(?<![A-Za-z])(?:Fed|FOMC|FedWatch)(?![A-Za-z])|Federal Reserve|聯準會|聯邦準備|美聯儲|美聯準|美國央行|鮑爾|Powell", re.I)
_OTHER = re.compile(
    r"(?:歐洲|歐盟|歐元區|歐|日本|英國|英格蘭|中國|大陸|印尼|印度|澳洲|加拿大|土耳其|巴西|俄羅斯|南韓|韓國|菲律賓|泰國|越南|馬來西亞|新加坡|瑞士|瑞典|挪威"
    r"|紐西蘭|墨西哥|阿根廷|南非|波蘭|智利|匈牙利|捷克|以色列|香港|奈及利亞|哈薩克|各國|全球|主要|多國|三大|四大|五大|超級|新興市場)\s?(?:央行|銀行)"
    r"|日銀|人行|中國人民銀行|(?<![A-Za-z])(?:ECB|BoJ|BOJ|BoE|BOE|PBOC|RBA|RBNZ|BoC|SNB)(?![A-Za-z])|European Central Bank|Bank of (?:Japan|England|Canada)|People's Bank", re.I)
_CBC = re.compile(r"央行|理監事|重貼現率|楊金龍|中央銀行|(?<![A-Za-z])CBC(?![A-Za-z])|Taiwan(?:'s)? central bank|Central Bank of (?:the Republic of China|Taiwan)", re.I)
_MULTI = re.compile(r"[歐日英美台加澳陸中韓]{2,}\s?央行")                    # 『歐日英央行』『歐日台央行接力上場』：複數央行

_FOREIGN_CTX = re.compile(r"日本|日圓|日股|英國|英鎊|歐洲|歐元|歐盟|印尼|印度|澳洲|澳幣|加拿大|土耳其|巴西|俄羅斯|南韓|韓國|韓元|菲律賓|泰國|泰銖|越南|馬來西亞|新加坡|瑞士|瑞典|挪威"
                          r"|紐西蘭|墨西哥|阿根廷|南非|波蘭|智利|匈牙利|捷克|以色列|香港|中國|大陸|人民幣|美國|美元|美股|美債|兩國|各國|多國|全球|國際")
_TW_CTX = re.compile(r"台灣央行|我國央行|本國央行|理監事|楊金龍|重貼現率|新台幣|台幣|台股|台灣|國內|房貸|房市|房價|青安")
_NON = re.compile(r"非(?:升|降)息")
_WORRY = re.compile(r"憂|擔心|擔憂|砲轟|痛批|批評|開轟|抨擊")
_QUESTION = re.compile(
    r"\?|(?:是否|會不會|能不能|要不要|該不該|會否|可否|有沒有|還會)[^,，。 ]{0,10}(?:升|降|維持|按兵)"
    r"|(?:升|降)息(?:半碼|[0-9一二兩三]碼)?[^,，。 ]{0,3}嗎|如何|怎麼|為何|為什麼|何時|多久|到底")
_COND = re.compile(r"若|如果|假如|倘若|萬一|一旦|要是|假設")
_OPINION = re.compile(r"主張|呼籲|籲|建議|應該|不應|必須|盼")
_REACT = re.compile(                                                              # 已經公布之後的報導（不是會前預期）
    r"(?:符合|如|不如|出乎|超乎|優於|低於|高於|好於|差於|遜於|不及|超出|超越|大致符合|完全符合)(?:市場|外界|多數)?(?:預期|所料|預料)|超預期|不出所料|意外|驚|震撼|閃電"
    r"|(?<![將要待會即])(?:宣布|宣佈|公布|出爐|拍板|敲定|定案|落地|揭示)(?!時間|前|在即|日期)"
    r"|(?:升|降)息(?:後|之後|以來|至今|了)|全票|一致(?:同意|通過)|首度(?:升|降)|睽違|暌違|年來(?:首|最)|會後|聲明全文|紀要|記者會(?:上|中|後)"
    r"|已(?:經)?(?:升|降)息|已(?:經)?調(?:升|降)|上路|生效|起實施")

_FORECAST = re.compile(                                                           # 明確的『預期』用語
    r"預期|預估|預料|預測|預計|預判|推估|估計|(?<![低高預推評重])估(?![值算價])|(?<![資材原飼燃塗染顏食數])料(?=將|升|降|維|按|持|不|央|聯|Fed|FOMC|\d|台)"
    r"|恐(?![怖懼慌怕])|可能|或將|或會|有望|可望|傾向|看(?=升|降|央行|聯準會|Fed|台灣央行|明|本|下|\d)"
    r"|機率|機會大|機會高|呼聲|押注|定價|不排除|不排斥|箭在弦上|幾成定局|勢在必行|板上釘釘|市場認為"
    r"|expect(?:ed|s|ing)?|forecast|likely|odds|probabilit\w*|priced? in|poised|set to|bets?\b|brac(?:e|ing)|chance", re.I)
_ACT_AHEAD = r"(?=.{0,8}(?:升|降|維持|按兵|凍|hike|cut|hold))"
_FUTURE = re.compile(                                                             # 只有『還沒發生』的時間詞（周四、本週、17日…）；『週一衝破 105 點』這種過去式不算
    rf"(?:本|這|下|下個|下一)(?:周|週){_ACT_AHEAD}|(?:周|週)[一二三四五六日]{_ACT_AHEAD}|明(?:天|日|晚|早|晨){_ACT_AHEAD}|明(?:舉行|登場|揭曉)|今(?:晚|夜){_ACT_AHEAD}"
    rf"|(?<![0-9])(?:[12]?\d|3[01])日{_ACT_AHEAD}|(?<![0-9])\d{{1,2}}/\d{{1,2}}{_ACT_AHEAD}"
    r"|登場|召開|前瞻|前夕|倒數|this week|next week|tomorrow|tonight", re.I)

_NEG = re.compile(r"(?:不(?:會|太可能|太會)?|暫(?:停|緩|不)|未(?:必)?|沒有?)(?:再)?(?:升|降)息")
_HIKE = re.compile(r"升息|加息|升半碼|升[一二兩三1-3]碼|(?:調升|調高|上調)(?:政策)?(?:利率|重貼現率)|rate hikes?|\bhike[sd]?\b|rais(?:e|es|ed|ing) (?:interest |benchmark |policy |key )?rates?", re.I)
_CUT = re.compile(r"降息|減息|降半碼|降[一二兩三1-3]碼|(?:調降|調低|下調)(?:政策)?(?:利率|重貼現率)|rate cuts?|\bcut(?:s|ting)? (?:interest |benchmark |policy |key )?rates?|\blower(?:s|ed|ing)? (?:interest )?rates?", re.I)
_HOLD = re.compile(r"按兵不動|維持.{0,6}不變|利率.{0,4}不變|(?:政策)?利率(?:將)?(?:維持|持平)|續凍|再凍|凍結利率|(?:hold|holds|holding|keeps?|leave[sd]?) (?:interest )?rates? (?:steady|unchanged|on hold)|\bon hold\b|\bpause\b", re.I)
_STREAK = re.compile(r"連\s?[0-9一二兩三四五六七八九十]+\s?凍")
_STREAK_END = re.compile(r"告終|終結|結束|告別|打破|劃下句點")

_CN_NUM = {"一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_PROB_A = re.compile(r"(?:機率|可能性|勝率|押注|odds|probabilit\w*|chance)[^\d%]{0,8}(\d{1,3}(?:\.\d+)?)\s?%", re.I)
_PROB_B = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?%\s?(?:的)?(?:機率|可能性|勝率|chance|probabilit\w*|odds)", re.I)
_PROB_C = re.compile(r"(?:機率|可能性)[^\d,，。 ]{0,6}([一二兩三四五六七八九])成|([一二兩三四五六七八九])成(?:的)?(?:機率|可能)")
_MONTHS = re.compile(r"(?<![\d連續近前累逾超滿])(1[0-2]|0?[1-9])\s?月(?!底|初|中|份)")
_DAYS = re.compile(r"(?<!\d)(3[01]|[12]\d|0?[1-9])\s?日(?![本圓內])")
_SLASH = re.compile(r"(?<![\d/])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?![\d/])")
_EN_MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7, "august": 8,
              "september": 9, "october": 10, "november": 11, "december": 12}
_LATER = re.compile(                                                              # 講的是更後面的會議：明年、年底、再升 N 次
    r"(?:明年|年底|年內|全年|今年底|下半年|上半年|第[一二三四]季|Q[1-4](?!理監)|未來[一兩幾數]?(?:年|季|個月)|next year|year[- ]end)"
    r"[^,，。 ]{0,8}(?:升息|降息|加息|減息|不變|維持|按兵不動|hike|cut)"
    r"|(?:升|降)息[^,，。 ]{0,4}(?:\d|[一二兩三])\s?次|連(?:續)?(?:[一二兩三四五六七八九十]|\d+)\s?次(?:升|降)息|(?:繼續|持續|續)(?:升|降)息|(?:升|降)[^,，。 ]{0,3}\d\s?(?:至|到|~|-)\s?\d\s?碼")


def _n(s: str) -> float:
    return float(_CN_NUM[s]) if s in _CN_NUM else float(s)


@dataclass
class Parsed:
    bank: str                      # 聯準會／台灣央行
    action: str                    # 升息／降息／維持
    bp: float | None               # 標題寫出來的幅度（基點，取絕對值；維持＝0；沒寫＝None）
    prob: float | None             # 標題寫出來的機率（%）
    stance: str                    # strong＝有明確預期用語（預估、機率、恐…）；weak＝只有時間詞（周四、本週、17日）
    marker: str                    # 命中的用語（審計用）
    later: bool                    # 講的是更後面的會議（明年、再升 N 次…）
    months: list[int] = field(default_factory=list)
    days: list[int] = field(default_factory=list)


def clean_title(title: str) -> tuple[str, str]:
    """標題 → （去掉結尾「 - 媒體名稱」的標題、媒體名稱）；全形字統一成半形，方便比對。"""
    t = unicodedata.normalize("NFKC", title or "").replace("\u200b", "").strip()
    m = re.search(r"\s+-\s+([^-]{1,30})$", t)
    return (t[:m.start()].strip(), m.group(1).strip()) if m else (t, "")


def banks_in(t: str) -> set[str]:
    """標題提到哪些央行（先拿掉聯準會、外國央行的字樣，剩下的『央行』才算台灣央行）。"""
    if _MULTI.search(t):
        return {FED, OTHER}
    found: set[str] = set()
    rest = t
    for name, rx in ((FED, _FED), (OTHER, _OTHER)):
        if rx.search(rest):
            found.add(name)
            rest = rx.sub(" ", rest)
    if _CBC.search(rest):
        found.add(CBC)
    return found


def _action(t: str) -> tuple[str, tuple[int, int]] | None:
    """標題在講升息／降息／維持，以及那句話在標題裡的位置；同時有兩種（升息又降息）或都沒有就回 None。"""
    neg = _NEG.search(t)
    t2 = _NEG.sub(lambda m: " " * len(m.group(0)), t)                  # 『暫停升息』先換成等長空白，不然會被當成升息；位置不跑掉
    hike, cut, hold = _HIKE.search(t2), _CUT.search(t2), _HOLD.search(t2)
    spans = {"升息": [hike.span()] if hike else [], "降息": [cut.span()] if cut else [], "維持": [m.span() for m in (neg, hold) if m]}
    if not any(spans.values()):
        st = _STREAK.search(t2)
        if st and not _STREAK_END.search(t2):
            spans["維持"] = [st.span()]                                # 『預期連 11 凍』
    votes = [(a, (min(x for x, _ in sp), max(y for _, y in sp))) for a, sp in spans.items() if sp]
    return votes[0] if len(votes) == 1 else None


def _gap(a: tuple[int, int], b: tuple[int, int]) -> int:
    """兩段文字之間隔幾個字（相連或重疊＝0）。"""
    return max(0, b[0] - a[1], a[0] - b[1])


def _size(t: str) -> float | None:
    if re.search(r"\d\s?(?:至|到|~|-)\s?\d\s?碼", t):
        return None                                                    # 『升 2 至 3 碼』是區間，不猜
    found: set[float] = set()
    if re.search(r"半碼|(?<!\d)0?\.5\s?碼", t):
        found.add(12.5)
    for m in re.finditer(r"(\d+(?:\.\d+)?|[一二兩三四五六七八九十])\s?碼", t):
        found.add(25 * _n(m.group(1)))
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s?(?:個)?基點|(\d+(?:\.\d+)?)\s?(?:bps?|basis points?)\b", t, re.I):
        found.add(float(m.group(1) or m.group(2)))
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s?個百分點", t):
        found.add(100 * float(m.group(1)))
    if re.search(r"quarter[- ]?point|quarter[- ]percentage", t, re.I):
        found.add(25.0)
    if re.search(r"half[- ]?point|half[- ]percentage", t, re.I):
        found.add(50.0)
    return found.pop() if len(found) == 1 else None


def _prob(t: str) -> float | None:
    vals = {float(m.group(1)) for rx in (_PROB_A, _PROB_B) for m in rx.finditer(t)}
    vals |= {10.0 * _n(m.group(1) or m.group(2)) for m in _PROB_C.finditer(t)}
    vals = {v for v in vals if 0 < v <= 100}
    return vals.pop() if len(vals) == 1 else None


def parse(title: str, today: datetime | None = None) -> Parsed | None:
    """新聞標題 → 會前預期（不是預期、或分不清就回 None）。"""
    t, _ = clean_title(title)
    if not t:
        return None
    banks = banks_in(t)
    if len(banks) != 1 or OTHER in banks:
        return None
    bank = next(iter(banks))
    if bank == CBC and _FOREIGN_CTX.search(t) and not _TW_CTX.search(t):
        return None                                                    # 『支持央行本周升息』卻在講日本、英國的央行
    if any(rx.search(t) for rx in (_QUESTION, _COND, _OPINION, _NON, _WORRY, _REACT)):
        return None
    act = _action(t)
    if act is None:
        return None
    action, span = act
    near = [m for m in _FORECAST.finditer(t) if _gap(m.span(), span) <= 8]      # 預期用語要貼著升降息那句話，不然可能在講別的（『PPI 達預期兩倍』）
    stance, m = "strong", (near[0] if near else None)
    if m is None:
        stance, m = "weak", _FUTURE.search(t)
        if m is None:
            return None
    seg = t[max(0, span[0] - 10):span[1]]                              # 會議的月份、日期要寫在升降息那句話前面不遠處
    months = {int(x.group(1)) for x in _MONTHS.finditer(seg)} | {int(x.group(1)) for x in _SLASH.finditer(seg)}
    wide = t[max(0, span[0] - 10):span[1] + 45]                        # 英文的月份通常寫在後面：'cut rates by 25 basis points in December'
    months |= {v for k, v in _EN_MONTHS.items() if re.search(rf"\b{k}\b", wide, re.I)}
    days = {int(x.group(1)) for x in _DAYS.finditer(seg)} | {int(x.group(2)) for x in _SLASH.finditer(seg)}
    year = (today or now_tw()).year
    later = bool(_LATER.search(t)) or any(int(y) > year for y in re.findall(r"(?<!\d)(20[2-9]\d)(?!\d)", t))
    return Parsed(bank=bank, action=action, bp=0.0 if action == "維持" else _size(t), prob=_prob(t),
                  stance=stance, marker=m.group(0), later=later, months=sorted(months), days=sorted(days))


# ====================================================================== 預期紀錄（每輪）

def _iso(s: str) -> str:
    """新聞的發布時間字串 → 台灣時區 ISO（讀不懂回空字串）。"""
    s = (s or "").strip()
    if not s:
        return ""
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return ""
    d = d.replace(tzinfo=TW_TZ) if d.tzinfo is None else d.astimezone(TW_TZ)
    return d.isoformat(timespec="minutes")


def _dt(s: str) -> datetime | None:
    try:
        d = datetime.fromisoformat((s or "").strip())
    except ValueError:
        return None
    return d.replace(tzinfo=TW_TZ) if d.tzinfo is None else d.astimezone(TW_TZ)


def _load(path: Path, empty: dict) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else dict(empty)
    except (OSError, ValueError):
        return dict(empty)


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _story_time(r: dict) -> datetime | None:
    """這則稿子『公開』的時間：媒體標的發布時間（不晚於我們看到的時間）；沒有就用我們第一次看到的時間。"""
    seen, pub = _dt(r.get("seen", "")), _dt(r.get("published", ""))
    if pub and (not seen or pub <= seen + timedelta(minutes=5)):
        return pub
    return seen


def observe(items: list, now: datetime | None = None) -> int:
    """新聞標題 → 會前預期紀錄（state/expectations.json）。回傳這次新記的筆數。"""
    conf = _conf()
    if not conf["enabled"]:
        return 0
    now = now or now_tw()
    st = _load(STATE_PATH, {})
    recs: list[dict] = list(st.get("records") or [])
    ids = {r.get("id") for r in recs}
    added = 0
    for it in items:
        if it.source.startswith(_SKIP_SOURCES):
            continue
        title, outlet = clean_title(it.title)
        p = parse(title, now)
        if not p:
            continue
        rid = hashlib.md5(title_key(it.title).encode("utf-8")).hexdigest()[:12]
        if rid in ids:
            continue
        ids.add(rid)
        recs.append({"id": rid, "seen": now.isoformat(timespec="seconds"), "published": _iso(it.published),
                     "bank": p.bank, "action": p.action, "bp": p.bp, "prob": p.prob, "stance": p.stance, "marker": p.marker,
                     "later": p.later, "months": p.months, "days": p.days,
                     "title": title, "outlet": outlet or it.source, "source": it.source, "url": it.url, "rules": RULES_VERSION})
        added += 1
    keep_from = now - timedelta(days=int(conf["keep_days"]))
    kept = [r for r in recs if (_dt(r.get("seen", "")) or now) >= keep_from][-int(conf["max_records"]):]
    if added or len(kept) != len(recs):
        _save(STATE_PATH, {"version": 1, "rules": RULES_VERSION, "records": kept})
    return added


# ====================================================================== 事件日記錄（官方公告出來時）

_RANK = {"降息": -1, "維持": 0, "升息": 1}


def _topic_ok(r: dict, decided: datetime, bank: str) -> bool:
    """這則預期稿講的是不是『這一次』會議：標題寫了日期就看日期、寫了月份就看月份、講明年或再升幾次的不算。"""
    days = set(r.get("days") or [])
    months = set(r.get("months") or [])
    if days:
        okd = {decided.day} | ({(decided - timedelta(days=1)).day} if bank == FED else set())     # 聯準會：美東日期比台北早一天
        okm = {decided.month} | ({(decided - timedelta(days=1)).month} if bank == FED else set())
        return bool(days & okd) and (not months or bool(months & okm))
    if months:
        okm = {decided.month} | ({(decided - timedelta(days=1)).month} if bank == FED else set())
        return bool(months & okm)
    return not r.get("later")


def summarize(records: list[dict], bank: str, decided: datetime, cutoff: datetime, conf: dict | None = None) -> dict:
    """公布前 window_days 天內、這家央行、講這一次會議的預期稿 → 會前預期摘要。"""
    conf = conf or _conf()
    start = decided - timedelta(days=int(conf["window_days"]))
    picked = []
    for r in records:
        if r.get("bank") != bank:
            continue
        t = _story_time(r)
        if t is None or t < start or t >= cutoff or not _topic_ok(r, decided, bank):
            continue
        picked.append((t, r))
    picked.sort(key=lambda x: x[0])
    n = len(picked)
    acts = Counter(r["action"] for _, r in picked)
    ranked = acts.most_common(2)
    top, top_n = ranked[0] if ranked else (None, 0)
    tie = len(ranked) > 1 and ranked[1][1] == top_n
    share = round(top_n / n, 3) if n else 0.0
    consensus = top if (n and not tie and share >= float(conf["min_consensus_share"])) else None
    sizes = Counter(r["bp"] for _, r in picked if r["action"] == consensus and r.get("bp") is not None and consensus != "維持")
    sz = sizes.most_common(2)
    bp_mode = sz[0][0] if sz and not (len(sz) > 1 and sz[1][1] == sz[0][1]) else None
    probs = [r["prob"] for _, r in picked if r.get("prob") is not None and r["action"] == consensus]
    limit = int(conf["evidence_limit"])
    return {
        "n": n, "strong": sum(1 for _, r in picked if r.get("stance") == "strong"),
        "outlets": len({r.get("outlet") for _, r in picked}),
        "by_action": dict(acts), "consensus": consensus, "consensus_share": share,
        "bp_mode": bp_mode, "bp_counts": {f"{k:g}": v for k, v in sizes.items()},
        "prob": ({"n": len(probs), "min": min(probs), "max": max(probs), "median": statistics.median(probs)} if probs else None),
        "first": picked[0][0].isoformat(timespec="minutes") if picked else "",
        "last": picked[-1][0].isoformat(timespec="minutes") if picked else "",
        "window_days": int(conf["window_days"]),
        "evidence": [{"t": t.isoformat(timespec="minutes"), "outlet": r.get("outlet", ""), "action": r["action"], "bp": r.get("bp"),
                      "prob": r.get("prob"), "stance": r.get("stance"), "title": r["title"]} for t, r in picked[-limit:]],
    }


def judge(exp: dict, actual: dict) -> dict:
    """預期 vs 實際。bp_diff＝實際（帶正負號）減預期（帶正負號）：正數＝比預期鷹、負數＝比預期鴿。"""
    a = actual.get("action")
    out = {"verdict": "", "bp_diff": None, "expected_action": exp.get("consensus"), "expected_bp": None,
           "actual_action": a, "actual_bp": actual.get("bp")}
    if a not in _RANK:
        out["verdict"] = "官方公告未能判讀"
        return out
    if not exp.get("n"):
        out["verdict"] = "無預期稿"
        return out
    c = exp.get("consensus")
    if not c:
        out["verdict"] = "預期分歧"
        return out
    exp_bp = None if c == "維持" else exp.get("bp_mode")
    exp_signed = 0.0 if c == "維持" else (_RANK[c] * exp_bp if exp_bp is not None else None)
    out["expected_bp"] = exp_signed
    act_signed = actual.get("bp")
    if exp_signed is not None and act_signed is not None:
        out["bp_diff"] = round(act_signed - exp_signed, 3)
    if _RANK[a] != _RANK[c]:
        out["verdict"] = "比預期鷹" if _RANK[a] > _RANK[c] else "比預期鴿"
    elif out["bp_diff"] is None or abs(out["bp_diff"]) < 0.01:
        out["verdict"] = "符合預期"
    else:
        out["verdict"] = "比預期鷹" if out["bp_diff"] > 0 else "比預期鴿"
    return out


def _times(d: Decision, detected: datetime, conf: dict) -> tuple[datetime, str, datetime]:
    """（公布時間、精度、預期稿截止時間）。官網只有日期的，截止時間＝當天 cutoff_hm 與『我們讀到公告』較早者。"""
    at = (d.at or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", at):
        day = datetime.fromisoformat(at).replace(tzinfo=TW_TZ)
        h, m = (int(x) for x in (conf["cutoff_hm"].get(d.bank) or "23:59").split(":"))
        return day, "date", min(detected, day.replace(hour=h, minute=m))
    t = _dt(at)
    if t is None:
        return detected, "detected", detected
    return t, "minute", min(t, detected)


def _build_event(d: Decision, records: list[dict], now: datetime, conf: dict) -> dict:
    decided, precision, cutoff = _times(d, now, conf)
    actual = {"action": d.action, "bp": d.bp, "step": d.step, "rate_old": d.rate_old, "rate_new": d.rate_new,
              "vote": d.vote, "headline": d.short, "url": d.url}
    exp = summarize(records, d.bank, decided, cutoff, conf)
    return {"id": f"{d.bank}|{decided:%Y-%m-%d}", "bank": d.bank, "type": "利率決議",
            "decided_at": decided.isoformat(timespec="minutes") if precision != "date" else f"{decided:%Y-%m-%d}",
            "precision": precision, "detected_at": now.isoformat(timespec="minutes"),
            "cutoff_at": cutoff.isoformat(timespec="minutes"), "status": "open",
            "actual": actual, "expected": exp, "surprise": judge(exp, actual), "rules": RULES_VERSION}


def _event_times(ev: dict) -> tuple[datetime | None, datetime | None]:
    d = ev.get("decided_at", "")
    decided = datetime.fromisoformat(d).replace(tzinfo=TW_TZ) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else _dt(d)
    return decided, _dt(ev.get("cutoff_at", ""))


def log_decisions(decisions: list[Decision], now: datetime | None = None) -> list[dict]:
    """central_bank.check() 讀到新決議時呼叫：寫一筆事件（會前預期＋實際結果）。同一天同一家央行不重複記。"""
    conf = _conf()
    if not conf["enabled"] or not decisions:
        return []
    now = now or now_tw()
    log_ = _load(EVENT_PATH, {})
    events: list[dict] = list(log_.get("events") or [])
    recs = list(_load(STATE_PATH, {}).get("records") or [])
    made = []
    for d in decisions:
        ev = _build_event(d, recs, now, conf)
        if any(e.get("id") == ev["id"] for e in events):
            continue
        events.append(ev)
        made.append(ev)
    if made:
        _save(EVENT_PATH, {"version": 1, "rules": RULES_VERSION, "events": events})
        write_markdown(events)
    return made


def refresh_events(now: datetime | None = None) -> int:
    """公布後 refresh_hours 小時內，每輪用最新的預期紀錄重算（接住晚到的標題）；過了就定案。回傳有變動的筆數。"""
    conf = _conf()
    if not conf["enabled"]:
        return 0
    now = now or now_tw()
    log_ = _load(EVENT_PATH, {})
    events: list[dict] = list(log_.get("events") or [])
    if not any(e.get("status") == "open" for e in events):
        return 0
    recs = list(_load(STATE_PATH, {}).get("records") or [])
    changed = 0
    for ev in events:
        if ev.get("status") != "open":
            continue
        det = _dt(ev.get("detected_at", ""))
        if det and now - det > timedelta(hours=float(conf["refresh_hours"])):
            ev["status"] = "final"
            changed += 1
            continue
        decided, cutoff = _event_times(ev)
        if not decided or not cutoff:
            continue
        exp = summarize(recs, ev["bank"], decided, cutoff, conf)
        sur = judge(exp, ev["actual"])
        if exp != ev.get("expected") or sur != ev.get("surprise"):
            ev["expected"], ev["surprise"] = exp, sur
            changed += 1
    if changed:
        _save(EVENT_PATH, {"version": 1, "rules": RULES_VERSION, "events": events})
        write_markdown(events)
    return changed


def _expect_text(exp: dict) -> str:
    if not exp.get("n"):
        return "沒有預期稿"
    parts = [f"{a}×{k}" for a, k in sorted((exp.get("by_action") or {}).items(), key=lambda x: -x[1])]
    size = f" {exp['bp_mode']:g}bp" if exp.get("consensus") not in (None, "維持") and exp.get("bp_mode") else ""
    prob = exp.get("prob")
    ptxt = f"，標題寫的機率 {prob['min']:g}～{prob['max']:g}%" if prob and prob["min"] != prob["max"] else (f"，標題寫的機率 {prob['max']:g}%" if prob else "")
    return f"{'、'.join(parts)}（共 {exp['n']} 則）" + (f"→ 共識：{exp['consensus']}{size}" if exp.get("consensus") else "→ 沒有共識") + ptxt


def write_markdown(events: list[dict]) -> None:
    """可讀版：state/event_log.md（每次事件有變動就整份重寫）。"""
    rows = ["| 公布時間（台灣） | 央行 | 實際 | 會前預期（標題抽出，不是共識值） | 判斷 |", "|---|---|---|---|---|"]
    for ev in sorted(events, key=lambda e: e.get("decided_at", ""), reverse=True):
        a, s = ev["actual"], ev["surprise"]
        step = f" {a['step']}" if a.get("step") else ""
        rate = f"，{a['rate_old']} → {a['rate_new']}" if a.get("rate_old") and a.get("rate_new") and a["rate_old"] != a["rate_new"] else (f"，{a['rate_new']}" if a.get("rate_new") else "")
        vote = f"（{a['vote']}）" if a.get("vote") else ""
        when = ev["decided_at"].replace("T", " ")[:16] if ev.get("precision") != "date" else ev["decided_at"] + "（官網只有日期）"
        diff = f"（差 {s['bp_diff']:+g}bp）" if s.get("bp_diff") else ""
        rows.append(f"| {when} | {ev['bank']} | {a['action']}{step}{rate}{vote} | {_expect_text(ev['expected'])} | {s['verdict']}{diff}"
                    f"{'' if ev.get('status') == 'final' else '（還在補）'} |")
    text = ("# 事件日記錄（聯準會、台灣央行利率決議）\n\n"
            "由 market_intel/expectations.py 自動寫入：官方公告出來時，把公布前的新聞標題整理成『會前預期』，和官方公告的『實際結果』並排。\n"
            "預期只來自標題文字（沒有市場共識值），大方向可參考、數字不要當精確值。完整內容（每則預期稿的標題、時間、媒體）在 state/event_log.json；"
            "公布前後的價格由台海期權組另存，用事件 id 與公布時間對接。\n\n" + "\n".join(rows) + "\n")
    EVENT_MD_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVENT_MD_PATH.write_text(text, encoding="utf-8")
