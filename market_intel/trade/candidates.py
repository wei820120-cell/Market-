"""可卡位標的：把一個族群／研究題材裡有股票期貨的股票，逐一檢查訊號與口數，推進出場機器人。

用在三個時機（一條龍）：
1. 族群資金湧入當下（還沒研究也先推）
2. 盤後資金流入前幾名族群
3. 題材研究完成時

每檔：現價與漲跌、離 20 日高、量比、訊號（突破／拉回／接近突破）、停損參考、一般／小型股期一口停損虧損、2% 規則能不能做。
排序：可做且有訊號 → 有訊號但做不了 → 接近突破（距 20 日高 3% 內）→ 其他。

放空（2026-12-23 使用者：「研究組跟選股組都有支援」；config trade_lists.shorts，關掉＝照舊）：大盤空頭（加權收盤 < 60 日線
且 20 日線 < 60 日線）時，名單多一節「可放空」——rows_short 找這批股票裡有放空訊號的（跌破前 20 日低、反彈到 20 日線收不過去、
離 20 日低 3% 內），停損在進場價上方（收盤＋1.5ATR），口數照 2% 規則算（bt.size side＝-1）。訊號和模擬帳 B 放空的規則是同一套。
只是推播文字：機器人不下單，實單帳只記做多。大盤多頭或沒開放空時，訊息和以前一模一樣。
"""
from __future__ import annotations

import math

import pandas as pd

from .. import config
from . import backtest as bt
from .paper import PARAMS, regime_of

SHORT_NOTE = ("規則（放空）：跌破前 20 日低（放量、收在 60 日線下）或反彈到 20 日線收不過去｜停損＋1.5ATR（在進場價上方）、"
              "+2R 回補一半、站上 20 日線回補｜機器人不下單，模擬帳 B 照規則記帳；實單帳只記做多，放空不用回報成交")


def shorts_enabled() -> bool:
    """名單推播在大盤空頭時要不要標出可放空（config trade_lists.shorts）。沒設定或壞值＝False＝照舊（空頭／盤整一律「先不要下新單」）。"""
    v = (config.settings().get("trade_lists") or {}).get("shorts")
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(v) if isinstance(v, (bool, int, float)) else False


def regime_for(index_df) -> tuple[bool, str | None]:
    """名單推播用的大盤狀態：（做多濾網 mkt, regime）。regime＝多頭／空頭／盤整；名單放空沒開＝None＝舊格式。
    指數資料不到 61 天：mkt＝False（和以前一樣），regime＝盤整（放空開著時）。"""
    enough = index_df is not None and len(index_df) > 60
    mkt = bool(bt.market_ok(index_df).iloc[-1]) if enough else False
    if not shorts_enabled():
        return mkt, None
    mkt_s = bool(bt.market_ok_short(index_df).iloc[-1]) if enough else False
    return mkt, regime_of(mkt, mkt_s, True)


def rows(codes: list[str], hist: dict[str, pd.DataFrame], futures: dict, names: dict, equity: float,
         rates: dict) -> list[dict]:
    p = PARAMS
    out = []
    for code in dict.fromkeys(codes):
        info = futures.get(code) or {}
        df = hist.get(code)
        if not (info.get("std") or info.get("mini")) or df is None or len(df) < 80:
            continue
        d = bt.prepare(df, p)
        r = d.iloc[-1]
        close, a = float(r["close"]), float(r["atr"])
        stop = close - p.atr_mult * a
        contract, mult, qty = bt.size(equity, close, stop, info, p, rates.get(code, p.margin_rate))
        hh = float(r["hh"])
        gap = (hh / close - 1) * 100 if close else None  # 距 20 日高還差幾 %（負數＝已突破）
        signal = "突破" if r["sig_a"] else ("拉回" if r["sig_b"] else ("接近突破" if gap is not None and 0 < gap <= 3 else ""))
        m = bt.MINI if info.get("mini") else bt.STD
        out.append({"code": code, "name": names.get(code, code), "close": close,
                    "pct": float(close / d["close"].iloc[-2] - 1) * 100, "vr": float(r["vr"]), "gap": gap,
                    "signal": signal, "stop": stop, "dist": close - stop, "info": info, "contract": contract,
                    "qty": qty, "risk": (close - stop) * mult * qty if qty else (close - stop) * m,
                    "need": (close - stop) * m / p.risk_pct})
    rank = {"突破": 0, "拉回": 0, "接近突破": 2, "": 3}
    return sorted(out, key=lambda x: (rank[x["signal"]] + (0 if x["qty"] else 1) * (x["signal"] in ("突破", "拉回")),
                                      -x["vr"]))


