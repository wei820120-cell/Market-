"""XQ 全球贏家自選股匯入檔（market_intel/xq.py）與它的推播（notify.send_document、cli._send_xq_watchlist）。

起因：使用者要「早上把選股組抓的股票帶進 XQ 的自選股」。XQ 沒有外部寫入介面，只能產生匯入檔：
單欄 CSV、沒有標題列、每行「代號.TW」（CMoney 2023-11 教學筆記）。"""
from __future__ import annotations

import pandas as pd
import requests

from market_intel import cli, config, notify, xq

TOKEN = "123456789:" + "A" * 35
ALT_TOKEN = "987654321:" + "B" * 35


def _picks(codes):
    return pd.DataFrame({"代號": codes, "名稱": [f"股{c}" for c in codes], "分數": range(len(codes), 0, -1)})


# ---------- xq.py ----------

def test_symbol_adds_suffix_and_rejects_non_codes():
    assert xq.symbol("2330") == "2330.TW"
    assert xq.symbol(" 6488 ") == "6488.TW"
    assert xq.symbol("00981a") == "00981A.TW"              # 含字母的 ETF
    assert xq.symbol("2330", ".TWO") == "2330.TWO"
    assert xq.symbol("6488", ".TW", ".TWO", "otc") == "6488.TWO"        # 上櫃股另用後綴
    assert xq.symbol("2330", ".TW", ".TWO", "tse") == "2330.TW"
    assert xq.symbol("6488", ".TW", None, "otc") == "6488.TW"           # 沒設 otc_suffix 就全部同後綴
    for bad in ("", "ABC", "23", "TSMC", "2330.TW", "12345678", None):
        assert xq.symbol(bad) is None


def test_codes_from_picks_keeps_order_dedupes_and_limits():
    df = _picks(["2330", "2317", "2330", "ABCD", "6488", "3008"])
    assert xq.codes_from_picks(df, 10) == ["2330", "2317", "6488", "3008"]
    assert xq.codes_from_picks(df, 2) == ["2330", "2317"]
    assert xq.codes_from_picks(df, 0) == []
    assert xq.codes_from_picks(pd.DataFrame(), 10) == []
    assert xq.codes_from_picks(None, 10) == []
    assert xq.codes_from_picks(pd.DataFrame({"名稱": ["x"]}), 10) == []   # 沒有「代號」欄


def test_watchlist_text_is_one_symbol_per_line_crlf_without_header():
    text = xq.watchlist_text(["2330", "2317", "2330", "ABC"])
    assert text == "2330.TW\r\n2317.TW\r\n"


def test_watchlist_text_uses_otc_suffix_from_listings():
    listings = {"2330": {"market": "tse"}, "6488": {"market": "otc"}, "3491": {"market": "otc"}}
    text = xq.watchlist_text(["2330", "6488", "3491", "2317"], ".TW", ".TWO", listings)
    assert text == "2330.TW\r\n6488.TWO\r\n3491.TWO\r\n2317.TW\r\n"     # 清單裡沒有的代號當上市
    assert xq.watchlist_text(["6488"], ".TW", None, listings) == "6488.TW\r\n"


def test_write_watchlist_is_ascii_and_skips_empty(tmp_path):
    p = xq.write_watchlist(tmp_path / "sub" / "x.csv", ["2330", "6488"])
    assert p is not None and p.read_bytes() == b"2330.TW\r\n6488.TW\r\n"
    assert xq.write_watchlist(tmp_path / "none.csv", ["ABC", ""]) is None
    assert not (tmp_path / "none.csv").exists()


def test_caption_says_how_to_import():
    c = xq.caption("12/01 09:15 強勢標的", 7)
    assert "7 檔" in c and "匯入" in c and ".TW" in c and len(c) < 1024
    assert "上櫃.TWO" in xq.caption("x", 3, ".TW", ".TWO")


# ---------- notify.send_document ----------

