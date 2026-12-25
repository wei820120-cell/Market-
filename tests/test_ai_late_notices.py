"""收盤前、盤後的「AI 判斷沒收到」提醒（ai_judge.late_notices，trade_ai.late_notices，預設關閉）。

盤前那一則（deadline_notice）一直都有，另有測試（test_trade_ai.py）。這裡的兩則是新增的推播：預設關、使用者同意才開，
所以先守住「沒開就一則都不推」，再守住開了之後：只在決策包有產生、決策檔卻沒來才推；一天一次；休市不推；推播失敗下一輪再試。"""
from __future__ import annotations

import json
from datetime import datetime

import pytest
import yaml
from pathlib import Path

from market_intel import cli
from market_intel.trade import ai_judge

from test_trade_ai import (NOW, TZ, _decision_file, _publish, ai_on, at, make_inp, post_packet)  # noqa: F401

MID_ID, POST_ID = "2026-12-10-mid", "2026-12-09-post"


def day(date: str, hm: str) -> datetime:
    return datetime.fromisoformat(f"{date}T{hm}:00").replace(tzinfo=TZ)


@pytest.fixture
def on(ai_on):
    ai_on["late_notices"] = True
    return ai_on


def mid_packet() -> None:
    ai_judge.save_packet(ai_judge.build_packet("mid", at("13:05:00"), make_inp(market_open=True)))


def post_pk() -> None:
    ai_judge.save_packet(post_packet())


def notices(now: datetime, **kw) -> list[str]:
    sent: list[str] = []
    out = ai_judge.late_notices(now, send=lambda t: sent.append(t) or True, **kw)
    assert out == sent
    return sent


# ---------------------------------------------------------------- 預設關：一則都不推

def test_off_by_default_in_code_and_in_the_shipped_settings():
    assert ai_judge.DEFAULTS["late_notices"] is False
    cfg = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "settings.yaml").read_text(encoding="utf-8"))["trade_ai"]
    assert cfg["late_notices"] is False and cfg["mid_deadline"] == "13:20" and cfg["post_deadline"] == "17:30"
    assert isinstance(cfg["mid_deadline"], str) and isinstance(cfg["post_deadline"], str)        # 加了引號：不會被 YAML 當成六十進位數字


def test_nothing_is_sent_while_the_switch_is_off_even_when_everything_is_missing(ai_on):
    mid_packet()
    post_pk()
    assert ai_on["late_notices"] is False
    assert notices(day("2026-12-10", "13:25")) == [] and notices(day("2026-12-09", "18:00")) == []


def test_the_mid_packet_tells_claude_the_same_deadline_the_notice_uses(on):
    """決策包的 deadline.mid 就是逾時提醒的 mid_deadline：改設定檔兩邊一起變，不會變成一個說 13:20、一個 13:25 才提醒。"""
    assert ai_judge.build_packet("mid", at("13:05:00"), make_inp(market_open=True))["deadline"] == "13:20"
    on["mid_deadline"] = "13:25"
    assert ai_judge.build_packet("mid", at("13:05:00"), make_inp(market_open=True))["deadline"] == "13:25"
    assert ai_judge.build_packet("pre", at("08:20:00"), make_inp())["deadline"] == ai_judge.DEFAULTS["pre_deadline"]


def test_the_switch_needs_the_ai_judge_to_be_on_too(on):
    mid_packet()
    on["enabled"] = False
    assert notices(day("2026-12-10", "13:25")) == []


# ---------------------------------------------------------------- 收盤前

def test_mid_notice_fires_once_after_the_deadline_when_the_decision_never_came(on):
    mid_packet()
    assert notices(day("2026-12-10", "13:19")) == []                                              # 還沒到 13:20
    got = notices(day("2026-12-10", "13:20"))
    assert len(got) == 1 and "收盤前判斷到 13:20 還沒有結論" in got[0] and "今天收盤前先不要依 AI 進場" in got[0] and "停損、停利提醒照常" in got[0]
    assert notices(day("2026-12-10", "13:24")) == []                                              # 一天一次
    assert ai_judge._read_json(ai_judge.PROCESSED_PATH, {})["notice:2026-12-10:mid"] == "13:20"


def test_mid_notice_window_closes_with_the_market(on):
    mid_packet()
    assert notices(day("2026-12-10", "13:30")) == [] and notices(day("2026-12-10", "15:00")) == []


def test_mid_notice_is_skipped_when_the_decision_arrived(on):
    mid_packet()
    out, sent = _publish(_decision_file(id=MID_ID, summary="收盤前不進場"), now=day("2026-12-10", "13:12"))
    assert ai_judge._read_json(ai_judge.PROCESSED_PATH, {})[MID_ID] == 1
    assert notices(day("2026-12-10", "13:25")) == []


def test_mid_notice_is_skipped_when_no_packet_was_made(on):
    """決策包沒產生是系統的事，不是 Claude 沒跑：這則不亂說。"""
    assert notices(day("2026-12-10", "13:25")) == []


# ---------------------------------------------------------------- 盤後

def test_post_notice_fires_once_after_the_deadline_and_keeps_quiet_afterwards(on):
    post_pk()
    assert notices(day("2026-12-09", "17:29")) == []
    got = notices(day("2026-12-09", "17:30"))
    assert len(got) == 1 and "盤後檢討到 17:30 還沒有收到" in got[0] and "明天盤前結論不會附今天的檢討" in got[0] and "不受影響" in got[0]
    assert notices(day("2026-12-09", "17:45")) == [] and notices(day("2026-12-09", "23:00")) == []


