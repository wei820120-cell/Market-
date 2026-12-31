"""央行官方公告監看（market_intel/central_bank.py）：聯準會 FOMC 聲明、台灣央行理監事會決議新聞稿。

2026-12-17 使用者：央行的部分是要抓即時發出來的訊息（今天下午宣布升息、Fed 升息或降息）。
那天台灣央行官網 16:48 掛出決議新聞稿，我們靠新聞標題 16:59 才讀到——改成每輪直接讀官網。
tests/fixtures/central_bank/ 是 12/17 從官網抓下來、裁小的真實頁面（今天的升息公告、前幾次維持、Fed 最近四次聲明與 RSS、央行決議列表）。
這裡全部不連網：central_bank._get 換成假官網（conftest 預設讓它丟錯，確保沒有測試偷偷上網或改真的 state）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from market_intel import central_bank as cb
from market_intel import cli, config, notify, research
from market_intel.fetchers.news import NewsItem
from market_intel.utils import TW_TZ

FIX = Path(__file__).parent / "fixtures" / "central_bank"
NOW = datetime(2026, 12, 17, 17, 5, tzinfo=TW_TZ)
LISTINGS = {c: {"name": n} for c, n in {"2881": "富邦金", "2882": "國泰金", "2891": "中信金", "2886": "兆豐金", "2884": "玉山金"}.items()}

FED_LINK = "https://www.federalreserve.gov/newsevents/pressreleases/monetary{}.htm"
CBC_PAGE = "https://www.cbc.gov.tw/tw/cp-357-{}-1.html"


def _text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def _bytes(name: str) -> bytes:
    return (FIX / name).read_bytes()


class FakeSites:
    """假官網：網址 → 內容（bytes）或例外；沒列的網址一律 404（OSError）。順便記下每次連了哪些網址。"""

    def __init__(self):
        self.pages: dict[str, bytes | Exception] = {
            cb.FED_FEED: _bytes("fed_press_monetary.xml"),
            cb.CBC_LIST: _bytes("cbc_list_357.html"),
            FED_LINK.format("20261209a"): _bytes("fomc_20261209a.html"),
            FED_LINK.format("20261028a"): _bytes("fomc_20261028a.html"),
            FED_LINK.format("20260916a"): _bytes("fomc_20260916a.html"),
            FED_LINK.format("20260729a"): _bytes("fomc_20260729a.html"),
            CBC_PAGE.format("197347-b0c83"): _bytes("cbc_release_20261217_hike.html"),
            CBC_PAGE.format("192864-4319f"): _bytes("cbc_release_20260917_hold.html"),
        }
        self.calls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        v = self.pages.get(url)
        if isinstance(v, Exception):
            raise v
        if v is None:
            raise OSError(f"404 {url}")
        return v

    # ---- 讓官網「出現新公告」的小幫手 ----
    def new_fed_statement(self, sid: str, page_html: str) -> str:
        link = FED_LINK.format(sid)
        item = (f"<item><title>Federal Reserve issues FOMC statement</title><link><![CDATA[{link}]]></link><guid><![CDATA[{link}]]></guid>"
                f"<description><![CDATA[Federal Reserve issues FOMC statement]]></description><category>Monetary Policy</category>"
                f"<pubDate><![CDATA[Wed, 27 Jan 2027 19:00:00 GMT]]></pubDate></item>")
        xml = self.pages[cb.FED_FEED].decode("utf-8-sig").replace("<language>en</language>", "<language>en</language>" + item, 1)
        self.pages[cb.FED_FEED] = xml.encode("utf-8")
        self.pages[link] = page_html.encode("utf-8")
        return link

    def new_cbc_decision(self, news_id: str, page_html: str, date: str = "2027-03-18") -> str:
        url = CBC_PAGE.format(f"{news_id}-abcde")
        row = (f'<li><span class="num">0</span><time>{date}</time><a href="/tw/cp-357-{news_id}-abcde-1.html" '
               f'title="中央銀行理監事聯席會議決議新聞稿">中央銀行理監事聯席會議決議新聞稿</a></li>')
        html = self.pages[cb.CBC_LIST].decode("utf-8").replace('<ul>\n', '<ul>\n' + row + "\n", 1)
        self.pages[cb.CBC_LIST] = html.encode("utf-8")
        self.pages[url] = page_html.encode("utf-8")
        return url


@pytest.fixture
def sites(monkeypatch):
    s = FakeSites()
    monkeypatch.setattr(cb, "_get", s)
    monkeypatch.setattr(cb, "now_tw", lambda: NOW)
    return s


# ============================== 解析（真實頁面） ==============================

def test_fed_feed_picks_out_only_the_rate_decisions():
    items = cb.parse_fed_feed(_bytes("fed_press_monetary.xml"))          # 真實 RSS 開頭有 BOM、CDATA 連結
    stmts = [i for i in items if i["title"].strip().lower() == cb.FED_STATEMENT_TITLE]
    assert [i["link"].rsplit("/", 1)[-1] for i in stmts] == ["monetary20261209a.htm", "monetary20261028a.htm", "monetary20260916a.htm", "monetary20260729a.htm"]
    assert len(items) == 15 and all(i["pub"] is not None for i in items)
    # 會議紀要、經濟預測、貼現窗口紀要都在同一個 RSS 裡，不是利率決議
    assert any("Minutes of the Federal Open Market Committee" in i["title"] for i in items) and any("economic projections" in i["title"] for i in items)
    assert cb.parse_fed_feed(_text("fed_press_monetary.xml").lstrip("\ufeff"))[0]["link"].endswith("monetary20261209a.htm")    # 字串輸入也行


@pytest.mark.parametrize("sid, action, step, rng, vote", [
    ("20261209a", "升息", "1碼", "4%–4.25%", "表決 12–0（全票通過）"),
    ("20260916a", "升息", "1碼", "3.75%–4%", "表決 12–0（全票通過）"),
    ("20261028a", "維持", "", "3.75%–4%", "表決 10–2（2 票反對，反對者主張升息1碼）"),
    ("20260729a", "維持", "", "3.5%–3.75%", "表決 9–3（3 票反對，反對者主張升息1碼）"),
])
def test_fomc_statements_are_read_correctly(sid, action, step, rng, vote):
    d = cb.parse_fomc(_text(f"fomc_{sid}.html"), FED_LINK.format(sid), "12/10 03:00")
    assert (d.bank, d.action, d.step) == (cb.FED, action, step)
    assert rng in d.short and rng in d.lines[1] and vote in d.lines
    assert d.uid == d.url == FED_LINK.format(sid) and d.headline().startswith("【聯準會官網公告】FOMC")
    assert ("維持利率不變" in d.short) == (action == "維持") and (step in d.short)


def test_fomc_hike_shows_the_old_range_and_size():
    d = cb.parse_fomc(_text("fomc_20261209a.html"), "u", "12/10 03:00")
    assert d.lines[1] == "決議升息 0.25 個百分點（1碼），聯邦基金利率目標區間 4%–4.25% ← 原 3.75%–4%"


def _fed(statement: str, vote: str = "12-0") -> str:
    return (f'<html><head><meta name="description" content="x"/></head><body><div id="article"><p>The Federal Open Market Committee approved the '
            f'following statement for release by a {vote} vote:</p><p>{statement}</p></div></body></html>')


def test_fomc_cuts_half_point_moves_unicode_fractions_and_2020_wording():
    cut = cb.parse_fomc(_fed("The Committee decided to lower the target range for the federal funds rate by 1/4 percentage point to 3-1/2 to 3-3/4 percent, in support."), "u")
    assert (cut.action, cut.step) == ("降息", "1碼") and "目標區間 3.5%–3.75%" in cut.short and "← 原 3.75%–4%" in cut.lines[1]
    big = cb.parse_fomc(_fed("The Committee decided to lower the target range for the federal funds rate by 1/2 percentage point to 4-3/4 to 5 percent."), "u")
    assert (big.action, big.step) == ("降息", "2碼") and "4.75%–5%" in big.short
    frac = cb.parse_fomc(_fed("The Committee decided to raise the target range for the federal funds rate by ¼ percentage point to 4¼ to 4½ percent."), "u")
    assert (frac.action, frac.step) == ("升息", "1碼") and "4.25%–4.5%" in frac.short
    old = cb.parse_fomc(_fed("The Committee decided to lower the target range for the federal funds rate to 0 to 1/4 percent."), "u")      # 2020 年的寫法：沒有 by
    assert (old.action, old.step) == ("降息", "") and "0%–0.25%" in old.short


def test_fomc_ignores_the_decision_sentence_hiding_in_meta_tags_and_gives_up_cleanly():
    """真實頁面的 <meta> 描述裡也有決議句的開頭；只看本文。本文沒有決議句就回 None（呼叫端改推『請看原文』）。"""
    html = ('<html><head><meta name="description" content="The Committee decided to raise the target range for the federal funds rate by 1/4 '
            'percentage point to 4 to 4-1/4 percent"/></head><body><p>Longer-run goals statement.</p></body></html>')
    assert cb.parse_fomc(html, "u") is None
    assert cb.parse_fomc("<html></html>", "u") is None


def test_cbc_list_reads_ids_dates_and_finds_the_decision_releases():
    rows = cb.parse_cbc_list(_text("cbc_list_357.html"))
    assert [r["id"] for r in rows][:4] == ["197374", "197354", "197350", "197347"] and rows == sorted(rows, key=lambda r: -int(r["id"]))
    dec = [r for r in rows if cb.CBC_DECISION_TITLE in r["title"]]
    assert [(r["id"], r["date"], r["url"]) for r in dec] == [
        ("197347", "2026-12-17", "https://www.cbc.gov.tw/tw/cp-357-197347-b0c83-1.html"),
        ("192864", "2026-09-17", "https://www.cbc.gov.tw/tw/cp-357-192864-4319f-1.html")]      # 記者會簡報、議事錄摘要不算
    with pytest.raises(ValueError):
        cb.parse_cbc_list("<html>改版了</html>")


def test_cbc_hike_release_of_2026_12_17_is_read_correctly():
    d = cb.parse_cbc_release(_text("cbc_release_20261217_hike.html"), "u", "197347", "12/17")
    assert (d.bank, d.action, d.step) == (cb.CBC, "升息", "半碼")
    assert d.short == "理監事會升息半碼，重貼現率 2% → 2.125%"
    assert d.lines == ["央行官網新聞稿 12/17：本行理事一致同意調升政策利率0.125個百分點",
                       "重貼現率 2% → 2.125%｜擔保放款融通利率 2.375% → 2.5%｜短期融通利率 4.25% → 4.375%｜12/18 起實施",
                       "另：本行理事一致同意調整選擇性信用管制措施"]
    assert d.headline() == "【央行官網公告】理監事會升息半碼，重貼現率 2% → 2.125%" and d.changed


@pytest.mark.parametrize("name, uid, heading", [
    ("cbc_release_20251218_hold.html", "189508", "本行理事一致同意維持政策利率不變"),
    ("cbc_release_20260917_hold.html", "192864", "本行理事同意維持政策利率不變"),      # 『一致同意』與『同意』兩種寫法
])
def test_cbc_hold_releases_are_read_correctly(name, uid, heading):
    d = cb.parse_cbc_release(_text(name), "u", uid, "09/17")
    assert (d.action, d.step, d.changed) == ("維持", "", False)
    assert d.short == "理監事會維持利率不變，重貼現率 2%" and d.lines[0].endswith(heading)
    assert d.lines[1] == "重貼現率 2%｜擔保放款融通利率 2.375%｜短期融通利率 4.25%"


def test_cbc_note_about_credit_controls_only_comes_from_a_short_heading():
    """2025/12 那份的第四點是一長段說明（不是『調整選擇性信用管制』的標題），不能被當成另一項調整。"""
    assert not [x for x in cb.parse_cbc_release(_text("cbc_release_20251218_hold.html"), "u", "1").lines if x.startswith("另：")]
    assert [x for x in cb.parse_cbc_release(_text("cbc_release_20260917_hold.html"), "u", "1").lines if x.startswith("另：")] == ["另：本行理事同意調整選擇性信用管制措施"]


def test_cbc_cut_and_one_notch_variants_and_unknown_wording():
    hike = _text("cbc_release_20261217_hike.html")
    cut = (hike.replace("調升政策利率0.125個百分點", "調降政策利率0.125個百分點")
           .replace("各調升0.125個百分點，分別由年息2%、2.375%及4.25%調整為2.125%、2.5%及4.375%", "各調降0.125個百分點，分別由年息2.125%、2.5%及4.375%調整為2%、2.375%及4.25%"))
    d = cb.parse_cbc_release(cut, "u", "1", "03/18")
    assert (d.action, d.step) == ("降息", "半碼") and d.short == "理監事會降息半碼，重貼現率 2.125% → 2%"
    one = cb.parse_cbc_release(hike.replace("0.125個百分點", "0.25個百分點"), "u", "1")
    assert one.step == "1碼" and one.short.startswith("理監事會升息1碼")
    odd = cb.parse_cbc_release(hike.replace("分別由年息2%、2.375%及4.25%調整為2.125%、2.5%及4.375%", "並自即日起生效"), "u", "1")     # 句型和預期不同：照放原句，不硬拆數字
    assert odd.action == "升息" and odd.short == "理監事會升息半碼" and "並自即日起生效" in odd.lines[1]
    assert cb.parse_cbc_release(hike.replace("政策利率", "利率政策"), "u", "1") is None       # 標題句型完全變了：回 None，改推『請看原文』
    assert cb.parse_cbc_release("<html>空白頁</html>", "u", "1") is None


def test_small_helpers():
    assert [cb._step(x) for x in (0.125, 0.25, 0.375, 0.5, 0.75, 1.0)] == ["半碼", "1碼", "1.5碼", "2碼", "3碼", "4碼"]
    assert [cb._num(x) for x in ("4-1/4", "3-3/4", "1/4", "4", "0.125", "abc")] == [4.25, 3.75, 0.25, 4.0, 0.125, None]


@pytest.mark.parametrize("title, bank", [
    ("〈央行理監事會〉2年半來首度升息半碼 憂心恐有第二輪通膨效應", cb.CBC),
    ("央行升息半碼 跟進Fed 房貸族每月多繳", cb.CBC),                 # 兩家都提到：誰先出現算誰
    ("Fed升息1碼 台指期夜盤逆漲322點", cb.FED),
    ("Fed全票升息1碼 央行下週也要開會", cb.FED),
    ("聯準會升息1碼 FOMC最新聲明", cb.FED),
    ("歐洲央行升息1碼 存款利率升至2.75%", cb.OTHER),
    ("日銀升息1碼 利率升至1.5%創31年新高", cb.OTHER),
    ("日本央行升息至0.75% 創30年新高", cb.OTHER),
    ("黃仁勳出席computex發表演說預告新品", None),
])
def test_bank_of_names_the_bank_the_headline_is_about(title, bank):
    assert cb.bank_of(title) == bank


# ============================== 每輪檢查：第一次只記錄、新公告才推 ==============================

def test_first_run_only_records_and_keeps_the_latest_parse_for_verification(sites):
    assert cb.check() == []
    st = json.loads(cb.STATE_PATH.read_text(encoding="utf-8"))
    assert st[cb.FED]["seen"] and st[cb.CBC]["seen"] == ["197347", "192864"] and not st.get("pushed")
    # 上線後看這個檔就知道官網讀不讀得到、解析對不對：最近一次決議的解析結果
    assert st[cb.FED]["latest"]["short"] == "FOMC升息1碼，聯邦基金利率目標區間 4%–4.25%"
    assert st[cb.CBC]["latest"]["short"] == "理監事會升息半碼，重貼現率 2% → 2.125%"
    assert st[cb.FED]["ok"] == st[cb.CBC]["ok"] == "12-17 17:05" and st[cb.FED]["error"] == "" and st[cb.CBC]["errors"] == 0


def test_second_run_with_nothing_new_pushes_nothing_and_reads_only_the_two_lists(sites):
    cb.check()
    sites.calls.clear()
    assert cb.check() == []
    assert sites.calls == [cb.FED_FEED, cb.CBC_LIST]                  # 沒有新公告就只各讀一份列表（約 55 KB），不重讀聲明頁


def test_new_fed_cut_is_returned_once_and_remembered(sites):
    cb.check()
    cut = _text("fomc_20261209a.html").replace("decided to raise", "decided to lower").replace("to 4 to 4-1/4 percent", "to 3-1/2 to 3-3/4 percent")
    link = sites.new_fed_statement("20270127a", cut)
    got = cb.check()
    assert [(d.bank, d.action, d.step, d.uid) for d in got] == [(cb.FED, "降息", "1碼", link)]
    assert got[0].released == "01/28 03:00" and "聯準會官網 01/28 03:00 發布" in got[0].lines[0]
    assert cb.check() == [] and cb.recent_banks(NOW) == {cb.FED}


def test_new_cbc_hold_decision_is_returned_once(sites):
    cb.check()
    url = sites.new_cbc_decision("200001", _text("cbc_release_20260917_hold.html"))
    got = cb.check()
    assert [(d.bank, d.action, d.uid, d.url) for d in got] == [(cb.CBC, "維持", "200001", url)]
    assert got[0].released == "03/18" and cb.check() == []


def test_decisions_carry_the_structured_fields_the_event_log_needs():
    """事件日記錄（expectations.py）要配對『預期 vs 實際』：實際幅度（帶正負號的基點）、新舊利率、表決，不能只有給人看的文字。"""
    fed = {sid: cb.parse_fomc(_text(f"fomc_{sid}.html"), "u", "12/10 03:00") for sid in ("20261209a", "20261028a")}
    assert (fed["20261209a"].bp, fed["20261209a"].rate_old, fed["20261209a"].rate_new, fed["20261209a"].vote) == (25.0, "3.75%–4%", "4%–4.25%", "12–0")
    assert (fed["20261028a"].bp, fed["20261028a"].rate_old, fed["20261028a"].rate_new, fed["20261028a"].vote) == (0.0, "3.75%–4%", "3.75%–4%", "10–2")
    hike = cb.parse_cbc_release(_text("cbc_release_20261217_hike.html"), "u", "197347", "12/17")
    hold = cb.parse_cbc_release(_text("cbc_release_20260917_hold.html"), "u", "192864", "09/17")
    assert (hike.bp, hike.rate_old, hike.rate_new) == (12.5, "2%", "2.125%") and (hold.bp, hold.rate_old, hold.rate_new) == (0.0, "2%", "2%")
    cut = _text("cbc_release_20261217_hike.html").replace("調升", "調降").replace("由年息2%、2.375%及4.25%調整為2.125%、2.5%及4.375%", "由年息2.125%、2.5%及4.375%調整為2%、2.375%及4.25%")
    d = cb.parse_cbc_release(cut, "u", "1", "12/17")
    assert (d.action, d.bp, d.rate_old, d.rate_new) == ("降息", -12.5, "2.125%", "2%")                  # 降息是負的
    old = cb.parse_fomc(_fed("The Committee decided to lower the target range for the federal funds rate to 0 to 1/4 percent."), "u")
    assert (old.action, old.bp, old.rate_old, old.rate_new) == ("降息", None, "", "0%–0.25%")          # 2020 年寫法沒有幅度：不猜


def test_check_stamps_the_official_release_time_for_the_event_log(sites):
    cb.check()
    cut = _text("fomc_20261209a.html").replace("decided to raise", "decided to lower").replace("to 4 to 4-1/4 percent", "to 3-1/2 to 3-3/4 percent")
    sites.new_fed_statement("20270127a", cut)
    sites.new_cbc_decision("200001", _text("cbc_release_20260917_hold.html"))
    got = {d.bank: d for d in cb.check()}
    # 聯準會 RSS 的發布時間是精確的（換成台灣時間）；央行官網只有日期
    assert got[cb.FED].at == "2027-01-28T03:00+08:00" and got[cb.CBC].at == "2027-03-18"


def test_unreadable_announcement_still_carries_its_release_time(sites):
    cb.check()
    link = sites.new_fed_statement("20270127a", "")
    sites.pages[link] = OSError("連線逾時")
    cb.check()
    cb.check()
    d, = cb.check()
    assert d.action == "未判讀" and d.at == "2027-01-28T03:00+08:00" and d.bp is None


def test_decision_page_that_cannot_be_read_is_retried_then_announced_without_details(sites):
    cb.check()
    link = sites.new_fed_statement("20270127a", "")
    sites.pages[link] = OSError("連線逾時")
    assert cb.check() == [] and cb.check() == []                      # 前兩輪：可能只是頁面還沒備好，不推、下一輪再試
    got = cb.check()                                                  # 第三輪：不能一直等，先通知『已發布，請看原文』
    assert len(got) == 1 and got[0].action == "未判讀" and "公告頁暫時讀不到" in got[0].short and got[0].url == link
    assert cb.check() == []


def test_decision_page_without_a_recognisable_decision_is_announced_immediately(sites):
    cb.check()
    sites.new_fed_statement("20270127a", "<html><body><p>Statement on something else entirely.</p></body></html>")
    got = cb.check()
    assert len(got) == 1 and (got[0].action, cb.event_name(got[0])) == ("未判讀", "聯準會決議（官方公告）") and "頁面上找不到決議句" in got[0].short


def test_site_down_never_raises_and_recovers(sites):
    sites.pages[cb.FED_FEED] = OSError("DNS 失敗")
    assert cb.check() == [] and cb.check() == []
    st = json.loads(cb.STATE_PATH.read_text(encoding="utf-8"))
    assert st[cb.FED]["errors"] == 2 and "OSError" in st[cb.FED]["error"] and "seen" not in st[cb.FED]       # 還沒成功過，沒有記錄任何東西
    assert st[cb.CBC]["seen"] and st[cb.CBC]["errors"] == 0                                                  # 一邊壞不影響另一邊
    sites.pages[cb.FED_FEED] = _bytes("fed_press_monetary.xml")
    assert cb.check() == []                                                                                    # 恢復後第一次成功＝這家的『第一次』，只記錄
    st = json.loads(cb.STATE_PATH.read_text(encoding="utf-8"))
    assert st[cb.FED]["errors"] == 0 and st[cb.FED]["error"] == "" and st[cb.FED]["seen"]


def test_redesigned_site_is_reported_in_the_state_file_not_swallowed_silently(sites):
    cb.check()
    sites.pages[cb.CBC_LIST] = "<html>整站改版，找不到列表</html>".encode("utf-8")
    assert cb.check() == []
    st = json.loads(cb.STATE_PATH.read_text(encoding="utf-8"))
    assert "ValueError" in st[cb.CBC]["error"] and st[cb.CBC]["errors"] == 1 and st[cb.CBC]["seen"]


def test_can_be_switched_off_in_config(sites, monkeypatch):
    monkeypatch.setattr(cb.config, "load", lambda name: {"enabled": False})
    assert cb.check() == [] and sites.calls == [] and not cb.STATE_PATH.exists()


def test_recent_banks_window(sites):
    cb.check()
    sites.new_cbc_decision("200001", _text("cbc_release_20260917_hold.html"))
    cb.check()
    assert cb.recent_banks(NOW) == {cb.CBC} and cb.recent_banks(NOW + timedelta(hours=35)) == {cb.CBC}
    assert cb.recent_banks(NOW + timedelta(hours=37)) == set() and cb.recent_banks(NOW - timedelta(hours=1)) == set()


# ============================== 推播：官方公告 → major_events ==============================

@pytest.fixture
def pushed(tmp_path, monkeypatch, sites):
    monkeypatch.setattr(cli, "now_tw", lambda: NOW)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "index.json")
    monkeypatch.setattr(cli, "MAJOR_PATH", tmp_path / "major.json")
    monkeypatch.setattr(cli.macro, "fresh", lambda *a, **k: [])
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)))
    cli.central_bank_watch(LISTINGS)                                                   # 第一次：只記錄
    assert sent == []
    return sent, tmp_path


def _queued(tmp) -> list[Path]:
    return sorted((tmp / "queue").glob("*")) if (tmp / "queue").exists() else []


def test_cbc_hike_is_pushed_in_full_with_themes_and_research(pushed, sites):
    sent, tmp = pushed
    sites.new_cbc_decision("200001", _text("cbc_release_20261217_hike.html"))
    assert cli.central_bank_watch(LISTINGS) == ["台灣央行利率決策（官方公告）"]
    (channel, text), = sent
    assert channel == "news" and text.startswith("🌐 重大事件｜台灣央行利率決策（官方公告）")
    assert "・【央行官網公告】理監事會升息半碼，重貼現率 2% → 2.125%" in text
    assert "本行理事一致同意調升政策利率0.125個百分點" in text and "重貼現率 2% → 2.125%｜擔保放款融通利率 2.375% → 2.5%｜短期融通利率 4.25% → 4.375%｜12/18 起實施" in text
    assert "另：本行理事一致同意調整選擇性信用管制措施" in text and "https://www.cbc.gov.tw/tw/cp-357-200001-abcde-1.html" in text
    assert "金融｜看細節" in text and "2881 富邦金" in text and "未驗證" in text
    assert "→ 已排入研究：供需事件：央行利率決策對台股的影響" in text and len(_queued(tmp)) == 1


def test_fed_hike_is_pushed_in_full_with_the_fed_themes(pushed, sites):
    sent, tmp = pushed
    sites.new_fed_statement("20270127a", _text("fomc_20261209a.html"))
    assert cli.central_bank_watch(LISTINGS) == ["聯準會利率決策（官方公告）"]
    (channel, text), = sent
    assert channel == "news" and "重大事件｜聯準會利率決策（官方公告）" in text and "・【聯準會官網公告】FOMC升息1碼，聯邦基金利率目標區間 4%–4.25%" in text
    assert "決議升息 0.25 個百分點（1碼）" in text and "表決 12–0（全票通過）" in text and "AI伺服器｜看細節" in text and "金融｜看細節" in text
    assert "→ 已排入研究：供需事件：聯準會利率決策對台股的影響" in text and len(_queued(tmp)) == 1


def test_hold_is_a_light_flash_without_research_or_theme_guesses(pushed, sites):
    sent, tmp = pushed
    sites.new_fed_statement("20270127a", _text("fomc_20261028a.html"))
    sites.new_cbc_decision("200001", _text("cbc_release_20260917_hold.html"))
    assert sorted(cli.central_bank_watch(LISTINGS)) == ["台灣央行決議（官方公告）", "聯準會決議（官方公告）"]
    assert len(sent) == 2
    for _channel, text in sent:
        assert "初步推論" not in text and "已排入研究" not in text and "未驗證" not in text
    assert any("FOMC維持利率不變，聯邦基金利率目標區間 3.75%–4%" in t and "表決 10–2（2 票反對，反對者主張升息1碼）" in t for _c, t in sent)
    assert any("理監事會維持利率不變，重貼現率 2%" in t for _c, t in sent)
    assert _queued(tmp) == []                                                          # 不佔 AI 研究額度


def test_unreadable_announcement_is_a_light_flash_pointing_to_the_original(pushed, sites):
    sent, tmp = pushed
    sites.new_cbc_decision("200001", "<html><body>版型變了</body></html>")
    assert cli.central_bank_watch(LISTINGS) == ["台灣央行決議（官方公告）"]
    (_c, text), = sent
    assert "理監事會決議新聞稿已發布（頁面上找不到政策利率決議，請看原文）" in text and "cp-357-200001-abcde-1.html" in text and _queued(tmp) == []


def test_headlines_about_a_bank_already_announced_officially_are_not_pushed_again(pushed, sites):
    sent, tmp = pushed
    sites.new_cbc_decision("200001", _text("cbc_release_20261217_hike.html"))
    cli.central_bank_watch(LISTINGS)
    n = len(sent)

    def headline(t, i=0):
        return [NewsItem(source="Google", title=t, summary="", url=f"http://x/{i}")]

    # 同一次台灣央行決議的新聞標題（16:59 起抓到二十多則）：官方公告已經推過了，不重複
    assert "央行利率決策" not in cli.major_events(headline("〈央行理監事會〉2年半來首度升息半碼 憂心恐有第二輪通膨效應"), LISTINGS, macro_rows=[])
    assert "央行利率決策" not in cli.major_events(headline("央行升息半碼 跟進Fed 房貸族每月多繳", 1), LISTINGS, macro_rows=[])
    assert len(sent) == n
    # 沒用官方公告推過的別家央行（歐洲央行、聯準會），標題照舊會推
    assert "央行利率決策" in cli.major_events(headline("歐洲央行升息1碼 存款利率升至2.75%", 2), LISTINGS, macro_rows=[])
    assert "央行利率決策" in cli.major_events(headline("Fed升息1碼 台指期夜盤逆漲322點", 3), LISTINGS, macro_rows=[])
    assert len(sent) == n + 2


def test_headline_path_still_works_when_the_official_site_was_unreachable(pushed, sites):
    """官網連不到（沒有官方公告推播）時，新聞標題那條路照舊：不能因為新增官網監看反而漏推。"""
    sent, tmp = pushed
    sites.pages[cb.CBC_LIST] = OSError("連不到")
    assert cli.central_bank_watch(LISTINGS) == [] and sent == []
    got = cli.major_events([NewsItem(source="Google", title="〈央行理監事會〉2年半來首度升息半碼 憂心恐有第二輪通膨效應", summary="", url="http://x")], LISTINGS, macro_rows=[])
    assert "央行利率決策" in got


def test_headline_dedupe_expires_after_a_day_and_a_half(pushed, sites, monkeypatch):
    sent, tmp = pushed
    sites.new_cbc_decision("200001", _text("cbc_release_20261217_hike.html"))
    cli.central_bank_watch(LISTINGS)
    later = NOW + timedelta(hours=40)
    monkeypatch.setattr(cli, "now_tw", lambda: later)
    got = cli.major_events([NewsItem(source="Google", title="央行升息半碼 房貸族每月多繳", summary="", url="http://x")], LISTINGS, macro_rows=[])
    assert "央行利率決策" in got


def test_official_events_never_fire_from_headlines(tmp_path, monkeypatch):
    """官方公告事件不比對標題樣式（patterns 空）：新聞標題再像決議，也只會觸發原本的『央行利率決策』。"""
    monkeypatch.setattr(cli, "now_tw", lambda: NOW)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "index.json")
    monkeypatch.setattr(cli, "MAJOR_PATH", tmp_path / "major.json")
    monkeypatch.setattr(notify, "send", lambda *a, **k: None)
    titles = ["【央行官網公告】理監事會升息半碼，重貼現率 2% → 2.125%", "【聯準會官網公告】FOMC升息1碼，聯邦基金利率目標區間 4%–4.25%", "央行升息半碼 重貼現率升至2.125%", "Fed升息1碼"]
    got = cli.major_events([NewsItem(source="Google", title=t, summary="", url=f"http://x/{i}") for i, t in enumerate(titles)], LISTINGS, macro_rows=[])
    assert not [g for g in got if "官方公告" in g]


def test_push_news_runs_the_official_check_first_and_survives_its_failure(tmp_path, monkeypatch):
    calls: list[str] = []

    def boom(listings):
        calls.append("watch")
        raise RuntimeError("官網壞了")
    monkeypatch.setattr(cli, "central_bank_watch", boom)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "collect_news", lambda full=False: calls.append("collect") or [])
    cli.push_news({}, 3)                                                              # 官方公告監看丟錯，新聞推播照常往下走
    assert calls == ["watch", "collect"]


# ============================== 設定檔本身 ==============================

def test_official_event_config_is_consistent():
    events = config.major_events()["events"]
    decisions = {
        (cb.FED, True): cb.Decision(cb.FED, "升息", "u", "u"), (cb.FED, False): cb.Decision(cb.FED, "維持", "u", "u"),
        (cb.CBC, True): cb.Decision(cb.CBC, "降息", "u", "u"), (cb.CBC, False): cb.Decision(cb.CBC, "未判讀", "u", "u")}
    assets = config.load("macro_assets")["assets"]
    for key, d in decisions.items():
        name = cb.event_name(d)
        spec = events[name]
        assert name.endswith("（官方公告）") and spec["patterns"] == [] and spec["show_summary"] is True and spec["max_per_day"] >= 2
        assert all(w in assets for w in spec.get("watch", [])) and spec["watch"]
        assert all(th in config.themes()["tw"] for th in spec.get("themes", {}))
        full = key[1]                                                                 # 升息／降息＝完整事件；維持／未判讀＝輕量快訊
        assert (spec.get("research", True) is True) == full and bool(spec.get("themes")) == full and bool(spec.get("topic")) == full
    assert events["央行利率決策"]["official_dedupe"] is True
    assert not any(sp.get("official_dedupe") for n, sp in events.items() if n != "央行利率決策")


def test_central_bank_config_points_at_the_official_sites():
    conf = config.load("central_bank")
    assert conf["enabled"] is True
    assert re.fullmatch(r"https://www\.federalreserve\.gov/feeds/press_monetary\.xml", conf["fed_feed"])
    assert re.fullmatch(r"https://www\.cbc\.gov\.tw/tw/lp-357-1\.html", conf["cbc_list"])
    assert (conf["fed_feed"], conf["cbc_list"]) == (cb.FED_FEED, cb.CBC_LIST)