class Resp:
    def __init__(self, status: int = 200):
        self.status_code, self.ok, self.text = status, status < 400, ""


def _env(monkeypatch):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_PICKS_BOT_TOKEN", "TELEGRAM_PICKS_CHAT_ID", "TELEGRAM_TRADE_BOT_TOKEN",
              "TELEGRAM_TRADE_CHAT_ID", "DISCORD_WEBHOOK_URL", "DISCORD_PICKS_WEBHOOK_URL"):
        monkeypatch.delenv(k, raising=False)


def test_send_document_nothing_configured_counts_as_delivered(monkeypatch, tmp_path):
    _env(monkeypatch)
    f = tmp_path / "a.csv"
    f.write_bytes(b"2330.TW\r\n")
    assert notify.send_document(f, "說明", channel="picks") is True


def test_send_document_uses_the_picks_bot_and_caption(monkeypatch, tmp_path):
    _env(monkeypatch)
    monkeypatch.setenv("TELEGRAM_PICKS_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_PICKS_CHAT_ID", "7")
    f = tmp_path / "a.csv"
    f.write_bytes(b"2330.TW\r\n")
    calls = []
    monkeypatch.setattr(notify, "_post_document", lambda token, chat, path, caption: calls.append((token, chat, str(path), caption)) or Resp(200))
    assert notify.send_document(f, "XQ 匯入", channel="picks") is True
    assert calls == [(TOKEN, "7", str(f), "XQ 匯入")]


def test_send_document_falls_back_when_token_is_invalid(monkeypatch, tmp_path):
    _env(monkeypatch)
    monkeypatch.setenv("TELEGRAM_PICKS_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_PICKS_CHAT_ID", "7")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", ALT_TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    f = tmp_path / "a.csv"
    f.write_bytes(b"2330.TW\r\n")
    used = []

    def post(token, chat, path, caption):
        used.append(token)
        return Resp(401 if token == TOKEN else 200)
    monkeypatch.setattr(notify, "_post_document", post)
    assert notify.send_document(f, "x", channel="picks") is True
    assert used == [TOKEN, ALT_TOKEN]


def test_send_document_reports_failure(monkeypatch, tmp_path):
    _env(monkeypatch)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    f = tmp_path / "a.csv"
    f.write_bytes(b"2330.TW\r\n")
    monkeypatch.setattr(notify, "_post_document", lambda *a, **k: Resp(400))
    assert notify.send_document(f, "x") is False
    monkeypatch.setattr(notify, "_post_document", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError()))
    assert notify.send_document(f, "x") is False


# ---------- cli._send_xq_watchlist ----------

def _setup_cli(monkeypatch, tmp_path, cfg):
    sent = []
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "settings", lambda: {"xq_watchlist": cfg} if cfg is not None else {})
    monkeypatch.setattr(notify, "send_document", lambda path, caption="", channel="market": sent.append((open(path, "rb").read(), caption, channel)))
    return sent


def test_cli_sends_the_picks_as_an_xq_file_to_the_picks_channel(monkeypatch, tmp_path):
    sent = _setup_cli(monkeypatch, tmp_path, {"top": 3})
    cli._send_xq_watchlist(_picks(["2330", "2317", "6488", "3008"]), "12/01 09:15 強勢標的", "20261201_0915", "first_intraday")
    assert len(sent) == 1
    body, caption, channel = sent[0]
    assert body == b"2330.TW\r\n2317.TW\r\n6488.TW\r\n" and channel == "picks"
    assert "3 檔" in caption and "12/01 09:15" in caption
    assert (tmp_path / "xq" / "xq_picks_20261201_0915.csv").exists()


def test_cli_defaults_apply_without_any_settings(monkeypatch, tmp_path):
    sent = _setup_cli(monkeypatch, tmp_path, None)
    cli._send_xq_watchlist(_picks([str(2000 + i) for i in range(15)]), "盤後", "d", "after_close")
    assert len(sent) == 1 and sent[0][0].count(b"\r\n") == xq.DEFAULT_TOP   # 預設最多 10 檔


