"""央行利率決策（config/major_events.yaml『央行利率決策』）：決議已出的標題要推新聞機器人，預測、預告、問句、外國小央行不推。

2026-12-17 台灣央行理監事會升息半碼（睽違十季、2 年半來首度）：16:59 起抓到二十多則標題，但評分關鍵字沒有利率類別、
『聯準會與利率』只認 Fed 又天天用掉額度，新聞機器人一則都沒推。標題都是 12/17 當天真實抓到的。
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest

from market_intel import cli, config, notify, research
from market_intel.fetchers.news import NewsItem
from market_intel.utils import TW_TZ

EVENT = "央行利率決策"
NOW = datetime(2026, 12, 17, 17, 5, tzinfo=TW_TZ)
LISTINGS = {c: {"name": n} for c, n in {"2881": "富邦金", "2882": "國泰金", "2891": "中信金", "2886": "兆豐金", "2884": "玉山金"}.items()}

# 12/17 決議後抓到的真實標題（含 Fed 決議）
DECISIONS = [
    "〈央行理監事會〉2年半來首度升息半碼 憂心恐有第二輪通膨效應",
    "央行升息半碼 第二戶房貸取消7成限制 第三戶放寬至4成 12/18上路",
    "睽違近三年央行升息半碼 千萬房貸一年多繳7716元",
    "睽違十季升息",
    "便當漲完房貸也要漲！央行終結利率連10凍、升息半碼 台幣貶破33元",
    "Fed升息1碼 台指期夜盤逆漲322點",
    "Fed全票升息1碼 逾9成官員看明年再升2至3碼 六大重點一次看",
    "歐洲央行升息1碼 存款利率升至2.75%",
    "日銀升息1碼 利率升至1.5%創31年新高",
    "日本央行升息至0.75% 創30年新高",
    "央行維持利率不變 連11凍 重貼現率維持2%",
    "央行降息半碼 房貸族每月少繳",
]

# 決議前一兩天的預測、預告、問句，與不相干的利率新聞：一則都不能推（也不能先用掉當天額度）
NOT_YET = [
    "央行是否升息明揭曉 專家點出2關鍵拉鋸",
    "央行理監事會明舉行 林伯豐主張不應升息",
    "台灣央行周四會升息半碼嗎？彭博：難題在於半世紀最熱經濟遇AI寒流",
    "林建甫預估央行17日升息半碼 房市不會祭新措施",
    "央行今若升息半碼 能扭轉新台幣貶勢？匯銀揭重返32元的關鍵條件",
    "學者神預言！央行今確定升息半碼 兩大關鍵曝光",
    "國泰金上修經濟成長率 估央行17日可能升息半碼",
    "央行利率連10凍大考驗 彭博曝升半碼呼聲高",
    "TWA00加權指數17日下午台灣央行要宣布要不要升息 對股市融資戶應該不影響吧",
    "日銀料升息1碼 日圓有撐",
    "央行恐升息半碼 房市受壓",
    "央行即將宣布升息半碼 銀行股走強",
    "歐洲央行今晚3度升息幾成定局 存款利率料升至2.75%",
    "Fed官員放鷹 市場估明年1月升息機率達80%",
    "央行理監事會登場 升息半碼機率曝光",
    "聯準會升息1碼 FOMC最新9月聲明全文一次看",       # 舊文章重新出現
    "印尼央行意外加息25個基點至6.25%",                 # 外國小央行
    "澳洲央行升息半碼 澳幣大漲",
    "樂天銀行升息 定存利率升至2%",                       # 銀行自己的利率，不是央行決策
    "黃仁勳出席computex發表演說預告新品",
]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "now_tw", lambda: NOW)
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(research, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(research, "INDEX_PATH", tmp_path / "index.json")
    monkeypatch.setattr(cli, "MAJOR_PATH", tmp_path / "major.json")
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(notify, "send", lambda text, channel="market": sent.append((channel, text)))
    return sent, tmp_path


def _items(titles: list[str], start: int = 0) -> list[NewsItem]:
    return [NewsItem(source="Google", title=t, summary="", url=f"http://x/{start + i}") for i, t in enumerate(titles)]


def test_decision_headlines_each_fire_the_event(setup):
    """每則決議稿單獨出現（一天的第一則）都要推；推播是新聞機器人、附初步推論與研究主題。"""
    sent, tmp = setup
    for i, title in enumerate(DECISIONS):
        (tmp / "major.json").unlink(missing_ok=True)            # 每則各算一天，檢查的是『這則標題會不會中』
        fired = cli.major_events(_items([title], i), LISTINGS, macro_rows=[])
        assert EVENT in fired, f"沒推：{title}"
    channel, text = sent[0]
    assert channel == "news" and f"重大事件｜{EVENT}" in text and "2年半來首度升息半碼" in text
    assert "供需事件：央行利率決策對台股的影響" in text
    assert "金融｜看細節" in text and "2881 富邦金" in text and "未驗證" in text


def test_previews_questions_and_foreign_small_banks_do_not_fire(setup):
    sent, tmp = setup
    for i, title in enumerate(NOT_YET):
        (tmp / "major.json").unlink(missing_ok=True)
        assert EVENT not in cli.major_events(_items([title], i), LISTINGS, macro_rows=[]), f"不該推：{title}"
    assert not [s for s in sent if EVENT in s[1]]


def test_previews_do_not_use_up_the_daily_quota(setup):
    """決議前的預測稿不能先把當天額度用掉；決議稿一出現就推。"""
    sent, tmp = setup
    assert cli.major_events(_items(NOT_YET), LISTINGS, macro_rows=[]) in ([], ["聯準會與利率"]) and not [s for s in sent if EVENT in s[1]]
    state = json.loads((tmp / "major.json").read_text(encoding="utf-8")) if (tmp / "major.json").exists() else {}
    assert not any(k.startswith(EVENT) for k in state)
    assert EVENT in cli.major_events(_items(DECISIONS[:1], 99), LISTINGS, macro_rows=[])


def test_at_most_two_pushes_a_day_and_hits_are_listed_together(setup):
    sent, tmp = setup
    r1 = cli.major_events(_items(DECISIONS[:4]), LISTINGS, macro_rows=[])        # 同一輪四則：合併成一則推播，最多列 3 則標題
    assert EVENT in r1
    text = [s[1] for s in sent if EVENT in s[1]][0]
    assert text.count("・") >= 3 and DECISIONS[3] not in text.split("初步推論")[0]
    assert EVENT in cli.major_events(_items(DECISIONS[4:5], 10), LISTINGS, macro_rows=[])      # 第二則
    assert EVENT not in cli.major_events(_items(DECISIONS[5:6], 11), LISTINGS, macro_rows=[])  # 第三則：一天最多 2 則
    assert len([s for s in sent if EVENT in s[1]]) == 2


def test_quota_is_separate_from_the_fed_event(setup):
    """『聯準會與利率』樣式寬、天天用掉額度（12/10～12/17 每天都觸發）；央行這條要自己計額度，不能被它擋掉。"""
    sent, tmp = setup
    (tmp / "major.json").write_text(json.dumps({"聯準會與利率|2026-12-17": 1}), encoding="utf-8")
    assert EVENT in cli.major_events(_items(DECISIONS[:1]), LISTINGS, macro_rows=[])
    state = json.loads((tmp / "major.json").read_text(encoding="utf-8"))
    assert state["聯準會與利率|2026-12-17"] == 1 and state[f"{EVENT}|2026-12-17"] == 1


def test_event_config_is_consistent():
    """設定檔本身：樣式都能編譯、族群名稱在 themes.yaml、行情代號在 macro_assets.yaml、額度與其他設定同風格。"""
    spec = config.major_events()["events"][EVENT]
    for p in spec["patterns"] + spec["exclude"]:
        re.compile(p, flags=re.I)
    assert spec["title_only"] is True and spec["max_per_day"] == 2
    assert spec["topic"] and all(th in config.themes()["tw"] for th in spec["themes"])
    assets = config.load("macro_assets")["assets"]
    assert spec["watch"] and all(w in assets for w in spec["watch"])
    assert not any(not isinstance(x, str) or not x.strip() for x in spec["exclude"]), "空字串會讓每則標題都被排除（或全不排除）"