def test_post_notice_is_skipped_when_the_review_arrived(on):
    post_pk()
    _publish(_decision_file(id=POST_ID, summary="今天沒進場", rev=1), now=day("2026-12-09", "16:30"))
    assert notices(day("2026-12-09", "17:40")) == []


def test_post_notice_is_skipped_when_no_post_packet_exists(on):
    assert notices(day("2026-12-09", "18:00")) == []                                              # 休市或結算沒跑：沒有決策包


def test_a_late_arrival_after_the_notice_does_not_send_a_second_one(on):
    post_pk()
    assert len(notices(day("2026-12-09", "17:31"))) == 1
    _publish(_decision_file(id=POST_ID, summary="補上了"), now=day("2026-12-09", "17:50"))
    assert notices(day("2026-12-09", "17:55")) == []


# ---------------------------------------------------------------- 休市、週末、推播失敗

def test_a_closed_market_is_not_a_missing_decision(on):
    mid_packet()
    assert notices(day("2026-12-10", "13:22"), is_open=lambda: False) == []
    assert ai_judge._read_json(ai_judge.PROCESSED_PATH, {})["notice:2026-12-10:mid"] == "休市"
    assert notices(day("2026-12-10", "13:25"), is_open=lambda: True) == []                         # 休市記下來了，今天不再問


def test_unknown_market_state_still_notifies_and_open_is_not_asked_before_it_matters(on):
    asked = []
    assert notices(day("2026-12-10", "13:25"), is_open=lambda: asked.append(1) or True) == []       # 沒有決策包：根本不用問開不開盤
    assert asked == []
    mid_packet()
    assert len(notices(day("2026-12-10", "13:25"), is_open=lambda: None)) == 1                    # 不知道有沒有開盤：照常提醒（和盤前那則一樣只攔「確定休市」）


def test_weekends_are_quiet(on):
    ai_judge.save_packet(ai_judge.build_packet("mid", day("2026-12-12", "13:05"), make_inp(market_open=True)))
    assert notices(day("2026-12-12", "13:25")) == [] and notices(day("2026-12-13", "18:00")) == []


def test_a_failed_send_is_retried_on_the_next_round_and_not_recorded(on):
    mid_packet()
    calls: list[str] = []
    send = lambda t: calls.append(t) or len(calls) > 1
    assert ai_judge.late_notices(day("2026-12-10", "13:21"), send=send) == []
    assert "notice:2026-12-10:mid" not in ai_judge._read_json(ai_judge.PROCESSED_PATH, {})
    assert len(ai_judge.late_notices(day("2026-12-10", "13:22"), send=send)) == 1 and len(calls) == 2


def test_the_old_pre_notice_is_untouched_by_the_new_switch(on):
    """盤前那則（deadline_notice）不看 late_notices：關著也照常。"""
    on["late_notices"] = False
    sent: list[str] = []
    txt = ai_judge.deadline_notice(day("2026-12-11", "09:30"), lambda t: sent.append(t) or True, is_open=lambda: True)
    assert txt and "盤前判斷到 09:10 還沒有結論" in txt and len(sent) == 1


def test_markers_are_pruned_with_the_other_old_records(on):
    ai_judge._write_json(ai_judge.PROCESSED_PATH, {"notice:2026-10-01:mid": "13:20", "notice:2026-12-01:post": "17:30"})
    mid_packet()
    assert len(notices(day("2026-12-10", "13:25"))) == 1
    kept = ai_judge._read_json(ai_judge.PROCESSED_PATH, {})
    assert "notice:2026-10-01:mid" not in kept and "notice:2026-12-01:post" in kept and "notice:2026-12-10:mid" in kept


# ---------------------------------------------------------------- 接進常駐監看

def test_cycle_calls_it_every_round_on_weekdays_and_survives_its_failure(on, monkeypatch):
    monkeypatch.setenv("TELEGRAM_TRADE_BOT_TOKEN", "x")
    seen: list = []
    monkeypatch.setattr(ai_judge, "run_publish", lambda now, **k: [])
    monkeypatch.setattr(ai_judge, "deadline_notice", lambda now, **k: None)
    monkeypatch.setattr(cli, "_market_open_today", lambda now: True)
    monkeypatch.setattr(cli, "_ai_slot_packet", lambda *a, **k: {})                               # 手動指定時段會產生決策包：不連網

    def fake(now, send=None, is_open=None):
        seen.append((f"{now:%H:%M}", is_open() if is_open else None))
        return []
    monkeypatch.setattr(ai_judge, "late_notices", fake)
    cli._trade_ai_cycle(at("13:21:00"), {"ai_pre": "2026-12-10", "ai_mid": "2026-12-10"}, lambda k: None)
    cli._trade_ai_cycle(at("17:35:00"), {}, lambda k: None)
    assert seen == [("13:21", True), ("17:35", True)]                                             # 休市與否交給 _market_open_today（行事曆加即時報價）
    cli._trade_ai_cycle(datetime(2026, 12, 12, 17, 35, tzinfo=TZ), {}, lambda k: None)             # 週六：不呼叫
    cli._trade_ai_cycle(at("17:35:00"), {}, lambda k: None, force="pre")                           # 手動指定時段：不呼叫
    assert len(seen) == 2
    monkeypatch.setattr(ai_judge, "late_notices", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    cli._trade_ai_cycle(at("17:36:00"), {}, lambda k: None)                                       # 例外不往外丟
