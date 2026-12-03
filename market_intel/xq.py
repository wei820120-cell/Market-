"""XQ 全球贏家「自選股」匯入檔：把選股組的強勢標的做成 CSV，早上在 XQ 匯入就能直接觀察。

XQ 沒有讓外部程式寫入自選股的介面，所以做法是每天產生一份匯入檔、由選股機器人傳到手機／電腦，
再到 XQ 的「自選股 → 修改商品 → 匯入（綠色箭頭）」選這個檔（步驟出自 CMoney 2023-11 的教學筆記，目前只有這一個來源）。
檔案格式照那篇教學：單欄 CSV、沒有標題列、每行一檔「代號.TW」。

代號後綴：XQ 官方論壇有一則回覆（搜尋結果摘要，沒能開原頁核對）寫上市、上櫃商品都是 .TW、興櫃是 .TE，
2026-12-01 使用者實測：匯入含昇達科（3491）、穩懋（3105）等上櫃股的檔案，截圖裡名稱都正常顯示。
所以預設全部用 .TW；萬一有檔匯入後找不到商品，才用 settings.yaml 的 xq_watchlist.otc_suffix 另外指定。

匯入是「加入」：2026-12-01 使用者實測（匯入到原本就有股票的「看盤重點」清單），清單原有、檔案裡沒有的商品都還在，
檔案裡已經在清單的（例如台積電）看起來沒有重複加。所以每天匯入會一直累積，昨天的標的不會自己消失；
想每天只看當天的標的，請用專用清單、匯入前先把它清空。
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

DEFAULT_SUFFIX = ".TW"
DEFAULT_TOP = 10
_CODE = re.compile(r"[0-9]{4,6}[A-Z]?")   # 4 位數股票、5 位數 ETF、含字母的 ETF（例如 00981A）；其他一律略過


def symbol(code, suffix: str = DEFAULT_SUFFIX, otc_suffix: str | None = None, market: str | None = None) -> str | None:
    """「2330」→「2330.TW」；不像股票代號的回傳 None。上櫃股（market＝"otc"）可以另外指定後綴（otc_suffix）。"""
    c = str(code).strip().upper()
    if not _CODE.fullmatch(c):
        return None
    return c + (otc_suffix if market == "otc" and otc_suffix else suffix)


def codes_from_picks(df, top: int = DEFAULT_TOP) -> list[str]:
    """選股清單（DataFrame、欄位「代號」，已依分數排序）取前 top 檔；去掉重複、不是股票代號的。"""
    if df is None or getattr(df, "empty", True) or "代號" not in df:
        return []
    limit = max(0, int(top))
    out: list[str] = []
    for c in df["代號"].tolist():
        if len(out) >= limit:
            break
        c = str(c).strip().upper()
        if _CODE.fullmatch(c) and c not in out:
            out.append(c)
    return out


def theme_codes(themes: dict) -> list[str]:
    """題材（族群→成分股）→ 去重、保留第一次出現的順序的 4 碼股票代號（ETF 與壞代號略過）；給 XQ 策略雷達當監控範圍用。"""
    out: list[str] = []
    for codes in (themes or {}).values():
        for c in codes or []:
            c = str(c).strip().upper()
            if re.fullmatch(r"[0-9]{4}", c) and not c.startswith("0") and c not in out:
                out.append(c)
    return out


def codes_from_report(text: str, top: int = DEFAULT_TOP) -> list[str]:
    """盤後報告（reports/latest.md）「## 0. 今日強勢標的」表格裡的代號（表格已依分數排序）；離開第 0 節就停。"""
    out: list[str] = []
    in_section = False
    limit = max(0, int(top))
    for line in text.splitlines():
        if line.startswith("## "):
            if in_section:
                break
            in_section = line.startswith("## 0.")
            continue
        if not in_section or not line.startswith("|") or len(out) >= limit:
            continue
        first = line.strip().strip("|").split("|")[0].strip().upper()
        if _CODE.fullmatch(first) and first not in out:
            out.append(first)
    return out


