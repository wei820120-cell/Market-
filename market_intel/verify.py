"""即時事件的真偽查證（不用 AI）：同一件事有幾家「獨立媒體」在報、有沒有第一手來源、最早什麼時候。

為什麼需要
- 2026-12-06 22:19 金十快訊「美國司法部長：沒有證據表明英偉達或黃仁勳犯罪」（轉述 ABC）：快訊是二手，要先判斷真偽，才能談對台股的利多。
  當天新聞流程其實 23:23 就讀到中文標題（比快訊晚約 1 小時），但沒有規則處理，所以沒推播、沒查真偽、沒列受惠股。

做法
- 事件規則（config/major_events.yaml）寫 verify_queries；命中時用這些查詢去 Google 新聞（中英文）找同一件事，
  依 Google 回傳的出處（<source>）數有幾家「不同的媒體」，分四級：
    高：有第一手來源（政府、公司官網）加一家一線媒體，或三家以上一線媒體各自報導，或兩家一線加另一家獨立媒體（共三家以上）
    中：兩家以上獨立媒體，其中至少一家一線；或一線媒體加另一家一般媒體
    低：只有一家，或只有聚合站、部落格、加密貨幣新聞站（轉載同一則快訊不算獨立）
    無：查不到其他媒體（剛發生，或來源就是單一快訊）
- 名單（一線、第一手、聚合站）在 config/news_keywords.yaml 的 verify。
- 這個等級只回答「這件事有沒有真的被多家媒體報導」，不回答「報導的內容對不對、影響多大」——內容與影響仍由研究佇列的研究員逐項核對。
"""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus, urlparse

from . import config, net
from .utils import TW_TZ

log = logging.getLogger(__name__)

LEVELS = ("高", "中", "低", "無")
ICON = {"高": "✅", "中": "🟡", "低": "⚠", "無": "⚠"}

DEFAULTS = {
    "primary_domains": ["justice.gov", "sec.gov", "whitehouse.gov", "federalregister.gov", "congress.gov", "commerce.gov", "bis.gov",
                        "nvidia.com", "tsmc.com", "twse.com.tw", "mops.twse.com.tw"],
    "tier1": ["reuters", "bloomberg", "wall street journal", "wsj", "new york times", "nytimes", "financial times", "ft.com",
              "associated press", "ap news", "apnews", "cnbc", "cnn", "abc news", "abcnews", "cbs news", "nbc news", "npr", "bbc",
              "politico", "axios", "washington post", "路透", "彭博", "華爾街日報", "紐約時報", "金融時報", "中央社", "cna",
              "聯合新聞網", "經濟日報", "工商時報", "自由時報", "鉅亨"],
    "aggregators": ["yahoo", "msn", "newsbreak", "phemex", "crypto briefing", "cryptobriefing", "fourweekmba", "tokenpost", "金十", "jin10",
                    "stocktwits", "tradingview", "longbridge", "futunn", "富途", "新浪", "搜狐", "網易", "騰訊", "東方財富", "雪球",
                    "blockonomi", "coinmarketcap", "panews", "odaily", "chainnews"],
    "window_hours": 36,
}


@dataclass
class Mention:
    title: str
    publisher: str
    url: str = ""
    source_url: str = ""
    published: datetime | None = None


@dataclass
class Verdict:
    level: str = "無"
    primary: list[str] = field(default_factory=list)      # 第一手來源（政府、公司官網）
    tier1: list[str] = field(default_factory=list)        # 一線媒體（通訊社、電視網、財經大報）
    other: list[str] = field(default_factory=list)        # 其他獨立媒體
    aggregators: list[str] = field(default_factory=list)  # 聚合站、轉載（不算獨立）
    earliest: datetime | None = None
    n_items: int = 0

    @property
    def independent(self) -> list[str]:
        return self.primary + self.tier1 + self.other


def settings() -> dict:
    cfg = dict(DEFAULTS)
    cfg.update(config.news_keywords().get("verify") or {})
    return cfg


# ---------------------------------------------------------------- 解析與分類

def parse_google_rss(xml_text: str) -> list[Mention]:
    """Google 新聞 RSS：標題「標題 - 媒體」、<source url="媒體網址">媒體名</source>、<pubDate>。"""
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        src = it.find("source")
        publisher = (src.text or "").strip() if src is not None else ""
        source_url = (src.get("url") or "").strip() if src is not None else ""
        title = (it.findtext("title") or "").strip()
        if not publisher and " - " in title:        # 少數項目沒有 <source>：標題結尾「 - 媒體」
            publisher = title.rsplit(" - ", 1)[-1].strip()
        pub = None
        raw = it.findtext("pubDate") or ""
        try:
            pub = parsedate_to_datetime(raw)
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            pub = None
        out.append(Mention(title=title, publisher=publisher, url=(it.findtext("link") or "").strip(), source_url=source_url, published=pub))
    return out


