"""消費端漲價（餐飲、飲料、連鎖品牌、民生規費）不抓：只拿掉「漲價」的計分，供應鏈漲價與其他類別照舊。

2026-12-02 使用者：春水堂這類漲價新聞不用抓，專注供應鏈漲價、族群資金流入會不會帶動漲價。
"""
from __future__ import annotations

import copy

import pytest

from market_intel import config
from market_intel.analysis import news_signals as ns
from market_intel.analysis import picks
from market_intel.fetchers import news


@pytest.fixture(scope="module")
def kw() -> dict:
    return config.news_keywords()


def score(title: str, kw: dict, source: str = "Google新聞", summary: str = "", codes=None):
    return ns.score_item(news.NewsItem(source, title, summary=summary, codes=list(codes or [])), kw)


CONSUMER = [
    "壽司郎、瓦城、春水堂接連漲價 餐飲營收增幅追不上外食物價 業者調價前該做的3件事",
    "〈消費趨勢〉餐飲漲價潮來襲 路易莎、麥味登恐跟進",
    "快訊／漢來海港漲價了！明年3月起貴40元 平日晚餐破千",
    "漢來海港buffet明年3月起漲價 平日午餐漲破1000元",
    "麥當勞 12月起 薯條漲價5元",
    "雀巢日本宣布美祿等5項產品漲價 漲幅最高約25%",
    "技術士技能檢定明年元旦起漲價 學術科平均漲幅16%",
    "星巴克 咖啡 全面調漲 每杯貴5元",
    # 2026-12-17 使用者：蘇媽媽湯圓漲價（+3，剛好過推播門檻）被推播，這種食品民生漲價不需要抓
    "蘇媽媽施家湯圓漲510元 南門湯圓老店元旦起喊漲",
    "獨家原因曝光 雞蛋不缺卻漲價 春節前擬維持批發每台斤52元",
    "月餅禮盒年年漲價 今年再貴一成",
    "年菜預購開跑 價格調漲5%",
]

FOOD_WORDS = ["湯圓", "元宵", "水餃", "粽子", "月餅", "年菜", "冬至", "食用油", "沙拉油", "豆漿", "雞蛋", "蛋價", "米價", "豬肉", "醬油", "麵粉"]

SUPPLY_CHAIN = [
    ("富喬玻纖布喊漲三成", {"漲價信", "漲價"}),
    ("國巨(2327)發漲價信 MLCC 調漲報價10%", {"漲價信", "漲價"}),
    ("三星 DRAM 全面漲價 合約價調漲15%", {"漲價信", "漲價"}),
    ("1303南亞12月明年1月持續漲價", {"漲價"}),
    ("中系功率半導體再掀漲價潮 揚杰科技年內二度調升價格", {"漲價"}),
    ("大陸輪胎業掀集體漲價潮 業者不排除下月還有一波", {"漲價"}),
    ("記憶體漲價持續衝擊2027手機市況 折疊機出貨逆勢上看4000萬支", {"漲價"}),
    ("蘋果要漲價了 庫克認了成本撐不住", {"漲價"}),   # 手機漲價是成本轉嫁的結果，仍當供應鏈線索（使用者可自行加進 title_words）
]


@pytest.mark.parametrize("title", CONSUMER)
def test_consumer_price_hikes_score_zero(title, kw):
    it = score(title, kw)
    assert ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score == 0 and it.tags == [] and it.themes == []


@pytest.mark.parametrize("word", FOOD_WORDS)
def test_food_and_grocery_hikes_are_consumer(word, kw):
    """食品民生品項（湯圓、年菜、食用油…）的漲價一律不計分；同一批字詞都要在設定檔裡。"""
    assert word in kw["consumer_hike"]["title_words"]
    title = f"{word}全面漲價 明年元旦起生效"
    it = score(title, kw)
    assert ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score == 0 and it.tags == [] and it.themes == []


def test_su_mama_tangyuan_headline_no_longer_reaches_push_threshold(kw):
    """12/17 17:39 真實標題：改前 +3（漲價(喊漲)）剛好過盤中推播門檻 3；改後 0 分，不會進推播。"""
    title = "蘇媽媽施家湯圓漲510元 南門湯圓老店元旦起喊漲"
    off = copy.deepcopy(kw)
    off["consumer_hike"]["title_words"] = [w for w in kw["consumer_hike"]["title_words"] if w not in FOOD_WORDS]
    before, after = score(title, off), score(title, kw)
    assert before.score == 3 and [t.split("(")[0] for t in before.tags] == ["漲價"]
    assert after.score == 0 and after.tags == []


@pytest.mark.parametrize("title,tags", SUPPLY_CHAIN)
def test_supply_chain_price_hikes_still_count(title, tags, kw):
    it = score(title, kw)
    assert not ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score >= 3
    assert tags <= {t.split("(")[0] for t in it.tags}