def report_date(text: str) -> str | None:
    """報告標題「# 盤後情報 2026-12-01」的日期；找不到回傳 None。"""
    m = re.search(r"^# 盤後情報 (\d{4}-\d{2}-\d{2})", text, re.M)
    return m.group(1) if m else None


def watchlist_text(codes: Iterable[str], suffix: str = DEFAULT_SUFFIX, otc_suffix: str | None = None,
                   listings: dict | None = None) -> str:
    """每行一檔、換行用 CRLF（Windows 的 XQ 讀取最保險）；沒有標題列。

    listings＝{代號: {"market": "tse"/"otc", ...}}（上市櫃清單）；有給 otc_suffix 時，上櫃股改用那個後綴。"""
    listings = listings or {}
    syms = []
    for c in codes:
        key = str(c).strip().upper()
        market = (listings.get(key) or {}).get("market")
        s = symbol(key, suffix, otc_suffix, market)
        if s:
            syms.append(s)
    return "".join(s + "\r\n" for s in dict.fromkeys(syms))


def write_watchlist(path, codes: Iterable[str], suffix: str = DEFAULT_SUFFIX, otc_suffix: str | None = None,
                    listings: dict | None = None) -> Path | None:
    """寫成匯入檔（只有 ASCII，不用煩惱 Big5／UTF-8）；沒有任何有效代號就不寫、回傳 None。"""
    text = watchlist_text(codes, suffix, otc_suffix, listings)
    if not text:
        return None
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("ascii"))
    return p


def caption(label: str, n: int, suffix: str = DEFAULT_SUFFIX, otc_suffix: str | None = None, note: str = "") -> str:
    sfx = f"上市{suffix}、上櫃{otc_suffix}" if otc_suffix and otc_suffix != suffix else suffix
    return (f"📥 XQ 自選股匯入檔｜{label}｜{n} 檔（代號後綴 {sfx}，每行一檔）\n"
            + (note + "\n" if note else "")
            + "匯入：XQ 自選股 → 修改商品 → 匯入（綠色箭頭）→ 選這個檔。\n"
            "匯入是「加入」：不會清掉清單原有的股票，已在清單裡的會略過；想每天只看當天的標的，請用專用清單、匯入前先清空。上櫃股也寫 .TW（實測正常）。")


def _section0_rows(text: str) -> tuple[list[str], list[list[str]]]:
    """盤後報告「## 0.」表格的（欄位名稱, 各列儲存格）。"""
    header: list[str] = []
    rows: list[list[str]] = []
    in_section = False
    for line in text.splitlines():
        if line.startswith("## "):
            if in_section:
                break
            in_section = line.startswith("## 0.")
            continue
        if not in_section or not line.startswith("|") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not header:
            header = cells
        else:
            rows.append(cells)
    return header, rows


def report_names(text: str) -> dict[str, str]:
    """盤後報告第 0 節表格的 {代號: 名稱}。"""
    header, rows = _section0_rows(text)
    return {r[0].upper(): r[1] for r in rows if len(r) > 1 and _CODE.fullmatch(r[0].upper())}


def report_warnings(text: str, codes: Iterable[str]) -> dict[str, str]:
    """盤後報告第 0 節表格「警示」欄的 {代號: 警示文字}（只回有警示的、且在 codes 裡的）；舊報告沒有這一欄就是空的。"""
    header, rows = _section0_rows(text)
    if "警示" not in header:
        return {}
    i = header.index("警示")
    want = {str(c).upper() for c in codes}
    return {r[0].upper(): r[i] for r in rows if len(r) > i and r[0].upper() in want and r[i]}


def warn_note(flagged: dict[str, str], names: dict[str, str] | None = None) -> str:
    """匯入檔說明裡的一行警示：⚠ 其中有警示：6908 宏碁遊戲-創（注意股、近5日+34%）；沒有就回空字串。"""
    names = names or {}
    items = [f"{c} {names[c]}（{w}）" if names.get(c) else f"{c}（{w}）" for c, w in flagged.items() if w]
    return ("⚠ 其中有隔天風險警示（只標示、沒有排除）：" + "、".join(items)) if items else ""
