"""新聞訊號：依 config/news_keywords.yaml 的關鍵字（漲價、缺貨、擴產、下修…）幫新聞打分數並標出相關個股。"""
from __future__ import annotations

import re

from .. import name_match
from ..fetchers.news import NewsItem


def score_item(item: NewsItem, keywords: dict) -> NewsItem:
    text = f"{item.title} {item.summary}"
    lower = text.lower()
    score, tags = 0.0, []
    # 排除字（凍漲、民生物價等跟個股無關的新聞）
    if any(str(w).lower() in item.title.lower() for w in keywords.get("exclude_words", [])):
        item.score, item.tags = 0.0, []
        return item
    consumer = is_consumer_hike(item, keywords)   # 消費端漲價（餐飲、飲料、連鎖品牌…）：拿掉「漲價」的計分，其他類別照舊
    for cat, spec in (keywords.get("categories") or {}).items():
        if consumer and cat == "漲價":
            continue
        weight = float(spec.get("weight", 1))
        hit = [w for w in spec.get("words", []) if str(w).lower() in lower]
        hit += [m.group(0) for pat in spec.get("patterns", []) if (m := re.search(pat, text, flags=re.I))]  # 正規表示式（詞序不固定的說法）
        if hit:
            score += weight
            tags.append(f"{cat}({hit[0]})")
    spec = keywords.get("price_letter") or {}
    letter = None if consumer else detect_price_letter(item, spec)
    if letter or any(t.startswith("漲價") for t in tags):
        item.themes = hike_themes(text, spec)
    # 漲價信要對得到個股或產業族群才算（排除手機、天然氣這類民生漲價）
    if letter and (item.codes or item.themes or item.source.startswith("MOPS")):
        tag, weight = letter
        score += weight
        tags.insert(0, tag)
    item.score = score
    item.tags = tags
    return item


def _hit(word, text: str, lower: str) -> bool:
    """詞有沒有出現在文字裡。英文詞要是獨立的字（可加複數、後面可接數字，例如 DDR5、DRAMs）：
    短代號（InP、NOR）不會再誤中 input、minor；中文詞照舊子字串比對。"""
    w = str(word)
    if not w:
        return False
    if w.isascii():
        return re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?:s|es)?(?![A-Za-z])", text, flags=re.I) is not None
    return w.lower() in lower


def has_hike_wording(item: NewsItem, keywords: dict) -> bool:
    """標題＋摘要有沒有漲價說法：「漲價」類別的字詞、漲價信的樣式，重大訊息再加正式公告的樣式。"""
    text = f"{item.title} {item.summary}"
    lower = text.lower()
    cat = (keywords.get("categories") or {}).get("漲價") or {}
    if any(str(w).lower() in lower for w in cat.get("words", [])):
        return True
    spec = keywords.get("price_letter") or {}
    pats = list(spec.get("patterns", [])) + (list(spec.get("official_patterns", [])) if item.source.startswith("MOPS") else [])
    return any(re.search(p, text, flags=re.I) for p in pats)


def has_supply_evidence(text: str, keywords: dict) -> bool:
    """有沒有供應鏈證據：漲價信的產品詞（MLCC、DRAM、玻纖布…）、供需偵測的關鍵原料（鎵、稀土、載板…）、consumer_hike.keep_words。"""
    lower = text.lower()
    words = list((keywords.get("price_letter") or {}).get("product_themes") or {})
    words += list((keywords.get("consumer_hike") or {}).get("keep_words") or [])
    words += str((keywords.get("supply_shock") or {}).get("relevance_words") or "").split("|")      # 單純的詞表（用 | 隔開），逐詞比對才能做英文的整字判斷（chip 不會誤中 Chipotle）
    return any(_hit(w, text, lower) for w in words)


_CJK = re.compile(r"[\u3400-\u9fff]")           # 有中文字（含擴充 A 區）


def has_exempt_word(item: NewsItem, keywords: dict) -> bool:
    """標題有沒有 hardware_words（手機、相機、筆電…：漲價常是記憶體、零組件成本轉嫁的結果）、stock_words（目標價、EPS、漲價股…：個股評論與漲價題材文章）
    或 finance_words（期貨、選擇權、保證金、Fed、台股…：金融商品相關，使用者要先留意）。只在「中文漲價要有證據」這條規則用；只看標題。"""
    cfg = keywords.get("consumer_hike") or {}
    title = item.title
    lower = title.lower()
    return any(_hit(w, title, lower) for key in ("hardware_words", "stock_words", "finance_words") for w in cfg.get(key) or [])