def test_consumer_filter_changes_only_consumer_titles(kw):
    """真實設定：關掉過濾前後，只有消費端標題的分數不一樣；供應鏈標題一個字都沒動。"""
    off = copy.deepcopy(kw)
    off["consumer_hike"]["enabled"] = False
    for title in CONSUMER:
        assert score(title, off).score >= 3, "關掉過濾就是舊行為（漲價 +3）"
    for title, _ in SUPPLY_CHAIN:
        a, b = score(title, off), score(title, kw)
        assert (a.score, a.tags, a.themes) == (b.score, b.tags, b.themes)


def test_consumer_item_keeps_its_other_categories(kw):
    """只拿掉「漲價」：同一則新聞的營收創高、法說上修照舊計分。"""
    it = score("瓦城漲價 前三季營收創新高 年增6%", kw)
    assert it.tags and all(not t.startswith("漲價") for t in it.tags)
    assert {t.split("(")[0] for t in it.tags} == {"營運上修"} and it.score == 2


def test_supply_evidence_overrides_consumer_words(kw):
    """標題有消費字眼、但標題或摘要有供應鏈證據（產品詞、關鍵原料）→ 不當消費端。"""
    assert not ns.is_consumer_hike(news.NewsItem("g", "晶片漲價 衝擊手搖飲 智慧販賣機"), kw)
    assert not ns.is_consumer_hike(news.NewsItem("g", "咖啡機廠喊漲 MLCC 成本上升"), kw)
    assert not ns.is_consumer_hike(news.NewsItem("g", "餐飲設備廠漲價", summary="不銹鋼 原料價格大漲"), kw)
    assert ns.is_consumer_hike(news.NewsItem("g", "餐飲設備廠漲價", summary="人事成本上升"), kw)


def test_no_hike_wording_is_not_flagged(kw):
    """消費字眼本身不算：沒有漲價說法的新聞不受影響（王品營收新聞照舊計分）。"""
    it = score("王品11月營收創新高 年增8%", kw)
    assert not ns.is_consumer_hike(it, kw)
    assert it.score == 2


def test_price_letter_from_consumer_company_is_dropped(kw):
    it = score("瓦城(2729)發漲價信 全品牌調漲5%", kw, codes=["2729"])
    assert not ns.is_price_letter(it) and it.score == 0
    mops = score("2729 瓦城：公告調整部分產品價格", kw, source="MOPS重大訊息(上櫃)", codes=["2729"])
    assert not ns.is_price_letter(mops) and mops.score == 0
    # 工業公司的正式公告照舊
    ok = score("2327 國巨：公告調整被動元件產品價格", kw, source="MOPS重大訊息(上市)", codes=["2327"])
    assert ns.is_price_letter(ok) and ok.score >= 6


def test_disabled_or_missing_config_keeps_old_behaviour(kw):
    title = CONSUMER[0]
    missing = {k: v for k, v in kw.items() if k != "consumer_hike"}
    assert score(title, missing).score >= 3 and not ns.is_consumer_hike(news.NewsItem("g", title), missing)
    off = copy.deepcopy(kw)
    off["consumer_hike"]["enabled"] = False
    assert score(title, off).score >= 3
    empty = copy.deepcopy(kw)
    empty["consumer_hike"]["title_words"] = []
    assert score(title, empty).score >= 3


def test_config_words_are_clean(kw):
    """空字串會讓每則新聞都被當成消費端漲價——設定檔裡不准有。"""
    cfg = kw["consumer_hike"]
    for key in ("title_words", "keep_words"):
        assert cfg[key] and all(isinstance(w, str) and w.strip() == w and len(w) >= 2 for w in cfg[key]), key
    assert len(set(map(str.lower, cfg["title_words"]))) == len(cfg["title_words"])


def test_rank_and_picks_ignore_consumer_hike(kw):
    """排名（推播、研究自動偵測、盤後報告共用）不再出現春水堂；選股也不替瓦城加新聞分與漲價分。"""
    items = [news.NewsItem("Google新聞", CONSUMER[0]),
             news.NewsItem("Google新聞", "國巨(2327)發漲價信 MLCC 調漲報價10%")]
    ranked = ns.rank(items, kw, {"瓦城": "2729", "國巨": "2327"}, set(), min_score=1, all_codes={"2729", "2327"})
    assert [it.title for it in ranked] == ["國巨(2327)發漲價信 MLCC 調漲報價10%"]
    by_code = picks.news_by_code(ns.rank(items, kw, {"瓦城": "2729", "國巨": "2327"}, set(), min_score=0, all_codes={"2729", "2327"}))
    assert "2729" not in by_code
    assert by_code["2327"]["hike"] and by_code["2327"]["letter"]


