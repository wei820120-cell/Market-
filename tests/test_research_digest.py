"""研究日報：研究完成不再各推一堆（文字摘要＋相簿＋題材卡），改成定時彙整成一則（market_intel/research_digest.py）。"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta

import pytest

from market_intel import cli, config, notify, research, research_digest as rd, theme_card
from market_intel.utils import TW_TZ


def tw(h: int, m: int = 0, day: int = 2) -> datetime:
    return datetime(2026, 12, day, h, m, tzinfo=TW_TZ)


def stock(code, name, impact="受惠", futures="無"):
    return {"code": code, "name": name, "role": "角色", "impact": impact, "futures": futures}


def study(topic, *, status="混合", one_line="一句話", stocks=(), conclusion=None, horizon="短期（3個月內）", file=None):
    layers = [{"layer": "層", "description": "", "global_players": [], "tw_stocks": list(stocks)}] if stocks else []
    data = {"topic": topic, "status": status, "horizon": horizon, "one_line": one_line, "conclusion": conclusion or []}
    return {"data": data, "layers": layers, "file": file or f"2026-12-02-{topic}.md", "message": f"🔬 題材研究：{topic}"}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    conf = {"enabled": True, "times": ["08:05", "12:10", "17:10", "22:10"]}
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, **conf})
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")


# ---------------------------------------------------------------- 一句話

def test_brief_takes_first_sentence_and_respects_brackets():
    assert rd.brief("第一句。第二句。") == "第一句"
    # 括號裡的句點、分號不算句子結尾
    assert rd.brief("12/1 納入（三進二出；生效日 12/1。基金經理人說達標）已證實；其他", 90) == "12/1 納入（三進二出；生效日 12/1。基金經理人說達標）已證實"


def test_brief_cuts_long_text_at_a_comma_or_hard_without_open_bracket():
    long = "A" * 30 + "，" + "B" * 30 + "，" + "C" * 80
    out = rd.brief(long, 70)
    assert out == "A" * 30 + "，" + "B" * 30 + "…"
    hard = "X" * 40 + "（" + "Y" * 80 + "）"                      # 沒有逗號可切：不能留下沒關的括號
    out = rd.brief(hard, 60)
    assert out == "X" * 40 + "…" and "（" not in out
    assert rd.brief("", 50) == "" and rd.brief(None, 50) == ""


def test_one_liner_prefers_a_real_short_one_line_else_first_conclusion():
    short = rd._one_liner({"one_line": "M9 板材需要石英布，供不應求", "conclusion": ["別的。"]}, 90)
    assert short == "M9 板材需要石英布，供不應求"
    stuffed = rd._one_liner({"one_line": "很長" * 80, "conclusion": ["結論第一點，帶數字 12%。第二點"]}, 90)
    assert stuffed == "結論第一點，帶數字 12%"
    assert rd._one_liner({"one_line": "很長" * 80}, 40).endswith("…") and rd._one_liner({}, 40) == ""


# ---------------------------------------------------------------- 記進日報

def test_make_entry_dedupes_stocks_caps_and_marks_futures():
    stocks = [stock("2330", "台積電", futures="一般 CDF"), stock("2330", "台積電"), stock("2454", "聯發科"),
              stock("1111", "甲"), stock("2222", "乙"), stock("3333", "丙"), stock("4444", "丁"), stock("5555", "戊"),
              stock("6666", "己", impact="受傷"), stock("7777", "庚", impact="中性")]
    e = rd.make_entry(study("題材A", stocks=stocks, file="a.md"), tw(10))
    assert [g["code"] for g in e["gain"]] == ["2330", "2454", "1111", "2222", "3333", "4444"] and e["more_gain"] == 1
    assert e["gain"][0]["fut"] is True and e["gain"][1]["fut"] is False
    assert [h["code"] for h in e["hurt"]] == ["6666"] and [f["code"] for f in e["flat"]] == ["7777"]
    again = rd.make_entry(study("題材B", stocks=[stock("2330", "台積電"), stock("2330", "台積電", impact="中性"),
                                                stock("2454", "聯發科", impact="受傷"), stock("2454", "聯發科", impact="中性")]), tw(10))
    assert again["flat"] == []                                      # 同一檔已經列在受惠／受傷，不再重複列成中性
    assert e["url"] == "https://github.com/owner/repo/blob/main/research/a.md" and e["added"].startswith("2026-12-02T10:00")


def test_make_entry_tolerates_missing_fields():
    e = rd.make_entry({"message": "ok", "data": {"topic": "只有名稱"}}, tw(9))
    assert e["topic"] == "只有名稱" and e["gain"] == [] and e["url"] == "" and e["brief"] == ""
    assert rd.make_entry({}, tw(9))["topic"] == ""


def test_add_replaces_same_topic_and_caps_pending(monkeypatch):
    rd.add(study("A", one_line="舊"), tw(9))
    rd.add(study("B"), tw(9, 5))
    rd.add(study("A", one_line="新"), tw(9, 10))
    pend = rd.load()["pending"]
    assert [e["topic"] for e in pend] == ["B", "A"] and pend[-1]["brief"] == "新"
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": True, "max_pending": 3})
    for i in range(6):
        rd.add(study(f"T{i}"), tw(10, i))
    assert [e["topic"] for e in rd.load()["pending"]] == ["T3", "T4", "T5"]


# ---------------------------------------------------------------- 排版

def entries():
    mk = lambda *a, **k: rd.make_entry(study(*a, **k), tw(9))     # noqa: E731
    return [
        mk("傳聞題材", status="傳聞", stocks=[stock("1101", "台泥")]),
        mk("混合有股期", stocks=[stock("2330", "台積電", futures="CDF"), stock("2454", "聯發科")]),
        mk("已證實一檔", status="已證實", stocks=[stock("2317", "鴻海")]),
        mk("混合沒股期兩檔", stocks=[stock("1111", "甲"), stock("2222", "乙")]),
        mk("供需事件：無台股的事件", one_line="事件一句話"),
        mk("供需事件：傳聞事件", status="傳聞"),
        mk("只有中性股", stocks=[stock("6538", "倉和", impact="中性")]),
    ]


def test_build_sections_and_ordering():
    [text] = rd.build(entries(), tw(17, 10), queue=["待研究甲", "待研究乙"])
    assert text.startswith("📚 研究日報｜12/02 17:10（新增 7 份：有受惠／受傷股 4、事件／背景 3）")
    i_with, i_back = text.index(rd.SEC_STOCKS), text.index(rd.SEC_BACKGROUND)
    assert i_with < i_back
    order = [t for t in ["已證實一檔", "混合有股期", "混合沒股期兩檔", "傳聞題材"] if t in text]
    assert len(order) == 4 and [text.index(t) for t in order] == sorted(text.index(t) for t in order)   # 已證實 → 混合（有股期優先）→ 傳聞
    assert text.index("只有中性股") > i_back and "● 6538 倉和" in text.split(rd.SEC_BACKGROUND)[1]           # 只有中性股的研究收在背景那一段
    assert "▲ 2330 台積電（股期）、2454 聯發科" in text
    assert text.index("供需事件：無台股的事件") > i_back and "👀" not in text
    assert "⏳ 佇列還有 2 題：待研究甲、待研究乙" in text and text.rstrip().endswith(rd.HINT)
    assert "https://github.com/owner/repo/blob/main/research/2026-12-02-已證實一檔.md" in text


def test_build_splits_long_digests_from_whole_entries():
    many = [rd.make_entry(study(f"題材{i:02d}", stocks=[stock("2330", "台積電")], one_line="說明" * 20), tw(9, i)) for i in range(20)]
    msgs = rd.build_messages(many, tw(22, 10), limit=1200)
    assert len(msgs) > 1 and sum(len(es) for _, es in msgs) == 20
    for text, es in msgs:
        assert len(text) <= 1200 + 400                              # 最後一則多一個頁尾
        assert all(e["topic"] in text for e in es)                  # 每一筆完整落在同一則
        assert rd.SEC_STOCKS in text                                # 續頁也標得出是哪一段
    assert msgs[0][0].startswith("📚 研究日報｜") and msgs[1][0].startswith("📚 研究日報（續）")
    assert rd.build([], tw(9)) == [] and rd.build_messages([], tw(9)) == []


# ---------------------------------------------------------------- 彙整時間

def test_first_call_sets_cursor_and_does_not_flush_old_slot():
    rd.add(study("A"), tw(14))
    sent = []
    assert rd.flush(tw(14, 5), sender=lambda t, channel="research": sent.append(t)) == [] and sent == []
    assert rd.load()["cursor"].startswith("2026-12-02T12:10") and len(rd.load()["pending"]) == 1       # 下一個時間（17:10）才推


def test_flush_at_slot_once_and_later_studies_wait_for_next_slot():
    sent = []
    send = lambda t, channel="research": sent.append(t) or True        # noqa: E731
    rd.flush(tw(16, 0), sender=send)                                    # 設游標
    rd.add(study("A"), tw(16, 30))
    assert rd.flush(tw(17, 0), sender=send) == []                       # 還沒到 17:10
    out = rd.flush(tw(17, 11), sender=send)
    assert len(out) == 1 and "A" in out[0] and rd.load()["pending"] == []
    rd.add(study("B"), tw(17, 12))                                      # 彙整時間剛過才加進來：等下一個
    assert rd.flush(tw(17, 14), sender=send) == [] and rd.flush(tw(21, 59), sender=send) == []
    out = rd.flush(tw(22, 10), sender=send)
    assert len(out) == 1 and "B" in out[0] and "A" not in out[0].split("\n\n", 1)[1]
    assert rd.flush(tw(22, 20), sender=send) == []                      # 沒有新研究就不推
    assert len(sent) == 2


def test_flush_catches_up_after_downtime_and_skips_empty_slots():
    send = lambda t, channel="research": True                           # noqa: E731
    rd.flush(tw(7, 0), sender=send)                                     # 游標＝昨天 22:10
    rd.add(study("A"), tw(7, 30))
    assert rd.flush(tw(7, 40), sender=send) == []
    out = rd.flush(tw(9, 0), sender=send)                               # 監看 08:05 沒在跑：下一輪補發
    assert len(out) == 1 and "A" in out[0]
    assert rd.flush(tw(9, 5), sender=send) == []


def test_force_flushes_now_and_says_nothing_when_empty():
    sent = []
    send = lambda t, channel="research": sent.append(t) or True        # noqa: E731
    assert rd.flush(tw(10), force=True, sender=send) == []              # 沒有新研究
    rd.add(study("A"), tw(10, 1))
    out = rd.flush(tw(10, 2), force=True, sender=send)
    assert len(out) == 1 and rd.load()["pending"] == [] and rd.load()["last_flush"].startswith("2026-12-02T10:02")


def test_failed_send_keeps_unsent_entries_and_retries_without_resending(monkeypatch):
    many = [rd.make_entry(study(f"題材{i:02d}", stocks=[stock("2330", "台積電")], one_line="說明" * 20), tw(9, i)) for i in range(12)]
    st = rd.load()
    st["pending"] = many
    rd.save(st)
    calls = []

    def flaky(text, channel="research"):
        calls.append(text)
        return len(calls) != 2                                          # 第 2 則送失敗

    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": True, "message_chars": 1000})   # 讓日報分成好幾則
    sent = rd.flush(tw(10), force=True, sender=flaky)
    assert len(sent) == 1 and rd.load()["retry"] is True
    left = [e["topic"] for e in rd.load()["pending"]]
    assert left and all(t not in sent[0] for t in left) and len(left) < 12      # 已送出的那則不再重送
    ok = []
    out = rd.flush(tw(10, 3), sender=lambda t, channel="research": ok.append(t) or True)       # 沒到彙整時間也會重試
    assert out and not rd.load().get("retry") and rd.load()["pending"] == []
    assert all(e["topic"] in "\n".join(ok) for e in [{"topic": t} for t in left])


def test_bad_times_are_ignored():
    assert rd._slots(tw(23), ["25:99x", "abc", "08:05"]) == [tw(8, 5, day=1), tw(8, 5)]


# ---------------------------------------------------------------- cli 串接

@pytest.fixture
def wired(tmp_path, monkeypatch):
    sent, cards, trade = [], [], []
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "research" / "index.json")
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(research, "INBOX_DIR", tmp_path / "inbox")
    monkeypatch.setattr(research, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(theme_card, "SENT_PATH", tmp_path / "sent.json")
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli, "_auto_due", lambda: False)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market": sent.append((channel, text)) or True)
    monkeypatch.setattr(theme_card, "from_research", lambda topic: {"title": topic})
    monkeypatch.setattr(theme_card, "build", lambda found, listings, context="", futures=None: found)
    monkeypatch.setattr(theme_card, "send", lambda card, channel="research": cards.append((channel, card["title"])))
    monkeypatch.setattr(cli, "push_trade_candidates", lambda title, codes, listings, context="", futures=None: trade.append(title))
    return sent, cards, trade


def test_announce_study_in_digest_mode_sends_nothing_to_the_research_group(wired):
    sent, cards, trade = wired
    out = study("題材A", stocks=[stock("2330", "台積電")])
    cli._announce_study(out, {}, "research", "🔬 研究完成")
    assert sent == [] and cards == []                              # 研究組：沒有文字摘要、沒有圖卡
    assert trade == ["題材A（研究完成）"]                          # 進出場機器人的可卡位標的照舊
    assert [e["topic"] for e in rd.load()["pending"]] == ["題材A"]


def test_announce_study_sends_only_gain_stocks_to_the_trade_bot(wired, monkeypatch):
    """2026-12-17 使用者：研究完成後給進出場的名單只送受惠股（中性、受傷不送）。"""
    got = []
    monkeypatch.setattr(cli, "push_trade_candidates", lambda title, codes, listings, context="", futures=None: got.append((title, list(codes), context)))
    out = study("題材B", stocks=[stock("2330", "台積電"), stock("2317", "鴻海", "中性"), stock("2303", "聯電", "受傷"), stock("3711", "日月光")])
    cli._announce_study(out, {}, "research", "🔬 研究完成")
    assert got == [("題材B（研究完成）", ["2330", "3711"], "🔬 研究完成，以下是研究標為「受惠」且有股期的標的")]


def test_announce_study_without_gain_stocks_pushes_nothing_to_the_trade_bot(wired):
    _, _, trade = wired
    cli._announce_study(study("題材C", stocks=[stock("2317", "鴻海", "中性"), stock("2303", "聯電", "受傷")]), {}, "research", "🔬 研究完成")
    cli._announce_study(study("題材D"), {}, "research", "🔬 研究完成")        # 事件類研究沒有台股名單
    assert trade == []
    assert theme_card.already_sent("trade:研究完成:題材C")                      # 仍記一筆，同一天不重判


def test_announce_study_flags_rumor_status_for_the_trade_bot(wired, monkeypatch):
    got = []
    monkeypatch.setattr(cli, "push_trade_candidates", lambda title, codes, listings, context="", futures=None: got.append(context))
    cli._announce_study(study("題材E", status="傳聞", stocks=[stock("2330", "台積電")]), {}, "research", "🔬 研究完成")
    assert len(got) == 1 and "傳聞" in got[0] and "受惠" in got[0]


def test_done_candidates_read_saved_study_when_layers_not_given(wired, monkeypatch, tmp_path):
    """重送圖卡、「題材 XXX」指令沒有剛存好的分層，就讀 research/data 的存檔；檔不在或題材名稱對不上（slug 只取前 40 字）不當受惠。"""
    got = []
    monkeypatch.setattr(cli, "push_trade_candidates", lambda title, codes, listings, context="", futures=None: got.append((title, list(codes))))
    data = tmp_path / "research" / "data"
    data.mkdir(parents=True)
    saved = {"topic": "題材F", "status": "混合", "layers": [{"layer": "層", "tw_stocks": [
        {"code": "2330", "name": "台積電", "role": "r", "impact": "受惠"}, {"code": "2317", "name": "鴻海", "role": "r", "impact": "中性"}]}]}
    (data / "題材F.json").write_text(json.dumps(saved), encoding="utf-8")
    cli._push_done_candidates("題材F", {})
    assert got == [("題材F（研究完成）", ["2330"])]
    (data / "題材G.json").write_text(json.dumps({**saved, "topic": "別的題材"}), encoding="utf-8")   # 檔名相同但是別的題材
    cli._push_done_candidates("題材G", {})
    cli._push_done_candidates("沒有存檔的題材", {})
    assert len(got) == 1


def test_impact_codes_keeps_order_and_dedupes():
    layers = [{"tw_stocks": [{"code": "2330", "impact": "受惠"}, {"code": "2317", "impact": "中性"}]},
              {"tw_stocks": [{"code": "3711", "impact": "受惠"}, {"code": "2330", "impact": "受惠"}, {"code": "2303", "impact": "受傷"}]}]
    assert research.impact_codes(layers) == ["2330", "3711"]
    assert research.impact_codes(layers, "受傷") == ["2303"]
    assert research.impact_codes(None) == [] and research.impact_codes([{}]) == []


def test_announce_study_old_behaviour_when_digest_is_off(wired, monkeypatch):
    sent, cards, trade = wired
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": False})
    cli._announce_study(study("題材A", stocks=[stock("2330", "台積電")]), {}, "research", "🔬 研究完成")
    assert sent == [("research", "🔬 題材研究：題材A")] and cards == [("research", "題材A")] and trade == ["題材A（研究完成）"]
    assert rd.load()["pending"] == []


def test_announce_study_falls_back_to_individual_push_if_digest_cannot_record(wired, monkeypatch):
    sent, cards, trade = wired
    monkeypatch.setattr(rd, "add", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    cli._announce_study(study("題材A"), {}, "research", "🔬 研究完成")
    assert sent == [("research", "🔬 題材研究：題材A")] and cards == [("research", "題材A")]


def test_digest_tick_sends_at_slot_with_queue_and_swallows_errors(wired, monkeypatch, tmp_path):
    sent, _, _ = wired
    (tmp_path / "queue").mkdir()
    (tmp_path / "queue" / "q.json").write_text(json.dumps({"topic": "待研究題材", "trigger": "t"}), encoding="utf-8")
    monkeypatch.setattr(cli.research_digest, "flush", lambda **k: ["📚 研究日報"] if k["queue"] == ["待研究題材"] else [])
    assert cli._digest_tick("research") == ["📚 研究日報"]
    monkeypatch.setattr(cli.research_digest, "flush", lambda **k: (_ for _ in ()).throw(ValueError("boom")))
    assert cli._digest_tick("research") == []                       # 日報出錯不影響其他監看
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": False})
    assert cli._digest_tick("research", force=True) == []


def test_cmd_research_flushes_due_digest_even_with_nothing_else_to_do(wired, monkeypatch):
    sent, _, _ = wired
    send = lambda text, channel="research": sent.append((channel, text)) or True        # noqa: E731
    monkeypatch.setattr(rd.notify, "send", send)
    args = argparse.Namespace(topic=None, commands=False, inbox=False, auto=False, auto_slots=False)
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": True, "times": ["00:00"]})   # 任何時間都「剛過 00:00」
    cli.cmd_research(args)                                           # 第一輪只設游標
    rd.add(study("題材A", stocks=[stock("2330", "台積電")]), datetime.now(TW_TZ))
    st = rd.load()
    st["cursor"] = (datetime.now(TW_TZ) - timedelta(days=1)).isoformat(timespec="minutes")     # 游標落後：模擬彙整時間剛過
    rd.save(st)
    cli.cmd_research(args)
    assert len(sent) == 1 and sent[0][0] == "research" and "題材A" in sent[0][1] and sent[0][1].startswith("📚 研究日報")


def test_digest_command_flushes_now_and_replies_when_empty(wired, monkeypatch):
    sent, _, _ = wired
    monkeypatch.setattr(rd.notify, "send", lambda text, channel="research": sent.append((channel, text)) or True)
    monkeypatch.setattr(cli.notify, "bot_token", lambda ch: "tok")
    monkeypatch.setattr(cli.notify, "owner_chat", lambda ch: "1")
    monkeypatch.setattr(research, "load_offset", lambda tok: None)
    monkeypatch.setattr(research, "save_offset", lambda tok, off: None)
    monkeypatch.setattr(cli.notify, "get_updates", lambda ch, off: [{"update_id": 1, "message": {"chat": {"id": 1}, "text": "日報"}}])
    args = argparse.Namespace(topic=None, commands=True, inbox=False, auto=False, auto_slots=False)
    cli.cmd_research(args)
    assert sent == [("research", "上次日報之後沒有新研究。")]
    sent.clear()
    rd.add(study("題材A"), tw(10))
    cli.cmd_research(args)
    assert len(sent) == 1 and sent[0][1].startswith("📚 研究日報") and "題材A" in sent[0][1]
    sent.clear()
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": False})
    cli.cmd_research(args)
    assert len(sent) == 1 and "關閉" in sent[0][1]


def test_parse_request_digest_beats_research_command():
    for t in ("日報", "/日報", "研究日報", "摘要", "digest"):
        assert research.parse_request(t) == ("digest", "")
    assert research.parse_request("研究 玻纖布") == ("research", "玻纖布")
    assert research.parse_request("日報 玻纖布") is None


def test_real_settings_have_digest_on_with_valid_times():
    conf = config.settings()["research"]["digest"]
    assert conf["enabled"] is True and len(conf["times"]) >= 2
    for t in conf["times"]:
        hh, mm = t.split(":")
        assert 0 <= int(hh) < 24 and 0 <= int(mm) < 60
    assert conf["message_chars"] <= 4000                           # Telegram 一則上限 4096 字


def test_queue_notices_say_where_the_finished_study_will_show_up(monkeypatch):
    assert cli._done_note("研究完成會推研究圖表") == "完成後收進研究日報"
    monkeypatch.setattr(rd, "settings", lambda: {**rd.DEFAULTS, "enabled": False})
    assert cli._done_note("研究完成會推研究圖表") == "研究完成會推研究圖表"


def test_studies_you_asked_for_are_pushed_at_once_not_held_for_the_digest(wired, monkeypatch):
    """「研究 XXX」、手動指定：已經回覆「約 3～8 分鐘後回報」，做完要馬上推；日報只收系統自己排的、Claude 研究好的。"""
    sent, cards, trade = wired
    cli._announce_study(study("我要的題材"), {}, "research", "🔬 研究完成", immediate=True)
    assert sent == [("research", "🔬 題材研究：我要的題材")] and cards == [("research", "我要的題材")] and rd.load()["pending"] == []
    done = []
    monkeypatch.setattr(cli.ai, "available", lambda: True)
    monkeypatch.setattr(cli.ai, "budget_left", lambda: True)
    monkeypatch.setattr(cli.research, "research_topic", lambda topic, trigger, l, f, auto=False: done.append(topic) or study(topic))
    monkeypatch.setattr(cli, "_record_entry_prices", lambda out, listings: None)
    cli.cmd_research(argparse.Namespace(topic="手動題材", commands=False, inbox=False, auto=False, auto_slots=False))
    assert done == ["手動題材"] and ("research", "🔬 題材研究：手動題材") in sent and rd.load()["pending"] == []
    sent.clear()
    queue_dir = research.QUEUE_DIR
    queue_dir.mkdir(parents=True, exist_ok=True)
    (queue_dir / "q.json").write_text(json.dumps({"topic": "佇列題材", "trigger": "資金流入"}), encoding="utf-8")
    monkeypatch.setattr(cli.research, "read_queue", lambda: [(queue_dir / "q.json", {"topic": "佇列題材", "trigger": "資金流入"})])
    monkeypatch.setattr(cli.research, "researched_today", lambda: 0)
    cli.cmd_research(argparse.Namespace(topic=None, commands=False, inbox=True, auto=False, auto_slots=False))
    assert [e["topic"] for e in rd.load()["pending"]] == ["佇列題材"] and sent == []          # 系統排的研究才進日報
