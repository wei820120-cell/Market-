"""行情異動警報後馬上找原因（market_intel/analysis/macro_cause.py，2026-12-31，使用者：機器人有發現銅行情異常就要趕快找）。

範本是 12/31 銅的實際經過：11:16 銅漲超過 3% 推了異動警報，原因（川普拍板精煉銅關稅）11:57 才進新聞庫。
標題照 12/31 抓到的 22 則銅關稅標題、以及同一天不該當成原因的銅價評論。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from market_intel import cli, config, notify, research
from market_intel.analysis import macro_cause as mc
from market_intel.fetchers import macro
from market_intel.fetchers.news import NewsItem
from market_intel.utils import TW_TZ, now_tw

T0 = datetime(2026, 12, 31, 11, 16, tzinfo=TW_TZ)          # 銅警報響起的時間
ALERT = {"key": "HG=F|2026-12-31|up", "symbol": "HG=F", "name": "銅", "direction": "up", "why": "單日 +3.4%", "last": 5.8, "asof": "12/31 11:15"}
TARIFF = "川普拍板精煉銅關稅2027元旦起課15％2028年翻倍至30％"


def alert_at(t: datetime, **kw) -> dict:
    """警報的報價時間比警報早 10 分鐘（算新鮮）；測試用真實『現在』時，警報的 asof 要跟著現在走，不然會被當成過時的報價。"""
    return {**ALERT, "asof": f"{t - timedelta(minutes=10):%m/%d %H:%M}", **kw}


def item(title: str, published: str = "", source: str = "鉅亨網", url: str = "") -> NewsItem:
    return NewsItem(source=source, title=title, url=url or f"https://example.com/{abs(hash(title)) % 10**8}", published=published)


def iso(d: datetime) -> str:
    return d.isoformat(timespec="minutes")


class Searcher:
    """假的 Google 新聞搜尋：記下每次查了什麼，回傳預先放好的結果。"""

    def __init__(self, found: list | None = None, boom: bool = False):
        self.calls: list[tuple[str, str]] = []
        self.found = found or []
        self.boom = boom

    def __call__(self, query: str, lang: str = "zh-TW") -> list:
        self.calls.append((query, lang))
        if self.boom:
            raise RuntimeError("Google 擋了")
        return list(self.found)


def entries() -> dict:
    return json.loads(mc.STATE_PATH.read_text(encoding="utf-8"))["entries"]


# ============================== 標題比對 ==============================

REAL_CAUSES = [      # 12/31 抓到的銅關稅標題（seen_news.json，已去標點的版本）：每一則都要認得出來
    "川普拍板精煉銅關稅2027元旦起課15％2028年翻倍至30％",
    "〈焦點股〉川普拍板精煉銅關稅推升銅價大漲線纜族群急拉走揚",
    "川普拍板精煉銅關稅明年15%後年加倍銅價應聲大漲8%",
    "川普銅關稅再出重拳稅率最高飆30lme銅價暴漲81％美銅一度狂飆18％",
    "美國元旦起對進口精煉銅課15%關稅2028年升至30%紐約銅價一度飆18%",
    "川普對進口精煉銅課15%關稅倫敦銅價一度大漲8%",
    "川普拍板精煉銅關稅明年15%後年30%紐約銅價一度飆18%",
    "中國汽車在美國至少禁售至2042年川普簽署跨黨派法案並對精煉銅分階段加徵最高30%關稅bbcnews中文",
    "特朗普再出招禁中國車入美至少到2042年元旦起加徵精煉銅關稅",
    "美國對精煉銅加徵關稅第一銅2009漲停線纜廠怎麼報價",
    "回馬槍川普簽法禁中國車再祭銅關稅北京批經貿武器化",
    "川普簽署最新公告2027年起對精煉銅加徵最高30%關稅",
    "川普宣布對進口銅課15%關稅國際銅價盤中飆漲逾12%",
    "銅價暴衝近10%川普宣佈精煉銅關稅礦業龍頭股齊飆引發市場震盪",
    "即時新聞標普500指數spy連兩年不敵歐股川普祭出15%銅關稅推升歐洲原物料類股走高",
    "川普拍板精煉銅關稅元旦起加徵15%2028年升至30%",
    "川普宣布對進口精煉銅開徵關稅國際銅價應聲大漲",
    "今日最夯etf川普拍板精煉銅關稅00763u跳漲逾14%",
    "川普突襲課銅關稅元旦起精煉銅徵15%2028年翻倍美銅一度狂飆11%",
    "花旗美國銅關税將降低庫存外流風險推高倫敦和上海銅價",
    "川普拍板精煉銅關稅2027年課15％2028年升至30％國際銅價飆漲",
    "美國突徵15%精煉銅關稅推升ai基建成本10年期公債殖利率飆破515%",
    "Trump signs proclamation imposing tariff on refined copper imports - Reuters",
    "Chile copper mine strike halts output, copper price jumps",
    "智利銅礦罷工 銅價飆升 供應吃緊",
]
NOT_CAUSES = [       # 同一天、同一批新聞裡提到銅、但不是原因的：評論、預測、別的東西
    "2027年亞洲市場大預測外銀看好新台幣高盛估銅價再漲3成",
    "德銀2027年展望電力基建與黃金成雙主軸金價看4500美元銅價劍指145萬美元",
    "〈美股早盤〉伊朗戰火恐再起油價銅價大漲美股封關日主要指數齊跌",          # 只有一個弱字眼（戰火）
    "〈港股盤後〉2026收官恒指全年跌1115%封關日銅業股集體狂歡",
    "鑽石導熱是銅5倍搶進ai散熱商機投顧喊買這大廠",
    "2027ccl概念股有哪些ccl銅箔基板是什麼漲價潮能否延續聯茂台燿與台光電等供應鏈一次看",
    "財政風險及電氣化需求帶動黃金與銅走勢看好頭條新聞新聞",
    "448g光模組的難題不在光在那20公分的銅pam4與pam6怎麼選",
    "奧運銅牌得主返國 川普關稅話題不斷",                                      # 銅牌不是銅價
    "銅價大漲8%",                                                             # 只講行情、沒有原因
    "川普宣布對半導體課關稅 台積電受惠",                                       # 有原因字眼、沒有銅
]


@pytest.fixture
def cfg() -> dict:
    return mc.settings()


@pytest.fixture
def spec() -> dict:
    return mc.specs()["HG=F"]


@pytest.mark.parametrize("title", REAL_CAUSES)
def test_copper_tariff_headlines_are_recognised_as_causes(title, spec, cfg):
    assert mc.score_title(title, spec, cfg) > 0, title


@pytest.mark.parametrize("title", NOT_CAUSES)
def test_commentary_and_unrelated_headlines_are_not_causes(title, spec, cfg):
    assert mc.score_title(title, spec, cfg) == 0, title


def test_weak_words_only_count_when_two_show_up(spec, cfg):
    assert mc.score_title("銅價創高 AI需求強勁 供應吃緊", spec, cfg) == 2                 # 需求＋供應：弱字眼 2 個
    assert mc.score_title("銅價創高 AI需求強勁", spec, cfg) == 0                         # 只有一個弱字眼
    assert mc.score_title("銅價創高 智利罷工 供應吃緊", spec, cfg) == 4                   # 強 3 分＋弱 1 分
    assert mc.score_title("川普課銅關稅 加徵 15%", spec, cfg) > mc.score_title("川普課銅關稅", spec, cfg)      # 字眼越多越像原因


# ============================== 警報響起（start） ==============================

def test_start_registers_only_assets_that_have_a_cause_setting_and_never_twice():
    oil = {"key": "BZ=F|2026-12-31|down", "symbol": "BZ=F", "name": "布蘭特原油", "direction": "down", "why": "單日 -3.5%"}
    s = Searcher()
    assert mc.start([ALERT, oil], now=T0, search=s) == []
    e = entries()
    assert list(e) == ["HG=F|2026-12-31|up"] and e[ALERT["key"]]["status"] == "searching" and e[ALERT["key"]]["fired"] == iso(T0)
    assert s.calls == [("銅價", "zh-TW"), ("精煉銅 關稅", "zh-TW"), ("copper price", "en")]         # 當下先搜一輪；英文查詢走英文版
    assert mc.start([ALERT], now=T0 + timedelta(minutes=1), search=s) == [] and len(s.calls) == 3   # 同一則警報不重複登記、不重複搜
    assert mc.start([], now=T0, search=s) == [] and mc.start([oil], now=T0, search=s) == []


def test_found_by_the_search_at_the_moment_of_the_alert():
    s = Searcher([item("川普宣布對進口銅課15%關稅 國際銅價盤中飆漲逾12% - 經濟日報", published=iso(T0 - timedelta(minutes=20)), url="https://example.com/a")])
    msgs = mc.start([ALERT], now=T0, search=s)
    assert len(msgs) == 1 and msgs[0].startswith("🔎 銅 行情異動（單日 +3.4%，11:16 警報）可能的原因")
    assert "警報後" not in msgs[0] and "川普宣布對進口銅課15%關稅 國際銅價盤中飆漲逾12% - 經濟日報（12/31 10:56）" in msgs[0] and "https://example.com/a" in msgs[0]
    e = entries()[ALERT["key"]]
    assert e["status"] == "done" and e["pushed"] == iso(T0) and e["found"][0]["url"] == "https://example.com/a"


def test_news_that_came_before_the_alert_is_found_from_the_buffer_without_searching():
    """消息比價格警報早出現（價格要漲過 3% 才響）：新進標題先存暫存，警報一響立刻就找得到。"""
    assert mc.check([item(TARIFF, published=iso(T0 - timedelta(minutes=30)))], now=T0 - timedelta(minutes=25)) == []
    s = Searcher()
    msgs = mc.start([ALERT], now=T0, search=s)
    assert len(msgs) == 1 and TARIFF in msgs[0] and s.calls == []


def test_quote_time_reads_month_day_and_handles_the_new_year():
    now = datetime(2027, 1, 1, 0, 2, tzinfo=TW_TZ)
    assert mc.quote_time("12/31 23:04", now) == datetime(2026, 12, 31, 23, 4, tzinfo=TW_TZ)          # 跨年：1/1 看 12/31 的報價
    assert mc.quote_time("01/01 00:04", now) == datetime(2027, 1, 1, 0, 4, tzinfo=TW_TZ)
    assert mc.quote_time(" 1/1 0:04 ", now) == datetime(2027, 1, 1, 0, 4, tzinfo=TW_TZ)
    assert mc.quote_time("", now) is None and mc.quote_time("昨天", now) is None and mc.quote_time("02/30 10:00", now) is None


def test_an_alert_on_a_frozen_holiday_quote_is_not_searched():
    """2027/1/2 00:12 的銅：報價停在 1/1 05:59（休市），單日 +10.1% 還是 12/31 那一波；警報鍵含日期，跳日又響一次——不是新異動，不登記、不搜尋、不推。"""
    now = datetime(2027, 1, 2, 0, 12, tzinfo=TW_TZ)
    stale = {**ALERT, "key": "HG=F|2027-01-02|up", "why": "單日 +10.1%", "asof": "01/01 05:59"}
    s = Searcher([item(TARIFF, published=iso(now - timedelta(hours=2)))])
    assert mc.start([stale], now=now, search=s) == [] and s.calls == [] and not mc.STATE_PATH.exists()
    mc.check([item(TARIFF, published=iso(now - timedelta(hours=1)))], now=now + timedelta(minutes=5), search=s)       # 之後的新聞掃描：標題照存暫存，但沒有待找原因的警報，不搜尋
    state = json.loads(mc.STATE_PATH.read_text(encoding="utf-8"))
    assert s.calls == [] and not state.get("entries") and len(state["recent"]["HG=F"]) == 1


def test_the_staleness_limit_is_three_hours_and_unreadable_quote_times_do_not_block():
    now = datetime(2026, 12, 31, 11, 16, tzinfo=TW_TZ)
    for n, (asof, searched) in enumerate([("12/31 08:16", True), ("12/31 08:15", False), ("12/31 11:04", True), ("", True), ("報價時間不明", True)]):
        key = f"HG=F|2026-12-31|up{n}"
        s = Searcher()
        mc.start([{**ALERT, "key": key, "asof": asof}], now=now, search=s)
        assert bool(s.calls) is searched, (asof, s.calls)                                        # 剛好 3 小時還算新鮮，多 1 分鐘就算過時


def test_the_staleness_limit_can_be_changed_in_the_setting(monkeypatch):
    orig = mc.settings
    monkeypatch.setattr(mc, "settings", lambda: {**orig(), "stale_hours": 24})
    s = Searcher()
    mc.start([{**ALERT, "asof": "12/30 13:00"}], now=T0, search=s)
    assert s.calls                                                                               # 22 小時前的報價，在 24 小時的門檻內照找


# ============================== 每輪新聞掃描（check） ==============================

def test_cause_arrives_after_the_alert_and_is_pushed_exactly_once():
    assert mc.start([ALERT], now=T0, search=Searcher()) == []
    t1 = T0 + timedelta(minutes=41)                                                     # 12/31 的實際情況：11:57 第一則進來
    msgs = mc.check([item("川普銅價大漲 今天的盤勢"), item(TARIFF, published=iso(t1 - timedelta(minutes=3)), url="https://example.com/t")], now=t1, search=Searcher())
    assert len(msgs) == 1
    m = msgs[0]
    assert m.splitlines()[0] == "🔎 銅 行情異動（單日 +3.4%，11:16 警報）可能的原因｜警報後 41 分鐘找到"
    assert f"・{TARIFF}（12/31 11:54）" in m and "https://example.com/t" in m and "不等於已驗證的原因" in m
    assert entries()[ALERT["key"]]["status"] == "done"
    later = [item("川普拍板精煉銅關稅明年15%後年加倍銅價應聲大漲8%")]
    assert mc.check(later, now=t1 + timedelta(minutes=7), search=Searcher()) == []        # 一則警報只推一次


def test_only_titles_inside_the_lookback_window_count():
    mc.start([ALERT], now=T0, search=Searcher())
    stale = item(TARIFF, published=iso(T0 - timedelta(hours=8)))                       # 8 小時前的舊聞：不算（lookback 6 小時）
    assert mc.check([stale], now=T0 + timedelta(minutes=5), search=Searcher()) == []
    ok = item("美國突徵15%精煉銅關稅 推升AI基建成本", published=iso(T0 - timedelta(hours=5)))   # 美國時段的消息，台灣早上警報響時已是幾小時前
    assert len(mc.check([ok], now=T0 + timedelta(minutes=10), search=Searcher())) == 1


def test_nothing_found_in_the_window_ends_quietly():
    mc.start([ALERT], now=T0, search=Searcher())
    assert mc.check([item("銅價大漲8%")], now=T0 + timedelta(hours=3), search=Searcher()) == []
    late = T0 + timedelta(hours=6, minutes=1)
    assert mc.check([item(TARIFF)], now=late, search=Searcher()) == []                  # 時間到了才出現的標題，不再回頭推
    assert entries()[ALERT["key"]]["status"] == "expired"


def test_active_search_is_throttled_and_capped(monkeypatch):
    orig = mc.settings
    monkeypatch.setattr(mc, "settings", lambda: {**orig(), "max_searches": 2, "search_every_min": 10})
    s = Searcher()
    mc.start([ALERT], now=T0, search=s)                                                  # 第 1 輪（3 個查詢）
    mc.check([], now=T0 + timedelta(minutes=5), search=s)                               # 不到 10 分鐘：不搜
    assert len(s.calls) == 3
    mc.check([], now=T0 + timedelta(minutes=11), search=s)                              # 第 2 輪
    mc.check([], now=T0 + timedelta(minutes=30), search=s)                              # 已達上限：不再搜
    assert len(s.calls) == 6 and entries()[ALERT["key"]]["searches"] == 2


def test_a_failing_search_is_swallowed_and_still_counts():
    s = Searcher(boom=True)
    assert mc.start([ALERT], now=T0, search=s) == []
    assert entries()[ALERT["key"]]["searches"] == 1 and len(s.calls) == 3


def test_search_results_found_on_a_later_round_are_pushed():
    mc.start([ALERT], now=T0, search=Searcher())
    found = Searcher([item("智利銅礦罷工 銅價飆升 供應吃緊", published=iso(T0 + timedelta(minutes=12)))])
    msgs = mc.check([], now=T0 + timedelta(minutes=14), search=found)
    assert len(msgs) == 1 and "智利銅礦罷工" in msgs[0] and "警報後 14 分鐘找到" in msgs[0]


def test_company_filings_are_not_causes():
    mc.start([ALERT], now=T0, search=Searcher())
    mops = item("2009 第一銅：公告董事會決議調整銅價避險部位 關稅影響評估", source="MOPS重大訊息(上市)")
    assert mc.check([mops], now=T0 + timedelta(minutes=5), search=Searcher()) == []
    assert "recent" not in json.loads(mc.STATE_PATH.read_text(encoding="utf-8")) or not json.loads(mc.STATE_PATH.read_text(encoding="utf-8"))["recent"]


def test_rewrites_of_the_same_story_are_shown_once_and_the_best_first():
    mc.start([ALERT], now=T0, search=Searcher())
    items = [item("川普拍板精煉銅關稅 2027 元旦起課 15%"), item("川普拍板精煉銅關稅 2027元旦起課15% - 另一家媒體"),
             item("智利銅礦罷工 銅價飆升 供應吃緊"), item("銅價創高 加徵關稅 禁令 制裁 供應中斷"), item("美國公告銅進口配額 銅價上揚")]
    m, = mc.check(items, now=T0 + timedelta(minutes=41), search=Searcher())
    shown = [ln for ln in m.splitlines() if ln.startswith("・")]
    assert len(shown) == 3 and shown[0].startswith("・銅價創高 加徵關稅 禁令 制裁 供應中斷")           # 分數最高的排第一
    assert sum("川普拍板精煉銅關稅" in ln for ln in shown) <= 1                                       # 改寫的版本只留一則


def test_the_same_story_is_not_pushed_again_for_the_next_alert_of_the_same_asset():
    """前一則警報（上漲）已經推過的消息，下一則警報（隔天、或反方向）不重複推；有新的原因才推。"""
    mc.start([ALERT], now=T0, search=Searcher())
    first = mc.check([item(TARIFF, published=iso(T0 + timedelta(minutes=30)))], now=T0 + timedelta(minutes=41), search=Searcher())
    assert len(first) == 1
    down = {**ALERT, "key": "HG=F|2026-12-31|down", "direction": "down", "why": "單日 -3.1%"}
    t2 = T0 + timedelta(hours=2)
    s = Searcher([item(TARIFF + " - 另一家媒體", published=iso(T0 + timedelta(minutes=35)))])
    assert mc.start([down], now=t2, search=s) == []                                       # 找到的只有已推過的那則（改寫版）：不推、繼續找
    assert entries()[down["key"]]["status"] == "searching"
    fresh = item("智利銅礦罷工 銅價飆升 供應吃緊", published=iso(t2 + timedelta(minutes=20)))
    msgs = mc.check([fresh], now=t2 + timedelta(minutes=25), search=Searcher())
    assert len(msgs) == 1 and "智利銅礦罷工" in msgs[0] and TARIFF not in msgs[0]


def test_an_old_push_does_not_block_a_later_alert_after_a_day():
    mc.start([ALERT], now=T0, search=Searcher())
    mc.check([item(TARIFF, published=iso(T0 + timedelta(minutes=30)))], now=T0 + timedelta(minutes=41), search=Searcher())
    t2 = T0 + timedelta(hours=26)
    nxt = alert_at(t2, key="HG=F|2027-01-02|up")
    again = Searcher([item(TARIFF, published=iso(t2 - timedelta(hours=1)))])
    assert len(mc.start([nxt], now=t2, search=again)) == 1                                # 一天後同一則消息還在當天頭條：照樣算原因


def test_buffer_is_pruned_and_state_is_not_rewritten_when_nothing_changes():
    mc.check([item(TARIFF)], now=T0)
    before = mc.STATE_PATH.read_text(encoding="utf-8")
    mc.check([], now=T0 + timedelta(minutes=5))
    assert mc.STATE_PATH.read_text(encoding="utf-8") == before                           # 沒變就不寫檔（監看迴圈會把 state/ 自動 commit）
    mc.check([], now=T0 + timedelta(hours=13))
    assert json.loads(mc.STATE_PATH.read_text(encoding="utf-8")).get("recent") == {}      # 暫存只留 12 小時


def test_nothing_is_written_until_there_is_something_to_track():
    mc.check([item("台積電法說會登場 外資看好"), item("國巨發漲價信 MLCC 調漲報價10%")], now=T0)
    assert not mc.STATE_PATH.exists()                                                    # 沒有警報、沒有銅的標題：不產生狀態檔（監看迴圈會把 state/ 自動 commit）
    mc.check([item("銅價大漲8%")], now=T0)                                                # 只講行情、不像原因：還是不存
    assert not mc.STATE_PATH.exists()
    mc.check([item(TARIFF)], now=T0)
    assert mc.STATE_PATH.exists() and len(json.loads(mc.STATE_PATH.read_text(encoding="utf-8"))["recent"]["HG=F"]) == 1


def test_can_be_switched_off(monkeypatch):
    orig = mc.settings
    monkeypatch.setattr(mc, "settings", lambda: {**orig(), "enabled": False})
    s = Searcher([item(TARIFF)])
    assert mc.start([ALERT], now=T0, search=s) == [] and mc.check([item(TARIFF)], now=T0, search=s) == []
    assert not mc.STATE_PATH.exists() and s.calls == []


def test_removing_the_setting_ends_a_pending_search_quietly(monkeypatch):
    mc.start([ALERT], now=T0, search=Searcher())
    monkeypatch.setattr(mc, "specs", lambda: {"BZ=F": {"name": "布蘭特原油", "words": ["油價"]}})
    assert mc.check([item(TARIFF)], now=T0 + timedelta(minutes=5), search=Searcher()) == []
    assert entries()[ALERT["key"]]["status"] == "no_spec"


# ============================== 掛進行情警報與推播流程 ==============================

def _rows(pct: float, asof: str | None = None) -> list[dict]:
    """asof 不給＝10 分鐘前（新鮮）；cmd_macro 用真實的『現在』，所以不能寫死日期。"""
    asof = asof or f"{now_tw() - timedelta(minutes=10):%m/%d %H:%M}"
    return [{"symbol": "HG=F", "name": "銅", "group": "工業金屬", "last": 5.8, "prev": 5.6, "d1_pct": pct, "d1_abs": 0.2, "d5_pct": 4.0, "d20_pct": 6.0, "asof": asof}]


def test_alerts_leave_structured_records_for_the_cause_search(tmp_path, monkeypatch):
    monkeypatch.setattr(macro, "ALERT_PATH", tmp_path / "alerts.json")
    msgs = macro.alerts(_rows(3.6))
    assert len(msgs) == 1 and "國際行情異動｜銅" in msgs[0]
    a, = macro.LAST_ALERTS
    assert (a["symbol"], a["name"], a["direction"], a["why"]) == ("HG=F", "銅", "up", "單日 +3.6%") and a["key"].startswith("HG=F|") and a["key"].endswith("|up")
    assert a["asof"] == _rows(3.6)[0]["asof"]                                            # 報價時間一併帶出（找原因用它判斷報價是不是過時）
    assert macro.alerts(_rows(3.6)) == [] and macro.LAST_ALERTS == []                    # 同方向一天一次：第二次沒有新警報，記錄也清掉
    assert macro.alerts(_rows(1.0)) == [] and macro.LAST_ALERTS == []                    # 沒到門檻


def _old_snapshot(tmp_path) -> None:
    """已有舊快照（價格或報價時間不同）：才算有更新、才會推警報；同一天同方向的警報紀錄也清掉。"""
    older = [{**r, "last": 5.6, "asof": "12/31 10:45"} for r in _rows(0.5)]
    (tmp_path / "snap.json").write_text(json.dumps({"fetched": "2026-12-31 10:00", "rows": older}), encoding="utf-8")
    (tmp_path / "alerts.json").unlink(missing_ok=True)


def _macro_env(tmp_path, monkeypatch):
    monkeypatch.setattr(macro, "SNAP_PATH", tmp_path / "snap.json")
    monkeypatch.setattr(macro, "ALERT_PATH", tmp_path / "alerts.json")
    _old_snapshot(tmp_path)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    return sent


def test_cmd_macro_pushes_the_alert_then_the_cause_found_at_once(tmp_path, monkeypatch):
    sent = _macro_env(tmp_path, monkeypatch)
    monkeypatch.setattr(macro, "snapshot", lambda: _rows(4.2))
    monkeypatch.setattr(mc, "_default_search", lambda q, lang="zh-TW": [item(TARIFF, url="https://example.com/t")] if q == "精煉銅 關稅" else [])
    cli.cmd_macro(SimpleNamespace(force=True, every=15, no_push=False))
    assert [c for c, _ in sent] == ["news", "news"]
    assert "國際行情異動｜銅" in sent[0][1] and sent[1][1].startswith("🔎 銅 行情異動（單日 +4.2%") and TARIFF in sent[1][1]


def test_cmd_macro_keeps_the_alert_when_nothing_is_found_or_the_search_breaks(tmp_path, monkeypatch):
    sent = _macro_env(tmp_path, monkeypatch)
    monkeypatch.setattr(macro, "snapshot", lambda: _rows(4.2))
    cli.cmd_macro(SimpleNamespace(force=True, every=15, no_push=False))                   # 搜不到：只有警報、待找原因留在狀態檔
    assert len(sent) == 1 and list(entries().values())[0]["status"] == "searching"

    def boom(*a, **k):
        raise RuntimeError("找原因壞了")
    sent.clear()
    _old_snapshot(tmp_path)
    monkeypatch.setattr(mc, "start", boom)
    cli.cmd_macro(SimpleNamespace(force=True, every=15, no_push=False))                   # 找原因出錯：警報照推、不丟例外
    assert len(sent) == 1 and "國際行情異動｜銅" in sent[0][1]


def test_cmd_macro_on_a_frozen_quote_pushes_the_alert_but_does_not_look_for_a_cause(tmp_path, monkeypatch):
    sent = _macro_env(tmp_path, monkeypatch)
    frozen = f"{now_tw() - timedelta(days=1):%m/%d %H:%M}"
    monkeypatch.setattr(macro, "snapshot", lambda: _rows(10.1, asof=frozen))
    searched: list[str] = []
    monkeypatch.setattr(mc, "_default_search", lambda q, lang="zh-TW": searched.append(q) or [item(TARIFF)])
    cli.cmd_macro(SimpleNamespace(force=True, every=15, no_push=False))
    assert [c for c, _ in sent] == ["news"] and "國際行情異動｜銅" in sent[0][1]                  # 原本的行情警報照推（那是另一個功能）
    assert searched == [] and not mc.STATE_PATH.exists()


def _push_env(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "ROOT", tmp_path)
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "state" / "seen_news.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(cli, "central_bank_watch", lambda listings: [])
    monkeypatch.setattr(cli, "_name_to_code", lambda l: {"國巨": "2327", "華新科": "2492"})
    monkeypatch.setattr(cli, "_us_symbols", lambda: set())
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli, "mops_to_push", lambda *a, **k: [])
    monkeypatch.setattr(cli.signals, "process", lambda *a, **k: [])
    monkeypatch.setattr(cli, "supply_shocks", lambda *a, **k: [])
    monkeypatch.setattr(cli, "major_events", lambda *a, **k: [])
    monkeypatch.setattr(cli.prefetch, "from_news", lambda *a, **k: [])
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    return sent


LISTINGS = {"2327": {"name": "國巨"}, "2492": {"name": "華新科"}}
MLCC = "國巨(2327)、華新科(2492)發漲價信 MLCC 調漲報價10% 供應鏈名單"


def test_push_news_follows_up_a_pending_alert_with_the_cause(tmp_path, monkeypatch):
    sent = _push_env(tmp_path, monkeypatch)
    now = datetime.now(TW_TZ)
    mc.start([alert_at(now - timedelta(minutes=41))], now=now - timedelta(minutes=41), search=Searcher())     # 41 分鐘前響過銅警報，還沒找到
    monkeypatch.setattr(cli, "collect_news", lambda full=False: [item(TARIFF, url="https://example.com/t"), item(MLCC, source="Google新聞", url="https://example.com/m")])
    cli.push_news(LISTINGS, 3)
    follow = [t for c, t in sent if t.startswith("🔎 銅")]
    assert len(follow) == 1 and TARIFF in follow[0] and "警報後 41 分鐘找到" in follow[0]
    assert any("MLCC" in t for _, t in sent)                                              # 原本的推播照常


def test_push_news_first_scan_does_not_search_and_a_failure_never_blocks_the_other_pushes(tmp_path, monkeypatch):
    sent = _push_env(tmp_path, monkeypatch)
    now = datetime.now(TW_TZ)
    mc.start([alert_at(now - timedelta(minutes=5))], now=now - timedelta(minutes=5), search=Searcher())
    (tmp_path / "state" / "seen_news.json").unlink()
    monkeypatch.setattr(cli, "collect_news", lambda full=False: [item(TARIFF)])
    cli.push_news(LISTINGS, 3)                                                            # 第一次掃描：既有新聞只記錄，不當成原因
    assert sent == [] and list(entries().values())[0]["status"] == "searching"

    def boom(*a, **k):
        raise RuntimeError("壞了")
    monkeypatch.setattr(mc, "check", boom)
    monkeypatch.setattr(cli, "collect_news", lambda full=False: [item(MLCC, source="Google新聞", url="https://example.com/m")])
    cli.push_news(LISTINGS, 3)                                                            # 找原因丟錯：新聞推播照常
    assert any("MLCC" in t for _, t in sent)


# ============================== 設定檔 ==============================

def test_config_has_the_copper_setting_and_every_word_list():
    conf = config.load("macro_assets")
    c = conf["cause"]
    assert c["enabled"] is True and int(c["window_hours"]) >= int(c["lookback_hours"]) > 0 and int(c["weak_min"]) >= 2
    assert c["cause_words"] and c["weak_words"] and c["exclude_words"]
    assert not set(c["cause_words"]) & set(c["weak_words"])                               # 強弱字眼不重複，分數才有意義
    assert set(mc.specs()) == {"HG=F"}                                                    # 目前只開銅；鋁、原油、人民幣天天響警報，開了會多很多推播
    spec = mc.specs()["HG=F"]
    assert spec["name"] == "銅" and "精煉銅" in spec["words"] and "銅關稅" in spec["words"] and 1 <= len(spec["queries"]) <= 3
    asset = conf["assets"]["HG=F"]
    assert asset.get("alert_pct")                                                         # 沒有警報門檻的品項設了也不會觸發
    assert mc.settings()["cause_words"] == c["cause_words"]
