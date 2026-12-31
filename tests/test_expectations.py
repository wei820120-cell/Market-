"""央行／Fed 會前預期紀錄與事件日記錄（market_intel/expectations.py，2026-12-31，使用者：做預期紀錄，先從央行和 Fed 開始）。

測試用的標題都是照 12/12～12/17 真實抓到的 7,352 則標題的寫法（台灣央行 12/17 升息半碼那一週）；
解析規則要的是『精準』——寧可漏掉，不能把問句、假設、公布後的報導、別家央行記成會前預期。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from market_intel import central_bank as cb
from market_intel import cli, config, research
from market_intel import expectations as ex
from market_intel.fetchers.news import NewsItem
from market_intel.utils import TW_TZ

CBC, FED = cb.CBC, cb.FED
NOW = datetime(2026, 12, 17, 16, 59, tzinfo=TW_TZ)          # 央行官網 16:48 掛出決議、我們 16:59 讀到


def at(day: int, hm: str, month: int = 12) -> str:
    return f"2026-{month:02d}-{day:02d}T{hm}:00+08:00"


def item(title: str, published: str = "", source: str = "鉅亨網", url: str = "") -> NewsItem:
    return NewsItem(source=source, title=title, url=url or f"https://example.com/{abs(hash(title)) % 10**8}", published=published)


# ============================== 標題解析：該記的 ==============================

@pytest.mark.parametrize("title, bank, action, bp, prob, stance, later, months, days", [
    # 台灣央行（12/17 升息半碼那一週的真實寫法）
    ("央行週四召開理監事會 外界預估升息半碼機會大 終結連10凍", CBC, "升息", 12.5, None, "strong", False, [], []),
    ("學者看央行17日升息半碼機率高 房市管制維持審慎基調", CBC, "升息", 12.5, None, "strong", False, [], [17]),
    ("央行利率連十凍將告終！Q4理監事會升息機率大增 3金融人士點出可能變數｜日報", CBC, "升息", None, None, "strong", False, [], []),
    ("國泰台大估台灣央行12月可望升息半碼 明年GDP成長5.1%", CBC, "升息", 12.5, None, "strong", False, [12], []),
    ("2330台積電1213早報 央行本周恐升息半碼 AI與貿易戰最新風向", CBC, "升息", 12.5, None, "strong", False, [], []),
    ("通膨連7月逾2% 貨幣供給增幅超標 國泰台大團隊估央行本周升息半碼", CBC, "升息", 12.5, None, "strong", False, [], []),   # 『連 7 月』不是會議月份
    ("央行利率連10凍大考驗 彭博曝升半碼呼聲高", CBC, "升息", 12.5, None, "strong", False, [], []),
    ("打破利率連10凍 央行1217恐升息半碼 新青安上次沒漲息這次躲得過嗎", CBC, "升息", 12.5, None, "strong", False, [], []),     # 句尾的『嗎』在講別的
    ("央行17日利率決策受矚 學者不排除升息半碼", CBC, "升息", 12.5, None, "strong", False, [], []),
    ("市場預期央行將升息一碼", CBC, "升息", 25.0, None, "strong", False, [], []),
    ("央行周四升息半碼 台股3萬7保衛戰警報大響 分析師急喊別亂買金融股 高估值電子股也小心了", CBC, "升息", 12.5, None, "weak", False, [], []),   # 『高估值』的估不是預估
    ("央行理監事會將登場 只升半碼沒影響 專家搖頭", CBC, "升息", 12.5, None, "weak", False, [], []),
    ("央行理監事會議今登場 中華信評前瞻 明年利率估不變", CBC, "維持", 0.0, None, "strong", True, [], []),                    # 講明年：記下來，但不算這一次
    # 聯準會
    ("Fed升息箭在弦上 陳唯泰曝1關鍵 台股有望逆轉", FED, "升息", None, None, "strong", False, [], []),
    ("CME FedWatch顯示 12月降息機率 85%", FED, "降息", None, 85.0, "strong", False, [12], []),
    ("國際金價連四日累跌近3.5% 市場估聯準會升息機率破八成", FED, "升息", None, 80.0, "strong", False, [], []),
    ("Fed理事沃勒放鷹 12月不排除升2碼 美債殖利率走揚", FED, "升息", 50.0, None, "strong", False, [12], []),
    ("Fed官員放鷹 通膨恐2029年才達標 市場估明年1月升息機率達80%", FED, "升息", None, 80.0, "strong", True, [1], []),
    ("聯準會儘管股市遭拋售仍預期將再升息兩次 道明證券", FED, "升息", None, None, "strong", True, [], []),
    ("華爾街預計Fed 12月暫停升息 料按兵不動", FED, "維持", 0.0, None, "strong", False, [12], []),
    ("Fed expected to cut rates by 25 basis points in December", FED, "降息", 25.0, None, "strong", False, [12], []),
    ("Fed expected to hold rates steady in December - Reuters", FED, "維持", 0.0, None, "strong", False, [12], []),
    ("Ｆｅｄ預期降息１碼", FED, "降息", 25.0, None, "strong", False, [], []),                                              # 全形字
])
def test_pre_decision_expectations_are_read(title, bank, action, bp, prob, stance, later, months, days):
    p = ex.parse(title, NOW)
    assert p is not None, title
    assert (p.bank, p.action, p.bp, p.prob, p.stance, p.later, p.months, p.days) == (bank, action, bp, prob, stance, later, months, days)


# ============================== 標題解析：不該記的 ==============================

@pytest.mark.parametrize("why, title", [
    ("問句", "台灣央行周四會升息半碼嗎？彭博：難題在於半世紀最熱經濟遇AI寒流"),
    ("問句", "央行今是否升息 產學界預測兩極"),
    ("問句", "央行將召開理監事會 利率是否連凍受關注"),
    ("假設", "央行今若升息半碼 能扭轉新台幣貶勢"),
    ("建議", "央行理監事會明舉行 林伯豐主張不應升息"),
    ("建議", "專家呼籲央行升息半碼抑制通膨"),
    ("公布後", "〈央行理監事會〉2年半來首度升息半碼 憂心恐有第二輪通膨效應"),
    ("公布後", "高利率恐延續 Fed全票升息1碼 逾9成官員看明年再升2至3碼"),
    ("公布後", "聯準會升息1碼 FOMC最新9月聲明全文一次看"),
    ("公布後", "央行升息半碼 符合預期 台股收漲"),
    ("公布後", "Fed升息1碼 出乎市場預期 美股重挫"),
    ("公布後", "央行升息半碼 第二戶房貸取消7成限制 1218上路"),
    ("公布後", "Fed升息後美長債殖利率反降 恐犯錯"),
    ("沒有預期用語", "央行升息半碼 千萬房貸月繳增600多元"),
    ("沒有預期用語", "Fed升息1碼 台指期夜盤逆漲322點"),
    ("沒有預期用語", "川普痛批聯準會升息瘋狂 指控政策蒸發股市23兆美元"),
    ("複數央行", "聯準會鷹起來 超級央行周登場 日歐英料集體升息1碼"),
    ("複數央行", "超級央行周本周登場 歐日料升1碼 台灣高機率告別連10凍"),
    ("複數央行", "央行升息半碼 預期跟進Fed 年底前再升"),
    ("別家央行", "歐洲央行料將第3度升息 通膨壓力與高層人事交接受矚目"),
    ("別家央行", "印尼央行連兩月升息至6.25% 力阻印尼盾貶勢"),
    ("別國脈絡", "日本大型製造商信心升至1991年以來最高水準 支持央行本周升息"),
    ("別國脈絡", "英國11月CPI年增率維持3.6% 外界預期央行將升息"),
    ("憂慮批評", "貝森特砲轟Fed太常看後照鏡 憂升息過頭恐傷經濟 加劇美股賣壓"),
    ("非升息", "問題複雜非升息能解決 Q4理監事會陷抉擇交鋒"),
    ("預期用語離太遠", "Fed升息壓力難消 美國11月核心PPI月增幅達預期兩倍"),
    ("預期用語離太遠", "高盛預警美國衰退機率上升至20% AI投資降溫+Fed升息拖累明年經濟"),
    ("互相矛盾", "央行利率不變 預期升息"),
    ("不是利率", "央行預期外匯存底續創高"),
    ("空的", ""),
])
def test_things_that_are_not_pre_decision_expectations_are_left_out(why, title):
    assert ex.parse(title, NOW) is None, f"{why}：{title}"


def test_clean_title_strips_the_outlet_and_unifies_width():
    assert ex.clean_title("央行預期升息半碼 - 經濟日報") == ("央行預期升息半碼", "經濟日報")
    assert ex.clean_title("Ｆｅｄ預期降息１碼")[0] == "Fed預期降息1碼"
    assert ex.clean_title("標題沒有媒體") == ("標題沒有媒體", "")


def test_a_year_after_this_one_counts_as_a_later_meeting():
    p = ex.parse("〈中華信評展望〉AI為2027關鍵變數 預估台灣央行利率持平 GDP成長4.3%", NOW)
    assert p and p.later and p.action == "維持"
    assert not ex.parse("〈中華信評展望〉AI為2027關鍵變數 預估台灣央行利率持平", datetime(2027, 3, 1, tzinfo=TW_TZ)).later      # 到了 2027 年就不算『更後面』


# ============================== 每輪記錄 ==============================

def test_observe_records_only_expectations_and_is_idempotent():
    items = [item("央行週四召開理監事會 外界預估升息半碼機會大 - 經濟日報", "2026-12-17T01:30:00+00:00", source="Google新聞[央行 升息]"),
             item("Fed升息箭在弦上 陳唯泰曝1關鍵", "2026-12-17T05:00:00+08:00"),
             item("央行升息半碼 千萬房貸月繳增600多元"),                                       # 沒有預期用語
             item("歐洲央行料將第3度升息", ),                                                  # 別家央行
             item("2330 台積電：預期央行升息半碼", source="MOPS重大訊息(上市)")]                    # 不看公司重大訊息
    assert ex.observe(items, NOW) == 2
    st = json.loads(ex.STATE_PATH.read_text(encoding="utf-8"))
    cbc, fed = st["records"]
    assert (cbc["bank"], cbc["action"], cbc["bp"], cbc["stance"], cbc["outlet"], cbc["title"]) == (
        CBC, "升息", 12.5, "strong", "經濟日報", "央行週四召開理監事會 外界預估升息半碼機會大")      # 標題去掉媒體後綴、媒體另存
    assert cbc["published"] == "2026-12-17T09:30+08:00" and cbc["seen"] == NOW.isoformat(timespec="seconds")       # 發布時間換成台灣時區
    assert (fed["bank"], fed["outlet"], fed["rules"]) == (FED, "鉅亨網", ex.RULES_VERSION) and st["version"] == 1
    before = ex.STATE_PATH.read_bytes()
    assert ex.observe(items, NOW + timedelta(minutes=5)) == 0                                    # 同一批再來一次：不重複、不改檔
    assert ex.STATE_PATH.read_bytes() == before


def test_observe_prunes_old_records_and_caps_the_file(monkeypatch):
    monkeypatch.setattr(ex, "_conf", lambda: {**ex.DEFAULTS, "keep_days": 10, "max_records": 3})
    for i, day in enumerate((1, 2, 3, 4, 5)):
        ex.observe([item(f"預期央行本周升息半碼 第{i}版")], datetime(2026, 12, day, 10, 0, tzinfo=TW_TZ))
    assert [r["title"] for r in json.loads(ex.STATE_PATH.read_text(encoding="utf-8"))["records"]] == ["預期央行本周升息半碼 第2版", "預期央行本周升息半碼 第3版", "預期央行本周升息半碼 第4版"]
    ex.observe([], datetime(2026, 12, 14, 10, 0, tzinfo=TW_TZ))                                 # 12/14：12/3 以前的超過 10 天
    assert [r["title"][-3:] for r in json.loads(ex.STATE_PATH.read_text(encoding="utf-8"))["records"]] == ["第3版", "第4版"]


def test_observe_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(ex, "_conf", lambda: {**ex.DEFAULTS, "enabled": False})
    assert ex.observe([item("預期央行本周升息半碼")], NOW) == 0 and not ex.STATE_PATH.exists()
    assert ex.log_decisions([cb.Decision(CBC, "升息", "u", "1")], NOW) == [] and ex.refresh_events(NOW) == 0


# ============================== 預期 vs 實際 ==============================

def seed(*rows) -> None:
    """rows＝(標題, 發布時間)；用 observe 寫進預期紀錄（我們看到的時間設在發布後 1 分鐘）。"""
    for title, pub in rows:
        t = datetime.fromisoformat(pub)
        ex.observe([item(title, pub)], t + timedelta(minutes=1))


CBC_WEEK = [   # 12/17 台灣央行升息半碼那一週（會前）
    ("央行週四召開理監事會 外界預估升息半碼機會大 終結連10凍", at(11, "10:20")),
    ("學者看央行17日升息半碼機率高 房市管制維持審慎基調", at(12, "09:00")),
    ("2330台積電1213早報 央行本周恐升息半碼 AI與貿易戰最新風向", at(13, "07:10")),
    ("央行利率連10凍將終結 學者估升息半碼 房市管制難鬆綁", at(14, "11:00")),
    ("預期央行本周升息半碼 徐之強提四大理由", at(15, "13:30")),
    ("央行周四升息半碼 台股3萬7保衛戰警報大響", at(16, "18:00")),
    ("央行利率連十凍將告終！Q4理監事會升息機率大增", at(16, "20:00")),                       # 沒寫幾碼：不影響幅度共識
]
CBC_NOISE = [
    ("預期央行明年續升息 房市恐受衝擊", at(15, "10:00")),                                  # 講明年：不算這一次
    ("歐洲央行料將第3度升息", at(15, "10:05")),                                            # 別家央行
    ("國泰金估央行1月升息半碼", at(14, "10:00")),                                          # 月份對不上（12 月會議）
    ("學者估央行16日升息半碼", at(15, "10:10")),                                           # 日期對不上（17 日）
    ("預期央行升息半碼 房貸族注意", at(17, "16:30")),                                      # 16:00 以後發出的：算公布後
    ("預期央行本周升息半碼", at(2, "10:00")),                                              # 8 天前以前：太早
]


def cbc_hike(**kw) -> cb.Decision:
    base = dict(bank=CBC, action="升息", url="https://www.cbc.gov.tw/tw/cp-357-197347-b0c83-1.html", uid="197347", released="12/17",
                step="半碼", short="理監事會升息半碼，重貼現率 2% → 2.125%", at="2026-12-17", bp=12.5, rate_old="2%", rate_new="2.125%")
    return cb.Decision(**{**base, **kw})


def test_cbc_hike_week_is_summed_up_as_met_expectations():
    seed(*CBC_WEEK, *CBC_NOISE)
    ev, = ex.log_decisions([cbc_hike()], NOW)
    exp = ev["expected"]
    assert (ev["id"], ev["bank"], ev["precision"], ev["status"]) == ("台灣央行|2026-12-17", CBC, "date", "open")
    assert ev["decided_at"] == "2026-12-17" and ev["cutoff_at"] == "2026-12-17T16:00+08:00"          # 官網只有日期：取當天 16:00（比我們 16:59 讀到早）
    assert (exp["n"], exp["by_action"], exp["consensus"], exp["consensus_share"], exp["bp_mode"]) == (7, {"升息": 7}, "升息", 1.0, 12.5)
    assert exp["bp_counts"] == {"12.5": 6} and exp["strong"] == 6 and exp["outlets"] == 1 and exp["prob"] is None
    assert exp["first"] == at(11, "10:20")[:16] + "+08:00" and exp["last"].startswith("2026-12-16T20:00")
    assert [e["title"] for e in exp["evidence"]][0].startswith("央行週四召開理監事會") and len(exp["evidence"]) == 7
    assert ev["surprise"]["verdict"] == "符合預期" and ev["surprise"]["bp_diff"] == 0.0
    assert ev["actual"] == {"action": "升息", "bp": 12.5, "step": "半碼", "rate_old": "2%", "rate_new": "2.125%", "vote": "",
                            "headline": "理監事會升息半碼，重貼現率 2% → 2.125%", "url": "https://www.cbc.gov.tw/tw/cp-357-197347-b0c83-1.html"}


def test_the_same_decision_is_never_logged_twice_and_the_markdown_is_readable():
    seed(*CBC_WEEK)
    assert len(ex.log_decisions([cbc_hike()], NOW)) == 1
    assert ex.log_decisions([cbc_hike()], NOW + timedelta(minutes=5)) == []
    assert len(json.loads(ex.EVENT_PATH.read_text(encoding="utf-8"))["events"]) == 1
    md = ex.EVENT_MD_PATH.read_text(encoding="utf-8")
    assert "| 2026-12-17（官網只有日期） | 台灣央行 | 升息 半碼，2% → 2.125% | 升息×7（共 7 則）→ 共識：升息 12.5bp | 符合預期（還在補） |" in md


def fed_decision(action="升息", bp=25.0, step="1碼", day_at="2026-12-10T03:00+08:00", **kw) -> cb.Decision:
    base = dict(bank=FED, action=action, url="https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm",
                uid="https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm", released="12/10 03:00", step=step,
                short="FOMC升息1碼，聯邦基金利率目標區間 4%–4.25%", at=day_at, bp=bp, rate_old="3.75%–4%", rate_new="4%–4.25%", vote="12–0")
    return cb.Decision(**{**base, **kw})


FED_WEEK = [
    ("CME FedWatch顯示 12月升息1碼機率 85%", at(4, "10:00")),
    ("市場預期Fed 12月升息1碼 鮑爾談話受矚", at(8, "09:00")),
    ("華爾街預估聯準會9日升息1碼", at(9, "08:00")),
    ("Fed官員放鷹 市場估明年1月升息機率達80%", at(5, "10:00")),                              # 講 1 月會議：不算 12 月這一次
]


def test_fed_decision_uses_the_exact_release_time_and_the_us_date_of_the_headline():
    seed(*FED_WEEK, ("華爾街預估聯準會11日升息1碼", at(8, "09:30")), ("華爾街預估聯準會升息1碼 公布後記者會要看", at(10, "03:30")))
    ev, = ex.log_decisions([fed_decision()], datetime(2026, 12, 10, 3, 4, tzinfo=TW_TZ))
    exp = ev["expected"]
    assert (ev["id"], ev["precision"], ev["decided_at"], ev["cutoff_at"]) == ("聯準會|2026-12-10", "minute", "2026-12-10T03:00+08:00", "2026-12-10T03:00+08:00")
    # 『9 日』是美東日期（台北已是 10 日凌晨），算；『11 日』不算；03:30 發的是公布後
    assert (exp["n"], exp["by_action"], exp["bp_mode"]) == (3, {"升息": 3}, 25.0)
    assert exp["prob"] == {"n": 1, "min": 85.0, "max": 85.0, "median": 85.0}
    assert ev["surprise"] == {"verdict": "符合預期", "bp_diff": 0.0, "expected_action": "升息", "expected_bp": 25.0, "actual_action": "升息", "actual_bp": 25.0}


@pytest.mark.parametrize("decision, verdict, diff", [
    (dict(action="升息", bp=50.0, step="2碼"), "比預期鷹", 25.0),
    (dict(action="升息", bp=12.5, step="半碼"), "比預期鴿", -12.5),
    (dict(action="維持", bp=0.0, step=""), "比預期鴿", -25.0),
    (dict(action="降息", bp=-25.0, step="1碼"), "比預期鴿", -50.0),
    (dict(action="未判讀", bp=None, step=""), "官方公告未能判讀", None),
])
def test_surprise_is_actual_minus_expected_in_basis_points(decision, verdict, diff):
    seed(*FED_WEEK)
    ev, = ex.log_decisions([fed_decision(**decision)], datetime(2026, 12, 10, 3, 4, tzinfo=TW_TZ))
    assert (ev["surprise"]["verdict"], ev["surprise"]["bp_diff"]) == (verdict, diff)


def test_no_expectations_and_split_expectations_are_said_so():
    ev, = ex.log_decisions([cbc_hike()], NOW)
    assert ev["expected"]["n"] == 0 and ev["expected"]["consensus"] is None and ev["surprise"]["verdict"] == "無預期稿"
    seed(("預期央行本周升息半碼", at(15, "10:00")), ("預期央行本周升息半碼 第二家", at(15, "10:30")),
         ("預期央行本周按兵不動", at(15, "11:00")), ("預期央行本周按兵不動 第二家", at(15, "11:30")))
    ev2, = ex.log_decisions([cbc_hike(at="2026-12-18", uid="2")], NOW + timedelta(days=1))
    assert ev2["expected"]["by_action"] == {"升息": 2, "維持": 2} and ev2["expected"]["consensus"] is None and ev2["surprise"]["verdict"] == "預期分歧"


def test_expected_hold_but_the_bank_hiked_is_hawkish_without_a_size_comparison_for_hold():
    seed(("預期央行本周按兵不動", at(15, "10:00")), ("預期央行維持利率不變", at(15, "11:00")), ("預估央行利率不變", at(16, "11:00")))
    ev, = ex.log_decisions([cbc_hike()], NOW)
    assert ev["expected"]["consensus"] == "維持" and ev["expected"]["bp_mode"] is None
    assert (ev["surprise"]["verdict"], ev["surprise"]["bp_diff"], ev["surprise"]["expected_bp"]) == ("比預期鷹", 12.5, 0.0)


def test_same_direction_with_unknown_expected_size_is_met_expectations_but_not_compared():
    seed(("央行利率連十凍將告終！Q4理監事會升息機率大增", at(16, "20:00")), ("預期央行本周升息", at(15, "10:00")))
    ev, = ex.log_decisions([cbc_hike(bp=25.0, step="1碼")], NOW)
    assert ev["expected"]["bp_mode"] is None and (ev["surprise"]["verdict"], ev["surprise"]["bp_diff"]) == ("符合預期", None)


# ============================== 公布後補抓與定案 ==============================

def test_late_arriving_headlines_published_before_the_decision_are_picked_up_then_the_event_is_finalised():
    seed(*CBC_WEEK[:3])
    ev, = ex.log_decisions([cbc_hike()], NOW)
    assert ev["expected"]["n"] == 3
    # 公布前 15:30 發出、公布後才被我們抓到（17:10）：下一輪補進去；公布後（16:30）發出的不補
    ex.observe([item("預期央行本周升息半碼 房貸族注意", at(17, "15:30")), item("預期央行升息半碼 會後分析", at(17, "16:30"))], datetime(2026, 12, 17, 17, 10, tzinfo=TW_TZ))
    assert ex.refresh_events(datetime(2026, 12, 17, 17, 12, tzinfo=TW_TZ)) == 1
    ev = json.loads(ex.EVENT_PATH.read_text(encoding="utf-8"))["events"][0]
    assert ev["expected"]["n"] == 4 and ev["status"] == "open"
    assert ex.refresh_events(datetime(2026, 12, 17, 17, 20, tzinfo=TW_TZ)) == 0                    # 沒變就不寫檔
    assert ex.refresh_events(NOW + timedelta(hours=3, minutes=1)) == 1                              # 3 小時後定案
    ev = json.loads(ex.EVENT_PATH.read_text(encoding="utf-8"))["events"][0]
    assert ev["status"] == "final" and ev["expected"]["n"] == 4
    ex.observe([item("預期央行本周升息半碼 太晚才抓到", at(16, "12:00"))], NOW + timedelta(hours=5))
    assert ex.refresh_events(NOW + timedelta(hours=5)) == 0                                         # 定案後不再變
    assert "還在補" not in ex.EVENT_MD_PATH.read_text(encoding="utf-8")


def test_event_markdown_lists_newest_first_and_shows_vote_and_probability():
    seed(*FED_WEEK)
    ex.log_decisions([fed_decision()], datetime(2026, 12, 10, 3, 4, tzinfo=TW_TZ))
    seed(*CBC_WEEK)
    ex.log_decisions([cbc_hike()], NOW)
    lines = [ln for ln in ex.EVENT_MD_PATH.read_text(encoding="utf-8").splitlines() if ln.startswith("| 2026")]
    assert [ln.split(" | ")[1] for ln in lines] == [CBC, FED]
    assert "升息 1碼，3.75%–4% → 4%–4.25%（12–0）" in lines[1] and "標題寫的機率 85%" in lines[1]


# ============================== 接進新聞推播流程 ==============================

def test_central_bank_watch_logs_the_event_and_still_pushes(monkeypatch):
    seed(*CBC_WEEK)
    monkeypatch.setattr(cb, "check", lambda: [cbc_hike()])
    pushed: list = []
    monkeypatch.setattr(cli, "major_events", lambda items, listings, forced=None, **k: pushed.append(forced) or list(forced))
    monkeypatch.setattr(ex, "now_tw", lambda: NOW)
    assert cli.central_bank_watch({}) == ["台灣央行利率決策（官方公告）"] and len(pushed) == 1
    ev, = json.loads(ex.EVENT_PATH.read_text(encoding="utf-8"))["events"]
    assert ev["id"] == "台灣央行|2026-12-17" and ev["expected"]["n"] == 7


def test_a_failing_event_log_never_blocks_the_official_push(monkeypatch):
    monkeypatch.setattr(cb, "check", lambda: [cbc_hike()])
    pushed: list = []
    monkeypatch.setattr(cli, "major_events", lambda items, listings, forced=None, **k: pushed.append(forced) or list(forced))

    def boom(*a, **k):
        raise RuntimeError("磁碟滿了")
    monkeypatch.setattr(ex, "log_decisions", boom)
    assert cli.central_bank_watch({}) == ["台灣央行利率決策（官方公告）"] and len(pushed) == 1


def test_push_news_records_expectations_even_on_the_first_scan_and_survives_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "central_bank_watch", lambda listings: [])
    monkeypatch.setattr(cli, "collect_news", lambda full=False: [item("預期央行本周升息半碼", at(15, "10:00"))])
    cli.push_news({}, 3)                                                                              # 第一次掃描：只記錄、不推播，但預期紀錄照寫
    assert [r["action"] for r in json.loads(ex.STATE_PATH.read_text(encoding="utf-8"))["records"]] == ["升息"]

    def boom(*a, **k):
        raise RuntimeError("壞了")
    monkeypatch.setattr(ex, "observe", boom)
    (tmp_path / "state" / "seen_news.json").unlink()
    cli.push_news({}, 3)                                                                              # 預期紀錄丟錯：新聞推播流程照常走完


def test_expectation_config_matches_the_code_defaults():
    conf = config.load("expectations")
    assert conf["enabled"] is True and set(conf) <= set(ex.DEFAULTS)
    assert ex._conf() == {**ex.DEFAULTS, **{k: ({**ex.DEFAULTS[k], **v} if isinstance(v, dict) else v) for k, v in conf.items()}}
    assert conf["cutoff_hm"] == {"台灣央行": "16:00"} and conf["window_days"] >= 5
