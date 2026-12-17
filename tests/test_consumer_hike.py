"""消費端漲價（餐飲、飲料、連鎖品牌、民生規費）不抓：只拿掉「漲價」的計分，供應鏈漲價與其他類別照舊。

2026-12-02 使用者：春水堂這類漲價新聞不用抓，專注供應鏈漲價、族群資金流入會不會帶動漲價。
2026-12-17 使用者：蘇媽媽湯圓漲價被推播，這種不需要抓（加食品民生字詞）。
2026-12-18 使用者：鱔魚意麵漲價又被推播，選「漲價要有供應鏈證據」——中文漲價標題沒有供應鏈證據（產品／原料詞、點名個股、硬體字、個股評論字）就不計漲價分
（chinese_needs_evidence），不再一個字一個字補民生字詞。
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
    ("富喬玻纖布喊漲三成", {"漲價信", "漲價"}, []),
    ("國巨(2327)發漲價信 MLCC 調漲報價10%", {"漲價信", "漲價"}, []),
    ("三星 DRAM 全面漲價 合約價調漲15%", {"漲價信", "漲價"}, []),
    ("1303南亞12月明年1月持續漲價", {"漲價"}, ["1303"]),            # 標題只點名公司：rank() 會先替它標好代號（標題沒有供應鏈字，靠點名個股）
    ("中系功率半導體再掀漲價潮 揚杰科技年內二度調升價格", {"漲價"}, []),
    ("大陸輪胎業掀集體漲價潮 業者不排除下月還有一波", {"漲價"}, []),
    ("記憶體漲價持續衝擊2027手機市況 折疊機出貨逆勢上看4000萬支", {"漲價"}, []),
    ("蘋果要漲價了 庫克認了成本撐不住", {"漲價"}, []),   # 手機漲價是成本轉嫁的結果，仍當供應鏈線索（hardware_words 有「庫克」）
]


# 2026-12-18：12/12～12/17 實際推播過（或會被推播）、跟供應鏈無關的中文漲價標題。消費字眼清單裡沒有這些字，改靠「中文漲價要有供應鏈證據」擋。
NO_EVIDENCE_CHINESE = [
    "鱔魚變少成本高！台南名店鱔魚意麵將漲價",                         # 使用者貼的推播（12/18 00:22）
    "鱔魚變少成本高 台南在地名店鱔魚意麵將漲價",                       # 同一則新聞另一家媒體的標題：相似度剛好沒過去重門檻，會再推一次
    "2027年交通新制一次看 國道拖吊費最高調漲2成 台鐵學生票最低5折",
    "交通116年1月5大新制 國道快速公路拖救費調漲",
    "夜衝武嶺注意了！停車收費明年漲價 這兩處單日最高900元",
    "好市多示警：電視、沙發、床墊恐漲價 2類蔬果也被點名",
    "廢土處理費暴漲711%！國土署揭土資場平均費用反降175% 建商喊漲成本引熱議",
    "DJ在線／高球具漲價漸觸頂 產業轉向技術加值競爭",
    "國旅補助遭批飯店趁機漲價 觀光署研議改直接發給旅客",
    "全台跨年漲價潮 阿里山飆27萬、台北熱區滿房",
    "日本消費稅調降前掀漲價潮 專家估減稅效果有限",
    "水價明年調漲 水利署指示先檢討台水管理面",
    "安心亞被製作人求別漲價 她爽快答應打95折",
]

# 同一批資料裡「該留著」的：有供應鏈字、硬體字、個股評論字，或標題點名追蹤的個股（codes）
EVIDENCE_CHINESE = [
    ("手機漲價潮看不到盡頭 AI排擠產能 明年恐再漲", []),
    ("全球PC大漲價助長通膨 促使各國央行維持鷹派立場", []),
    ("漲潮來襲！電腦、手機、遊戲機全球大漲價", []),
    ("理光預告 RICOH GR IV 系列將於2027年1月6日調漲售價 單機最高上調3萬日圓", []),
    ("漲價效應＋訂單爆滿！這機器人大廠第四季EPS估34元 目標價喊510元", []),
    ("TPU明年迎大爆發 這檔IC設計大廠獲法人列首選 漲價＋產能助攻 目標價喊5400元", []),
    ("轉嫁成本 東京製鐵再度調漲鋼板價格", []),
    ("鈦白粉企業年末集中漲價 生產商幾乎家家排單發貨", []),
    ("類比IC漲價潮 延燒至2027", []),
    ("大陸輪胎業掀集體漲價潮 業者不排除下月還有一波", []),
    ("聯茂營收翻倍創高還能旺多久 比起再漲價這項關鍵指標更值得關注", ["6213"]),       # 只點名公司（rank() 會先標好代號）
    ("億元操盤手3：昔日台積電工程師靠漲價股大賺 明年卻不看好 點名3大新題材", ["2330"]),
]

# 2026-12-18 使用者：金融商品相關的可以先留意——標題在講期貨、選擇權、ETF、保證金、手續費、利率、Fed、台股盤勢的漲價說法，不套「沒證據不計分」
FINANCE_CHINESE = [
    "通膨降不下來 Fed調查企業今年漲價6% 明年擬再漲4.4% 升息壓力未退",
    "盡力保持操作一致性 早上做的SPX看漲價差策略 Credit Spread 入場是根據當前盤面走勢",      # 「看漲價差」是選擇權策略（不是漲價），也是金融商品
    "量先價行成台股止跌指標 靜待補量消化賣壓 資金轉向六大漲價題材黑馬",
    "達人理財：靠漲價股今年大賺160％ 前明星經理人揭3大操盤心法",
    "期交所調漲台指期保證金 12月起生效",
    "券商喊漲手續費 電子下單也調升",
    "ETF管理費調漲 投信公告明年起實施",
    "房貸利率調漲 銀行喊漲新貸利率",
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
    off["consumer_hike"]["chinese_needs_evidence"] = False      # 12/18 加的「中文要有證據」也會擋它；這裡只看食品字詞單獨的效果
    before, after = score(title, off), score(title, kw)
    assert before.score == 3 and [t.split("(")[0] for t in before.tags] == ["漲價"]
    assert after.score == 0 and after.tags == []


@pytest.mark.parametrize("title,tags,codes", SUPPLY_CHAIN)
def test_supply_chain_price_hikes_still_count(title, tags, codes, kw):
    it = score(title, kw, codes=codes)
    assert not ns.is_consumer_hike(news.NewsItem("Google新聞", title, codes=codes), kw)
    assert it.score >= 3
    assert tags <= {t.split("(")[0] for t in it.tags}


def test_consumer_filter_changes_only_consumer_titles(kw):
    """真實設定：關掉過濾前後，只有消費端標題的分數不一樣；供應鏈標題一個字都沒動。"""
    off = copy.deepcopy(kw)
    off["consumer_hike"]["enabled"] = False
    for title in CONSUMER:
        assert score(title, off).score >= 3, "關掉過濾就是舊行為（漲價 +3）"
    for title, _, codes in SUPPLY_CHAIN:
        a, b = score(title, off, codes=codes), score(title, kw, codes=codes)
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
    empty["consumer_hike"].update(title_words=[], english_needs_evidence=False, chinese_needs_evidence=False)      # 三條規則都沒開＝舊行為
    assert score(title, empty).score >= 3 and not ns.is_consumer_hike(news.NewsItem("g", title), empty)


def test_config_words_are_clean(kw):
    """空字串會讓每則新聞都被當成消費端漲價——設定檔裡不准有。"""
    cfg = kw["consumer_hike"]
    for key in ("title_words", "keep_words", "hardware_words", "stock_words", "finance_words"):
        assert cfg[key] and all(isinstance(w, str) and w.strip() == w and len(w) >= 2 for w in cfg[key]), key
        assert len(set(map(str.lower, cfg[key]))) == len(cfg[key]), f"{key} 有重複的字詞"
    assert cfg["chinese_needs_evidence"] is True and cfg["english_needs_evidence"] is True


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


def test_chinese_titles_are_not_judged_by_the_english_rule(kw):
    """中文漲價用自己的規則（chinese_needs_evidence）：關掉它之後，沒有消費字眼的中文漲價新聞照舊（外電規則只管沒有中文字的標題）。"""
    off = copy.deepcopy(kw)
    off["consumer_hike"]["chinese_needs_evidence"] = False
    for title in NO_EVIDENCE_CHINESE:
        assert not ns.is_consumer_hike(news.NewsItem("g", title), off) and score(title, off).score >= 3


def test_product_theme_keys_match_whole_words_only(kw):
    spec = kw["price_letter"]
    assert ns.hike_themes("DDR5 price hike", spec) == ["記憶體"] and ns.hike_themes("DRAM價格續漲", spec) == ["記憶體"]
    assert ns.hike_themes("NOR Flash 報價調漲", spec) == ["記憶體"]
    assert ns.hike_themes("minor price hike on input costs", spec) == []         # 以前 minor→NOR、input→InP 會被當成記憶體、光通訊雷射


def test_stock_price_phrase_is_not_a_price_hike(kw):
    assert score("今日最夯股／統一連二日量漲價增 挑戰前高可期？", kw).score == 0


# ---------------------------------------------------------------- 中文：漲價要有供應鏈證據（2026-12-18）

@pytest.mark.parametrize("title", NO_EVIDENCE_CHINESE)
def test_chinese_price_hikes_without_supply_chain_evidence_do_not_count(title, kw):
    it = score(title, kw)
    assert ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score == 0 and it.tags == [] and it.themes == []


@pytest.mark.parametrize("title,codes", EVIDENCE_CHINESE)
def test_chinese_price_hikes_with_evidence_still_count(title, codes, kw):
    it = score(title, kw, codes=codes)
    assert not ns.is_consumer_hike(news.NewsItem("Google新聞", title, codes=list(codes)), kw)
    assert it.score >= 3 and any(t.startswith("漲價") for t in it.tags)


def test_eel_noodle_push_from_the_screenshot_is_gone(kw):
    """12/18 00:22 使用者貼的推播：改前 +3（漲價(漲價)）剛好過推播門檻 3；改後 0 分。兩個媒體版本都一樣。"""
    off = copy.deepcopy(kw)
    off["consumer_hike"]["chinese_needs_evidence"] = False
    for title in NO_EVIDENCE_CHINESE[:2]:
        before, after = score(title, off), score(title, kw)
        assert before.score == 3 and [t.split("(")[0] for t in before.tags] == ["漲價"]
        assert after.score == 0 and after.tags == []


def test_chinese_rule_only_removes_the_hike_score(kw):
    """沒證據的漲價只拿掉「漲價」那一分：同一則新聞的其他類別（營收創高、法說上修…）照舊。"""
    it = score("好市多商品漲價 台灣區營收創新高 年增9%", kw)
    assert it.tags and all(not t.startswith("漲價") for t in it.tags)
    assert {t.split("(")[0] for t in it.tags} == {"營運上修"} and it.score == 2


def test_chinese_rule_switch_and_independence(kw):
    title = NO_EVIDENCE_CHINESE[0]
    off = copy.deepcopy(kw)
    off["consumer_hike"]["chinese_needs_evidence"] = False
    assert not ns.is_consumer_hike(news.NewsItem("g", title), off) and score(title, off).score >= 3
    assert ns.is_consumer_hike(news.NewsItem("g", CONSUMER[0]), off)             # 消費字眼清單（title_words）不受影響
    only_chinese = copy.deepcopy(kw)
    only_chinese["consumer_hike"]["title_words"] = []
    only_chinese["consumer_hike"]["english_needs_evidence"] = False
    assert ns.is_consumer_hike(news.NewsItem("g", title), only_chinese)           # 只開中文規則也成立
    assert not ns.is_consumer_hike(news.NewsItem("g", "Chipotle announces price increase"), only_chinese)


def test_exempt_words_do_not_rescue_consumer_brands(kw):
    """hardware_words、stock_words 只免除「沒證據」這條；標題有消費品牌（title_words）照樣當消費端。"""
    assert ns.is_consumer_hike(news.NewsItem("g", "麥當勞聯名手機殼漲價 目標價之外還有新品"), kw)
    assert ns.is_consumer_hike(news.NewsItem("g", "星巴克 咖啡 全面調漲 每杯貴5元 手機點餐再折"), kw)
    assert ns.is_consumer_hike(news.NewsItem("g", "王品、瓦城接連漲價 台股餐飲族群 ETF 成分股受惠？"), kw)       # 金融字（台股、ETF）也一樣


def test_company_announcements_count_without_product_words(kw):
    """公司自己的重大訊息（MOPS）調價：標題沒有任何產品詞也算有證據（工業公司的正式公告照舊）。"""
    text = "2002 中鋼：公告調整產品售價"
    for codes in (["2002"], []):
        it = score(text, kw, source="MOPS重大訊息(上市)", codes=codes)
        assert ns.is_price_letter(it) and it.score >= 6
    assert not ns.is_consumer_hike(news.NewsItem("MOPS重大訊息(上市)", text), kw)


def test_rank_uses_company_names_as_evidence(kw):
    """rank() 先依名稱標好個股，標題點名追蹤的公司就算有證據；同一標題沒對到公司就不算。"""
    title = "華新科調漲12月報價 每顆漲價5%"
    named = ns.rank([news.NewsItem("Google新聞", title)], kw, {"華新科": "2492"}, set(), min_score=1, all_codes={"2492"})
    unnamed = ns.rank([news.NewsItem("Google新聞", title)], kw, {}, set(), min_score=1, all_codes=set())
    assert [it.codes for it in named] == [["2492"]] and named[0].score >= 3
    assert unnamed == []


def test_push_news_skips_both_eel_noodle_headlines_but_pushes_supply_chain(tmp_path, monkeypatch, kw):
    """推播端到端：鱔魚意麵兩個版本都不推（也不排連動預研），供應鏈漲價照推。"""
    from market_intel import cli, research
    monkeypatch.setattr(research, "ROOT", tmp_path)
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "seen_news.json").write_text("[]", encoding="utf-8")
    eel_a = news.NewsItem("Google新聞", NO_EVIDENCE_CHINESE[0] + " - 鏡週刊Mirror Media", url="https://example.com/a")
    eel_b = news.NewsItem("Google新聞", NO_EVIDENCE_CHINESE[1] + " - 民視新聞網", url="https://example.com/b")
    supply = news.NewsItem("Google新聞", "玻纖布漲價 富喬(1815)、德宏(5475)受惠 供應鏈名單", url="https://example.com/s")
    listings = {"1815": {"name": "富喬"}, "5475": {"name": "德宏"}}
    monkeypatch.setattr(cli, "collect_news", lambda full=False: [eel_a, eel_b, supply])
    monkeypatch.setattr(cli, "_name_to_code", lambda l: {"富喬": "1815", "德宏": "5475"})
    monkeypatch.setattr(cli, "_us_symbols", lambda: set())
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "mops_to_push", lambda *a, **k: [])
    monkeypatch.setattr(cli.signals, "process", lambda *a, **k: [])
    monkeypatch.setattr(cli, "supply_shocks", lambda *a, **k: [])
    monkeypatch.setattr(cli, "major_events", lambda *a, **k: [])
    sent = []
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market": sent.append(text) or True)
    monkeypatch.setattr(cli.prefetch, "from_news", lambda *a, **k: [])
    cli.push_news(listings, 3)
    assert sent and all("鱔魚" not in t for t in sent)
    assert any("玻纖布" in t for t in sent)


@pytest.mark.parametrize("title", FINANCE_CHINESE)
def test_financial_product_price_hikes_are_kept(title, kw):
    """金融商品相關（期貨保證金、券商手續費、ETF 管理費、房貸利率、Fed、台股盤勢、選擇權策略）的漲價說法照舊計分、照舊推播。"""
    it = score(title, kw)
    assert not ns.is_consumer_hike(news.NewsItem("Google新聞", title), kw)
    assert it.score >= 3 and any(t.startswith("漲價") for t in it.tags)


def test_finance_words_switch_off_with_the_whole_rule(kw):
    """金融字詞只是「沒證據」這條規則的豁免：整條關掉（chinese_needs_evidence: false）就是舊行為；清掉 finance_words 就回到沒有這個豁免。"""
    title = FINANCE_CHINESE[1]
    no_finance = copy.deepcopy(kw)
    no_finance["consumer_hike"]["finance_words"] = []
    assert ns.is_consumer_hike(news.NewsItem("g", title), no_finance) and score(title, no_finance).score == 0
    off = copy.deepcopy(kw)
    off["consumer_hike"]["chinese_needs_evidence"] = False
    assert not ns.is_consumer_hike(news.NewsItem("g", title), off) and score(title, off).score >= 3