def _domain(url: str) -> str:
    host = urlparse(url if "//" in url else "//" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _hit(token: str, name: str, dom: str) -> bool:
    """名單比對：網域（含「.」）要整段或子網域相符（microsoft.com 不會被 ft.com 吃掉）；中文用包含；英文名稱用單字邊界（ap 不會中 apple）。"""
    t = str(token).lower()
    if "." in t:
        return dom == t or dom.endswith("." + t)
    if re.search(r"[\u4e00-\u9fff]", t):
        return t in name
    return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", name) is not None or t in dom.split(".")


def classify(publisher: str, source_url: str = "", cfg: dict | None = None) -> str:
    """primary（第一手）／tier1（一線媒體）／aggregator（聚合站、轉載）／other（其他媒體）。"""
    cfg = cfg or settings()
    name = (publisher or "").lower()
    dom = _domain(source_url)
    for d in cfg["primary_domains"]:
        if dom == d or dom.endswith("." + d):
            return "primary"
    for a in cfg["aggregators"]:
        if _hit(a, name, dom):
            return "aggregator"
    for t in cfg["tier1"]:
        if _hit(t, name, dom):
            return "tier1"
    return "other"


def _key(m: Mention) -> str:
    """同一家媒體只算一次：優先用網域，沒有就用名稱。"""
    return _domain(m.source_url) or re.sub(r"\W+", "", (m.publisher or m.title).lower())


def judge(mentions: list[Mention], cfg: dict | None = None, *, now: datetime | None = None) -> Verdict:
    cfg = cfg or settings()
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=float(cfg.get("window_hours", 36)))
    seen: dict[str, str] = {}
    v = Verdict()
    for m in sorted(mentions, key=lambda x: x.published or now):
        if m.published and m.published.astimezone(timezone.utc) < cutoff:
            continue
        key = _key(m)
        if not key or key in seen:
            continue
        kind = classify(m.publisher, m.source_url, cfg)
        seen[key] = kind
        name = m.publisher or key
        v.n_items += 1
        if m.published and (v.earliest is None or m.published < v.earliest) and kind != "aggregator":
            v.earliest = m.published
        {"primary": v.primary, "tier1": v.tier1, "other": v.other, "aggregator": v.aggregators}[kind].append(name)
    n1, n_primary, n_other = len(v.tier1), len(v.primary), len(v.other)
    if (n_primary >= 1 and n1 >= 1) or n1 >= 3 or (n1 >= 2 and len(v.independent) >= 3):
        v.level = "高"
    elif n1 >= 2 or (n1 >= 1 and n_other >= 1) or (n_primary >= 1 and n_other >= 1) or n_primary >= 2:
        v.level = "中"
    elif v.n_items:
        v.level = "低"
    return v


# ---------------------------------------------------------------- 抓取與整合

def _lang_of(query: str) -> str:
    return "zh-TW" if re.search(r"[一-鿿]", query) else "en"


def fetch_mentions(query: str) -> list[Mention]:
    lang = _lang_of(query)
    if lang == "zh-TW":
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}+when:1d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    else:
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}+when:1d&hl=en-US&gl=US&ceid=US:en"
    return parse_google_rss(net.get(url, timeout=10, retries=1).text)


def check(queries: list[str], *, fetch=None, cfg: dict | None = None, now: datetime | None = None) -> Verdict | None:
    """用事件規則的查詢（中英文）找同一件事的各家報導並評級。所有查詢都失敗回傳 None（不擋推播）。"""
    fetch = fetch or fetch_mentions
    mentions: list[Mention] = []
    ok = False
    for q in queries:
        try:
            mentions += fetch(q)
            ok = True
        except Exception as e:  # noqa: BLE001
            log.warning("真偽查證 %s 抓取失敗：%s", q, e)
    if not ok:
        return None
    return judge(mentions, cfg, now=now)


def format_line(v: Verdict | None) -> str:
    """推播裡的一行；查證本身失敗（None）就不放，避免誤導。"""
    if v is None:
        return ""
    names = v.independent
    shown = "、".join(names[:4]) + (f" 等 {len(names)} 家" if len(names) > 4 else "")
    when = f"；最早 {v.earliest.astimezone(TW_TZ):%m/%d %H:%M}" if v.earliest else ""
    if v.level == "高":
        first = "（含第一手：" + "、".join(v.primary) + "）" if v.primary else ""
        return f"🔎 真偽查證（自動）：{ICON['高']} 高｜{shown}{first}{when}｜多家獨立媒體各自報導，事件本身可信；內容細節仍待研究核對"
    if v.level == "中":
        return f"🔎 真偽查證（自動）：{ICON['中']} 中｜{shown}{when}｜有獨立媒體報導，但還沒到三家一線或第一手；可信但別追價"
    if v.level == "低":
        agg = f"；聚合站／轉載：{'、'.join(v.aggregators[:3])}" if v.aggregators else ""
        return f"🔎 真偽查證（自動）：{ICON['低']} 低｜只有 {shown or '聚合站'}{agg}｜先當傳聞，等第二家一線媒體或第一手"
    return f"🔎 真偽查證（自動）：{ICON['無']} 查不到其他媒體｜可能剛發生，或來源就是單一快訊；先當傳聞"
