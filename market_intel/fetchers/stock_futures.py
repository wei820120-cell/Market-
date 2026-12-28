"""股票期貨標的清單：每檔股票有沒有「股票期貨」、「小型股票期貨」、有沒有夜盤，以及契約代碼。

來源：
1. 期交所網站「股票期貨、選擇權商品標的」頁面 https://www.taifex.com.tw/cht/2/stockLists
   每列有商品代碼（如 CD → 期貨 CDF）、證券代號、是否為股票期貨標的、每口股數、盤後交易時段。
   每口 2,000 股＝一般股票期貨、100 股＝小型股票期貨（ETF：10,000／1,000 單位）。
2. 網頁抓不到時（2026-12-25 中午到 12/28 上午雲端回 403，之後又抓得到），改用期交所官方 OpenAPI：
   /SSFLists 列出每個契約（有小型契約的股票有兩列：一般＋小型，但列裡沒標哪個是小型）；
   /SingleStockFuturesMargining、/SingleStockFuturesETFMargining（保證金表）每個契約有中文簡稱，
   小型契約叫「小型台積電期貨」、一般叫「台積電期貨」，用這個名稱把兩列分開。沒有夜盤資訊（夜盤欄位只有網頁來源有）。
   （2026-12-28 前的備援只認 /SSFLists、同一股票兩列時後面那列蓋掉前面：小型契約代碼被寫進一般契約欄位、小型資訊也沒了。）
每天快取一次（備援沒抓全就不快取，下一輪再試）。
"""
from __future__ import annotations

import html
import json
import logging
import re

from .. import net
from ..utils import CACHE_DIR, now_tw, pick_contains

log = logging.getLogger(__name__)

TAIFEX_SWAGGER = "https://openapi.taifex.com.tw/swagger.json"
TAIFEX_OPENAPI = "https://openapi.taifex.com.tw/v1"
STOCK_LISTS_URL = "https://www.taifex.com.tw/cht/2/stockLists"
MARGIN_PATHS = ("/SingleStockFuturesMargining", "/SingleStockFuturesETFMargining")   # 保證金表（個股／ETF）：有每個契約的中文簡稱
CACHE = CACHE_DIR / "stock_futures_v3.json"     # v3：換了備援的解析；舊的 v2 快取裡有被寫錯的資料，不沿用


def find_openapi_path(swagger: dict) -> str | None:
    for path, ops in (swagger.get("paths") or {}).items():
        op = (ops or {}).get("get") or {}
        text = f"{op.get('summary', '')} {op.get('description', '')}"
        if "股票期貨" in text and "標的" in text:
            return path
    return None


MINI_SHARES = {100, 1000}  # 小型個股期貨 100 股、小型 ETF 期貨 1,000 單位


MINI_NAME = "小型"   # 保證金表裡小型契約的中文簡稱開頭：「小型台積電期貨」、「小型元大台灣50ETF期貨」


def parse_margin_names(rows: list[dict]) -> dict[str, str]:
    """OpenAPI 保證金表（/SingleStockFuturesMargining、/SingleStockFuturesETFMargining）：{契約代碼: 契約中文簡稱}，
    例如 {"CDF": "台積電期貨", "QFF": "小型台積電期貨"}。"""
    out: dict[str, str] = {}
    for r in rows:
        fut = str(r.get("Contract") or "").strip()
        name = str(r.get("ContractName") or "").strip()
        if re.fullmatch(r"[A-Z0-9]{2,4}", fut) and name:
            out[fut] = name
    return out


