"""股票期貨標的清單的備援（fetchers/stock_futures.py）：期交所網頁在雲端回 403 時改用官方 OpenAPI。

2026-12-25～28 的事故：備援只認 /SSFLists，有小型契約的股票在那裡有兩列（一般＋小型、列裡沒標哪個是小型），
後面那列蓋掉前面——小型契約代碼被寫進一般契約欄位（台積電 CDF → QFF），小型資訊也沒了；口數改用 2,000 股算，
技嘉等被擋下、候選偏少，而且沒有任何錯誤訊息。修法：用保證金表的契約中文簡稱（「小型台積電期貨」）把兩列分開。
樣本列是 2026-12-28 在雲端讀官方 OpenAPI 時印出來的真實資料（欄位名稱、契約代碼、中文簡稱原樣；只有南電的一般契約簡稱沒看到，
測試裡刻意不放，用來驗「只知道小型那個」的情形）。網路與快取全換成假的，不連線。"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import requests

from test_trade_ai import NOW, ai_on, make_inp  # noqa: F401  ai_on 是 fixture

from market_intel import cli
from market_intel.fetchers import stock_futures as sf
from market_intel.trade import ai_judge

TZ = ZoneInfo("Asia/Taipei")
TODAY = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)


def ssf(code: str, name: str, fut: str, typ: str = "上市普通股標的證券") -> dict:
    return {"Contract": fut, "UnderlyingStock": f"{name}股份有限公司", "StockCode": code, "StockName": name, "Type": typ}


# /SSFLists（官方原樣的欄位：Contract、UnderlyingStock、StockCode、StockName、Type）。有小型契約的有兩列：一般在前、小型在後
SSF_ROWS = [
    ssf("2330", "台積電", "CDF"), ssf("2330", "台積電", "QFF"),
    ssf("2376", "技嘉", "GHF"), ssf("2376", "技嘉", "SLF"),
    ssf("8046", "南電", "LYF"), ssf("8046", "南電", "QSF"),
    ssf("2883", "凱基金", "LRF"), ssf("9904", "寶成", "KLF"),
    ssf("0050", "元大台灣50ETF", "NYF", "上市ETF標的證券"), ssf("0050", "元大台灣50ETF", "SRF", "上市ETF標的證券"),
    ssf("00679B", "元大美債20年ETF", "RZF", ""),
]


def margin(code: str, fut: str, name: str) -> dict:
    return {"Contract": fut, "UnderlyingSecurityCode": code, "ContractName": name, "GroupLevel": "級距1", "Date": "20261224"}


# /SingleStockFuturesMargining（個股）、/SingleStockFuturesETFMargining（ETF）：每個契約的中文簡稱，小型的開頭是「小型」
STOCK_MARGIN = [
    margin("2330", "CDF", "台積電期貨"), margin("2330", "QFF", "小型台積電期貨"),
    margin("2376", "GHF", "技嘉期貨"), margin("2376", "SLF", "小型技嘉期貨"),
    margin("8046", "QSF", "小型南電期貨"),
    margin("2883", "LRF", "凱基金期貨"), margin("9904", "KLF", "寶成期貨"),
]
ETF_MARGIN = [margin("0050", "NYF", "元大台灣50ETF期貨"), margin("0050", "SRF", "小型元大台灣50ETF期貨"),
              margin("00679B", "RZF", "元大美債20年ETF期貨")]
NAMES = sf.parse_margin_names(STOCK_MARGIN + ETF_MARGIN)

TRUTH = {   # 網頁時期（2026-12-24 之前）的對照：2330「CDF／小型QFF／夜盤」、2376 GHF／SLF、8046「LYF／小型QSF」（見 12/24 盤後報告）
    "2330": {"std": "CDF", "mini": "QFF", "night": False},
    "2376": {"std": "GHF", "mini": "SLF", "night": False},
    "8046": {"std": "LYF", "mini": "QSF", "night": False},
    "2883": {"std": "LRF", "mini": None, "night": False},
    "9904": {"std": "KLF", "mini": None, "night": False},
    "0050": {"std": "NYF", "mini": "SRF", "night": False},
    "00679B": {"std": "RZF", "mini": None, "night": False},
}


# ---------------------------------------------------------------- 解析

def test_margin_names_keep_only_well_formed_rows():
    rows = [margin("2330", "QFF", "小型台積電期貨"), {"Contract": "CDF"}, {"ContractName": "沒有代碼期貨"},
            {"Contract": "cdf", "ContractName": "小寫代碼"}, {"Contract": "ABCDE", "ContractName": "太長的代碼"},
            {"Contract": "ZZF", "ContractName": ""}, {"Contract": "YYF", "ContractName": None}, margin("2330", "CDF", " 台積電期貨 ")]
    assert sf.parse_margin_names(rows) == {"QFF": "小型台積電期貨", "CDF": "台積電期貨"}          # 沒名稱的不收（收了會被當成一般契約）


def test_names_tell_the_standard_and_the_mini_contract_apart():
    """台積電的一般契約是 CDF、小型是 QFF——以前備援讀出來的一般契約是 QFF。"""
    got = sf.parse_openapi_rows(SSF_ROWS, NAMES)
    assert got["2330"] == {"std": "CDF", "mini": "QFF", "night": False}
    assert got["2330"]["std"] != "QFF"
    assert got == TRUTH


def test_the_row_order_does_not_matter():
    """列的順序是期交所排的、沒有保證：小型排在前面也要分得對（以前是後面那列蓋掉前面）。"""
    assert sf.parse_openapi_rows(list(reversed(SSF_ROWS)), NAMES) == TRUTH
    mixed = SSF_ROWS[1::2] + SSF_ROWS[0::2]
    assert sf.parse_openapi_rows(mixed, NAMES) == TRUTH


def test_without_names_a_second_contract_never_lands_in_the_standard_slot(caplog):
    """保證金表抓不到：兩個契約的股票只留第一個當一般、小型留空（寧可少一個小型），並且記一筆警告；只有一個契約的照常是一般。"""
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.parse_openapi_rows(SSF_ROWS)
    assert got["2330"] == {"std": "CDF", "mini": None, "night": False}
    assert got["2883"]["std"] == "LRF" and got["9904"]["std"] == "KLF"
    assert all(v["mini"] is None for v in got.values())
    assert "4 檔有兩個以上契約、卻查不到契約名稱" in caplog.text and "2330" in caplog.text
    assert len({v["std"] for v in got.values()}) == len(got)         # 沒有哪個契約代碼同時出現在兩檔


def test_only_the_mini_name_known_still_finds_the_standard_contract(caplog):
    """南電：保證金表只有小型那個的名稱 → 小型是 QSF，剩下的 LYF 就是一般（用刪去法，不必警告）。"""
    names = {"QSF": "小型南電期貨"}
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.parse_openapi_rows([ssf("8046", "南電", "LYF"), ssf("8046", "南電", "QSF")], names)
    assert got["8046"] == {"std": "LYF", "mini": "QSF", "night": False}
    assert "分不出" not in caplog.text


def test_only_the_standard_name_known_leaves_the_mini_empty_and_warns(caplog):
    names = {"LYF": "南電期貨"}
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.parse_openapi_rows([ssf("8046", "南電", "LYF"), ssf("8046", "南電", "QSF")], names)
    assert got["8046"] == {"std": "LYF", "mini": None, "night": False}
    assert "1 檔有兩個以上契約、卻查不到契約名稱" in caplog.text


def test_the_same_contract_listed_twice_is_not_a_second_contract(caplog):
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.parse_openapi_rows([ssf("2883", "凱基金", "LRF"), ssf("2883", "凱基金", "LRF")])
    assert got == {"2883": {"std": "LRF", "mini": None, "night": False}}
    assert "分不出" not in caplog.text


def test_junk_and_duplicate_rows_are_skipped():
    rows = [ssf("2330", "台積電", "CDF"), ssf("2330", "台積電", "CDF"), ssf("2330", "台積電", "QFF"),
            {"Contract": "XXF", "StockCode": "ABC", "StockName": "不是股票代號"}, {"StockCode": "2317"}, {"Contract": "DHF"}]
    got = sf.parse_openapi_rows(rows, NAMES)
    assert got == {"2330": {"std": "CDF", "mini": "QFF", "night": False}}


# ---------------------------------------------------------------- 載入（網頁 → OpenAPI → 快取）

HTML_OK = ("<table><tr><td>CD</td><td>台灣積體電路製造股份有限公司</td><td>2330</td><td>台積電</td><td>是股票期貨標的</td>"
           "<td>2,000</td><td>17:25~次日05:00</td></tr>"
           "<tr><td>QF</td><td>台灣積體電路製造股份有限公司</td><td>2330</td><td>台積電</td><td>是股票期貨標的</td><td>100</td><td>-</td></tr></table>")
SWAGGER = {"paths": {"/SSFLists": {"get": {"summary": "股票期貨交易標的", "description": "股票期貨交易標的"}}}}


class Net:
    """假的 market_intel.net：html＝None 就回 403（雲端 12/25 起的樣子）；fail＝這些路徑丟連線錯誤。"""

    def __init__(self, monkeypatch, tmp_path, html=None, ssf_rows=None, fail=(), now=TODAY, stock_margin=None):
        self.calls: list[str] = []
        self.html, self.fail = html, set(fail)
        self.ssf_rows = SSF_ROWS if ssf_rows is None else ssf_rows
        self.stock_margin = STOCK_MARGIN if stock_margin is None else stock_margin
        monkeypatch.setattr(sf, "CACHE", tmp_path / sf.CACHE.name)
        monkeypatch.setattr(sf, "now_tw", lambda: now)
        monkeypatch.setattr(sf.net, "get", self.get)
        monkeypatch.setattr(sf.net, "get_json", self.get_json)

    def get(self, url, **kw):
        self.calls.append(url)
        if self.html is None:
            raise requests.HTTPError(f"403 Client Error: Forbidden for url: {url}")
        return SimpleNamespace(text=self.html)

    def get_json(self, url, **kw):
        self.calls.append(url)
        path = url.split("/v1")[-1] if "/v1" in url else url.rsplit("/", 1)[-1]
        if path in self.fail or (path == "swagger.json" and "swagger" in self.fail):
            raise requests.ConnectionError(f"連不上 {url}")
        return {"swagger.json": SWAGGER, "/SSFLists": self.ssf_rows, "/SingleStockFuturesMargining": self.stock_margin,
                "/SingleStockFuturesETFMargining": ETF_MARGIN}[path]

    def hits(self, needle: str) -> int:
        return sum(needle in c for c in self.calls)


def test_a_blocked_page_falls_back_to_openapi_with_the_mini_contracts_intact(monkeypatch, tmp_path, caplog):
    net = Net(monkeypatch, tmp_path)
    with caplog.at_level(logging.INFO, logger=sf.log.name):
        got = sf.load_stock_futures()
    assert got == TRUTH
    assert "網頁抓取失敗：403" in caplog.text and "OpenAPI /SSFLists＋保證金表的契約名稱）：7 檔，其中 4 檔有小型股票期貨" in caplog.text
    assert sf.label(got["2330"]) == "CDF／小型QFF" and sf.label(got["2883"]) == "LRF"
    assert json.loads(sf.CACHE.read_text(encoding="utf-8")) == {"date": "2026-12-28", "data": TRUTH}
    before = len(net.calls)
    assert sf.load_stock_futures() == TRUTH and len(net.calls) == before          # 今天抓全了就用快取，不再連線


def test_the_page_is_used_when_it_works_and_openapi_is_left_alone(monkeypatch, tmp_path):
    net = Net(monkeypatch, tmp_path, html=HTML_OK)
    got = sf.load_stock_futures()
    assert got == {"2330": {"std": "CDF", "mini": "QFF", "night": True}}           # 網頁才有夜盤資訊
    assert net.hits("openapi.taifex.com.tw") == 0


def test_an_incomplete_fallback_is_returned_but_not_cached_so_the_next_round_retries(monkeypatch, tmp_path, caplog):
    net = Net(monkeypatch, tmp_path, fail={"/SingleStockFuturesETFMargining"})
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.load_stock_futures()
    assert got["2330"] == {"std": "CDF", "mini": "QFF", "night": False}             # 個股表抓到了：個股照樣分得對
    assert got["0050"] == {"std": "NYF", "mini": None, "night": False}              # ETF 表沒抓到：保守，只留一般
    assert "保證金表 /SingleStockFuturesETFMargining 抓取失敗" in caplog.text
    assert not sf.CACHE.exists()
    n = net.hits("/SSFLists")
    sf.load_stock_futures()
    assert net.hits("/SSFLists") == n + 1                                            # 沒存快取：下一輪重抓


def test_an_error_body_instead_of_a_list_counts_as_a_failed_fetch(monkeypatch, tmp_path, caplog):
    net = Net(monkeypatch, tmp_path)
    real_get_json = net.get_json
    monkeypatch.setattr(sf.net, "get_json", lambda url, **kw: ({"message": "Too Many Requests"} if url.endswith("/SingleStockFuturesMargining")
                                                              else real_get_json(url, **kw)))
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.load_stock_futures()
    assert "保證金表 /SingleStockFuturesMargining 抓取失敗" in caplog.text and "回傳的不是清單" in caplog.text
    assert got["2330"] == {"std": "CDF", "mini": None, "night": False} and not sf.CACHE.exists()   # 沒抓全：保守，不存快取


def test_an_incomplete_fallback_prefers_an_older_complete_cache(monkeypatch, tmp_path, caplog):
    Net(monkeypatch, tmp_path, fail={"/SingleStockFuturesMargining", "/SingleStockFuturesETFMargining"})
    sf.CACHE.write_text(json.dumps({"date": "2026-12-24", "data": TRUTH}, ensure_ascii=False), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        assert sf.load_stock_futures() == TRUTH                                       # 昨天以前完整抓到的，比今天半套的準
    assert "沿用 2026-12-24 存的" in caplog.text
    assert json.loads(sf.CACHE.read_text(encoding="utf-8"))["date"] == "2026-12-24"   # 舊快取不被半套的蓋掉


def test_everything_failing_gives_an_empty_list_or_the_last_good_cache(monkeypatch, tmp_path, caplog):
    Net(monkeypatch, tmp_path, fail={"swagger.json"})
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        assert sf.load_stock_futures() == {}
    assert "股票期貨標的清單抓取失敗" in caplog.text and "沒有股票期貨清單" in caplog.text
    sf.CACHE.write_text(json.dumps({"date": "2026-12-20", "data": TRUTH}, ensure_ascii=False), encoding="utf-8")
    assert sf.load_stock_futures() == TRUTH


def test_yesterdays_cache_is_replaced_by_a_fresh_complete_fetch(monkeypatch, tmp_path):
    Net(monkeypatch, tmp_path)
    sf.CACHE.write_text(json.dumps({"date": "2026-12-24", "data": {"1101": {"std": "DFF", "mini": None, "night": False}}}), encoding="utf-8")
    assert sf.load_stock_futures() == TRUTH
    assert json.loads(sf.CACHE.read_text(encoding="utf-8"))["date"] == "2026-12-28"


def test_the_polluted_v2_cache_is_not_used_and_a_broken_cache_file_is_ignored(monkeypatch, tmp_path):
    """舊版備援存下來的 stock_futures_v2.json（小型代碼在一般欄位）換了檔名就不會再被讀到；快取檔壞了也不當機。"""
    Net(monkeypatch, tmp_path)
    assert sf.CACHE.name == "stock_futures_v3.json"
    old = tmp_path / "stock_futures_v2.json"
    old.write_text(json.dumps({"date": "2026-12-28", "data": {"2330": {"std": "QFF", "mini": None, "night": False}}}), encoding="utf-8")
    assert sf.load_stock_futures()["2330"]["std"] == "CDF"
    sf.CACHE.write_text("{壞掉的 json", encoding="utf-8")
    assert sf.load_stock_futures()["2330"] == TRUTH["2330"]


def test_a_list_without_any_mini_contract_is_called_out(monkeypatch, tmp_path, caplog):
    rows = [ssf(f"{3000 + i}", f"股{i}", f"{chr(65 + i // 26)}{chr(65 + i % 26)}F") for i in range(120)]
    Net(monkeypatch, tmp_path, ssf_rows=rows)
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.load_stock_futures()
    assert len(got) == 120 and "120 檔裡一檔小型契約都沒有" in caplog.text
    assert not any(v["mini"] for v in got.values())


@pytest.mark.parametrize("n, with_mini, warns", [(99, False, False), (100, False, True), (100, True, False)])
def test_the_no_mini_warning_needs_a_big_list_without_any_mini(monkeypatch, tmp_path, caplog, n, with_mini, warns):
    rows = [ssf(f"{3000 + i}", f"股{i}", f"{chr(65 + i // 26)}{chr(65 + i % 26)}F") for i in range(n)]
    margin_rows = None
    if with_mini:                      # 第一檔多一個小型契約（保證金表裡叫「小型股0期貨」）
        rows.append(ssf("3000", "股0", "ZZF"))
        margin_rows = [margin("3000", "ZZF", "小型股0期貨")]
    Net(monkeypatch, tmp_path, ssf_rows=rows, stock_margin=margin_rows)
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        got = sf.load_stock_futures()
    assert len(got) == n and bool(got["3000"]["mini"]) is with_mini
    assert ("一檔小型契約都沒有" in caplog.text) is warns


def test_a_normal_list_does_not_trigger_the_no_mini_warning(monkeypatch, tmp_path, caplog):
    Net(monkeypatch, tmp_path)
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        sf.load_stock_futures()
    assert "一檔小型契約都沒有" not in caplog.text


# ---------------------------------------------------------------- 決策包的說明（futures_note）

def _futures(n: int, mini: int = 0) -> dict:
    return {f"{3000 + i}": {"std": "AAF", "mini": "AAM" if i < mini else None} for i in range(n)}


def test_futures_note_fires_only_for_a_big_list_with_no_mini_at_all():
    assert ai_judge.futures_note({}) == ""
    assert ai_judge.futures_note(_futures(99)) == ""                       # 太少：測試用的小宇宙、或根本沒抓到清單，不當成這個問題
    note = ai_judge.futures_note(_futures(100))
    assert "沒有任何小型契約" in note and "2,000 股" in note and "blocked" in note and "不是行情" in note
    assert ai_judge.futures_note(_futures(100, mini=1)) == ""              # 有一檔小型就算正常
    assert ai_judge.futures_note(_futures(274, mini=53)) == ""


def test_the_note_goes_into_the_packet_only_when_there_is_one(ai_on):
    assert "futures_note" not in ai_judge.build_packet("pre", NOW, make_inp())
    assert ai_judge.build_packet("pre", NOW, make_inp(futures_note="清單缺小型"))["futures_note"] == "清單缺小型"


def test_the_slot_packet_carries_the_note_when_the_list_has_no_mini(ai_on, monkeypatch):
    from test_ai_heal import CODES, wire
    wire(monkeypatch)
    ok = cli._ai_slot_packet("pre", NOW)
    assert "futures_note" not in ok                                        # wire 的小宇宙每檔都有小型
    broken = {**{c: {"std": "AAF", "mini": None} for c in CODES}, **{f"9{i:03d}": {"std": "ZZF", "mini": None} for i in range(50)}}
    monkeypatch.setattr(cli.stock_futures, "load_stock_futures", lambda: broken)
    pk = cli._ai_slot_packet("pre", NOW)
    assert pk["futures_note"] == ai_judge.futures_note(broken) and "沒有任何小型契約" in pk["futures_note"]
    saved = json.loads((ai_judge.PACKET_DIR / "latest.json").read_text(encoding="utf-8"))
    assert saved["futures_note"] == pk["futures_note"]                     # 存下來的決策包也有，Claude 讀的是這份


def test_the_runbook_explains_the_packet_field():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "knowledge" / "trade_ai" / "RUNBOOK.md").read_text(encoding="utf-8")
    assert "**`futures_note`（有才有）**" in text and "不是行情" in text and "heal／futures_note／bars_fixed／bars_note(有才有，見下)" in text


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    """這個檔的測試不該碰到真的網路：萬一漏換，直接失敗。"""
    def boom(*a, **k):
        raise AssertionError("測試不該連網")
    monkeypatch.setattr(requests.Session, "request", boom)
