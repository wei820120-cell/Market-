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


def test_real_settings_enable_the_feature_with_documented_defaults():
    cfg = config.settings()["xq_watchlist"]
    assert cfg["enabled"] is True and cfg["after_close"] is True and cfg["first_intraday"] is True
    assert cfg["top"] == xq.DEFAULT_TOP and cfg["suffix"] == xq.DEFAULT_SUFFIX and cfg["otc_suffix"] is None