def test_cli_uses_listings_for_the_otc_suffix(monkeypatch, tmp_path):
    sent = _setup_cli(monkeypatch, tmp_path, {"otc_suffix": ".TWO"})
    listings = {"2330": {"market": "tse"}, "3491": {"market": "otc"}}
    cli._send_xq_watchlist(_picks(["2330", "3491"]), "x", "g", "after_close", listings)
    assert sent[0][0] == b"2330.TW\r\n3491.TWO\r\n" and "上櫃.TWO" in sent[0][1]


def test_cli_respects_switches_suffix_and_empty_lists(monkeypatch, tmp_path):
    sent = _setup_cli(monkeypatch, tmp_path, {"enabled": False})
    cli._send_xq_watchlist(_picks(["2330"]), "x", "a", "after_close")
    assert sent == []
    sent = _setup_cli(monkeypatch, tmp_path, {"after_close": False})
    cli._send_xq_watchlist(_picks(["2330"]), "x", "b", "after_close")
    cli._send_xq_watchlist(_picks(["2330"]), "x", "c", "first_intraday")
    assert len(sent) == 1                                                   # 只關盤後，盤中照送
    sent = _setup_cli(monkeypatch, tmp_path, {"suffix": ".TWO"})
    cli._send_xq_watchlist(_picks(["6488"]), "x", "d", "after_close")
    assert sent[0][0] == b"6488.TWO\r\n"
    sent = _setup_cli(monkeypatch, tmp_path, {})
    cli._send_xq_watchlist(_picks([]), "x", "e", "after_close")
    cli._send_xq_watchlist(pd.DataFrame(), "x", "f", "after_close")
    assert sent == []                                                       # 沒有強勢標的就不送空檔


def test_real_settings_keep_the_push_off_since_the_radar_replaced_it(monkeypatch, tmp_path):
    """2026-12-03 使用者：選股組 XQ 就不用再推了（XQ 策略雷達上線）。總開關關掉；各時段的開關保留，要恢復只改 enabled。"""
    cfg = config.settings()["xq_watchlist"]
    assert cfg["enabled"] is False
    assert cfg["after_close"] is True and cfg["first_intraday"] is True and cfg["premarket"] is True
    sent = _setup_cli(monkeypatch, tmp_path, cfg)                           # 用真正的設定走一遍三個時段：什麼都不送
    for when in ("after_close", "first_intraday"):
        cli._send_xq_watchlist(_picks(["2330", "2317"]), "x", when, when)
    assert sent == []
    assert cfg["top"] == xq.DEFAULT_TOP and cfg["suffix"] == xq.DEFAULT_SUFFIX and cfg["otc_suffix"] is None


# ---------- 盤前版：解析盤後報告、cli.cmd_xq ----------

from datetime import datetime  # noqa: E402

from market_intel import research  # noqa: E402
from market_intel.utils import TW_TZ  # noqa: E402

REPORT = """# 盤後情報 2026-12-01

_產生時間 2026-12-01 04:29 (台北)_

## 0. 今日強勢標的（資金流入＋題材＋漲價，附股票期貨／小型股票期貨）

_分數＝量比×2…_

| 代號 | 名稱 | 漲跌% | 量比 | 法人(億) | 族群 | 漲價 | 股票期貨 | 分數 | 理由 | 新聞 |
|---|---|---|---|---|---|---|---|---|---|---|
| 5283 | 禾聯碩 | 0.8 | 0.71 | -0.0 |  | 漲價信 | 無 | 15.4 | 題材、漲價、漲價信 | x |
| 2413 | 環科 | 9.98 | 7.47 | 0.4 | 研究:環科（2413）題材與產業 |  | 無 | 12.1 | 量7.5倍 |  |
| ABCD | 壞資料 | 1 | 1 | 1 |  |  | 無 | 1 | x |  |
| 2330 | 台積電 | 1.63 | 0.72 | 108.1 | 研究:A、研究:B |  | 無 | 10.0 | x |  |
| 5283 | 重複 | 0 | 0 | 0 |  |  | 無 | 1 | x |  |

## 0b. 大跌日逆勢榜

| 代號 | 名稱 |
|---|---|
| 9999 | 不該被讀到 |

## 1. 台股族群資金流向

| 族群 | 檔數 |
|---|---|
| 低軌衛星 | 8 |
"""


