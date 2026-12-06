"""即時事件判讀（2026-12-07）：快訊 → 自動查真偽 → 列情緒面受惠族群，並把研究庫標『受傷』的公司列在旁邊。

起因：2026-12-06 22:19 金十快訊「美國司法部長：沒有證據表明英偉達或黃仁勳犯罪」（轉述 ABC）。新聞流程 23:23 才讀到中文標題（晚約 1 小時），
而且沒有規則處理：沒推播、沒查真偽、沒列受惠股。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from market_intel import cli, notify, research, verify
from market_intel.fetchers import news
from market_intel.fetchers.news import NewsItem
from market_intel.utils import TW_TZ

NOW = datetime(2026, 12, 7, 0, 30, tzinfo=TW_TZ)


def _rss(items: list[tuple[str, str, str, datetime]]) -> str:
    """Google 新聞 RSS：(標題, 媒體名, 媒體網址, 時間)。"""
    rows = "".join(
        f"<item><title>{t} - {p}</title><link>https://news.google.com/x/{i}</link>"
        f"<pubDate>{d.astimezone(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate>"
        f"<source url=\"{u}\">{p}</source></item>" for i, (t, p, u, d) in enumerate(items))
    return f"<?xml version=\"1.0\"?><rss><channel>{rows}</channel></rss>"


T0 = NOW - timedelta(hours=2)
ABC = ("Blanche: Justice Department has absolutely no evidence Huang, Nvidia committed crime", "ABC News", "https://abcnews.go.com", T0)
BBG = ("Nvidia, CEO Huang Not Accused of Crimes, DOJ's Blanche Says", "Bloomberg", "https://www.bloomberg.com", T0 + timedelta(minutes=20))
CNBC = ("DOJ says no evidence Nvidia or Huang committed a crime", "CNBC", "https://www.cnbc.com", T0 + timedelta(minutes=45))
PHEMEX = ("Nvidia jumps 5.5% in grey market after AG confirms no evidence", "Phemex", "https://phemex.com", T0 + timedelta(minutes=30))
YAHOO = ("DOJ finds no evidence of crimes by Nvidia", "Yahoo Finance", "https://finance.yahoo.com", T0 + timedelta(minutes=50))
LOCAL = ("司法部長稱無證據 輝達黃仁勳", "某地方報", "https://example-local-news.com", T0 + timedelta(minutes=60))
DOJ = ("Statement by the Attorney General", "Department of Justice", "https://www.justice.gov", T0 + timedelta(minutes=10))


def _judge(*items):
    return verify.judge(verify.parse_google_rss(_rss(list(items))), now=NOW)


def test_verify_levels_follow_independent_outlets_not_reposts():
    assert _judge(ABC, BBG, CNBC).level == "高"                    # 三家一線媒體各自報導
    assert _judge(DOJ, ABC).level == "高"                          # 第一手（司法部網站）＋一線媒體
    assert _judge(ABC, BBG).level == "中"                          # 兩家一線
    assert _judge(ABC, BBG, LOCAL).level == "高"                   # 兩家一線＋第三家獨立媒體：事件本身可信
    assert _judge(ABC, LOCAL).level == "中"                        # 一線＋一般媒體
    assert _judge(ABC).level == "低"                               # 只有一家
    assert _judge(PHEMEX, YAHOO).level == "低"                     # 只有聚合站、加密新聞站：轉載不算獨立
    assert _judge().level == "無"
    v = _judge(ABC, BBG, CNBC, PHEMEX, YAHOO)
    assert v.tier1 == ["ABC News", "Bloomberg", "CNBC"] and v.aggregators == ["Phemex", "Yahoo Finance"]
    assert v.earliest == T0                                        # 最早的一線報導時間；聚合站不算
    assert verify.classify("Reuters") == "tier1" and verify.classify("鉅亨網") == "tier1" and verify.classify("Crypto Briefing") == "aggregator"
    assert verify.classify("某網站", "https://www.sec.gov/x") == "primary"
    assert verify.classify("Microsoft News", "https://www.microsoft.com") == "other"         # ft.com 不會誤中 microsoft.com
    assert verify.classify("Apple Insider", "https://appleinsider.com") == "other"           # ap 不會誤中 apple
    assert verify.classify("ABC News", "https://abcnews.go.com") == "tier1" and verify.classify("", "https://www.wsj.com") == "tier1"


def test_verify_counts_each_outlet_once_and_ignores_old_items():
    again = ("Another ABC story", "ABC News", "https://abcnews.go.com", T0 + timedelta(minutes=5))
    old = ("Old BBG story", "Bloomberg", "https://www.bloomberg.com", NOW - timedelta(hours=80))
    v = _judge(ABC, again, old)
    assert v.tier1 == ["ABC News"] and v.level == "低"             # 同一家兩則只算一次；80 小時前的報導不算


def test_verify_line_texts_and_failure_is_silent():
    high = verify.format_line(_judge(ABC, BBG, CNBC, DOJ))
    assert "高" in high and "ABC News" in high and "第一手" in high and "Department of Justice" in high
    assert "中" in verify.format_line(_judge(ABC, BBG)) and "別追價" in verify.format_line(_judge(ABC, BBG))
    low = verify.format_line(_judge(PHEMEX))
    assert "低" in low and "先當傳聞" in low and "Phemex" in low
    assert "查不到其他媒體" in verify.format_line(_judge())
    assert verify.format_line(None) == ""                          # 查證本身失敗就不放，免得誤導


def test_verify_check_survives_failing_queries():
    calls = []

    def fake(q):
        calls.append(q)
        if "壞" in q:
            raise RuntimeError("網路失敗")
        return verify.parse_google_rss(_rss([ABC, BBG]))

    v = verify.check(["Nvidia Huang", "壞的查詢"], fetch=fake, now=NOW)
    assert calls == ["Nvidia Huang", "壞的查詢"] and v is not None and v.level == "中"      # 一個失敗不影響另一個
    assert verify.check(["壞的查詢"], fetch=fake, now=NOW) is None                         # 全失敗＝None（不推錯的結論）


def test_impact_labels_lists_recent_hurt_companies_only(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "now_tw", lambda: NOW)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "research" / "index.json")
    (tmp_path / "research" / "data").mkdir(parents=True)

    def put(topic, date, stocks, one_line="", keywords=()):
        research.save_index({**research.load_index(), topic: {"date": date}})
        (research.data_dir() / f"{research.slug(topic)}.json").write_text(json.dumps(
            {"topic": topic, "one_line": one_line, "keywords": list(keywords), "layers": [{"layer": "x", "tw_stocks": stocks}]}, ensure_ascii=False), encoding="utf-8")

    put("供需事件：華碩拿下輝達訂單或認證（傳聞求證）", "2026-12-06", [
        {"code": "2357", "name": "華碩", "role": "r", "impact": "受傷"}, {"code": "2382", "name": "廣達", "role": "r", "impact": "中性"}],
        one_line="輝達要求仁寶、華碩暫停出貨先進 AI 伺服器")
    put("仁寶（2324）題材與產業", "2026-12-05", [{"code": "2324", "name": "仁寶", "role": "r", "impact": "受傷"}],      # 題材名稱沒有輝達，一句話才有
        one_line="12/3 起日經說輝達要求仁寶、華碩暫停出貨", keywords=["仁寶"])
    put("供需事件：輝達舊事件", "2026-10-01", [{"code": "3231", "name": "緯創", "role": "r", "impact": "受傷"}], one_line="暫停出貨")      # 太舊
    put("銅箔供需", "2026-12-05", [{"code": "3037", "name": "欣興", "role": "r", "impact": "受傷"}], one_line="成本壓力")                   # 受傷但和暫停出貨無關
    got = research.impact_labels(["暫停出貨", "合規審查"], days=21)
    assert {c for c, _, _ in got} == {"2357", "2324"}
    assert got[0][0] == "2357"                                                                                                         # 最近的排前面
    assert research.impact_labels(["暫停出貨"], only_codes={"2324"}) == [("2324", "仁寶", "仁寶（2324）題材與產業")]
    assert research.impact_labels([]) == [] and research.impact_labels(["不存在的詞"]) == []


def _setup_events(tmp_path, monkeypatch, verdict):
    monkeypatch.setattr(cli, "now_tw", lambda: NOW)
    monkeypatch.setattr(research, "now_tw", lambda: NOW)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "research" / "index.json")
    monkeypatch.setattr(cli, "MAJOR_PATH", tmp_path / "major.json")
    (tmp_path / "research" / "data").mkdir(parents=True)
    research.save_index({"供需事件：輝達要求仁寶、華碩暫停出貨": {"date": "2026-12-05", "codes": ["2357", "2324"]}})
    (research.data_dir() / "a.json").write_text(json.dumps({"topic": "供需事件：輝達要求仁寶、華碩暫停出貨", "one_line": "輝達要求暫停出貨", "layers": [{"layer": "x", "tw_stocks": [
        {"code": "2357", "name": "華碩", "role": "r", "impact": "受傷"}, {"code": "2324", "name": "仁寶", "role": "r", "impact": "受傷"}]}]},
        ensure_ascii=False), encoding="utf-8")
    sent = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)))
    queries = []
    monkeypatch.setattr(verify, "check", lambda q, **k: (queries.append(list(q)), verdict)[1])
    return sent, queries


LISTINGS = {c: {"name": n} for c, n in {"2382": "廣達", "3231": "緯創", "6669": "緯穎", "2317": "鴻海", "2376": "技嘉", "2357": "華碩", "2324": "仁寶"}.items()}


def test_major_events_legal_relief_headlines_get_verdict_beneficiaries_and_cautions(tmp_path, monkeypatch):
    """12/6 當天實際讀到的三則標題（中文、中文快訊式、英文）都要命中；訊息要有真偽、受惠族群與『研究庫標受傷』的提醒。"""
    sent, queries = _setup_events(tmp_path, monkeypatch, _judge(ABC, BBG, CNBC))
    quiet = [NewsItem(source="Google", title="輝達執行長黃仁勳將三度赴國會作證美股動態", summary=""),
             NewsItem(source="Google", title="黃仁勳出席computex發表演說預告新品", summary=""),
             NewsItem(source="Google", title="司法部會不會撤案？輝達黃仁勳無罪機率曝光", summary=""),                      # 問句與機率：還沒發生
             NewsItem(source="Google", title="輝達調查台廠出貨 仁寶華碩暫停", summary="")]
    assert cli.major_events(quiet, LISTINGS, macro_rows=[]) == [] and sent == []
    real = [NewsItem(source="鉅亨網", title="美司法部目前無證據顯示輝達黃仁勳犯罪", summary="", url="http://x/1"),
            NewsItem(source="鉅亨網", title="台股能喘口氣了！司法部長替黃仁勳背書 輝達暗盤股價狂噴", summary="", url="http://x/2"),
            NewsItem(source="Google新聞[Nvidia]", title="Blanche: Justice Department has 'absolutely' no evidence Huang, Nvidia committed crime - ABC News", summary="", url="http://x/3")]
    assert cli.major_events(real, LISTINGS, macro_rows=[]) == ["龍頭法律風險解除"]
    channel, text = sent[0]
    assert channel == "news" and "無證據顯示輝達黃仁勳犯罪" in text
    assert "真偽查證" in text and "高" in text and "ABC News" in text                       # 先判斷真偽
    assert "AI伺服器｜受惠" in text and "2382 廣達" in text and "情緒面" in text            # 再列受惠族群（情緒面）
    assert "研究庫近期標『受傷』" in text and "2357 華碩" in text and "2324 仁寶" in text   # 仍被暫停出貨的公司別當利多
    assert "供需事件：龍頭企業法律風險解除對AI供應鏈的影響" in text
    assert queries == [["Nvidia Huang Justice Department no evidence", "輝達 黃仁勳 司法部 無證據"]]
    queued = [json.loads(f.read_text(encoding="utf-8")) for f in (tmp_path / "queue").glob("*.json")]
    assert queued and "真偽查證" in queued[0]["trigger"]                                     # 研究員看得到自動查證的結果


def test_major_events_legal_risk_rule_is_separate_and_capped(tmp_path, monkeypatch):
    sent, _ = _setup_events(tmp_path, monkeypatch, None)         # 查證失敗（None）：照推、只是沒有真偽那行
    risk = [NewsItem(source="鉅亨網", title="參議員華倫指控黃仁勳說謊拒握手擬啟動刑事轉介移送司法部", summary="", url="http://x/9")]
    assert cli.major_events(risk, LISTINGS, macro_rows=[]) == ["龍頭法律風險升高"]
    assert "真偽查證" not in sent[0][1] and "AI伺服器｜受傷" in sent[0][1] and "研究庫近期標" not in sent[0][1]
    relief = [NewsItem(source="Google", title="Nvidia, CEO Huang Not Accused of Crimes, DOJ's Blanche Says", summary="")]
    assert cli.major_events(relief, LISTINGS, macro_rows=[]) == ["龍頭法律風險解除"]           # 解除方向的標題不會被風險規則吃掉
    again = [NewsItem(source="Google", title="DOJ finds no evidence of crimes by Nvidia or CEO Jensen Huang", summary="")]
    assert cli.major_events(again, LISTINGS, macro_rows=[]) == ["龍頭法律風險解除"]           # 一天最多 2 則
    assert cli.major_events([NewsItem(source="Google", title="Attorney General says no evidence Nvidia committed crimes", summary="")],
                            LISTINGS, macro_rows=[]) == []


def test_collect_news_always_runs_fast_english_queries(monkeypatch):
    seen = []
    monkeypatch.setattr(news, "fetch_mops", lambda: [])
    monkeypatch.setattr(news, "fetch_cnyes", lambda *a, **k: [])
    monkeypatch.setattr(news, "fetch_google_news", lambda q, lang="zh-TW": (seen.append((lang, q)), [])[1])
    cli.collect_news(full=False)                                  # 盤中監看用的 full=False 也要查英文快訊
    fast = [q for lang, q in seen if lang == "en"]
    assert any("Justice Department" in q for q in fast) and any("subpoena" in q for q in fast)
    assert not any(q == "SpaceX FCC approval satellites" for _, q in seen)   # 原本只在 full 才查的英文查詢不受影響