def parse_openapi_rows(rows: list[dict], names: dict[str, str] | None = None) -> dict[str, dict]:
    """OpenAPI /SSFLists：每個契約一列 {"Contract": "CDF", "StockCode": "2330", ...}。有小型契約的股票有兩列（一般＋小型），
    列裡沒標哪個是小型，用 names（parse_margin_names 的結果）分：名稱以「小型」開頭＝小型契約，否則是一般契約。
    名稱查不到的契約：只有一個契約的股票當一般；有兩個以上又分不出來就只拿第一個當一般、小型留空
    （寧可少一個小型，也不把小型契約代碼寫進一般契約欄位——以前後面那列蓋掉前面，台積電的一般契約就變成小型的 QFF）。"""
    names = names or {}
    contracts: dict[str, list[str]] = {}
    for r in rows:
        code = str(r.get("StockCode") or pick_contains(r, "證券代號") or "").strip()
        fut = str(r.get("Contract") or pick_contains(r, "代碼") or "").strip()
        if re.fullmatch(r"\d{4,6}[A-Z]?", code) and re.fullmatch(r"[A-Z0-9]{2,4}", fut):
            lst = contracts.setdefault(code, [])
            if fut not in lst:
                lst.append(fut)
    out: dict[str, dict] = {}
    unsure: list[str] = []
    for code, futs in contracts.items():
        info = {"std": None, "mini": None, "night": False}
        unknown = []
        for fut in futs:
            name = names.get(fut)
            if name is None:
                unknown.append(fut)
            elif name.startswith(MINI_NAME):
                info["mini"] = info["mini"] or fut
            else:
                info["std"] = info["std"] or fut
        if unknown and not info["std"]:
            info["std"] = unknown.pop(0)      # 另一個（若有）已確定是小型，剩下這個就是一般；都查不到就拿第一個
        if unknown:
            unsure.append(code)               # 還有契約分不出來：不用它（小型留空）
        out[code] = info
    if unsure:
        log.warning("股票期貨 %d 檔有兩個以上契約、卻查不到契約名稱，分不出一般／小型：%s%s", len(unsure),
                    "、".join(unsure[:8]), "…" if len(unsure) > 8 else "")
    return out


def _cells(row_html: str) -> list[str]:
    return [re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", c)))
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row_html, flags=re.S | re.I)]


def parse_stock_lists_html(text: str) -> dict[str, dict]:
    """解析期交所標的頁：回傳 {證券代號: {"std": 一般股期代碼, "mini": 小型股期代碼, "night": 是否有夜盤}}。"""
    out: dict[str, dict] = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S | re.I):
        cells = _cells(row)
        if len(cells) < 4 or not re.fullmatch(r"[A-Z0-9]{2,3}", cells[0]):
            continue
        stock = next((c for c in cells[1:4] if re.fullmatch(r"\d{4,6}[A-Z]?", c)), None)
        if not stock or not any("是股票期貨標的" in c for c in cells):
            continue
        shares = next((int(c.replace(",", "")) for c in cells[4:] if re.fullmatch(r"\d{1,3}(,\d{3})*", c)), None)
        night = any(re.search(r"\d{1,2}:\d{2}~次日", c) for c in cells)
        info = out.setdefault(stock, {"std": None, "mini": None, "night": False})
        fut = cells[0] + "F"
        if shares in MINI_SHARES:
            info["mini"] = fut
        else:
            info["std"] = fut
        info["night"] = info["night"] or night
    return out


def label(info: dict | None) -> str:
    """表格／推播用文字，例如「CDF／小型QFF／夜盤」，沒有股票期貨回傳「無」。"""
    if not info or not (info.get("std") or info.get("mini")):
        return "無"
    parts = []
    if info.get("std"):
        parts.append(info["std"])
    if info.get("mini"):
        parts.append(f"小型{info['mini']}")
    if info.get("night"):
        parts.append("夜盤")
    return "／".join(parts)


def raw_samples() -> dict:
    """資料檢查用：回傳期交所兩個來源的原始樣本（欄位名稱、前幾列）。"""
    out: dict = {}
    try:
        sw = net.get_json(TAIFEX_SWAGGER)
        path = find_openapi_path(sw)
        out["openapi_path"] = path
        out["openapi_candidates"] = [p for p, ops in (sw.get("paths") or {}).items()
                                     if "股票" in str(((ops or {}).get("get") or {}).get("summary", ""))]
        if path:
            rows = net.get_json(f"{TAIFEX_OPENAPI}{path}")
            out["openapi_count"] = len(rows) if isinstance(rows, list) else None
            out["openapi_rows"] = rows[:5] if isinstance(rows, list) else rows
    except Exception as e:  # noqa: BLE001
        out["openapi_error"] = str(e)
    try:
        text = net.get(STOCK_LISTS_URL).text
        out["html_length"] = len(text)
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S | re.I)
        out["html_rows"] = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", r))[:300] for r in rows[:8]]
    except Exception as e:  # noqa: BLE001
        out["html_error"] = str(e)
    return out


