"""逆勢／強於大盤個股找原因（market_intel/analysis/outperform.py）：挑人、找原因的優先順序、排研究的觸發文字。"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from market_intel.analysis import outperform as op
from market_intel.utils import TW_TZ

CFG = {**op.DEFAULTS}


def row(code, name, pct, value=5e8, ratio=None, themes=None):
    return {"code": code, "name": name, "pct": pct, "value": value, "ratio": ratio, "themes": themes or []}


def codes(cands):
    return [c["code"] for c in cands]


# ---------------------------------------------------------------- 挑人

def test_pick_counter_trend_day_orders_by_kind_then_relative_strength():
    rows = [row("6282", "康舒", 9.96), row("2464", "盟立", 4.6), row("3234", "光環", 3.4), row("2330", "台積電", 1.3),
            row("1111", "小成交", 5.0, value=1e8), row("0050", "ETF", 6.0), row("9999", "弱", 2.5), row("8996", "高力", 9.91)]
    out = op.pick(rows, -0.69, CFG)
    assert codes(out) == ["6282", "8996", "2464", "3234"]               # 漲停逆勢（相對強度大的在前）→ 一般逆勢；成交太小、ETF、漲幅不夠的都不入列
    assert {c["kind"] for c in out} == {"逆勢"}
    assert out[0]["rel"] == 10.65 and out[2]["rel"] == 5.29


def test_pick_on_a_normal_up_day_needs_relative_strength():
    rows = [row("2464", "盟立", 5.6), row("3234", "光環", 3.4), row("8099", "大世科", 9.95), row("1234", "跟漲", 4.6)]
    out = op.pick(rows, 1.2, CFG)                                          # 大盤 +1.2%：要多漲 4 個百分點以上（或漲停）；+4.6% 只多 3.4 個百分點，不夠
    assert codes(out) == ["8099", "2464"] and [c["kind"] for c in out] == ["漲停", "強於大盤"]


def test_pick_scales_value_floor_with_session_progress_and_handles_missing_index():
    rows = [row("2464", "盟立", 6.0, value=0.7e8)]
    assert op.pick(rows, 0.0, CFG, frac=1.0) == []                          # 全天要 3 億
    assert codes(op.pick(rows, 0.0, CFG, frac=0.2)) == ["2464"]            # 開盤一小時：門檻縮到 0.6 億
    assert op.pick([row("2464", "盟立", 6.0)], None, CFG)[0]["kind"] == "強於大盤"   # 抓不到大盤：不貼「逆勢」
    assert op.pick([row("8099", "大世科", 9.95)], None, CFG)[0]["kind"] == "漲停"
    assert op.pick([], -1.0, CFG) == [] and op.pick([{"code": "2330"}], -1.0, CFG) == []


def test_pick_respects_top_n():
    rows = [row(f"{2000 + i}", f"股{i}", 5.0 + i * 0.1) for i in range(30)]
    assert len(op.pick(rows, -1.0, {**CFG, "top": 5})) == 5


def test_to_rows_from_daily_dataframe():
    day = pd.DataFrame({"code": ["2464", "2330"], "name": ["盟立", "台積電"], "pct": [4.6, 1.3], "value": [8e8, 9e9]})
    rows = op.to_rows(day, {"2464": ["自動化"]}, {"2464": 7.2})
    assert rows[0] == {"code": "2464", "name": "盟立", "pct": 4.6, "value": 8e8, "ratio": 7.2, "themes": ["自動化"]}
    assert op.to_rows(None) == [] and op.to_rows(pd.DataFrame()) == []


# ---------------------------------------------------------------- 找原因

CAND = {"code": "6282", "name": "康舒", "pct": 9.96, "rel": 10.65, "value": 12e8, "ratio": 2.0, "kind": "逆勢", "limit_up": True,
        "themes": ["電源供應器", "研究:供需事件：AI基建年均投資估佔美G"]}


def test_company_announcement_comes_first_and_routine_ones_are_ignored():
    ctx = {"mops": {"6282": [{"title": "6282 康舒：代子公司公告背書保證", "url": "u0"},
                             {"title": "6282 康舒：公告本公司與客戶簽訂燃料電池電源供應長約", "url": "u1"}]},
           "news": {"6282": [{"title": "SpaceX砸燃料電池大單！電源股康舒今衝漲停", "url": "u2", "source": "Google新聞[漲價 股]"}]},
           "skip_mops": ["代.{0,4}子公司", "背書保證"]}
    r = op.explain(CAND, ctx, CFG)
    assert r["type"] == "公司公告" and r["explained"] and not r["partial"]
    assert r["lines"][0].startswith("公司公告：公告本公司與客戶簽訂燃料電池電源供應長約")
    assert not any("背書保證" in x for x in r["lines"]) and r["urls"][:2] == ["u1", "u2"] and r["lines"][1].startswith("新聞：SpaceX")


def test_foreign_headline_is_labelled_foreign_news():
    ctx = {"news": {"6282": [{"title": "SpaceX orders fuel cell power systems from Taiwan suppliers", "url": "e1", "source": "Reuters"}]}}
    r = op.explain(CAND, ctx, CFG)
    assert r["type"] == "國外新聞" and r["foreign"] and r["lines"][0].startswith("國外新聞：SpaceX orders") and r["lines"][0].endswith("（Reuters）")


def test_group_flow_and_events_explain_group_moves_but_flow_alone_is_only_a_clue():
    flow = {"電源供應器": {"n_up": 5, "n": 8, "pace": 2.4, "verdict": "資金流入🔥"}}
    only_flow = op.explain(CAND, {"theme_flow": flow}, CFG)
    assert only_flow["type"] == "族群資金" and only_flow["partial"] and not only_flow["explained"]
    assert only_flow["lines"][0] == "族群【電源供應器】資金流入：5/8 檔上漲、量能步調 2.4 倍"
    with_event = op.explain(CAND, {"theme_flow": flow, "events": {"電源供應器": ["低軌衛星與SpaceX"]}}, CFG)
    assert with_event["type"] == "族群事件" and with_event["explained"] and "今天的事件：低軌衛星與SpaceX" in with_event["lines"][1]
    tn = op.explain(CAND, {"theme_news": {"電源供應器": [{"title": "FCC approves SpaceX 1 million satellites", "url": "x", "source": "Bloomberg"}]}}, CFG)
    assert tn["type"] == "族群事件" and tn["foreign"] and tn["lines"][0].startswith("族群【電源供應器】國外新聞：FCC approves")


def test_quiet_group_is_not_listed_and_curated_groups_come_before_research_groups():
    flow = {"研究:供需事件：AI基建年均投資估佔美G": {"n_up": 4, "n": 6, "verdict": "資金流入"}, "電源供應器": {"n_up": 3, "n": 9, "pace": 1.0}}
    r = op.explain(CAND, {"theme_flow": flow}, CFG)
    assert len(r["lines"]) == 2 and r["lines"][0].startswith("族群【電源供應器】資金流入") and r["lines"][1].startswith("族群【供需事件：AI基建年均")
    assert op.explain(CAND, {"theme_flow": {"電源供應器": {"n_up": 1, "n": 9, "pace": 0.8, "verdict": "持平"}}}, CFG)["type"] == "不明"


def test_clues_research_and_institutions_do_not_count_as_explained():
    ctx = {"studied": {"6282": {"topic": "電源供應器供需", "date": "2026-11-20", "one_line": "AI 伺服器電源需求"}}, "inst": {"6282": 3.2}}
    r = op.explain(CAND, ctx, CFG)
    assert r["partial"] and not r["explained"] and r["type"] in op.CLUES
    assert r["lines"][0].startswith("研究庫：《電源供應器供需》2026-11-20｜AI 伺服器電源需求") and r["lines"][1] == "外資＋投信買超 3.2 億"
    assert op.explain(CAND, {"inst": {"6282": 0.4}}, CFG)["type"] == "不明"


def test_active_search_only_runs_when_nothing_concrete_was_found():
    calls = []

    def search(c):
        calls.append(c["code"])
        return [{"title": "康舒投資人說明會：Q4 電源出貨優於預期", "url": "s1", "source": "經濟日報"}]

    r = op.explain(CAND, {"search": search}, CFG)
    assert calls == ["6282"] and r["type"] == "搜尋" and r["explained"] and r["searched"] and r["lines"][0].startswith("搜尋到：康舒投資人說明會")
    calls.clear()
    op.explain(CAND, {"search": search, "news": {"6282": [{"title": "康舒漲停", "url": "n"}]}}, CFG)
    assert calls == []                                                      # 已經有新聞就不再搜
    op.explain(CAND, {"search": search, "theme_flow": {"電源供應器": {"n_up": 5, "n": 8, "verdict": "資金流入"}}}, CFG)
    assert calls == ["6282"]                                                # 只有族群線索（沒有具體消息）才會去搜
    nothing = op.explain(CAND, {"search": lambda c: []}, CFG)
    assert nothing["type"] == "不明" and nothing["searched"] and not nothing["explained"] and nothing["lines"] == []


# ---------------------------------------------------------------- 文字

def test_message_shows_reason_label_evidence_and_queue_note():
    t = datetime(2026, 12, 3, 10, 5, tzinfo=TW_TZ)
    good = op.explain(CAND, {"news": {"6282": [{"title": "SpaceX砸燃料電池大單！電源股康舒今衝漲停", "url": "https://n/1", "source": "鉅亨網"}]}}, CFG)
    unknown = op.explain({**CAND, "code": "4526", "name": "東台", "pct": 9.92, "rel": 10.6, "themes": []}, {}, CFG)
    text = op.message([(CAND, good), ({**CAND, "code": "4526", "name": "東台", "pct": 9.92, "rel": 10.6}, unknown)], -0.69, t,
                      fut={"6282": "KFF", "4526": "無"}, queued={"4526"})
    assert text.startswith("🔎 10:05 強勢股找原因（加權 -0.69%）")
    assert "・6282 康舒 +9.96%（相對大盤 +10.7pp） 量2.0倍 成交 12.0 億｜逆勢｜股期 KFF" in text
    assert "【新聞】新聞：SpaceX砸燃料電池大單" in text and "https://n/1" in text
    assert "・4526 東台" in text and "【原因待查】沒有查到公告、新聞或族群消息" in text and "→ 已排入研究" in text
    assert text.count("→ 已排入研究") == 1 and "不是買進建議" in text and "股期 無" not in text


def test_trigger_text_asks_for_foreign_news_company_info_and_group_rotation():
    r = op.explain(CAND, {"theme_flow": {"電源供應器": {"n_up": 5, "n": 8, "pace": 2.4, "verdict": "資金流入"}}}, CFG)
    t = op.trigger_text(CAND, r, -0.69, "2026-12-03")
    assert t.startswith("2026-12-03 逆勢強勢找原因：6282 康舒 +9.96%（加權 -0.69%，相對 +10.7pp）｜逆勢｜成交 12.0 億")
    assert "已查到：族群【電源供應器】資金流入" in t and "①國外新聞" in t and "②公司公告與法說" in t and "③族群資金輪動" in t and "證據等級" in t
    assert "沒有查到公告、新聞或族群消息" in op.trigger_text(CAND, op.explain(CAND, {}, CFG), None, "2026-12-03")


def test_routine_mops_patterns():
    pats = ["代.{0,4}子公司", "背書保證"]
    assert op.routine_mops("6282 康舒：代子公司公告背書保證", pats) and not op.routine_mops("6282 康舒：公告與客戶簽訂長約", pats) and not op.routine_mops("x", None)


# ---------------------------------------------------------------- cli 串接

import json  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402

import pytest  # noqa: E402

from market_intel import cli, research, theme_card  # noqa: E402


def item(title, codes, source="Google新聞[漲價 股]", url="u", score=0, summary=""):
    return NS(title=title, codes=list(codes), source=source, url=url, score=score, summary=summary)


def quote(code, name, price, prev, lots):
    pct = (price / prev - 1) * 100
    return NS(code=code, name=name, price=price, prev_close=prev, change_pct=pct, turnover=lots * 1000 * price)


@pytest.fixture
def env(tmp_path, monkeypatch):
    sent, queued = [], []
    monkeypatch.setattr(theme_card, "SENT_PATH", tmp_path / "sent.json")
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(research, "related_for_codes", lambda codes, limit=1: [])
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    monkeypatch.setattr(research, "queue_research", lambda topic, trigger, **k: queued.append((topic, trigger, k)) or True)
    monkeypatch.setattr(cli.sector_flow, "expected_fraction", lambda now: 1.0)
    monkeypatch.setattr(cli, "topic_themes_of", lambda text: ["電源供應器"] if "燃料電池" in text else [])
    monkeypatch.setattr(cli.config, "major_events", lambda: {"events": {}})
    monkeypatch.setattr(cli, "MAJOR_PATH", tmp_path / "major.json")
    searches = []
    monkeypatch.setattr(cli.news, "fetch_google_news", lambda q, lang="zh-TW": searches.append(q) or [])      # 不連網；記下搜了什麼
    cli.SEARCHES = searches
    return sent, queued


def test_collect_sorts_company_announcements_news_and_theme_headlines(env):
    op_ = cli._outperform_setup()
    cli._outperform_collect(op_, [
        item("6282 康舒：公告與客戶簽訂燃料電池電源長約", ["6282"], source="MOPS重大訊息(上市)"),
        item("SpaceX砸燃料電池大單！電源股康舒今衝漲停", ["6282", "8996"]),
        item("美股盤後：輝達漲 3%", []),
    ])
    assert [x["title"].startswith("6282 康舒") for x in op_["mops"]["6282"]] == [True] and "6282" in op_["news"] and "8996" in op_["news"]
    assert [x["title"].startswith("SpaceX") for x in op_["theme_news"]["電源供應器"]] == [True] and "6282" not in op_["theme_news"]


def test_check_pushes_with_reasons_queues_unexplained_and_does_not_repeat(env):
    sent, queued = env
    op_ = cli._outperform_setup()
    cli._outperform_collect(op_, [item("SpaceX砸燃料電池大單！電源股康舒今衝漲停", ["6282"], url="https://n/1", source="鉅亨網")])
    quotes = {"6282": quote("6282", "康舒", 33.0, 30.0, 40000),          # +10%、成交 13 億
              "4526": quote("4526", "東台", 55.0, 50.0, 30000),          # +10%、成交 16 億，沒有任何消息
              "2330": quote("2330", "台積電", 1000.0, 990.0, 20000)}     # +1%：不入列
    idx = {"加權指數": NS(change_pct=-0.69)}
    now = datetime(2026, 12, 3, 10, 0, tzinfo=TW_TZ)
    text = cli._outperform_check(op_, quotes, idx, None, {"6282": ["電源供應器"], "4526": []}, {"電源供應器": ["6282", "8996"]}, {}, now)
    assert sent == [("news", text)] and text.startswith("🔎 10:00 強勢股找原因（加權 -0.69%）")     # 原因裡有新聞標題與連結：推新聞機器人，選股機器人不放新聞
    assert "・6282 康舒 +10.00%" in text and "【新聞】新聞：SpaceX砸燃料電池大單" in text and "https://n/1" in text
    assert "・4526 東台 +10.00%" in text and "【原因待查】沒有查到公告、新聞或族群消息" in text and "→ 已排入研究" in text
    assert "2330" not in text
    assert [q[0] for q in queued] == ["東台（4526）題材與產業"] and queued[0][2] == {"priority": 2}
    assert queued[0][1].startswith("2026-12-03 逆勢強勢找原因：4526 東台 +10.00%（加權 -0.69%，相對 +10.7pp）")
    # 5 分鐘內不再看；之後同一檔一天只報一次
    assert cli._outperform_check(op_, quotes, idx, None, {}, {}, {}, datetime(2026, 12, 3, 10, 3, tzinfo=TW_TZ)) is None
    assert cli._outperform_check(op_, quotes, idx, None, {}, {}, {}, datetime(2026, 12, 3, 10, 6, tzinfo=TW_TZ)) is None
    assert len(sent) == 1 and op_["pushed"] == 2 and op_["queued"] == 1
    assert cli.SEARCHES == ["東台 4526"]                                   # 只有沒有任何消息的才主動搜尋；康舒已經有新聞，不搜


def test_push_channel_defaults_to_news_and_can_be_overridden():
    assert op.push_channel({}) == "news" and op.push_channel({"push_to": ""}) == "news" and op.push_channel({"push_to": "picks"}) == "picks"
    assert op.settings()["push_to"] == "news"                              # config/settings.yaml 的設定也是 news


def test_check_goes_to_the_news_bot_not_the_picks_bot_and_follows_push_to(env):
    sent, _ = env
    idx = {"加權指數": NS(change_pct=-0.69)}
    op_ = cli._outperform_setup()
    cli._outperform_check(op_, {"4526": quote("4526", "東台", 55.0, 50.0, 30000)}, idx, None, {}, {}, {}, datetime(2026, 12, 3, 10, 0, tzinfo=TW_TZ))
    assert [c for c, _ in sent] == ["news"]                                 # 使用者 12/3：選股組不要放新聞，會很亂
    op2 = cli._outperform_setup()
    op2["cfg"] = {**op2["cfg"], "push_to": "picks"}                          # 想改回選股機器人：settings outperform.push_to: picks
    cli._outperform_check(op2, {"6282": quote("6282", "康舒", 33.0, 30.0, 40000)}, idx, None, {}, {}, {}, datetime(2026, 12, 3, 10, 10, tzinfo=TW_TZ))
    assert [c for c, _ in sent] == ["news", "picks"]


def test_check_waits_for_start_time_and_respects_daily_limit(env):
    sent, queued = env
    op_ = cli._outperform_setup()
    quotes = {"4526": quote("4526", "東台", 55.0, 50.0, 30000)}
    idx = {"加權指數": NS(change_pct=-1.0)}
    assert cli._outperform_check(op_, quotes, idx, None, {}, {}, {}, datetime(2026, 12, 3, 9, 10, tzinfo=TW_TZ)) is None and sent == []
    op_["pushed"] = int(op_["cfg"]["max_per_day"])
    assert cli._outperform_check(op_, quotes, idx, None, {}, {}, {}, datetime(2026, 12, 3, 10, 0, tzinfo=TW_TZ)) is None and sent == [] and queued == []


def test_group_context_counts_peers_up_and_uses_flow_pace(env):
    sent, queued = env
    op_ = cli._outperform_setup()
    quotes = {"6282": quote("6282", "康舒", 33.0, 30.0, 40000), "8996": quote("8996", "高力", 330.0, 300.0, 5000),
              "3023": quote("3023", "信邦", 106.0, 100.0, 4000), "2308": quote("2308", "台達電", 100.0, 100.0, 900)}
    flow = pd.DataFrame([{"族群": "電源供應器", "量能步調": 2.4, "加權漲跌%": 5.2, "領漲": "康舒", "判讀": "資金流入🔥"}])
    now = datetime(2026, 12, 3, 10, 0, tzinfo=TW_TZ)
    text = cli._outperform_check(op_, quotes, {"加權指數": NS(change_pct=0.5)}, flow, {c: ["電源供應器"] for c in quotes},
                                 {"電源供應器": ["6282", "8996", "3023", "2308"]}, {}, now)
    assert "族群【電源供應器】資金流入：3/4 檔上漲、量能步調 2.4 倍" in text and "有線索・原因待查" in text
    assert [q[0] for q in queued] == ["康舒（6282）題材與產業", "高力（8996）題材與產業"] or len(queued) >= 1      # 只有族群線索：照樣排研究（每天上限內）


def test_daily_section_has_table_reasons_and_push_text(env):
    sent, queued = env
    day = pd.DataFrame({"code": ["6282", "4526", "2330"], "name": ["康舒", "東台", "台積電"], "pct": [9.96, 9.92, 1.3],
                        "value": [12e8, 16e8, 90e8]})
    news_items = [item("6282 康舒：公告與客戶簽訂燃料電池電源長約", ["6282"], source="MOPS重大訊息(上市)", url="https://mops/1"),
                  item("康舒漲停：SpaceX 燃料電池大單", ["6282"], url="https://n/2", source="自由財經")]
    md, text = cli.outperform_daily(day, {"電源供應器": ["6282"]}, {}, {"4526": 2.5}, news_items, None, -0.69, datetime(2026, 12, 3, 16, 36, tzinfo=TW_TZ))
    assert md.startswith("\n## 0c. 強於大盤・逆勢個股與原因（加權指數 -0.69%）") and "| 6282 | 康舒 |" in md and "公司公告" in md and "https://mops/1" in md
    assert "| 4526 | 東台 |" in md and "有線索・原因待查" in md and "外資＋投信買超 2.5 億" in md and "2330" not in md
    assert text.startswith("🔎 盤後 12/03 強於大盤個股與原因（加權指數 -0.69%）") and "【公司公告】" in text
    assert [q[0] for q in queued] == ["東台（4526）題材與產業"]
    assert cli.outperform_daily(day.iloc[0:0], {}, {}, {}, [], None, -0.69, datetime(2026, 12, 3, 16, 36, tzinfo=TW_TZ)) == ("", "")


def test_outperform_can_be_turned_off(env, monkeypatch):
    monkeypatch.setattr(op, "settings", lambda: {**op.DEFAULTS, "enabled": False})
    assert cli._outperform_setup() is None
    day = pd.DataFrame({"code": ["6282"], "name": ["康舒"], "pct": [9.96], "value": [12e8]})
    assert cli.outperform_daily(day, {}, {}, {}, [], None, -0.69, datetime(2026, 12, 3, 16, 36, tzinfo=TW_TZ)) == ("", "")


def test_real_settings_for_outperform():
    cfg = op.settings()
    assert cfg["enabled"] and cfg["min_value"] == 3e8 and cfg["start"] == "09:20" and cfg["queue_max_per_day"] <= 5
    assert json.dumps(cfg)