def rows_short(codes: list[str], hist: dict[str, pd.DataFrame], futures: dict, names: dict, equity: float,
               rates: dict, alerts: dict | None = None) -> list[dict]:
    """放空版的 rows()：這批股票裡有股票期貨、有放空訊號的（只有有訊號的才列，沒有訊號的不是放空候選）。

    訊號和 B 帳放空同一套（backtest.prepare 的 sig_a_s／sig_b_s）：跌破＝收盤跌破前 20 日低、放量、收在 60 日線下；
    反彈＝20 日線在 60 日線下且向下、近 10 日內跌破過前低、今天摸到 20 日線附近收不過去；接近跌破＝還在 20 日低上方 3% 內、收在 60 日線下。
    停損＝收盤＋1.5ATR（進場價上方）；口數 bt.size(…, side＝-1)（風險 ≤ 權益 2%、準備金 3 倍保證金）。
    gap＝離 20 日低還差幾 %（正數＝還在上面，負數＝已跌破）；locked＝今天一字跌停鎖死（明天不一定放得到空）。
    alerts（處置／注意股）給了就排除處置股（B 帳也不做），注意股記在 warn。排序和 rows() 一樣：可做且有訊號 → 有訊號但做不了 → 接近。
    """
    p = PARAMS
    alerts = alerts or {}
    out = []
    for code in dict.fromkeys(codes):
        info = futures.get(code) or {}
        df = hist.get(code)
        if not (info.get("std") or info.get("mini")) or df is None or len(df) < 80:
            continue
        al = [str(a) for a in alerts.get(code, [])]
        if any("處置" in a for a in al):
            continue
        d = bt.prepare(df, p)
        r = d.iloc[-1]
        close, a, ll, ma60 = float(r["close"]), float(r["atr"]), float(r["ll"]), float(r["ma60"])
        if not close or any(math.isnan(x) for x in (a, ll, ma60)):
            continue
        gap = (close / ll - 1) * 100 if ll else None
        signal = ("跌破" if r["sig_a_s"] else ("反彈" if r["sig_b_s"] else
                  ("接近跌破" if gap is not None and 0 < gap <= 3 and close < ma60 else "")))
        if not signal:
            continue
        stop = close + p.atr_mult * a
        contract, mult, qty = bt.size(equity, close, stop, info, p, rates.get(code, p.margin_rate), 0.0, -1)
        m = bt.MINI if info.get("mini") else bt.STD
        prev = float(d["close"].iloc[-2])
        vr = float(r["vr"])
        out.append({"code": code, "name": names.get(code, code), "close": close,
                    "pct": float(close / prev - 1) * 100 if prev else 0.0, "vr": 0.0 if math.isnan(vr) else vr, "gap": gap,
                    "signal": signal, "stop": stop, "dist": stop - close, "info": info, "contract": contract, "qty": qty,
                    "risk": (stop - close) * mult * qty if qty else (stop - close) * m,
                    "need": (stop - close) * m / p.risk_pct, "side": -1,
                    "locked": bool(p.short_lock and bt.locked_down(r, prev)), "warn": "、".join(al)})
    rank = {"跌破": 0, "反彈": 0, "接近跌破": 2}
    return sorted(out, key=lambda x: (rank[x["signal"]] + (0 if x["qty"] else 1) * (x["signal"] in ("跌破", "反彈")),
                                      x["locked"], -x["vr"]))


def short_section(rs: list[dict], limit: int = 5, note: bool = True, header: str = "") -> str:
    """名單後面附的「可放空」一節（rs＝rows_short 的結果）；沒有放空標的回空字串。note＝False：規則說明由呼叫端另外寫。"""
    if not rs:
        return ""
    lines = [header or "\n📉 可放空（大盤空頭｜模擬放空，機器人不下單）："]
    for x in rs[:limit]:
        fut = "／".join(filter(None, [f"一般 {x['info']['std']}" if x["info"].get("std") else "",
                                       f"小型 {x['info']['mini']}" if x["info"].get("mini") else ""]))
        tag = {"跌破": "🔻跌破", "反彈": "↪️反彈受阻", "接近跌破": f"👀差 {x['gap']:.1f}% 跌破"}[x["signal"]]
        lines.append(f"{tag} {x['code']} {x['name']} {x['close']:,.2f}（{x['pct']:+.1f}%）量比 {x['vr']:.1f}｜{fut}"
                     + ("｜📚研究判定受傷" if x.get("hurt") else "")
                     + ("｜⛔今天跌停鎖死，明天不一定放得到空" if x.get("locked") else "")
                     + (f"｜⚠{x['warn']}" if x.get("warn") else ""))
        if x["qty"]:
            lines.append(f"  🟣 可放空 {x['contract']} {x['qty']} 口｜停損 {x['stop']:,.2f}（進場價上方）｜最大虧損 {x['risk']:,.0f}")
        else:
            lines.append(f"  🟡 停損 {x['stop']:,.2f}｜一口虧 {x['risk']:,.0f} 超過 2% 上限，需本金約 {x['need']:,.0f}")
    if note:
        lines.append(SHORT_NOTE)
    return "\n".join(lines)


