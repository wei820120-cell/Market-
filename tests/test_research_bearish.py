"""研究組：利空題材研究（2026-12-23 使用者：研究組要有利空題材研究）。

方向只靠題材名稱：以「利空：」開頭＝研究誰會受傷（空方）。一般題材（誰受惠）的提示、存檔、監控、推播一個字都不能變——
這支測試把兩邊都釘住：利空題材沒有做多這一側的任何足跡（codes 空、不進族群監控、不連動預研），
受傷的股票改記在 hurt_codes，供 AI 判斷、研究完成的可放空名單、B 帳空單優先（預設關）使用。
全部用合成資料與手算的數字／文字。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from market_intel import ai, cli, config, notify, prefetch, research, research_digest
from market_intel.trade import ai_judge, candidates, paper

from test_trade_ai import FUT, NAMES, RATES, bars, index_frame
from test_trade_ai_short import chop_index, down_bars
from test_trade_lists_short import LISTINGS, _wire_lists, lists_on  # noqa: F401
from test_trade_paper_short import SIM_CFG, bear_world, cfg, signal_world  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
BEAR = "利空：記憶體跌價"

LIST_R = {"2408": {"name": "南亞科"}, "2344": {"name": "華邦電"}, "3260": {"name": "威剛"}, "2330": {"name": "台積電"}}
FUT_R = {"2408": {"std": "DAF", "mini": "DBF"}, "3260": {"mini": "ZZF"}}


@pytest.fixture
def rdir(tmp_path, monkeypatch):
    """研究庫、佇列、待發布都寫到暫存資料夾。"""
    monkeypatch.setattr(research, "RESEARCH_DIR", tmp_path / "research")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "research" / "index.json")
    monkeypatch.setattr(research, "AUTO_THEMES_PATH", tmp_path / "research" / "auto_themes.yaml")
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "state" / "queue")
    monkeypatch.setattr(research, "PENDING_DIR", tmp_path / "research" / "pending")
    monkeypatch.setattr(research, "PUBLISHED_PATH", tmp_path / "state" / "published_pending.json")
    monkeypatch.setattr(research, "COMMAND_STATE", tmp_path / "state" / "cmd.json")
    monkeypatch.setattr(ai, "USAGE_PATH", tmp_path / "usage.json")
    return tmp_path


def report_data(topic: str) -> dict:
    """記憶體跌價：兩檔受傷（南亞科、華邦電）、一檔相對受惠（威剛）、一檔中性（台積電）、一檔不存在的代號。"""
    return {"topic": topic, "one_line": "DRAM 報價連兩季下跌，原廠庫存評價損失", "status": "混合", "horizon": "中期（3-12個月）",
            "layers": [
                {"layer": "DRAM 原廠", "description": "報價下跌", "global_players": ["Micron"],
                 "tw_stocks": [{"code": "2408", "name": "南亞科", "role": "標準型 DRAM 報價下跌", "impact": "受傷"},
                               {"code": "2344", "name": "華邦電", "role": "利基型 DRAM", "impact": "受傷"},
                               {"code": "9999", "name": "不存在", "role": "?", "impact": "受傷"}]},
                {"layer": "模組廠", "description": "買方", "global_players": [],
                 "tw_stocks": [{"code": "3260", "name": "威剛", "role": "進貨成本下降", "impact": "受惠"},
                               {"code": "2330", "name": "台積電", "role": "產業相關，供貨關係待確認", "impact": "中性"},
                               {"code": "2408", "name": "南亞科", "role": "（同一檔在不同層）", "impact": "受傷"}]}],
            "keywords": ["DRAM 跌價", "記憶體報價"], "catalysts": ["現貨價續跌"], "risks": ["報價落底"],
            "spec_tables": [], "evolution": [], "concepts": [], "conclusion": ["報價下跌"], "sources": []}


def save(topic: str, data: dict | None = None):
    return research._save_report(topic, data or report_data(topic), "# 報告", "手動指定", LIST_R, FUT_R, ai.Usage(), False)


# ---------------------------------------------------------------- 1. 名稱與指令

def test_bearish_is_decided_by_the_topic_name():
    assert research.is_bearish("利空：記憶體跌價") and research.is_bearish("利空:記憶體跌價") and research.is_bearish("  利空：X")
    assert not research.is_bearish("記憶體跌價") and not research.is_bearish("") and not research.is_bearish(None)
    assert not research.is_bearish("利空出盡") and not research.is_bearish("AI 利空：X")       # 一定是開頭＋冒號
    assert research.bearish_topic("記憶體跌價") == "利空：記憶體跌價"
    assert research.bearish_topic("利空：記憶體跌價") == "利空：記憶體跌價"
    assert research.bearish_topic("利空:記憶體跌價") == "利空：記憶體跌價" == research.bearish_topic(" 利空: 記憶體跌價 ")      # 前綴統一用全形冒號
    assert research.bearish_core("利空：記憶體跌價") == "記憶體跌價" == research.bearish_core("利空: 記憶體跌價")
    assert research.bearish_core("記憶體跌價") == "記憶體跌價" and research.bearish_core(None) == ""


@pytest.mark.parametrize("text,expect", [
    ("利空研究 記憶體跌價", ("research", "利空：記憶體跌價")),
    ("利空研究：記憶體跌價", ("research", "利空：記憶體跌價")),
    ("  /利空研究 記憶體跌價", ("research", "利空：記憶體跌價")),
    ("空方研究 記憶體跌價", ("research", "利空：記憶體跌價")),
    ("bearish DRAM", ("research", "利空：DRAM")),
    ("利空研究 利空：記憶體跌價", ("research", "利空：記憶體跌價")),                         # 自己加了前綴也不會變成「利空：利空：」
    ("研究 利空：記憶體跌價", ("research", "利空：記憶體跌價")),                              # 一般的「研究」指令照樣認得前綴
    ("研究 利空:記憶體跌價", ("research", "利空：記憶體跌價")),                               # 半形冒號統一成全形
    ("研究 利空：", None), ("研究 利空:  ", None),                                           # 只有前綴沒有題材：不當指令
    ("研究 記憶體", ("research", "記憶體")),                                                # 一般題材不變
    ("題材 記憶體", ("card", "記憶體")),
    ("利空研究", None), ("利空研究 ", None), ("利空研究：", None), ("利空 出盡了嗎", None),   # 沒有題材、或只是聊天（不是指令詞）
])
def test_parse_request_bearish_alias(text, expect):
    assert research.parse_request(text) == expect


def test_parse_request_bearish_topic_is_cut_to_a_short_name():
    kind, topic = research.parse_request("利空研究 " + "字" * 80)
    assert kind == "research" and topic == "利空：" + "字" * 37                       # 題材名稱上限 40 字（前綴算在內）
    assert research.parse_request("利空研究 第一行\n第二行") == ("research", "利空：第一行")      # 只取第一行


def test_pending_requests_turns_the_alias_into_a_research_request():
    ups = [{"update_id": 5, "message": {"chat": {"id": 9}, "text": "利空研究 記憶體跌價"}},
           {"update_id": 6, "message": {"chat": {"id": 8}, "text": "利空研究 別人的"}}]
    reqs, off = research.pending_requests(ups, "9", None)
    assert reqs == [("research", BEAR)] and off == 7


def test_researching_one_direction_does_not_block_the_other(rdir):
    today = research.now_tw().strftime("%Y-%m-%d")
    idx = {"記憶體": {"date": today}, BEAR: {"date": today}}
    assert research.recently_researched("記憶體跌價", {"記憶體": {"date": today}})         # 一般題材照舊：名稱互相包含就算（舊行為）
    assert not research.recently_researched(BEAR, {"記憶體": {"date": today}})            # 研究過利多，不擋利空
    assert not research.recently_researched("記憶體", {BEAR: {"date": today}})            # 研究過利空，不擋利多
    assert research.recently_researched(BEAR, {BEAR: {"date": today}})                    # 同方向照舊
    assert research.recently_researched(BEAR, idx) and research.recently_researched("記憶體", idx)
    old = {BEAR: {"date": "2000-01-01"}}
    assert not research.recently_researched(BEAR, old)


# ---------------------------------------------------------------- 2. 存檔：利空題材沒有做多這一側的足跡

def test_bearish_report_leaves_no_long_side_footprint(rdir, monkeypatch):
    calls = []
    monkeypatch.setattr(prefetch, "expand", lambda *a, **k: calls.append((a, k)))
    out = save(BEAR)
    e = research.load_index()[BEAR]
    assert e["codes"] == []                                              # 做多這一側會讀的成分：空（受傷的不能變成「題材成分」）
    assert e["hurt_codes"] == ["2408", "2344"]                           # 受傷：依出現順序、同一檔只算一次、不存在的代號已剔除
    assert e["direction"] == "利空" and e["status"] == "混合" and e["date"] == research.now_tw().strftime("%Y-%m-%d")
    assert not (rdir / "research" / "auto_themes.yaml").exists()         # 不加進族群監控
    assert calls == [] and not (rdir / "state" / "queue").exists()       # 不連動預研、佇列沒有東西
    assert (rdir / "research" / out["file"]).exists()                    # 報告與資料檔照存（題材卡、資訊圖要用）
    data = json.loads((rdir / "research" / "data" / f"{research.slug(BEAR)}.json").read_text(encoding="utf-8"))
    assert data["topic"] == BEAR and [s["impact"] for s in data["layers"][0]["tw_stocks"]] == ["受傷", "受傷"]


def test_bullish_report_keeps_the_old_shape_and_gains_hurt_codes_only_when_there_are_some(rdir, monkeypatch):
    calls = []
    monkeypatch.setattr(prefetch, "expand", lambda topic, layers, listings, depth=0: calls.append((topic, depth)))
    save("AI伺服器")
    e = research.load_index()["AI伺服器"]
    assert e["codes"] == ["2408", "2344", "3260", "2330", "2408"]            # 一般題材 codes＝全部（受傷的也在、同一檔在不同層重複出現，都是舊行為）
    assert "direction" not in e
    assert e["hurt_codes"] == ["2408", "2344"]
    auto = yaml.safe_load((rdir / "research" / "auto_themes.yaml").read_text(encoding="utf-8"))
    assert auto["tw"]["研究:AI伺服器"] == ["3260"] and "研究:AI伺服器" in auto["topic_themes"]["DRAM 跌價"]    # 受惠股照舊進族群監控
    assert calls == [("AI伺服器", 0)]                                      # 連動預研照舊
    clean = report_data("光學鏡頭")
    for layer in clean["layers"]:
        for s in layer["tw_stocks"]:
            s["impact"] = "受惠"
    save("光學鏡頭", clean)
    e2 = research.load_index()["光學鏡頭"]
    assert set(e2) == {"file", "date", "keywords", "codes", "status", "usd", "auto"}                   # 沒有受傷的股票：索引欄位和以前完全一樣


def test_publish_pending_accepts_a_bearish_report_written_by_a_session(rdir):
    d = report_data(BEAR)
    (rdir / "research" / "pending").mkdir(parents=True)
    (rdir / "research" / "pending" / "b.json").write_text(json.dumps({**d, "report": "# x", "trigger": "t"}, ensure_ascii=False), encoding="utf-8")
    outs = research.publish_pending(LIST_R, FUT_R)
    assert len(outs) == 1 and outs[0]["message"].startswith("🔻 利空題材研究：記憶體跌價\n")
    assert research.load_index()[BEAR]["direction"] == "利空" and not list((rdir / "research" / "pending").glob("*.json"))


# ---------------------------------------------------------------- 3. 提示詞：利空走另一套，一般題材一個字都不變

def run_research(topic: str, rdir_, monkeypatch) -> dict:
    seen = {}
    monkeypatch.setattr(ai, "check_budget", lambda: None)

    def fake_research(system, prompt, usage):
        seen["system"], seen["prompt"] = system, prompt
        usage.calls.append("research")
        return "# r"

    monkeypatch.setattr(ai, "web_research", fake_research)
    monkeypatch.setattr(ai, "extract_json", lambda ins, text, schema, usage, label="extract": report_data(topic))
    research.research_topic(topic, "手動指定", LIST_R, FUT_R)
    return seen


def test_bearish_topics_use_the_bearish_prompt_and_normal_ones_are_untouched(rdir, monkeypatch):
    monkeypatch.setattr(prefetch, "expand", lambda *a, **k: None)
    bear = run_research(BEAR, rdir, monkeypatch)
    plain = run_research("光學鏡頭", rdir, monkeypatch)
    assert plain["system"] == research.SYSTEM                                                    # 一般題材：系統提示原文
    assert plain["prompt"] == research.REPORT_TEMPLATE.format(topic="光學鏡頭", trigger="手動指定", knowledge="")
    assert bear["system"] == research.SYSTEM + research.BEARISH_SYSTEM and "誰會因為這件事變差" in bear["system"]
    assert bear["prompt"] == research.BEARISH_PROMPT + research.REPORT_TEMPLATE.format(topic=BEAR, trigger="手動指定", knowledge="")
    assert bear["system"].startswith(research.SYSTEM) and "受傷" in research.BEARISH_SYSTEM and "不給放空建議" in research.BEARISH_SYSTEM
    assert research.load_index()[BEAR]["direction"] == "利空" and "direction" not in research.load_index()["光學鏡頭"]


# ---------------------------------------------------------------- 4. 摘要訊息與研究日報

LAYER = {"layer": "L1", "tw_stocks": [{"code": "1", "name": "甲", "role": "r1", "impact": "受惠", "futures": "無"},
                                      {"code": "2", "name": "乙", "role": "r2", "impact": "受傷", "futures": "XXF"}]}


def test_summary_message_for_normal_topics_is_the_old_text():
    data = {"topic": "T", "status": "混合", "horizon": "中期（3-12個月）", "one_line": "one"}
    assert research.summary_message(data, [LAYER], "http://u") == (
        "🔬 題材研究：T\n混合｜中期（3-12個月）\n\none\n\n【L1】\n  ▲ 1 甲：r1\n  ▼ 2 乙：r2｜股期 XXF\n\n🤖 AI 研究，僅供參考\nhttp://u")


def test_summary_message_for_bearish_topics_leads_with_the_hurt_stocks():
    many = {"layer": "L1", "tw_stocks": [{"code": str(10 + i), "name": f"傷{i}", "role": "r", "impact": "受傷", "futures": "無"} for i in range(8)]
            + [{"code": str(20 + i), "name": f"惠{i}", "role": "r", "impact": "受惠", "futures": "無"} for i in range(5)]}
    data = {"topic": BEAR, "status": "傳聞", "horizon": "短期（3個月內）", "one_line": "one"}
    text = research.summary_message(data, [many], "http://u")
    lines = text.splitlines()
    assert lines[0] == "🔻 利空題材研究：記憶體跌價" and lines[1] == "傳聞｜短期（3個月內）"
    body = [x for x in lines if x.startswith("  ")]
    assert [x.split()[0] for x in body] == ["▼"] * 6 + ["▲"] * 3                                  # 受傷最多 6 檔排前面、相對受惠最多 3 檔
    assert "傷5" in text and "傷6" not in text and "惠2" in text and "惠3" not in text


def test_summary_message_for_normal_topics_caps_gain_at_six_and_hurt_at_three():
    many = {"layer": "L1", "tw_stocks": [{"code": str(10 + i), "name": f"惠{i}", "role": "r", "impact": "受惠", "futures": "無"} for i in range(8)]
            + [{"code": str(20 + i), "name": f"傷{i}", "role": "r", "impact": "受傷", "futures": "無"} for i in range(5)]}
    text = research.summary_message({"topic": "T", "status": "混合", "horizon": "中期（3-12個月）", "one_line": "x"}, [many], "http://u")
    body = [x for x in text.splitlines() if x.startswith("  ")]
    assert [x.split()[0] for x in body] == ["▲"] * 6 + ["▼"] * 3
    assert "惠5" in text and "惠6" not in text and "傷2" in text and "傷3" not in text


def digest_out(topic: str, layers: list[dict]) -> dict:
    return {"data": {"topic": topic, "status": "混合", "horizon": "中期", "one_line": "x"}, "layers": layers, "file": "f.md"}


def test_digest_entry_counts_the_main_side_first_for_bearish_topics():
    conf = {"max_gain": 2, "max_hurt": 1, "max_neutral": 1, "brief_chars": 90}
    st = lambda code, imp: {"code": code, "name": code, "impact": imp, "futures": "無"}   # noqa: E731
    layers = [{"layer": "L", "tw_stocks": [st("1", "受惠"), st("2", "受惠"), st("3", "受惠"), st("2", "受傷"), st("4", "受傷"),
                                           st("5", "受傷")]}]                                   # "2" 兩邊都有
    e = research_digest.make_entry(digest_out("一般", layers), conf=conf)
    assert [g["code"] for g in e["gain"]] == ["1", "2"] and e["more_gain"] == 1                 # 一般題材：受惠 2 檔（同一檔兩邊都有算受惠）、受傷 1 檔
    assert [h["code"] for h in e["hurt"]] == ["4"] and e["more_hurt"] == 1
    b = research_digest.make_entry(digest_out(BEAR, layers), conf=conf)
    assert [h["code"] for h in b["hurt"]] == ["2", "4"] and b["more_hurt"] == 1                  # 利空題材：受傷用 max_gain 的名額（2 檔），同一檔兩邊都有算受傷
    assert [g["code"] for g in b["gain"]] == ["1"] and b["more_gain"] == 1                       # 受惠用 max_hurt 的名額（1 檔）；"2" 已列在受傷、不重複


# ---------------------------------------------------------------- 5. 名單推播（candidates）

def test_short_section_tags_research_hurt_stocks_only_when_flagged():
    rs = candidates.rows_short(["8046", "2368"], {"8046": down_bars(), "2368": down_bars(base=107)}, FUT, NAMES, 500_000, RATES)
    assert {x["code"] for x in rs} == {"8046", "2368"} and "📚" not in candidates.short_section(rs)
    rs[0]["hurt"] = True
    text = candidates.short_section(rs)
    lines = [l for l in text.splitlines() if l.startswith(("🔻", "↪️", "👀"))]
    assert "📚研究判定受傷" in lines[0] and "📚" not in lines[1]


def test_bearish_message_text_in_each_market_state():
    hurt = [{"code": "8046", "name": "南電", "info": FUT["8046"]}, {"code": "2368", "name": "金像電", "info": FUT["2368"]}]
    head = "📉 利空研究：T\nCTX\n"
    lists = "\n研究判定受傷、有股票期貨的標的：\n  ▼ 8046 南電｜一般 LYF／小型 QSF\n  ▼ 2368 金像電｜一般 CDF／小型 QXF"
    assert candidates.bearish_message("T", "CTX", hurt, [], False, "空頭") == (
        head + "大盤：🔴 空頭：依規則多單不開新倉，模擬帳 B 只放空；下面是研究判定受傷的標的" + "\n" + lists
        + "\n\n目前這些股票都沒有放空訊號（跌破前 20 日低、反彈受阻、離前 20 日低 3% 內）：先觀察，不追\n\n" + candidates.SHORT_NOTE)
    assert candidates.bearish_message("T", "CTX", hurt, [], True, "多頭") == (
        head + "大盤：🟢 多頭：依規則只做多、不放空；下面受傷的標的只供觀察" + "\n" + lists)                  # 多頭：不放空，沒有放空那一節與規則說明
    assert candidates.bearish_message("T", "CTX", hurt, [], False, "盤整") == (
        head + "大盤：🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單；下面受傷的標的只供觀察" + "\n" + lists)
    assert "大盤：🟢 多頭：依規則只做多" in candidates.bearish_message("T", "", hurt, [], True, None)       # 名單放空沒開（regime None）：只分多空兩種
    off = candidates.bearish_message("T", "", hurt, [], False, None)
    assert off.startswith("📉 利空研究：T\n大盤：🔴 空頭／盤整，依規則先不要下新單；下面受傷的標的只供觀察")
    many = [{"code": str(1000 + i), "name": f"股{i}", "info": {"mini": "XF"}} for i in range(15)]
    text = candidates.bearish_message("T", "", many, [], True, "多頭")
    assert "1011 股11" in text and "1012" not in text and "…還有 3 檔" in text
    exact = candidates.bearish_message("T", "", many[:12], [], True, "多頭")
    assert "1011 股11" in exact and "還有" not in exact                                            # 剛好 12 檔：不顯示「還有 0 檔」
    assert "還有 1 檔" in candidates.bearish_message("T", "", many[:13], [], True, "多頭")


def test_bearish_message_has_no_long_section():
    text = candidates.bearish_message("T", "", [{"code": "8046", "name": "南電", "info": FUT["8046"]}], [], False, "空頭")
    assert "🎯" not in text and "可做" not in text and "突破" not in text and "做多成交後回報" not in text


# ---------------------------------------------------------------- 6. 推播接線（cli）

def test_bearish_push_in_a_bear_market_lists_the_hurt_stocks_and_the_shorts_among_them(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(False))
    cli.push_trade_candidates("記憶體跌價（利空研究完成）", [], LISTINGS, "🔬 利空研究完成", FUT, hurt_codes=["8046", "2368"], bearish=True)
    assert len(sent) == 1 and sent[0][0] == "trade"
    text = sent[0][1]
    assert text.startswith("📉 利空研究：記憶體跌價（利空研究完成）\n🔬 利空研究完成\n大盤：🔴 空頭：依規則多單不開新倉，模擬帳 B 只放空")
    assert "  ▼ 8046 南電｜一般 LYF／小型 QSF" in text and "  ▼ 2368 金像電｜一般 CDF／小型 QXF" in text
    sec = text.split("📉 可放空")[1]
    assert "🔻跌破 8046 南電" in sec and "｜📚研究判定受傷" in sec and "2368" not in sec        # 2368 一路上漲：沒有放空訊號
    x = candidates.rows_short(["8046"], {"8046": down_bars()}, FUT, NAMES, paper.load()["equity"], RATES)[0]
    assert f"🟣 可放空 QSF {x['qty']} 口｜停損 {x['stop']:,.2f}（進場價上方）" in sec
    assert "🎯" not in text and "規則：只做多" not in text                                 # 利空題材沒有做多的名單


def test_bearish_push_when_the_market_is_not_bearish_only_lists_for_reference(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(True))
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, hurt_codes=["8046", "2368"], bearish=True)
    assert "大盤：🟢 多頭：依規則只做多、不放空；下面受傷的標的只供觀察" in sent[0][1] and "📉 可放空" not in sent[0][1]
    sent.clear()
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d": (chop_index(), {}))
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, hurt_codes=["8046"], bearish=True)
    assert "大盤：🟡 盤整" in sent[0][1] and "📉 可放空" not in sent[0][1] and "  ▼ 8046 南電" in sent[0][1]


def test_bearish_push_with_lists_off_uses_the_two_state_wording(monkeypatch):
    monkeypatch.setattr(config, "settings", lambda: {"trade_lists": {"shorts": False}})
    sent = _wire_lists(monkeypatch, index_frame(False))
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, hurt_codes=["8046"], bearish=True)
    assert "大盤：🔴 空頭／盤整，依規則先不要下新單；下面受傷的標的只供觀察" in sent[0][1] and "📉 可放空" not in sent[0][1]


def test_bearish_push_edge_cases(monkeypatch, lists_on):
    sent = _wire_lists(monkeypatch, index_frame(False))
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, hurt_codes=["9999"], bearish=True)       # 受傷的股票都沒有股票期貨
    assert sent == [("trade", "📉 T：研究判定受傷的股票裡沒有股票期貨標的")]
    sent.clear()
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, hurt_codes=[], bearish=True)             # 沒有受傷的股票：什麼都不推
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, bearish=True)
    assert sent == []
    monkeypatch.delenv("TELEGRAM_TRADE_BOT_TOKEN")
    cli.push_trade_candidates("T", [], LISTINGS, "", FUT, hurt_codes=["8046"], bearish=True)       # 沒設進出場機器人：略過
    assert sent == []


def test_bearish_push_hands_the_shorts_to_the_ai_as_short_candidates_and_nothing_as_long(monkeypatch, lists_on):
    _wire_lists(monkeypatch, index_frame(False))
    seen = []
    monkeypatch.setattr(ai_judge, "route", lambda kind, text, **kw: seen.append((kind, kw)) or True)
    cli.push_trade_candidates("T（利空研究完成）", [], LISTINGS, "", FUT, hurt_codes=["8046", "2368"], bearish=True)
    assert seen == [("可卡位標的", {"codes": [], "title": "T（利空研究完成）", "short_codes": ["8046"]})]


def test_normal_push_tags_research_hurt_stocks_and_is_otherwise_the_same(monkeypatch, lists_on):
    hist = {"8046": down_bars(), "2368": down_bars(base=107)}
    sent = _wire_lists(monkeypatch, index_frame(False), hist)
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "ctx", FUT)
    base = sent[0][1]
    sent.clear()
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "ctx", FUT, hurt_codes=[])
    assert sent[0][1] == base and "📚" not in base                                              # 沒有受傷的股票：和以前一個字都不差
    sent.clear()
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "ctx", FUT, hurt_codes=["2368"])
    tagged = sent[0][1]
    assert tagged.replace("｜📚研究判定受傷", "") == base and tagged.count("📚研究判定受傷") == 1
    line = next(l for l in tagged.splitlines() if "📚" in l)
    assert "2368 金像電" in line and "8046" not in line
    sent.clear()
    monkeypatch.setattr(cli.yahoo, "fetch_chart", lambda sym, range_="1y", interval="1d": (index_frame(True), {}))
    cli.push_trade_candidates("PCB", ["8046", "2368"], LISTINGS, "ctx", FUT, hurt_codes=["2368"])  # 多頭：沒有放空那一節，也就沒有標記
    assert "📚" not in sent[0][1] and "📉" not in sent[0][1]


def test_bearish_done_push_never_hands_long_codes_over_even_for_a_hand_edited_index(rdir, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "push_trade_candidates", lambda title, codes, listings, context="", futures=None, **kw: calls.append((codes, kw)))
    research.save_index({BEAR: {"date": "2026-12-24", "codes": ["2408", "3260"], "hurt_codes": ["2408"], "direction": "利空"}})
    cli._push_done_candidates(BEAR, LIST_R)
    assert calls == [([], {"hurt_codes": ["2408"], "bearish": True})]                              # 利空題材沒有做多的名單，就算索引被手改過也一樣


def test_research_done_candidates_wiring(rdir, monkeypatch):
    calls = []
    monkeypatch.setattr(prefetch, "expand", lambda *a, **k: None)
    monkeypatch.setattr(cli, "push_trade_candidates", lambda title, codes, listings, context="", futures=None, **kw: calls.append((title, codes, context, kw)))
    save(BEAR)
    save("AI伺服器")
    clean = report_data("光學鏡頭")
    for layer in clean["layers"]:
        for s in layer["tw_stocks"]:
            s["impact"] = "受惠"
    save("光學鏡頭", clean)
    cli._push_done_candidates(BEAR, LIST_R)
    cli._push_done_candidates("AI伺服器", LIST_R)
    cli._push_done_candidates("光學鏡頭", LIST_R)
    assert calls[0] == ("記憶體跌價（利空研究完成）", [], "🔬 利空研究完成，以下是研究判定受傷的標的", {"hurt_codes": ["2408", "2344"], "bearish": True})
    assert calls[1][:3] == ("AI伺服器（研究完成）", research.load_index()["AI伺服器"]["codes"], "🔬 研究完成，以下是研究裡有股期的標的")
    assert calls[1][3] == {"hurt_codes": ["2408", "2344"]}
    assert calls[2][3] == {}                                                                      # 沒有受傷的股票：呼叫的樣子和以前完全一樣
    n = len(calls)
    cli._push_done_candidates(BEAR, LIST_R)                                                       # 一天一次
    assert len(calls) == n


def test_telegram_command_queues_a_bearish_topic_through_the_normal_research_path(rdir, monkeypatch):
    done, sent = [], []
    monkeypatch.setattr(cli, "_listings", lambda: {})
    monkeypatch.setattr(cli, "_auto_due", lambda: False)
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: {})
    monkeypatch.setattr(cli.notify, "send", lambda text, channel="market", **k: sent.append(text))
    monkeypatch.setattr(cli.notify, "bot_token", lambda ch: "1:x")
    monkeypatch.setattr(cli.notify, "owner_chat", lambda ch: "9")
    monkeypatch.setattr(cli.notify, "get_updates", lambda ch, off: [{"update_id": 3, "message": {"chat": {"id": 9}, "text": "利空研究 記憶體跌價"}}])
    monkeypatch.setattr(cli, "_send_card_for_topic", lambda *a, **k: None)
    monkeypatch.setattr(ai, "settings", lambda: {"max_per_day": 4, "min_importance": 3})
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(research, "research_topic", lambda topic, trigger, l, f, auto=False: done.append((topic, trigger, auto)) or {"message": "ok", "data": {"topic": topic}})
    cli.cmd_research(argparse.Namespace(topic=None, commands=True, inbox=False, auto=False, auto_slots=False))
    assert done == [(BEAR, "Telegram 指令", False)]
    assert "🔬 收到，開始研究「利空：記憶體跌價」，約 3～8 分鐘後回報。" in sent


# ---------------------------------------------------------------- 7. B 帳空單優先（預設關）

@pytest.mark.parametrize("value,expect", [(True, True), ("true", True), (" On ", True), (1, True), ("yes", True),
                                          (False, False), ("off", False), ("", False), (0, False), (None, False), ("abc", False), ([], False)])
def test_short_hurt_priority_switch(monkeypatch, value, expect):
    monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": {"short_hurt_priority": value}})
    assert paper.short_hurt_priority() is expect


def test_short_hurt_priority_defaults_off_and_the_repo_config_keeps_it_off(monkeypatch):
    monkeypatch.setattr(paper.config, "settings", lambda: {})
    assert paper.short_hurt_priority() is False
    monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": None})
    assert paper.short_hurt_priority() is False
    monkeypatch.undo()
    assert paper.short_hurt_priority() is False and paper.short_hurt_days() == 30                  # config/settings.yaml 現在的值（開它要有意識地改這個測試）


@pytest.mark.parametrize("value,expect", [(10, 10), ("7", 7), (3.0, 3), (1, 1), (0, 30), (-5, 30), ("x", 30), (None, 30), ([], 30)])
def test_short_hurt_days(monkeypatch, value, expect):
    monkeypatch.setattr(paper.config, "settings", lambda: {"trade_paper": {"short_hurt_days": value}})
    assert paper.short_hurt_days() == expect


def plan_codes(day, prepped, fut, names, short_themes=None, held=0, market_ok=False, themes=None):
    st = paper.new_ledger("AI")
    st["positions"] = [{"code": f"90{i}", "setup": "突破", "entry": 1, "mult": 100, "qty": 1} for i in range(held)]
    return [(c["code"], c["theme"]) for c in paper.make_plan(st, day, prepped, fut, names, {}, {}, market_ok, themes, short_ok=not market_ok,
                                                             short_themes=short_themes)]


def test_short_themes_move_research_hurt_shorts_to_the_front():
    day, prepped, fut, names = signal_world({"1101": (True, False, 2.0), "1102": (True, False, 1.6), "1103": (False, True, 3.0)})
    assert plan_codes(day, prepped, fut, names) == [("1101", ""), ("1102", ""), ("1103", "")]      # 沒給＝和以前一樣（跌破先、同型態量比大的先）
    assert plan_codes(day, prepped, fut, names, {}) == [("1101", ""), ("1102", ""), ("1103", "")]
    hurt = {"1102": "記憶體跌價（研究判定受傷）"}
    assert plan_codes(day, prepped, fut, names, hurt) == [("1102", "記憶體跌價（研究判定受傷）"), ("1101", ""), ("1103", "")]
    assert plan_codes(day, prepped, fut, names, hurt, held=2) == [("1102", "記憶體跌價（研究判定受傷）")]   # 只剩 1 個名額：研究判定受傷的先佔
    assert plan_codes(day, prepped, fut, names, None, held=2) == [("1101", "")]
    assert plan_codes(day, prepped, fut, names, {"1103": "X"}) == [("1103", "X"), ("1101", ""), ("1102", "")]   # 有標記的排最前面（和做多「有題材先」一樣）
    both = {"1102": "A", "1103": "B"}
    assert plan_codes(day, prepped, fut, names, both) == [("1102", "A"), ("1103", "B"), ("1101", "")]            # 兩檔都有標記：跌破先、再比量比


def test_short_themes_never_change_which_signals_exist_or_the_long_side():
    day, prepped, fut, names = signal_world({"1101": (True, False, 2.0)})
    assert plan_codes(day, prepped, fut, names, {"2222": "X"}) == [("1101", "")]                   # 沒有訊號的股票有標記也不會被排進計劃
    longs = {c: pd.DataFrame({"sig_a": [True], "sig_b": [False], "sig_a_s": [False], "sig_b_s": [False],
                              "atr": [2.0], "close": [100.0], "vr": [vr]}, index=[day]) for c, vr in (("1101", 2.0), ("1102", 1.6))}
    fut2, names2 = {c: {"mini": "QSF"} for c in longs}, {c: c for c in longs}
    got = plan_codes(day, longs, fut2, names2, {"1101": "不該被用到"}, market_ok=True, themes={"1102": "AI伺服器"})
    assert got == [("1102", "AI伺服器"), ("1101", "")]                                              # 做多只看 themes，short_themes 完全沒用到


def test_run_post_passes_short_themes_to_the_plan_and_defaults_to_the_old_behaviour(cfg):
    df, index_df = bear_world(101)
    today = f"{index_df.index[-1]:%Y-%m-%d}"
    from test_trade_short import FUT as F2
    args = ({"2330": df}, index_df, F2, {"2330": "台積"}, {"2330": 0.2025}, {}, today)
    paper.run_post(*args)
    assert paper.load()["plan"][0]["theme"] == "" and paper.load()["plan"][0]["side"] == -1       # 預設：空單不看研究
    paper.STATE.unlink()
    paper.run_post(*args, None, {"2330": "記憶體跌價（研究判定受傷）"})
    plan = paper.load()["plan"][0]
    assert plan["theme"] == "記憶體跌價（研究判定受傷）" and plan["side"] == -1 and plan["code"] == "2330"
    assert "題材 記憶體跌價（研究判定受傷）" in paper.entry_why(plan, "空頭")                        # 成交明細的進場理由看得到研究背景


def test_short_theme_map_uses_recent_hurt_codes_and_the_latest_research(rdir, monkeypatch):
    now = research.now_tw()
    day = lambda n: (now - pd.Timedelta(days=n)).strftime("%Y-%m-%d")                              # noqa: E731
    research.save_index({
        "利空：記憶體跌價": {"date": day(2), "codes": [], "hurt_codes": ["2408", "2344"], "direction": "利空"},
        "AI伺服器": {"date": day(1), "codes": ["3260", "2408"], "hurt_codes": ["2408"]},
        "舊題材": {"date": day(40), "codes": ["1101"], "hurt_codes": ["1101", "2344"]},
        "沒有受傷": {"date": day(1), "codes": ["1102"]},
    })
    assert cli._short_theme_map(30) == {"2408": "AI伺服器（研究判定受傷）", "2344": "記憶體跌價（研究判定受傷）"}   # 2408：取較新的一份；超過 30 天的不算
    assert cli._short_theme_map(60)["1101"] == "舊題材（研究判定受傷）"
    assert cli._short_theme_map(0) == {}


def test_short_theme_map_boundaries_and_same_day_ties(rdir):
    now = research.now_tw()
    day = lambda n: (now - pd.Timedelta(days=n)).strftime("%Y-%m-%d")                              # noqa: E731
    research.save_index({
        "剛好 30 天": {"date": day(30), "hurt_codes": ["1101"]},
        "31 天": {"date": day(31), "hurt_codes": ["1102"]},
        "同一天的先": {"date": day(3), "hurt_codes": ["1103"]},
        "同一天的後": {"date": day(3), "hurt_codes": ["1103"]},
    })
    m = cli._short_theme_map(30)
    assert "1101" in m and "1102" not in m                                                         # 30 天內（含第 30 天）算數，第 31 天不算
    assert m["1103"] == "同一天的後（研究判定受傷）"                                                # 同一天：索引裡排後面的（較晚研究的）算


def test_trade_post_run_builds_short_themes_only_when_the_switch_is_on():
    src = (ROOT / "market_intel" / "cli.py").read_text(encoding="utf-8")
    assert "short_themes=_short_theme_map(paper.short_hurt_days()) if paper.short_hurt_priority() else None" in src
    assert src.count("_short_theme_map(") == 2                                                     # 定義一處、使用一處


def test_hurt_codes_do_not_leak_into_the_long_theme_map_for_bearish_entries(rdir, monkeypatch):
    monkeypatch.setattr(prefetch, "expand", lambda *a, **k: None)
    save(BEAR)
    save("AI伺服器")
    themes = cli._trade_theme_map()
    assert BEAR not in set(themes.values())                                                       # 利空題材的受傷股不會變成「做多題材」
    assert themes["3260"] == "AI伺服器" and themes["2330"] == "AI伺服器"                           # 一般題材照舊：研究列出的股票都帶題材
