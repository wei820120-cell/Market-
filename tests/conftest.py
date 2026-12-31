"""所有測試共用：微台計畫帳的存檔與紀錄一律寫到暫存資料夾，不碰真的 state/。

以前沒有這層保護：測試跑 cli 的日盤檢查會把 2026-10-30 的測試場次寫進真的 state/futures_log.json（那筆 0 點的「測試紀錄」
就是這樣進到計畫帳報表、把累計場數多算一場），也會改寫 state/futures_yearly.md，每次跑完測試都要手動 git checkout 還原。
個別測試自己 monkeypatch 路徑時以它為準（後設定的蓋掉這裡的）。"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _futures_state_in_tmp(tmp_path_factory, monkeypatch):
    from market_intel.trade import futures_day, futures_log
    d = tmp_path_factory.mktemp("state_guard")
    monkeypatch.setattr(futures_day, "STATE_PATH", d / "futures_day.json")
    monkeypatch.setattr(futures_log, "LOG_PATH", d / "futures_log.json")
    monkeypatch.setattr(futures_log, "MD_PATH", d / "futures_log.md")
    monkeypatch.setattr(futures_log, "YEARLY_PATH", d / "futures_yearly.md")
    from market_intel import research_digest, theme_card
    monkeypatch.setattr(research_digest, "STATE_PATH", d / "research_digest.json")     # 研究日報的累積／游標也不碰真的 state/
    monkeypatch.setattr(theme_card, "SENT_PATH", d / "cards_sent.json")                 # 「今天推過了」記錄（研究完成的可卡位標的、題材卡）同理
    from market_intel.fetchers import tw_daily
    monkeypatch.setattr(tw_daily, "load_alerts", lambda *a, **k: {})                    # 選股會標處置／注意股：測試不連網抓公告清單（要測的測試自己再覆蓋）
    # AI 進出場判斷（trade/ai_judge.py、exit_watch.py）和它用到的模擬帳、實單帳：存檔一律寫暫存，不碰真的 state/trade/
    from market_intel.trade import ai_judge, exit_watch, paper, real, review, statement
    t = d / "trade"
    monkeypatch.setattr(statement, "DIR", t)                                             # 成交明細檔（盤後結算會寫）
    monkeypatch.setattr(paper, "STATE", t / "paper.json")
    monkeypatch.setattr(real, "STATE", t / "real.json")
    monkeypatch.setattr(ai_judge, "TRADE_DIR", t)
    monkeypatch.setattr(ai_judge, "PACKET_DIR", t / "ai_packet")
    monkeypatch.setattr(ai_judge, "LISTS_DIR", t / "ai_lists")
    monkeypatch.setattr(ai_judge, "LEVELS_PATH", t / "ai_levels.json")
    monkeypatch.setattr(ai_judge, "POOL_PATH", t / "ai_pool.json")
    monkeypatch.setattr(ai_judge, "PROCESSED_PATH", t / "ai_processed.json")
    monkeypatch.setattr(exit_watch, "STATE_PATH", t / "exit_alerts.json")
    monkeypatch.setattr(ai_judge, "REVIEW_PATH", t / "ai_review.json")                   # Claude 盤後寫的檢討
    monkeypatch.setattr(paper, "ai_sim_account", lambda: False)                          # AI 帳是不是 50 萬純模擬帳：真的設定檔開著，測試預設不開（要測的測試自己再開）
    _ai_settings = ai_judge.settings
    monkeypatch.setattr(ai_judge, "settings", lambda: {**_ai_settings(), "enabled": False})   # AI 判斷：真的設定檔 2026-12-25 起開著（trade_ai.enabled: true），測試預設當成關（舊行為），要測的測試自己再開
    monkeypatch.setattr(review, "LOG_PATH", t / "review_log.json")                       # 每日賺賠快照
    from market_intel.trade import performance
    monkeypatch.setattr(performance, "PATH", t / "performance.md")                       # 績效總覽檔（盤後寫）
    from market_intel.analysis import weakness
    monkeypatch.setattr(weakness, "LOG_PATH", d / "weakness_log.json")                  # 弱勢標的的榜單記錄（前瞻追蹤）


@pytest.fixture(autouse=True)
def _daybars_offline(monkeypatch):
    """決策包的日線補齊（trade/daybars.py）：測試不連證交所、櫃買。預設官方資料抓不到；要測它的測試自己換掉這兩個函式。"""
    from market_intel.trade import daybars
    monkeypatch.setattr(daybars, "_fetch_stocks", lambda: None)
    monkeypatch.setattr(daybars, "_fetch_index", lambda day: None)


@pytest.fixture(autouse=True)
def _central_bank_offline(tmp_path_factory, monkeypatch):
    """央行官方公告監看（market_intel/central_bank.py）：測試一律不連聯準會／央行官網、狀態檔寫到暫存資料夾。
    push_news 每輪第一件事就是讀官網；沒有這層保護，跑 push_news 的測試會真的上網、還會改寫真的 state/central_bank.json。
    要測它的測試自己再覆蓋 central_bank._get。"""
    from market_intel import central_bank
    d = tmp_path_factory.mktemp("central_bank_guard")
    monkeypatch.setattr(central_bank, "STATE_PATH", d / "central_bank.json")

    def _offline(url):
        raise OSError(f"測試不連網：{url}")
    monkeypatch.setattr(central_bank, "_get", _offline)


@pytest.fixture(autouse=True)
def _expectations_in_tmp(tmp_path_factory, monkeypatch):
    """央行／Fed 預期紀錄與事件日記錄（market_intel/expectations.py）：測試一律寫到暫存資料夾，不碰真的 state/。
    push_news、central_bank_watch 每輪都會寫它；沒有這層保護，跑它們的測試會改寫真的 state/expectations.json、event_log.json。"""
    from market_intel import expectations
    d = tmp_path_factory.mktemp("expectations_guard")
    monkeypatch.setattr(expectations, "STATE_PATH", d / "expectations.json")
    monkeypatch.setattr(expectations, "EVENT_PATH", d / "event_log.json")
    monkeypatch.setattr(expectations, "EVENT_MD_PATH", d / "event_log.md")


@pytest.fixture(autouse=True)
def _macro_cause_in_tmp(tmp_path_factory, monkeypatch):
    """行情異動警報後找原因（market_intel/analysis/macro_cause.py）：測試一律寫到暫存資料夾、不連 Google 新聞。
    cmd_macro 與 push_news 每輪都會碰它；沒有這層保護，跑它們的測試會改寫真的 state/macro_cause.json、還可能真的去搜尋。
    要測它的測試自己再覆蓋 _default_search。"""
    from market_intel.analysis import macro_cause
    d = tmp_path_factory.mktemp("macro_cause_guard")
    monkeypatch.setattr(macro_cause, "STATE_PATH", d / "macro_cause.json")
    monkeypatch.setattr(macro_cause, "_default_search", lambda query, lang="zh-TW": [])