def message(title: str, context: str, rs: list[dict], market_ok: bool, limit: int = 10, regime: str | None = None,
            rs_short: list[dict] | None = None) -> str:
    """regime＝多頭／空頭／盤整（名單放空開著時）；沒給＝舊格式，只分多空兩種。空頭時 rs_short 列在做多名單後面。"""
    p = PARAMS
    lines = [f"🎯 可卡位標的：{title}"] + ([context] if context else [])
    lines.append("大盤：" + ("🟢 多頭" if market_ok else {
        "空頭": "🔴 空頭：依規則多單不開新倉，模擬帳只放空；下面做多的名單只供觀察",
        "盤整": "🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單"}.get(regime, "🔴 空頭／盤整，依規則先不要下新單")))
    if not rs:
        return "\n".join(lines + ["這個題材裡沒有股票期貨標的"])
    for x in rs[:limit]:
        fut = "／".join(filter(None, [f"一般 {x['info']['std']}" if x["info"].get("std") else "",
                                       f"小型 {x['info']['mini']}" if x["info"].get("mini") else ""]))
        tag = {"突破": "🔥突破", "拉回": "↩️拉回", "接近突破": f"👀差 {x['gap']:.1f}% 突破"}.get(x["signal"], "—")
        lines.append(f"\n{tag} {x['code']} {x['name']} {x['close']:,.2f}（{x['pct']:+.1f}%）量比 {x['vr']:.1f}｜{fut}")
        if x["qty"]:
            lines.append(f"  🟢 可做 {x['contract']} {x['qty']} 口｜停損 {x['stop']:,.2f}｜最大虧損 {x['risk']:,.0f}")
        else:
            lines.append(f"  🟡 停損 {x['stop']:,.2f}｜一口虧 {x['risk']:,.0f} 超過 2% 上限，需本金約 {x['need']:,.0f}")
    if regime == "空頭":
        sec = short_section(rs_short or [], note=False)
        if sec:
            lines.append(sec)
        lines.append(f"\n規則：大盤多頭只做多、空頭只放空｜做多＝20 日高突破、停損 −{p.atr_mult}ATR；放空＝20 日低跌破（放量、60 日線下）或反彈受阻、"
                     f"停損 +{p.atr_mult}ATR｜+2R 出一半、20 日線出場｜做多成交後回報：名稱 價位 口數；放空只記模擬帳（機器人不下單），不用回報")
        return "\n".join(lines)
    lines.append(f"\n規則：只做多、停損 −{p.atr_mult}ATR、+2R 出一半、跌破 20 日線出場｜成交後回報：名稱 價位 口數")
    return "\n".join(lines)


def bearish_message(title: str, context: str, hurt: list[dict], rs_short: list[dict], market_ok: bool,
                    regime: str | None = None, limit: int = 12) -> str:
    """利空題材研究完成的名單（研究判定受傷、有股票期貨的股票）。沒有「做多」那一節：利空題材沒有做多的標的。

    hurt＝[{"code","name","info"}]；rs_short＝這批股票裡有放空訊號的（rows_short 的結果，大盤空頭時才有）。
    大盤空頭：列出可放空的（機器人不下單，模擬帳 B 照規則記帳）；多頭／盤整：只列受傷股供觀察，依規則不放空。
    regime＝None（名單放空沒開）：只分多空兩種，和舊的名單一樣的說法。"""
    lines = [f"📉 利空研究：{title}"] + ([context] if context else [])
    if regime == "空頭":
        lines.append("大盤：🔴 空頭：依規則多單不開新倉，模擬帳 B 只放空；下面是研究判定受傷的標的")
    elif regime == "盤整":
        lines.append("大盤：🟡 盤整（不是多頭也不是空頭）：多空都先不要下新單；下面受傷的標的只供觀察")
    elif market_ok:
        lines.append("大盤：🟢 多頭：依規則只做多、不放空；下面受傷的標的只供觀察")
    else:
        lines.append("大盤：🔴 空頭／盤整，依規則先不要下新單；下面受傷的標的只供觀察")
    lines.append("\n研究判定受傷、有股票期貨的標的：")
    for x in hurt[:limit]:
        fut = "／".join(filter(None, [f"一般 {x['info']['std']}" if x["info"].get("std") else "",
                                       f"小型 {x['info']['mini']}" if x["info"].get("mini") else ""]))
        lines.append(f"  ▼ {x['code']} {x['name']}｜{fut}")
    if len(hurt) > limit:
        lines.append(f"  …還有 {len(hurt) - limit} 檔")
    if regime == "空頭":
        sec = short_section(rs_short, note=False)
        lines.append(sec if sec else "\n目前這些股票都沒有放空訊號（跌破前 20 日低、反彈受阻、離前 20 日低 3% 內）：先觀察，不追")
        lines.append("\n" + SHORT_NOTE)
    return "\n".join(lines)