def is_consumer_hike(item: NewsItem, keywords: dict) -> bool:
    """跟供應鏈無關的漲價新聞（設定在 config/news_keywords.yaml 的 consumer_hike），回 True 就不計漲價分、不推播、不當選股／研究依據。要先有漲價說法，再看：
    1. 消費端：標題含 title_words（餐飲、飲料、連鎖品牌、民生規費…），而且標題＋摘要找不到供應鏈證據；
    2. 沒有證據：標題沒點名追蹤的個股（item.codes）、不是公司自己的重大訊息、找不到供應鏈證據，而且——
       外電（標題沒有中文字，english_needs_evidence）：汽車、電費、串流訂閱這類；
       中文（chinese_needs_evidence，2026-12-18 使用者：漲價要有供應鏈證據）：拖救費、停車費、鱔魚意麵這類說不完的民生漲價，
       除非標題有 hardware_words（手機、相機、筆電…）、stock_words（目標價、EPS、漲價股…）或 finance_words（期貨、選擇權、保證金、Fed、台股…）。
    沒有設定 consumer_hike 或 enabled: false 就一律回 False（舊行為）。"""
    cfg = keywords.get("consumer_hike") or {}
    if not cfg.get("enabled", True) or not (cfg.get("title_words") or cfg.get("english_needs_evidence") or cfg.get("chinese_needs_evidence")):
        return False
    if not has_hike_wording(item, keywords) or has_supply_evidence(f"{item.title} {item.summary}", keywords):
        return False
    title = item.title.lower()
    if any(str(w).lower() in title for w in cfg.get("title_words") or []):
        return True
    if item.codes or item.source.startswith("MOPS"):         # 點名追蹤的個股、公司自己的公告：算有證據
        return False
    if _CJK.search(item.title):
        return bool(cfg.get("chinese_needs_evidence")) and not has_exempt_word(item, keywords)
    return bool(cfg.get("english_needs_evidence"))


def detect_price_letter(item: NewsItem, spec: dict) -> tuple[str, float] | None:
    """偵測漲價信：公開資訊觀測站正式公告優先，其次是媒體報導公司發漲價信。"""
    if not spec:
        return None
    text = f"{item.title} {item.summary}"
    if item.source.startswith("MOPS"):
        for pat in spec.get("official_patterns", []):
            m = re.search(pat, text)
            if m and not re.search(r"(不|未|無|暫不|沒有)(調整|調漲|調升)", text):
                return f"公司公告漲價({m.group(0)[:12]})", float(spec.get("official_weight", 6))
    for pat in spec.get("patterns", []):
        m = re.search(pat, text, flags=re.I)
        if m:
            return f"漲價信({m.group(0)[:12]})", float(spec.get("weight", 5))
    return None


def hike_themes(text: str, spec: dict) -> list[str]:
    """漲價新聞提到哪些產品 → 對應的受惠族群。"""
    out = []
    lower = text.lower()
    for kw, theme in (spec.get("product_themes") or {}).items():
        if _hit(kw, text, lower) and theme not in out:
            out.append(theme)
    return out


def is_price_letter(item: NewsItem) -> bool:
    return any(t.startswith(("漲價信", "公司公告漲價")) for t in item.tags)


def tag_codes(item: NewsItem, name_to_code: dict[str, str], us_symbols: set[str] | None = None,
              all_codes: set[str] | None = None) -> NewsItem:
    """在標題中找出台股名稱/代號、美股代號。"""
    text = item.title
    codes = list(item.codes)
    valid = set(all_codes or ()) | set(name_to_code.values())
    # 只認「(2330)」「2330-TW」「2330 台積電」這類寫法，避免把年份 2027 當成代號
    for m in re.finditer(r"[(（](\d{4,6})[)）\-]|(?<!\d)(\d{4,6})-TW|(?<![\d.])(\d{4,6})\s+(\S{2,})", text):
        code = m.group(1) or m.group(2) or m.group(3)
        if code not in valid:
            continue
        if m.group(3) and not any(name_match.has_name(text, n) for n, c in name_to_code.items() if c == code):
            continue  # 「2027 財年」這種數字後面不是公司名稱，不算
        codes.append(code)
    for name, code in name_to_code.items():
        if len(name) >= 2 and name_match.has_name(text, name):  # 「東南亞」裡的「南亞」不算（見 name_match）
            codes.append(code)
    if us_symbols:
        for tok in re.findall(r"\b[A-Z]{1,5}\b", text):
            if tok in us_symbols:
                codes.append(tok)
    item.codes = list(dict.fromkeys(codes))
    return item


def is_market_wrap(item: NewsItem, spec: dict | None) -> bool:
    """鉅亨網的美股／台股盤後、早盤綜述（標題講大盤、指數、費半、權值股的整體走勢，不帶個股利多利空字詞，打分數是 0 會被濾掉）。
    spec＝config/news_keywords.yaml 的 market_wrap；標題要符合 title_patterns 之一，而且是鉅亨網的稿。"""
    if not spec or item.source != "鉅亨網":
        return False
    return any(re.search(p, item.title) for p in spec.get("title_patterns") or [])


def rank(items: list[NewsItem], keywords: dict, name_to_code: dict[str, str], us_symbols: set[str] | None = None,
         min_score: float | None = None, all_codes: set[str] | None = None) -> list[NewsItem]:
    for it in items:
        tag_codes(it, name_to_code, us_symbols, all_codes)  # 先標個股，漲價信判斷需要
        score_item(it, keywords)
    threshold = keywords.get("min_score", 1) if min_score is None else min_score
    hits = [it for it in items if abs(it.score) >= threshold]
    return sorted(hits, key=lambda it: (abs(it.score), bool(it.codes)), reverse=True)