def test_codes_from_report_reads_only_section_0_in_order():
    assert xq.codes_from_report(REPORT, 10) == ["5283", "2413", "2330"]       # 略過標題列、分隔列、壞代號、重複；不讀 0b 與其他節
    assert xq.codes_from_report(REPORT, 2) == ["5283", "2413"]
    assert xq.codes_from_report(REPORT, 0) == []
    assert xq.codes_from_report("", 10) == [] and xq.codes_from_report("沒有第 0 節\n| 1234 | x |", 10) == []


def test_report_date():
    assert xq.report_date(REPORT) == "2026-12-01"
    assert xq.report_date("沒有標題") is None


def _setup_pre(monkeypatch, tmp_path, cfg=None, report=REPORT):
    sent = []
    (tmp_path / "reports").mkdir(exist_ok=True)
    if report is not None:
        (tmp_path / "reports" / "latest.md").write_text(report, encoding="utf-8")
    monkeypatch.setattr(cli, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(cli, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(research, "ROOT", tmp_path)
    monkeypatch.setattr(config, "settings", lambda: {"xq_watchlist": cfg or {}})
    monkeypatch.setattr(notify, "send_document", lambda path, caption="", channel="market": sent.append((open(path, "rb").read(), caption, channel)))
    return sent


def _at(monkeypatch, y, m, d, hh, mm):
    monkeypatch.setattr(cli, "now_tw", lambda: datetime(y, m, d, hh, mm, tzinfo=TW_TZ))


def _args(**kw):
    import argparse
    return argparse.Namespace(**{"auto": False, "now": False, **kw})


def test_premarket_sends_once_per_weekday_between_0730_and_0915(monkeypatch, tmp_path):
    sent = _setup_pre(monkeypatch, tmp_path)
    _at(monkeypatch, 2026, 12, 2, 7, 29)                      # 週三 07:29：還沒到
    cli.cmd_xq(_args(auto=True))
    assert sent == []
    _at(monkeypatch, 2026, 12, 2, 7, 32)
    cli.cmd_xq(_args(auto=True))
    assert len(sent) == 1 and sent[0][0] == b"5283.TW\r\n2413.TW\r\n2330.TW\r\n" and sent[0][2] == "picks"
    assert "盤前版" in sent[0][1] and "12-01" in sent[0][1] and "3 檔" in sent[0][1]
    cli.cmd_xq(_args(auto=True))                              # 同一天第二次：不再送
    assert len(sent) == 1
    _at(monkeypatch, 2026, 12, 3, 9, 15)                      # 隔天 09:15：已經是盤中版的時間
    cli.cmd_xq(_args(auto=True))
    assert len(sent) == 1
    _at(monkeypatch, 2026, 12, 3, 8, 55)                      # 隔天 08:55：送（用同一份報告，還沒超過 4 天）
    cli.cmd_xq(_args(auto=True))
    assert len(sent) == 2


def test_premarket_skips_weekends_switches_and_requires_auto(monkeypatch, tmp_path):
    sent = _setup_pre(monkeypatch, tmp_path)
    _at(monkeypatch, 2026, 12, 5, 8, 55)                      # 週六
    cli.cmd_xq(_args(auto=True))
    _at(monkeypatch, 2026, 12, 2, 8, 55)
    cli.cmd_xq(_args())                                       # 沒有 --auto 也沒有 --now：什麼都不做
    assert sent == []
    for cfg in ({"enabled": False}, {"premarket": False}):
        sent = _setup_pre(monkeypatch, tmp_path, cfg)
        cli.cmd_xq(_args(auto=True))
        assert sent == []
    sent = _setup_pre(monkeypatch, tmp_path, {"premarket_time": "09:00"})      # 自訂時間：08:55 還沒到
    cli.cmd_xq(_args(auto=True))
    assert sent == []


def test_premarket_skips_stale_or_missing_reports_and_does_not_retry_all_morning(monkeypatch, tmp_path):
    sent = _setup_pre(monkeypatch, tmp_path, report=REPORT.replace("2026-12-01", "2026-11-20"))
    _at(monkeypatch, 2026, 12, 2, 8, 52)
    cli.cmd_xq(_args(auto=True))
    assert sent == []
    assert (tmp_path / "state" / "xq" / "slots.json").exists()               # 今天標記為處理過，不會每 2 分鐘再試
    cli.cmd_xq(_args(auto=True))
    assert sent == []


def test_premarket_now_ignores_time_and_does_not_mark(monkeypatch, tmp_path):
    sent = _setup_pre(monkeypatch, tmp_path)
    _at(monkeypatch, 2026, 12, 5, 20, 0)                      # 週六晚上也能手動送（報告 12/01，距今 4 天，還不算太舊）
    cli.cmd_xq(_args(now=True))
    assert len(sent) == 1
    assert not (tmp_path / "state" / "xq" / "slots.json").exists()


def test_premarket_uses_otc_suffix_with_listings(monkeypatch, tmp_path):
    sent = _setup_pre(monkeypatch, tmp_path, {"otc_suffix": ".TWO"})
    monkeypatch.setattr(cli, "_listings", lambda: {"5283": {"market": "otc"}, "2413": {"market": "tse"}})
    _at(monkeypatch, 2026, 12, 2, 8, 52)
    cli.cmd_xq(_args(auto=True))
    assert sent[0][0] == b"5283.TWO\r\n2413.TW\r\n2330.TW\r\n"


def test_xq_command_is_wired_into_the_watch_loop_and_parser(monkeypatch):
    from pathlib import Path
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "watch.yml").read_text(encoding="utf-8")
    assert "python -m market_intel xq --auto" in wf
    got = []
    monkeypatch.setattr(cli, "cmd_xq", lambda a: got.append(a))
    cli.main(["xq", "--auto"])
    assert got and got[0].auto is True and got[0].now is False


# ---------- 隔天風險警示（2026-12-03 使用者：早上抓 6908 結果跌停）----------

REPORT_WARN = """# 盤後情報 2026-12-02

## 0. 今日強勢標的

| 代號 | 名稱 | 漲跌% | 分數 | 近5日% | 警示 |
|---|---|---|---|---|---|
| 6908 | 宏碁遊戲-創 | 9.85 | 12.0 | 34.4 | 近5日+34% |
| 2330 | 台積電 | 1.3 | 8.4 | 2.0 |  |

## 1. 台股族群資金流向
"""


def test_warn_note_caption_and_report_helpers():
    assert xq.warn_note({}, {}) == "" and xq.warn_note({"2330": ""}, {}) == ""
    note = xq.warn_note({"6908": "注意股、近5日+34%", "2330": ""}, {"6908": "宏碁遊戲-創"})
    assert note == "⚠ 其中有隔天風險警示（只標示、沒有排除）：6908 宏碁遊戲-創（注意股、近5日+34%）"
    assert xq.warn_note({"6908": "注意股"}) == "⚠ 其中有隔天風險警示（只標示、沒有排除）：6908（注意股）"
    assert note in xq.caption("x", 3, note=note) and "⚠" not in xq.caption("x", 3)
    assert xq.report_names(REPORT_WARN) == {"6908": "宏碁遊戲-創", "2330": "台積電"}
    assert xq.report_warnings(REPORT_WARN, ["6908", "2330"]) == {"6908": "近5日+34%"}
    assert xq.report_warnings(REPORT_WARN, ["2330"]) == {} and xq.report_warnings(REPORT, ["5283", "2413"]) == {}      # 舊報告沒有警示欄


def test_cli_xq_caption_lists_flagged_picks_without_dropping_them(monkeypatch, tmp_path):
    sent = _setup_cli(monkeypatch, tmp_path, {"top": 5})
    df = _picks(["6908", "2330"])
    df["警示"] = ["注意股、近5日+34%", ""]
    cli._send_xq_watchlist(df, "12/02 盤後", "t", "after_close")
    body, caption, _ = sent[0]
    assert body == b"6908.TW\r\n2330.TW\r\n" and "6908 股6908（注意股、近5日+34%）" in caption and "2330（" not in caption
    clean = _setup_cli(monkeypatch, tmp_path, {"top": 5})
    cli._send_xq_watchlist(_picks(["2330"]), "x", "u", "after_close")                      # 沒有警示欄（舊資料）：說明不多一行
    assert "⚠" not in clean[0][1]


def test_premarket_caption_adds_fresh_attention_notice_and_the_evening_flag(monkeypatch, tmp_path):
    sent = _setup_pre(monkeypatch, tmp_path, report=REPORT_WARN)
    monkeypatch.setattr(cli.tw_daily, "load_alerts", lambda: {"6908": ["注意股"], "2330": []})      # 注意股公告是盤後才出來的：盤前這一份才補得上
    _at(monkeypatch, 2026, 12, 3, 7, 32)
    cli.cmd_xq(_args(auto=True))
    body, caption, channel = sent[0]
    assert body == b"6908.TW\r\n2330.TW\r\n" and channel == "picks"                         # 有警示也不排除
    assert "⚠ 其中有隔天風險警示（只標示、沒有排除）：6908 宏碁遊戲-創（注意股、近5日+34%）" in caption and "2330（" not in caption


# ---------- XQ 策略雷達的題材清單（python -m market_intel xq-themes）----------

def test_theme_codes_dedupes_keeps_order_and_skips_etfs_and_bad_codes():
    themes = {"甲": ["2330", "2317", "0050", "ABCD", " 3711 "], "乙": ["2317", 2454, None, "00981A"], "丙": []}
    assert xq.theme_codes(themes) == ["2330", "2317", "3711", "2454"]
    assert xq.theme_codes({}) == [] and xq.theme_codes(None) == []


def test_xq_themes_command_writes_core_and_research_lists(monkeypatch, tmp_path):
    import argparse
    sent = []
    monkeypatch.setattr(config, "settings", lambda: {"xq_watchlist": {"suffix": ".TW"}})
    monkeypatch.setattr(config, "load", lambda name: {"tw": {"甲": ["2330", "2317"], "乙": ["2330", "2454"]}} if name == "themes" else {})
    monkeypatch.setattr(config, "themes", lambda: {"tw": {"甲": ["2330", "2317"], "研究:丙": ["6908", "2330"]}})
    monkeypatch.setattr(notify, "send_document", lambda path, caption="", channel="market": sent.append((open(path, "rb").read(), caption, channel)))
    cli.cmd_xq_themes(argparse.Namespace(research=False, out=str(tmp_path), push=False))
    assert (tmp_path / "xq_themes_core.csv").read_bytes() == b"2330.TW\r\n2317.TW\r\n2454.TW\r\n" and not (tmp_path / "xq_themes_with_research.csv").exists() and sent == []
    cli.cmd_xq_themes(argparse.Namespace(research=True, out=str(tmp_path), push=True))
    assert (tmp_path / "xq_themes_with_research.csv").read_bytes() == b"2330.TW\r\n2317.TW\r\n6908.TW\r\n"
    assert [s[2] for s in sent] == ["picks", "picks"] and "核心" in sent[0][1] and "3 檔" in sent[0][1] and "含研究庫題材" in sent[1][1]
