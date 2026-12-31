"""決策包的日線補齊：Yahoo 的日線缺「前一個交易日」那一根時，用證交所、櫃買的官方日行情補上。

2026-12-29 起，盤前（08:20 左右）的決策包日線每天落後一個交易日：Yahoo 的日線（一年）早上還沒有前一個交易日那一根，
加權指數與個股都只到前天——bar_date 落後、個股的 close 是前天的收盤、setup（突破／拉回…）、口數與停損價都用前天算；
13:00 的收盤前決策包與盤後的是對的（盤後 Yahoo 有當天那一根）。原因沒查到（雲端連不上 Yahoo、早上的情形只有開市日 08:20 才看得到），
所以這裡不靠原因：照行事曆算出「前一個交易日」，日線最後一根比它舊，就補——個股用證交所、櫃買的官方日行情（前一個交易日收盤後就公布；
資料日期對得上才用），加權指數用證交所的指數日表。補不上的才在決策包寫明（bars_note），讓 Claude 知道哪些數字是舊的。

只動決策包拿到的日線（記憶體裡），不寫任何存檔、不推播。盤後那輪不經過這裡。"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pandas as pd

from ..fetchers import tw_daily
from . import holidays

log = logging.getLogger(__name__)

TAIPEI = "Asia/Taipei"
LISTED = 8                     # 說明裡最多列幾檔代號


@dataclass
class Filled:
    hist: dict                                  # 補完的 {代號: 日 K}（沒動的原樣，同一個物件）
    index_df: pd.DataFrame | None               # 補完的加權指數日 K
    expected: str                               # 行事曆算出的前一個交易日（YYYY-MM-DD）
    patched: int = 0                            # 補了幾檔個股
    index_patched: bool = False
    still: list = field(default_factory=list)   # 該補卻沒補到的個股代號
    index_missing: bool = False                 # 加權指數該補卻沒補到
    fixed: str = ""                             # 有補才有：寫進決策包 bars_fixed 的紀錄
    note: str = ""                              # 有沒補到的才有：寫進決策包 bars_note 的提醒


def last_day(df) -> str | None:
    """日線最後一根的日期（台北時間，YYYY-MM-DD）；沒有資料回 None。"""
    if df is None or not len(df):
        return None
    ts = df.index[-1]
    if getattr(ts, "tzinfo", None) is not None:
        ts = ts.tz_convert(TAIPEI)
    return f"{ts:%Y-%m-%d}"


def _behind(df, expected: str) -> bool:
    d = last_day(df)
    return d is not None and d < expected


def _stamp(df, day: str) -> pd.Timestamp:
    """新一根的時間戳，和這份日線其他根同一種格式（Yahoo 是 UTC：台北 09:00＝UTC 01:00；合成資料沒有時區）。"""
    tz = df.index.tz
    if tz is None:
        return pd.Timestamp(day)
    return pd.Timestamp(f"{day} 09:00", tz=TAIPEI).tz_convert(tz)


def _append(df: pd.DataFrame, day: str, o: float, h: float, low: float, c: float, v: float) -> pd.DataFrame:
    row = pd.DataFrame({"open": [o], "high": [h], "low": [low], "close": [c], "volume": [v]},
                       index=[_stamp(df, day)]).reindex(columns=df.columns)
    return pd.concat([df, row])


# ---------------------------------------------------------------- 官方資料（測試換掉這兩個）

def _fetch_stocks():
    """官方個股日行情（上市＋上櫃，最近一個交易日）；抓不到回 None，連線的錯誤丟出去。"""
    df = tw_daily.fetch_day_all()
    return df if df is not None and len(df) else None


def _fetch_index(day: str):
    """官方加權指數 day 那天的 {open,high,low,close}；沒有那天回 None；兩個來源都連不上丟例外。"""
    return tw_daily.fetch_taiex_bar(day)


def _official_rows(table: pd.DataFrame, expected: str) -> tuple[dict, dict]:
    """官方個股日行情 → ({代號: (開, 高, 低, 收, 量)}, {市場: 資料日期})。

    只收資料日期剛好是 expected 的市場（上市、上櫃各自的日期：有一邊還沒更新就只用另一邊），而且四個價都是正數的列
    （沒成交的是空的或 0，不能當一根日線）。沒有日期資訊的表不用：不知道是哪一天的行情，補上去比沒補更糟。"""
    dates = dict(table.attrs.get("dates") or {})
    if not dates and table.attrs.get("date"):
        dates = {"tse": table.attrs["date"], "otc": table.attrs["date"]}
    good = {m for m, d in dates.items() if d == expected}
    t = table[table["market"].isin(good)].copy()
    for col in ("open", "high", "low", "close", "volume"):
        t[col] = pd.to_numeric(t[col], errors="coerce")
    t = t[(t[["open", "high", "low", "close"]] > 0).all(axis=1)]
    t["volume"] = t["volume"].fillna(0.0)
    rows = {str(c).strip(): (float(o), float(h), float(low), float(cl), float(v))
            for c, o, h, low, cl, v in zip(t["code"], t["open"], t["high"], t["low"], t["close"], t["volume"])}
    return rows, dates


def _codes(codes: list) -> str:
    codes = sorted(codes)
    return "、".join(codes[:LISTED]) + (f"…等 {len(codes)} 檔" if len(codes) > LISTED else "")


# ---------------------------------------------------------------- 補齊

def fill(now, hist: dict, index_df: pd.DataFrame | None) -> Filled:
    """決策包用的日線（到昨天為止）缺行事曆算出的前一個交易日那一根，就補。回傳 Filled（輸入的 hist、index_df 不改）。
    沒缺就直接回（不連網）；補不到的不丟例外，記在 still／index_missing 與 note。
    萬一補齊本身出了預料之外的錯，也不丟：決策包用原本的日線照常產生，note 說明日線可能落後（沒有決策包比日線落後一天更糟）。"""
    try:
        return _fill(now, hist, index_df)
    except Exception as e:  # noqa: BLE001
        log.warning("日線補齊出錯，決策包用原本的日線：%s", e, exc_info=True)
        return Filled(hist, index_df, "", note=f"日線補齊程式出錯（{type(e).__name__}），日線可能比前一個交易日落後一天，數字可能是更舊的資料，照實判斷。")


def _fill(now, hist: dict, index_df: pd.DataFrame | None) -> Filled:
    expected = holidays.previous_trading_day(now)
    out = Filled(hist, index_df, expected)
    stock_behind = [c for c, df in hist.items() if _behind(df, expected)]
    index_behind = index_df is not None and _behind(index_df, expected)
    if not stock_behind and not index_behind:
        return out

    out.hist = dict(hist)
    why: list[str] = []
    if stock_behind:
        out.still = list(stock_behind)
        try:
            table = _fetch_stocks()
        except Exception as e:  # noqa: BLE001
            table = None
            log.warning("日線補齊：官方個股日行情抓取失敗：%s", e)
        if table is None:
            why.append("官方個股日行情抓不到")
        else:
            rows, dates = _official_rows(table, expected)
            if not rows:
                got = "、".join(sorted({str(d) for d in dates.values() if d})) or "沒有日期"
                why.append(f"官方個股日行情的資料日期是 {got}，不是 {expected}")
                log.warning("日線補齊：官方個股日行情的資料日期是 %s，不是 %s，不能補", got, expected)
            out.still = []
            for c in stock_behind:
                got_row = rows.get(c)
                if got_row is None:
                    out.still.append(c)
                    continue
                out.hist[c] = _append(hist[c], expected, *got_row)
                out.patched += 1
    if index_behind:
        out.index_missing = True
        try:
            bar = _fetch_index(expected)
        except Exception as e:  # noqa: BLE001
            bar = None
            why.append("官方加權指數日表抓不到")
            log.warning("日線補齊：官方加權指數日表抓取失敗：%s", e)
        else:
            if bar is None:
                why.append(f"官方加權指數日表還沒有 {expected}")
        if bar is not None:
            out.index_df = _append(index_df, expected, bar["open"], bar["high"], bar["low"], bar["close"], 0.0)
            out.index_patched, out.index_missing = True, False

    done = ([f"個股 {out.patched} 檔"] if out.patched else []) + ([f"加權指數（Yahoo 停在 {last_day(index_df)}）"] if out.index_patched else [])
    if done:
        out.fixed = (f"Yahoo 的日線缺前一個交易日（{expected}）那一根，已用證交所、櫃買的官方日行情補上：{'、'.join(done)}。"
                     + ("補上的個股，量用官方成交股數，通常比 Yahoo 的量多約 1%（九成的檔在 5% 以內），量比 vr 可能略偏高；"
                        "個別檔 Yahoo 的量本身不準、差很多，這時官方的才對。" if out.patched else ""))
    bad = ([f"加權指數日線只到 {last_day(index_df)}"] if out.index_missing else []) \
        + ([f"{len(out.still)} 檔個股日線沒補到（{_codes(out.still)}）"] if out.still else [])
    if bad:
        out.note = (f"日線沒補齊：行事曆的前一個交易日是 {expected}，" + "、".join(bad)
                    + (f"（{'；'.join(why)}）" if why else "")
                    + "。這些數字是更舊的資料（大盤多空、收盤價、口數、停損價都可能不是最新），照實判斷；前一個交易日若臨時休市（颱風假之類），這是正常的。")
    log.log(logging.WARNING if bad else logging.INFO, "日線補齊（前一個交易日 %s）：個股缺 %d 檔、補上 %d 檔；加權指數%s%s",
            expected, len(stock_behind), out.patched,
            "缺" if index_behind else "不缺", "、已補上" if out.index_patched else ("、沒補到" if out.index_missing else ""))
    return out