def _read_cache() -> dict:
    try:
        cached = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cached if isinstance(cached, dict) else {}


def _openapi_rows(path: str) -> list[dict]:
    rows = net.get_json(f"{TAIFEX_OPENAPI}{path}")
    if not isinstance(rows, list):
        raise ValueError(f"{path} 回傳的不是清單")
    return [r for r in rows if isinstance(r, dict)]


def _load_openapi() -> tuple[dict[str, dict], bool]:
    """期交所官方 OpenAPI：/SSFLists（每個契約一列）＋保證金表的契約中文簡稱（分一般／小型）。回傳（清單, 有沒有抓全）；
    保證金表抓不到＝沒抓全：還是回傳保守的清單（有兩個契約的股票只留第一個當一般契約），但不快取，下一輪再試。"""
    try:
        path = find_openapi_path(net.get_json(TAIFEX_SWAGGER)) or "/SSFLists"
        rows = _openapi_rows(path)
    except Exception as e:  # noqa: BLE001
        log.warning("股票期貨標的清單抓取失敗：%s", e)
        return {}, False
    names: dict[str, str] = {}
    failed = []
    for p in MARGIN_PATHS:
        try:
            names.update(parse_margin_names(_openapi_rows(p)))
        except Exception as e:  # noqa: BLE001
            failed.append(p)
            log.warning("保證金表 %s 抓取失敗（用它的契約名稱分一般／小型）：%s", p, e)
    data = parse_openapi_rows(rows, names)
    log.info("股票期貨標的（OpenAPI %s＋保證金表的契約名稱）：%d 檔，其中 %d 檔有小型股票期貨%s", path, len(data),
             sum(1 for v in data.values() if v.get("mini")), "" if not failed else "（保證金表沒抓全，小型資訊不完整）")
    return data, not failed


def _warn_if_no_mini(data: dict[str, dict]) -> None:
    """清單有一百檔以上卻一檔小型契約都沒有（正常時約五分之一有）＝資料多半不對，記一筆警告（決策包也會帶說明）。"""
    if len(data) >= 100 and not any(v.get("mini") for v in data.values()):
        log.warning("股票期貨清單 %d 檔裡一檔小型契約都沒有（正常時約五分之一有）：口數會用一般契約（2,000 股）算，候選會偏少", len(data))


def load_stock_futures() -> dict[str, dict]:
    """回傳 {股票代號: {"std": 一般股期代碼, "mini": 小型股期代碼, "night": 是否有夜盤}}。
    先試期交所網頁（有夜盤資訊）；抓不到（雲端 2026-12-25 起回 403）就用官方 OpenAPI。每天快取一次。"""
    today = now_tw().strftime("%Y-%m-%d")
    cached = _read_cache()
    if cached.get("date") == today and cached.get("data"):
        return cached["data"]
    data: dict[str, dict] = {}
    complete = True
    try:
        data = parse_stock_lists_html(net.get(STOCK_LISTS_URL).text)
        n_mini = sum(1 for v in data.values() if v.get("mini"))
        log.info("股票期貨標的（期交所網頁）：%d 檔，其中 %d 檔有小型股票期貨", len(data), n_mini)
    except Exception as e:  # noqa: BLE001
        log.warning("期交所股票期貨標的網頁抓取失敗：%s", e)
    if not data:
        data, complete = _load_openapi()
    if data and complete:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps({"date": today, "data": data}, ensure_ascii=False), encoding="utf-8")
    elif cached.get("data"):      # 這次沒抓到或沒抓全：沿用最近一次完整抓到的（可能是前幾天的），比半套的準
        log.warning("股票期貨清單這次沒抓到或沒抓全，沿用 %s 存的", cached.get("date"))
        data = cached["data"]
    if not data:
        log.warning("沒有股票期貨清單，強勢標的的「股票期貨」欄會顯示「未知」")
    else:
        _warn_if_no_mini(data)
    return data