def test_push_news_neither_pushes_nor_prefetches_consumer_hike(tmp_path, monkeypatch, kw):
    from market_intel import cli, research
    monkeypatch.setattr(research, "ROOT", tmp_path)
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "seen_news.json").write_text("[]", encoding="utf-8")
    consumer = news.NewsItem("Google新聞", "王品、瓦城、春水堂接連漲價 餐飲業者供應鏈名單", url="https://example.com/c")
    supply = news.NewsItem("Google新聞", "國巨(2327)、華新科(2492)發漲價信 MLCC 調漲報價10% 供應鏈名單", url="https://example.com/s")
    listings = {"2727": {"name": "王品"}, "2729": {"name": "瓦城"}, "2327": {"name": "國巨"}, "2492": {"name": "華新科"}}
    monkeypatch.setattr(cli, "collect_news", lambda full=False: [consumer, supply])
    monkeypatch.setattr(cli, "_name_to_code", lambda l: {"王品": "2727", "瓦城": "2729", "國巨": "2327", "華新科": "2492"})
    monkeypatch.setattr(cli, "_us_symbols", lambda: set())
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "mops_to_push", lambda *a, **k: [])
    monkeypatch.setattr(cli.signals, "process", lambda *a, **k: [])
    monkeypatch.setattr(cli, "supply_shocks", lambda *a, **k: [])
    monkeypatch.setattr(cli, "major_events", lambda *a, **k: [])
    sent, prefetched = [], []
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market": sent.append(text) or True)
    monkeypatch.setattr(cli.prefetch, "from_news", lambda title, codes, listings, url="": prefetched.append(title) or [])
    cli.push_news(listings, 3)
    assert prefetched == [supply.title]
    assert sent and all("春水堂" not in t and "瓦城" not in t for t in sent)
    assert any("國巨" in t or "MLCC" in t for t in sent)


# ---------------------------------------------------------------- 外電：要有供應鏈證據才算漲價

ENGLISH_OFF_CHAIN = [
    "Hyundai announces price hike of up to Rs 8,000 across select models from Dec 1 - The Statesman",
    "Audi India announces price hike of up to 2 pc amid rising input costs - The Hawk",       # input 不是 InP
    "Hyundai Motor India Ltd plans minor price increase from Dec 1, 2026 - EquityBulls",      # minor 不是 NOR
    "Xfinity Price Increase Could Be A Game Changer For Comcast (CMCSA) - Yahoo Finance",
    "Chancellor urges Londoners to lock in energy bills ahead of £440 price hike - AOL.co.uk",
    "Soybean oil price increased by 3 taka per liter, new price is 207 taka",
    "Chipotle announces price increase as beef costs climb",                                  # chip 不是 chip（晶片）
]

ENGLISH_SUPPLY_CHAIN = [
    "Super Micro stock jumps on Huang's reinstatement, AI server price hike report - StreetInsider",
    "Apple, Samsung Raise Prices as Memory Chip Shortage Grows - Wisevoter",
    "Samsung announces DRAM price hike of 15% for Q1",
    "TSMC to raise prices on advanced nodes next year",
    "Shanling and ONIX Raise Prices on 19 Hi-Fi Products as Rising Component Costs Hit Consumers Again",
    "Corning announces optical fiber price increase as AI data center demand surges",
    "DDR5 price hike ahead as DRAMs run short",
]


@pytest.mark.parametrize("title", ENGLISH_OFF_CHAIN)
def test_english_price_hikes_without_supply_chain_evidence_do_not_count(title, kw):
    it = score(title, kw)
    assert ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score == 0 and it.tags == [] and it.themes == []


@pytest.mark.parametrize("title", ENGLISH_SUPPLY_CHAIN)
def test_english_supply_chain_price_hikes_still_count(title, kw):
    it = score(title, kw)
    assert not ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score >= 3 and any(t.startswith("漲價") for t in it.tags)


def test_english_hike_naming_a_tracked_stock_counts_and_flag_turns_the_rule_off(kw):
    named = news.NewsItem("Yahoo Finance", "Acme Corp announces price increase for Q1", codes=["ACME"])
    assert not ns.is_consumer_hike(named, kw) and ns.score_item(named, kw).score >= 3
    plain = "Acme Corp announces price increase for Q1"
    assert ns.is_consumer_hike(news.NewsItem("g", plain), kw)
    off = copy.deepcopy(kw)
    off["consumer_hike"]["english_needs_evidence"] = False
    assert not ns.is_consumer_hike(news.NewsItem("g", plain), off) and score(plain, off).score >= 3
    assert ns.is_consumer_hike(news.NewsItem("g", CONSUMER[0]), off)            # 中文消費端的規則不受影響


def test_chinese_titles_are_not_treated_as_english(kw):
    """沒有消費字眼的中文漲價新聞，不管有沒有證據都照舊（中文只用消費字眼清單排除）。"""
    for title in ("類比IC漲價潮 延燒至2027", "大陸輪胎業掀集體漲價潮 業者不排除下月還有一波", "禾聯碩漲價 毛利將向上"):
        assert not ns.is_consumer_hike(news.NewsItem("g", title), kw) and score(title, kw).score >= 3


def test_product_theme_keys_match_whole_words_only(kw):
    spec = kw["price_letter"]
    assert ns.hike_themes("DDR5 price hike", spec) == ["記憶體"] and ns.hike_themes("DRAM價格續漲", spec) == ["記憶體"]
    assert ns.hike_themes("NOR Flash 報價調漲", spec) == ["記憶體"]
    assert ns.hike_themes("minor price hike on input costs", spec) == []         # 以前 minor→NOR、input→InP 會被當成記憶體、光通訊雷射


def test_stock_price_phrase_is_not_a_price_hike(kw):
    assert score("今日最夯股／統一連二日量漲價增 挑戰前高可期？", kw).score == 0
