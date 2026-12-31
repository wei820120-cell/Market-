"""進出場機器人（模擬模式）：每天依回測選定的規則（策略 B）產生計劃、模擬成交與記帳。

每天兩次（由常駐監看觸發）：
- 08:30 盤前：推「今日計劃」（大盤多空、候選標的、契約、口數、預估停損、保證金）
- 15:30 盤後：用今天的日 K 結算：開盤成交昨天的計劃 → 停損／+2R 先出一半 → 收盤檢查 20 日線與時間停損
             → 產生明天的計劃 → 推「盤後報告」（成交、持倉、權益、離目標還差多少）

並排模擬（2026-12-17 起預設關閉，只留 B 一個 50 萬帳）：A（最多 4 檔）、T3（品質分級下注）、Q3（品質分數≥3 才做）、L（領先專用位）是對照帳戶
（state/trade/paper_A.json、paper_T3.json、paper_Q3.json、paper_L.json），要開再把名字列進 config trade_paper.variants；開了就和 B 同一天結算，盤後報告最後附比較。

規則與 trade/backtest.py 相同（只做多、大盤濾網、突破／拉回、1.5ATR 停損、+2R 出一半、跌破 20 日線出場、
10 天時間停損、每筆風險 2%、最多 3 檔、小型股期優先、每口準備 3 倍原始保證金且合計不超過權益），另外排除處置股。
帳戶記錄在 state/trade/paper.json。模擬用股價代替期貨價，實際成交以期貨價為準。

放空（2026-12-23 使用者：「大盤空頭／盤整，不開新倉」這個條件可以改，可以建空單；config trade_paper.shorts，關掉＝回到只做多）：
只有 B 帳。大盤空頭（加權收盤 < 60 日線且 20 日線 < 60 日線；多頭濾網的鏡像，兩個不會同時成立）才開新的空單，規則是多方的鏡像：
跌破（收盤跌破前 20 日低、量比 ≥ 1.5、收在 60 日線下）、反彈（20 日線 < 60 日線且向下，近 10 日內跌破過前低，今日最高碰到 20 日線下 1% 內、收在均線下）；
停損＝進場價 + 1.5×ATR；跌到 +2R 先回補一半、停損移到成本；收盤站回 20 日線，或 10 天沒到 +1R → 隔天開盤回補；
漲停鎖死（日 K 近似）回補不到就順延、跌停鎖死放不到空；和做多共用 3 檔名額。大盤既不是多頭也不是空頭＝「盤整」，一樣不開新倉。
結算邏輯和回測引擎 trade/backtest.py 的 _short_day 一一對應（回測規則與結果見 README）。持倉與計劃的 side 欄位：沒有或 1＝做多、-1＝放空。

本金與交易成本（2026-12-17 使用者：10 萬的模擬單改成 50 萬純模擬單，手續費單邊 20，期交稅一併計入）：
純模擬帳（B；對照帳有開的話也算）用 config/settings.yaml 的 trade_paper（本金 50 萬、手續費單邊每口 20 元、
期交稅十萬分之 2、滑價 0.1%）；實單帳（real.json）與 AI 模擬帳（paper_AI.json）不受影響，仍是 10 萬、回測預設成本。
舊的 10 萬模擬帳第一次載入時轉成 50 萬新帳（convert_to_sim）：持倉與明天的計劃照舊，舊成績整份收進帳戶的 prior，新帳的勝率、報酬從 0 起算。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

import pandas as pd

from .. import config, notify
from ..analysis.indicators import sma
from ..utils import ROOT, now_tw
from . import backtest as bt
from . import liquidity

log = logging.getLogger(__name__)

STATE = ROOT / "state" / "trade" / "paper.json"
CHANNEL = "trade"
PARAMS = bt.Params(exit_ma="ma20")  # 回測選定：策略 B
TARGET = 200_000  # 實單帳（10 萬）的目標權益，real.py 沿用；模擬帳的目標是各自本金的 2 倍，見 target_of
# 並排模擬：B 是現行規則；A、T3、Q3、L 是對照組，各自一個模擬帳戶，累積實績後再決定要不要換
VARIANTS = {
    "A": ("A 每筆 2%、最多 4 檔", bt.Params(exit_ma="ma20", max_pos=4)),
    "T3": ("T3 品質分級（4 項條件符合 3～4 項給 3%，其餘 2%）",
           bt.Params(exit_ma="ma20", tier_risk=(0.02, 0.02, 0.02, 0.03, 0.03))),
    "Q3": ("Q3 高勝率：4 項條件至少符合 3 項才做，每筆 2%、最多 3 檔", bt.Params(exit_ma="ma20", min_score=3)),
    # 回測（近 3 年）：B 3 檔＋美股領先專用 1 檔，領先那一檔每筆約 +0.4～0.8R、回撤比單純 4 檔小；先模擬實測再決定實單要不要多開 1 檔
    "L": ("L 領先專用位：B 3 檔＋美股領先專用 1 檔（最多共 4 檔）", bt.Params(exit_ma="ma20", extra_slots=1)),
}


SIM_NAMES = ("B", *VARIANTS, "S")  # 純模擬帳：本金與交易成本照 config 的 trade_paper（S＝強勢股交易員，trade/strong.py）；AI 帳（paper_AI.json）只有 trade_ai.sim_account 開著才算（見 is_sim）
SIM_DEFAULTS = {"capital": 500_000.0, "fee_per_side": 20.0, "tax_rate": 0.00002, "slippage": bt.SLIP}


def settings() -> dict:
    """純模擬帳的本金與交易成本（config/settings.yaml 的 trade_paper）：缺的欄位用預設，壞值（不是數字、本金 ≤ 0、成本 < 0）也用預設，不丟錯。
    capital＝本金（元）；fee_per_side＝手續費每口單邊幾元；tax_rate＝期交稅（契約價值的比例）；slippage＝滑價（每邊契約價值的比例）。"""
    over = config.settings().get("trade_paper") or {}
    out = dict(SIM_DEFAULTS)
    for k, default in SIM_DEFAULTS.items():
        if over.get(k) is None:
            continue
        try:
            v = float(over[k])
        except (TypeError, ValueError):
            log.warning("trade_paper.%s 的設定值 %r 不是數字，改用預設 %s", k, over[k], default)
            continue
        if v < 0 or (k == "capital" and v <= 0):
            log.warning("trade_paper.%s 的設定值 %s 不合理，改用預設 %s", k, v, default)
            continue
        out[k] = v
    return out


def ai_sim_account() -> bool:
    """AI 帳（paper_AI.json）是不是獨立的純模擬帳（config trade_ai.sim_account，2026-12-25 使用者選「50 萬純模擬」）。
    開著：本金與交易成本照 trade_paper（50 萬、手續費單邊 20、期交稅、滑價），決策包的口數、名額、準備金只看 AI 帳自己（trade/ai_judge.basis）。
    沒設定或壞值＝False＝舊行為（AI 帳 10 萬、照回測預設成本、口數與名額跟實單帳共用）。"""
    v = (config.settings().get("trade_ai") or {}).get("sim_account")
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(v) if isinstance(v, (bool, int, float)) else False


def is_sim(name: str = "B") -> bool:
    if name == "AI":
        return ai_sim_account()
    return name in SIM_NAMES


def active_variants() -> dict:
    """每天要跟著結算的對照帳：config trade_paper.variants 列的名字（A、T3、Q3、L 的子集）。
    預設空＝只跑 B 一個 50 萬帳：對照帳不結算、不出現在報告、不排領先計劃，它們的舊檔留在原處不動（要再開，把名字列進去就接著跑）。"""
    want = (config.settings().get("trade_paper") or {}).get("variants") or []
    if not isinstance(want, (list, tuple, set)):
        want = [want]
    keep = {str(x).strip().upper() for x in want}
    return {k: v for k, v in VARIANTS.items() if k.upper() in keep}


def shorts_enabled() -> bool:
    """B 帳在大盤空頭時可不可以放空（config trade_paper.shorts）。沒設定或壞值＝False＝只做多（舊行為）。
    關掉之後已經持有的空單照規則繼續出場（結算看持倉自己的 side 欄位，不看這個開關）。"""
    v = (config.settings().get("trade_paper") or {}).get("shorts")
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(v) if isinstance(v, (bool, int, float)) else False


def short_hurt_priority() -> bool:
    """B 帳放空時，近期研究判定「受傷」的股票要不要排前面（config trade_paper.short_hurt_priority）。沒設定或壞值＝False＝照舊（空單不看研究）。
    只影響同一天好幾檔都有空方訊號時誰先佔名額：不會多開空單、不改訊號、停損、口數與出場。"""
    v = (config.settings().get("trade_paper") or {}).get("short_hurt_priority")
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(v) if isinstance(v, (bool, int, float)) else False


def short_hurt_days() -> int:
    """研究判定受傷多久內算數（config trade_paper.short_hurt_days，預設 30 天）；壞值、小於 1 都用預設。"""
    v = (config.settings().get("trade_paper") or {}).get("short_hurt_days")
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return 30
    return n if n >= 1 else 30


def regime_of(mkt: bool, mkt_s: bool, shorts_on: bool) -> str:
    """大盤狀態：多頭／空頭／盤整。放空沒開時維持舊的「空頭／盤整」（只分多空兩種）。"""
    if mkt:
        return "多頭"
    if not shorts_on:
        return "空頭／盤整"
    return "空頭" if mkt_s else "盤整"


def market_text(market_ok: bool, regime: str | None, when: str) -> str:
    """報告與盤前那一行「大盤：…」。when＝「明天」（盤後報告）或「今天」（盤前）。regime 沒給＝舊格式（只分多空兩種）。"""
    if regime == "空頭":
        return f"🔴 空頭，{when}只放空（模擬），不做多"
    if regime == "盤整":
        return f"🟡 盤整（不是多頭也不是空頭），{when}先不要下新單"
    if market_ok:
        return "🟢 多頭，可以依計劃進場" if when == "明天" else "🟢 多頭"
    return f"🔴 空頭／盤整，{when}先不要下新單"


def target_of(st: dict) -> float:
    """目標權益＝本金翻倍（10 萬 → 20 萬；50 萬 → 100 萬）。"""
    return 2 * float(st["capital"])


def _path(name: str = "B"):
    return STATE if name == "B" else STATE.with_name(f"paper_{name}.json")


def new_ledger(name: str = "B") -> dict:
    """全新的帳戶。純模擬帳（B、A、T3、Q3、L，AI 帳開了 trade_ai.sim_account 也是）用 trade_paper 的本金並標上 sim；其他帳戶（AI 帳預設）照回測預設本金。"""
    cap = settings()["capital"] if is_sim(name) else PARAMS.capital
    st = {"start": f"{now_tw():%Y-%m-%d}", "capital": cap, "equity": cap,
          "positions": [], "closed": [], "plan": [], "last_date": None, "regime": None}
    if is_sim(name):
        st["sim"] = True
    return st


def convert_to_sim(old: dict) -> dict:
    """舊的 10 萬模擬帳 → 50 萬純模擬帳（沒有 sim 標記的舊檔，第一次載入時做一次，下次存檔才寫回檔案）。

    持倉與明天的計劃照舊接著跑（口數在成交那天用新權益重算）；權益重設成新本金，已平倉紀錄與當時的本金、起訖日整份收進 prior（不刪），
    新帳的勝率、報酬從 0 起算，不混進 10 萬時期的成績（本金、手續費都不同）。"""
    prior = {"start": old.get("start"), "end": old.get("last_date"), "capital": old.get("capital"),
             "equity": old.get("equity"), "closed": old.get("closed", [])}
    cap = settings()["capital"]
    log.info("模擬帳轉 %.0f 萬：舊帳本金 %s、權益 %s、已平倉 %d 筆收進 prior", cap / 10000, old.get("capital"),
             old.get("equity"), len(prior["closed"]))
    return {**old, "sim": True, "start": f"{now_tw():%Y-%m-%d}", "capital": cap, "equity": cap, "closed": [],
            "prior": [*old.get("prior", []), prior]}


def load(name: str = "B") -> dict:
    path = _path(name)
    if not path.exists():
        return new_ledger(name)
    st = json.loads(path.read_text(encoding="utf-8"))
    return convert_to_sim(st) if is_sim(name) and not st.get("sim") else st


def save(st: dict, name: str = "B") -> None:
    path = _path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def margin(price: float, mult: int, qty: int, rate: float) -> float:
    return price * mult * qty * rate


def _cost(price, mult, qty, st: dict | None = None) -> float:
    """一次成交（進場、每次出場各算一次）的交易成本。純模擬帳（有 sim 標記）用 trade_paper 的手續費、期交稅、滑價；
    其他帳戶（AI 帳）照回測預設。"""
    if st is not None and st.get("sim"):
        c = settings()
        return bt.cost(price, mult, qty, fee=c["fee_per_side"], tax=c["tax_rate"], slip=c["slippage"])
    return bt.cost(price, mult, qty)


def cost_parts(price: float, mult: int, qty: int, st: dict | None = None) -> tuple[float, float, float]:
    """一次成交的交易成本拆成（手續費, 期交稅, 滑價）；加起來等於 _cost。純模擬帳照 trade_paper 的設定，其他帳戶（AI 帳）照回測預設。"""
    if st is not None and st.get("sim"):
        c = settings()
        fee, tax, slip = c["fee_per_side"], c["tax_rate"], c["slippage"]
    else:
        fee, tax, slip = bt.FEE, bt.TAX, bt.SLIP
    notional = price * mult * qty
    return qty * fee, notional * tax, notional * slip


def fill_rec(kind: str, day, price: float, qty: int, mult: int, st: dict | None = None, **extra) -> dict:
    """成交明細的一筆（記在持倉的 fills 裡，平倉後跟著進 closed）：
    kind＝in（進場）／half（+2R 先出一半）／out（最後出場）；px 成交價、q 口數；fee／tax／slip＝這一筆的手續費、期交稅、滑價（元）。
    extra＝選填的說明（例如 why：為什麼進場）。只有「成交明細」（trade/statement.py）讀它，結算邏輯不看。"""
    fee, tax, slip = cost_parts(price, mult, qty, st)
    return {"k": kind, "d": f"{day:%Y-%m-%d}", "px": float(price), "q": int(qty),
            "fee": round(fee, 2), "tax": round(tax, 2), "slip": round(slip, 2), **extra}


def entry_why(plan: dict, regime: str | None = None) -> str:
    """進場理由（成交明細用）：型態、量比、題材、計劃當時的大盤。"""
    parts = [str(plan.get("setup") or "")]
    if plan.get("vr"):
        parts.append(f"量比 {float(plan['vr']):.1f}")
    if plan.get("theme"):
        parts.append(f"題材 {plan['theme']}")
    if regime:
        parts.append(f"計劃當時大盤 {regime}")
    return "｜".join(x for x in parts if x)


def slot_full(st: dict, setup: str, p: bt.Params) -> bool:
    """這個型態的名額滿了沒。有「額外名額」的帳戶（L）：領先等額外型態有自己的名額，突破／拉回另算；其他帳戶共用 max_pos。"""
    n = len(st["positions"])
    if not p.extra_slots:
        return n >= p.max_pos
    n_extra = sum(x["setup"] not in bt.BASE_SETUPS for x in st["positions"])
    return n_extra >= p.extra_slots if setup not in bt.BASE_SETUPS else n - n_extra >= p.max_pos


def settle(st: dict, day: pd.Timestamp, prepped: dict, rates: dict, p: bt.Params | None = None) -> list[str]:
    """用當天日 K 結算：成交昨天的計劃、處理出場。回傳要推播的事件。"""
    p = p or PARAMS
    events = []
    # 1) 開盤成交昨天的計劃
    for plan in st.get("plan", []):
        if slot_full(st, plan["setup"], p) or any(x["code"] == plan["code"] for x in st["positions"]):
            continue
        d = prepped.get(plan["code"])
        if d is None or day not in d.index:
            continue
        side = plan.get("side", 1)  # 1＝做多（舊計劃沒有這個欄位）、-1＝放空
        entry = float(d.loc[day, "open"])
        if side < 0 and p.short_lock and bt.locked_down(d.loc[day], _prev_close(d, day)):
            events.append(f"⏭ {plan['code']} {plan['name']} 開盤跌停鎖死，放不到空，放棄")
            continue
        stop = entry - side * p.atr_mult * plan["atr"]
        rate = rates.get(plan["code"], p.margin_rate)
        used = sum(bt.reserve(x["entry"], x["mult"], x["qty"], rates.get(x["code"], p.margin_rate), p)
                   for x in st["positions"])
        pp = bt.Params(**{**p.__dict__, "risk_pct": plan.get("risk_pct", p.risk_pct)}) if p.tier_risk else p
        contract, mult, qty = bt.size(st["equity"], entry, stop, plan["info"], pp, rate, used, side)
        if not qty:
            events.append(f"⏭ {plan['code']} {plan['name']} 開盤 {entry:,.1f}，風險或 3 倍保證金準備金不足、算不出 1 口，放棄")
            continue
        c = _cost(entry, mult, qty, st)
        pos = {"code": plan["code"], "name": plan["name"], "setup": plan["setup"],
               "contract": contract, "mult": mult, "qty": qty, "qty0": qty,
               "entry_date": str(day.date()), "entry": entry, "stop": stop,
               "r0": (entry - stop) * side, "realized": -c, "half_done": False, "days": 0, "exit_next": ""}
        pos["fills"] = [fill_rec("in", day, entry, qty, mult, st, why=entry_why(plan, st.get("regime")))]
        if side < 0:
            pos["side"] = -1  # 做多的持倉不加這個欄位（舊的長倉檔案格式沒有 side）
            events.append(f"🟣 模擬放空 {plan['code']} {plan['name']}｜{contract} {qty} 口 @ {entry:,.1f}"
                          f"｜停損 {stop:,.1f}（進場價上方）｜{plan['setup']}")
        else:
            events.append(f"🟢 模擬進場 {plan['code']} {plan['name']}｜{contract} {qty} 口 @ {entry:,.1f}"
                          f"｜停損 {stop:,.1f}｜{plan['setup']}")
        st["positions"].append(pos)
    st["plan"] = []
    # 2) 出場
    for x in list(st["positions"]):
        d = prepped.get(x["code"])
        if d is None or day not in d.index:
            continue
        row = d.loc[day]
        x["days"] += 1
        side = x.get("side", 1)
        px, reason = None, ""
        if side < 0:
            px, reason = _short_exit_day(st, x, row, _prev_close(d, day), p, events, day)
        elif x["exit_next"]:
            px, reason = float(row["open"]), x["exit_next"]
        elif row["low"] <= x["stop"]:
            px, reason = min(float(row["open"]), x["stop"]), ("保本出場" if x["half_done"] else "停損")
        else:
            target = x["entry"] + p.take_r * x["r0"]
            if not x["half_done"] and row["high"] >= target:
                fill = max(float(row["open"]), target)
                half = x["qty"] // 2
                if half >= 1:
                    x["realized"] += (fill - x["entry"]) * x["mult"] * half - _cost(fill, x["mult"], half, st)
                    x["qty"] -= half
                    x.setdefault("fills", []).append(fill_rec("half", day, fill, half, x["mult"], st))
                    events.append(f"🎯 {x['code']} {bt.label(x['name'], x['mult'])} 到 +2R {fill:,.1f}，先出 {half} 口，停損移到成本")
                else:
                    events.append(f"🎯 {x['code']} {bt.label(x['name'], x['mult'])} 到 +2R {fill:,.1f}，只有 1 口不分批，停損移到成本")
                x["half_done"], x["stop"] = True, x["entry"]
            if x["days"] > 1 and row["close"] < row[p.exit_ma]:
                x["exit_next"] = "跌破20日線"
                events.append(f"⚠️ {x['code']} {bt.label(x['name'], x['mult'])} 收盤跌破 20 日線，明天開盤出場")
            elif x["days"] >= p.time_stop and not x["half_done"] and row["close"] < x["entry"] + x["r0"]:
                x["exit_next"] = "時間停損"
                events.append(f"⚠️ {x['code']} {bt.label(x['name'], x['mult'])} 持有 {x['days']} 天未達 +1R，明天開盤出場")
        if px is not None:
            x.setdefault("fills", []).append(fill_rec("out", day, px, x["qty"], x["mult"], st))
            pnl = x["realized"] + side * (px - x["entry"]) * x["mult"] * x["qty"] - _cost(px, x["mult"], x["qty"], st)
            r = pnl / (x["r0"] * x["mult"] * x["qty0"]) if x["r0"] > 0 else 0
            st["equity"] += pnl
            st["positions"].remove(x)
            st["closed"].append({**x, "exit_date": str(day.date()), "exit": px, "pnl": round(pnl), "r": round(r, 2),
                                 "reason": reason})
            events.append(f"{'🔴' if pnl < 0 else '✅'} 模擬{'出場' if side > 0 else '回補'} {x['code']} {bt.label(x['name'], x['mult'])} @ {px:,.1f}（{reason}）"
                          f"｜損益 {pnl:+,.0f}（{r:+.1f}R）")
    return events


def _prev_close(d: pd.DataFrame, day: pd.Timestamp) -> float:
    """前一個交易日的收盤（漲停／跌停鎖死要用漲跌幅判斷）；沒有前一天回 nan。"""
    i = d.index.get_loc(day)
    return float(d["close"].iloc[i - 1]) if isinstance(i, int) and i > 0 else float("nan")


def _short_exit_day(st: dict, x: dict, row, prev_close: float, p: bt.Params, events: list[str],
                    day: pd.Timestamp | None = None) -> tuple[float | None, str]:
    """空單一天的出場判斷（做多那一段的鏡像，和回測引擎 backtest._short_day 一一對應）：回傳（回補價, 原因）；今天沒回補回（None, ""）。

    順序：漲停鎖死（回補不到）→ 開盤回補昨天收盤排好的 → 盤中停損（跳空漲過停損價就用開盤價）
    → 跌到 +2R 先回補一半、停損移到成本 → 收盤站回 20 日線、時間停損（隔天開盤回補）。
    漲停鎖死那天整天成交不了：已排好的回補順延；鎖死價碰到停損價，停損單排著、等下一個能成交的開盤補（用開盤價）；
    收盤的判斷（站回均線、時間停損）照做，一樣下一個能成交的開盤補。"""
    label = bt.label(x["name"], x["mult"])
    if p.short_lock and bt.locked_up(row, prev_close):
        x["locked_days"] = x.get("locked_days", 0) + 1
        if not x["exit_next"]:
            if row["high"] >= x["stop"]:
                x["exit_next"] = "保本出場" if x["half_done"] else "停損"
            elif x["days"] >= p.ma_exit_from and row["close"] > row[p.exit_ma]:
                x["exit_next"] = "站回20日線"
            elif x["days"] >= p.time_stop and not x["half_done"] and row["close"] > x["entry"] - x["r0"]:
                x["exit_next"] = "時間停損"
        events.append(f"🔒 {x['code']} {label} 漲停鎖死，今天回補不到，順延到下一個能成交的開盤"
                      + (f"（已排定：{x['exit_next']}）" if x["exit_next"] else ""))
        return None, ""
    if x["exit_next"]:
        return float(row["open"]), x["exit_next"]
    if row["high"] >= x["stop"]:
        return max(float(row["open"]), x["stop"]), ("保本出場" if x["half_done"] else "停損")
    goal = x["entry"] - p.take_r * x["r0"]
    if not x["half_done"] and row["low"] <= goal:
        fill = min(float(row["open"]), goal)
        half = x["qty"] // 2
        if half >= 1:
            x["realized"] += (x["entry"] - fill) * x["mult"] * half - _cost(fill, x["mult"], half, st)
            x["qty"] -= half
            x.setdefault("fills", []).append(fill_rec("half", day if day is not None else row.name, fill, half, x["mult"], st))
            events.append(f"🎯 {x['code']} {label} 到 +2R {fill:,.1f}，先回補 {half} 口，停損移到成本")
        else:
            events.append(f"🎯 {x['code']} {label} 到 +2R {fill:,.1f}，只有 1 口不分批，停損移到成本")
        x["half_done"], x["stop"] = True, x["entry"]
    if x["days"] >= p.ma_exit_from and row["close"] > row[p.exit_ma]:
        x["exit_next"] = "站回20日線"
        events.append(f"⚠️ {x['code']} {label} 收盤站回 20 日線，明天開盤回補")
    elif x["days"] >= p.time_stop and not x["half_done"] and row["close"] > x["entry"] - x["r0"]:
        x["exit_next"] = "時間停損"
        events.append(f"⚠️ {x['code']} {label} 持有 {x['days']} 天未達 +1R，明天開盤回補")
    return None, ""


def quality_scores(day: pd.Timestamp, prepped: dict, index_df: pd.DataFrame) -> dict[str, int]:
    """品質分數 0～4（回測驗證有加分的四項）：離 52 週高 10% 內、站上向上 200 日線、近 120 日漲幅前 20%、大盤強勢。"""
    rets = {c: float(d.loc[day, "ret120"]) for c, d in prepped.items()
            if day in d.index and pd.notna(d.loc[day, "ret120"])}
    rank = pd.Series(rets, dtype=float).rank(pct=True)
    ic = index_df["close"]
    ma20 = sma(ic, 20)
    mkt = bool(ic.iloc[-1] > ma20.iloc[-1] and ma20.iloc[-1] > ma20.iloc[-11]) if len(ic) > 31 else False
    out = {}
    for c, d in prepped.items():
        if day in d.index:
            r = d.loc[day]
            out[c] = int(bool(r["f_hi"])) + int(bool(r["f_200"])) + int(rank.get(c, 0) >= 0.8) + int(mkt)
    return out


def make_plan(st: dict, day: pd.Timestamp, prepped: dict, futures: dict, names: dict, rates: dict,
              alerts: dict, market_ok: bool, themes: dict | None = None, p: bt.Params | None = None,
              scores: dict | None = None, short_ok: bool = False, short_themes: dict | None = None) -> list[dict]:
    """今天收盤的訊號 → 明天的計劃（題材股優先，再依量比排序；扣掉已持有、處置股，最多補滿 3 檔）。

    themes：{代號: "族群／研究題材名稱"}，有題材的排前面。有訊號但口數算不出來的題材股記在 st["blocked"]。
    short_ok：大盤空頭且放空打開（只有 B 帳會給 True）：改找跌破／反彈的空方訊號（計劃的 side＝-1）。
    大盤多頭和空頭不會同時成立；萬一都給 True 以做多為主。空單不看研究題材（題材是做多的理由），也不進 blocked 清單。
    short_themes：{代號: "研究判定受傷的題材"}，只有放空的計劃會看：有的排前面（trade_paper.short_hurt_priority 開著、cli 才會給；
    沒給＝空單不看研究，和以前一樣）。
    流動性（2026-12-31 使用者：B 帳放空了成交量很小的股票）：訊號日前 20 日平均成交值低於 trade_liquidity.min_value_yi 的股票不做，
    記在 st["thin"]（報告上列出來）；沒設定＝不限，和以前一樣。
    """
    p = p or PARAMS
    themes = themes or {}
    st["blocked"] = []
    st["thin"] = []
    floor = liquidity.min_value()
    if not market_ok and not short_ok:
        return []
    cands = []
    for code, d in prepped.items():
        if day not in d.index or code in [x["code"] for x in st["positions"]]:
            continue
        if any("處置" in a for a in alerts.get(code, [])):
            continue
        row = d.loc[day]
        side = 1 if market_ok else -1
        if side > 0:
            setup = "突破" if row["sig_a"] else ("拉回" if row["sig_b"] else "")
        else:
            setup = "跌破" if row["sig_a_s"] else ("反彈" if row["sig_b_s"] else "")
        if not setup:
            continue
        val = liquidity.value_of(d, day)
        if liquidity.thin(val, floor):
            st["thin"].append({"code": code, "name": names.get(code, code), "setup": setup, "side": side,
                               "val": None if val is None else round(val)})
            continue
        close, a = float(row["close"]), float(row["atr"])
        stop = close - side * p.atr_mult * a
        used = sum(bt.reserve(x["entry"], x["mult"], x["qty"], rates.get(x["code"], p.margin_rate), p)
                   for x in st["positions"])
        score = (scores or {}).get(code, 0)
        if p.min_score and score < p.min_score:
            continue  # 品質分數不夠的訊號不做（Q3 對照帳戶）
        pp = (bt.Params(**{**p.__dict__, "risk_pct": p.tier_risk[min(score, len(p.tier_risk) - 1)]})
              if p.tier_risk else p)
        contract, mult, qty = bt.size(st["equity"], close, stop, futures.get(code, {}), pp,
                                      rates.get(code, p.margin_rate), used, side)
        if not qty:
            if code in themes and side > 0:  # 有題材、有訊號，但 10 萬本金的風險／保證金規則做不了
                info = futures.get(code, {})
                m = bt.MINI if info.get("mini") else bt.STD
                c = info.get("mini") or info.get("std")
                one = (close - stop) * m
                st["blocked"].append({"code": code, "name": names.get(code, code), "setup": setup, "theme": themes[code],
                                      "contract": c, "risk_one": one, "need_capital": one / pp.risk_pct,
                                      "reserve_one": close * m * rates.get(code, p.margin_rate) * p.margin_mult})
            continue
        cand = {"code": code, "name": names.get(code, code), "setup": setup,
                "theme": themes.get(code, "") if side > 0 else (short_themes or {}).get(code, ""),
                "atr": a, "close": close,
                "vr": float(row["vr"]), "info": futures.get(code, {}), "contract": contract, "mult": mult,
                "qty": qty, "risk_pct": pp.risk_pct, "score": score, "stop_est": stop, "target_est": close + p.take_r * (close - stop),
                "margin_est": margin(close, mult, qty, rates.get(code, p.margin_rate)),
                "risk_est": abs((close - stop) * mult * qty)}
        if side < 0:
            cand["side"] = -1  # 做多的計劃不加這個欄位，檔案格式和以前一樣；空單的 target_est 在進場價下方
        cands.append(cand)
    cands.sort(key=lambda c: (bool(c["theme"]), c["setup"] in ("突破", "跌破"), c["vr"]), reverse=True)
    n_base = sum(x["setup"] in bt.BASE_SETUPS for x in st["positions"]) if p.extra_slots else len(st["positions"])
    return cands[:max(0, p.max_pos - n_base)]


def add_lead_plan(st: dict, picks: list[dict], prepped: dict, futures: dict, names: dict, rates: dict, alerts: dict,
                  market_ok: bool, p: bt.Params) -> list[dict]:
    """美股領先名單 → 今天開盤的計劃（只給有「額外名額」的帳戶，例如 L）。

    取分數最高、算得出口數的前幾檔（先成交的佔掉名額）；大盤空頭、領先位已有持倉、處置股都不加。會取代之前加過的領先計劃。
    """
    st["plan"] = [x for x in st.get("plan", []) if x["setup"] != "領先"]
    if not p.extra_slots or not market_ok:
        return []
    free = p.extra_slots - sum(x["setup"] not in bt.BASE_SETUPS for x in st["positions"])
    if free <= 0:
        return []
    held = {x["code"] for x in st["positions"]} | {x["code"] for x in st["plan"]}
    used = sum(bt.reserve(x["entry"], x["mult"], x["qty"], rates.get(x["code"], p.margin_rate), p) for x in st["positions"])
    out = []
    for pick in picks:
        code, d = pick["code"], prepped.get(pick["code"])
        if code in held or d is None or any("處置" in a for a in alerts.get(code, [])):
            continue
        close, a = float(d["close"].iloc[-1]), float(d["atr"].iloc[-1])
        stop = close - p.atr_mult * a
        contract, mult, qty = bt.size(st["equity"], close, stop, futures.get(code, {}), p, rates.get(code, p.margin_rate), used)
        if not qty:
            continue
        out.append({"code": code, "name": names.get(code, code), "setup": "領先", "theme": "、".join(pick.get("themes", [])[:1]),
                    "atr": a, "close": close, "vr": float(d["vr"].iloc[-1]), "info": futures.get(code, {}), "contract": contract,
                    "mult": mult, "qty": qty, "risk_pct": p.risk_pct, "score": pick.get("score", 0), "stop_est": stop,
                    "target_est": close + p.take_r * (close - stop),
                    "margin_est": margin(close, mult, qty, rates.get(code, p.margin_rate)),
                    "risk_est": (close - stop) * mult * qty, "why": "、".join(pick.get("why", [])[:2])})
        if len(out) >= free * 2:
            break
    st["plan"] += out
    return out


def report(st: dict, day: pd.Timestamp, events: list[str], market_ok: bool, prepped: dict, regime: str | None = None) -> str:
    """regime：多頭／空頭／盤整（放空打開時）；沒給＝舊格式，只分多空兩種。"""
    eq = st["equity"]
    mtm = 0.0
    lines = [f"📒 進出場（模擬）盤後 {day:%m/%d}",
             f"大盤：{market_text(market_ok, regime, '明天')}"]
    if events:
        lines += ["", "【今天】"] + events
    if st["positions"]:
        lines += ["", "【持倉】"]
        for x in st["positions"]:
            close = float(prepped[x["code"]]["close"].get(day, x["entry"])) if x["code"] in prepped else x["entry"]
            side = x.get("side", 1)
            u = side * (close - x["entry"]) * x["mult"] * x["qty"] + x["realized"]
            mtm += u
            lines.append(f"・{x['code']} {bt.label(x['name'], x['mult'])}{'（空）' if side < 0 else ''} {x['contract']} {x['qty']} 口"
                         f"｜{'放空價' if side < 0 else '成本'} {x['entry']:,.1f} 現價 {close:,.1f}"
                         f"｜未實現 {u:+,.0f}｜停損{'（上方）' if side < 0 else ''} {x['stop']:,.1f}｜第 {x['days']} 天")
    total = eq + mtm
    wins = [c for c in st["closed"] if c["pnl"] > 0]
    target = target_of(st)
    lines += ["", f"💰 權益 {total:,.0f}（已實現 {eq:,.0f}）｜起始 {st['capital']:,.0f}｜報酬 {total / st['capital'] - 1:+.1%}",
              f"🎯 目標 {target:,.0f}，還差 {max(0, target - total):,.0f}｜進度 {(total - st['capital']) / (target - st['capital']):.0%}",
              f"已平倉 {len(st['closed'])} 筆，勝率 {len(wins) / len(st['closed']):.0%}" if st["closed"] else "已平倉 0 筆"]
    if st.get("sim"):
        lines.append(cost_note())
    lines += ["", plan_text(st, market_ok, "明天", regime)]
    return "\n".join(lines)


def cost_note() -> str:
    """報告上的一行：模擬帳的損益已經扣了哪些交易成本（照目前 trade_paper 設定）。"""
    c = settings()
    parts = ([f"手續費單邊 {c['fee_per_side']:g} 元／口"] if c["fee_per_side"] else []) \
        + ([f"期交稅十萬分之 {c['tax_rate'] * 100000:g}"] if c["tax_rate"] else []) \
        + ([f"滑價 {c['slippage'] * 100:g}%／邊"] if c["slippage"] else [])
    return f"🧾 損益已扣：{'、'.join(parts)}" if parts else "🧾 損益沒有扣交易成本"


def blocked_text(st: dict) -> str:
    rows = st.get("blocked") or []
    if not rows:
        return ""
    cap = float(st.get("capital") or PARAMS.capital)  # 這個帳戶的本金（模擬帳 50 萬、舊帳與 AI 帳 10 萬）
    lines = ["", f"👀 有題材、有訊號，但 {cap / 10000:g} 萬本金規則做不了（僅供參考）"]
    for b in rows[:6]:
        lines.append(f"・{b['code']} {b['name']}〔{b['theme']}〕｜{b['setup']}｜{b['contract']} 一口停損約虧 {b['risk_one']:,.0f}"
                     f"（上限 {cap * PARAMS.risk_pct:,.0f}）｜要做 1 口需本金約 {b['need_capital']:,.0f}")
    return "\n".join(lines)


def thin_text(st: dict, limit: int = 4, floor: float | None = None) -> str:
    """有訊號、但 20 日均成交值太低（trade_liquidity.min_value_yi；強勢股交易員 S 帶自己的下限）而不做的股票；沒有就是空字串。"""
    rows = st.get("thin") or []
    if not rows:
        return ""
    floor = liquidity.min_value() if floor is None else floor
    lines = ["", f"💧 流動性不足、不做（20 日均成交值低於 {floor / liquidity.YI:g} 億；太冷門進出會滑價，股票期貨更難成交）"]
    for b in rows[:limit]:
        lines.append(f"・{b['code']} {b['name']}｜{b['setup']}｜20 日均成交值 {liquidity.yi(b.get('val'))}")
    if len(rows) > limit:
        lines.append(f"…另有 {len(rows) - limit} 檔")
    return "\n".join(lines)


def plan_text(st: dict, market_ok: bool, when: str = "今天", regime: str | None = None) -> str:
    """regime：多頭／空頭／盤整（放空打開時）；沒給＝舊格式，只分多空兩種。"""
    short = regime == "空頭"
    if regime == "盤整":
        return f"📋 {when}計劃：大盤盤整（不是多頭也不是空頭），不開新倉（持倉照停損與出場規則處理）"
    if not market_ok and not short:
        return f"📋 {when}計劃：大盤空頭／盤整，不開新倉（持倉照停損與出場規則處理）"
    if not st.get("plan"):
        what = "大盤空頭，可以放空，但沒有符合條件的標的" if short else "沒有符合條件的標的"
        return f"📋 {when}計劃：{what}（或持倉已滿 {PARAMS.max_pos} 檔）" + blocked_text(st) + thin_text(st)
    scale = f"模擬本金 {st['capital'] / 10000:g} 萬，" if st.get("sim") else ""  # 口數照模擬本金算，不是實單帳的 10 萬
    if short:
        lines = [f"📋 {when}計劃（{scale}開盤放空；停損＝進場價 + 1.5×ATR，在進場價上方，依實際開盤價重算口數）"]
    else:
        lines = [f"📋 {when}計劃（{scale}開盤進場；停損＝進場價 − 1.5×ATR，依實際開盤價重算口數）"]
    for c in st["plan"]:
        act = "放空 " if c.get("side", 1) < 0 else ""
        lines.append(f"・{c['code']} {c['name']}" + (f"〔{c['theme']}〕" if c.get("theme") else "")
                     + f"｜{c['setup']}｜{act}{c['contract']} {c['qty']} 口"
                     f"｜參考價 {c['close']:,.1f}｜停損約 {c['stop_est']:,.1f}｜+2R 約 {c['target_est']:,.1f}"
                     f"｜最大虧損約 {c['risk_est']:,.0f}｜保證金約 {c['margin_est']:,.0f}"
                     f"（準備 3 倍 {c['margin_est'] * PARAMS.margin_mult:,.0f}）")
    return "\n".join(lines) + blocked_text(st) + thin_text(st)


def run_post(data: dict, index_df: pd.DataFrame, futures: dict, names: dict, rates: dict, alerts: dict,
             today: str, themes: dict | None = None, short_themes: dict | None = None) -> str | None:
    """盤後：今天有新的日 K 才結算（休市日不動作）。回傳推播文字。"""
    st = load()
    prepped = {c: bt.prepare(df, PARAMS) for c, df in data.items() if len(df) > 80}
    if index_df.empty or last_date(index_df) != today:
        log.info("加權指數還沒有今天的日 K（休市或資料未更新），不結算")
        return None
    day = index_df.index[-1]
    if st.get("last_date") == today:
        log.info("今天已結算過")
        return ""
    mkt = bool(bt.market_ok(index_df).iloc[-1])
    shorts_on = shorts_enabled()
    mkt_s = shorts_on and bool(bt.market_ok_short(index_df).iloc[-1])  # 大盤空頭（多頭濾網的鏡像）才開新空單
    regime = regime_of(mkt, mkt_s, shorts_on)
    events = settle(st, day, prepped, rates) if st.get("last_date") else []
    st["plan"] = make_plan(st, day, prepped, futures, names, rates, alerts, mkt, themes, short_ok=mkt_s, short_themes=short_themes)
    st["last_date"], st["regime"] = today, regime
    msg = report(st, day, events, mkt, prepped, regime)
    save(st)
    write_statement("B", st, day, prepped)
    extra = run_variants(st, day, data, prepped, index_df, futures, names, rates, alerts, today, themes, mkt)
    strong_text = ""
    try:      # 強勢股交易員 S（trade_strong.enabled 才有；出任何錯都不能影響 B 與其他帳）
        from . import strong
        strong_text = strong.run_post(day, today, prepped, index_df, futures, names, rates, alerts, themes)
    except Exception as e:  # noqa: BLE001
        log.warning("強勢股交易員 S 結算失敗：%s", e)
    return msg + ("\n\n" + extra if extra else "") + ("\n\n" + strong_text if strong_text else "")


def write_statement(name: str, st: dict, day: pd.Timestamp, prepped: dict) -> None:
    """結算完把這個帳的成交明細寫成 state/trade/statement_<帳>.md（trade/statement.py）。失敗只記警告，不影響結算與推播。"""
    try:
        from . import statement
        statement.write(name, st, statement.closes_of(st, day, prepped))
    except Exception as e:  # noqa: BLE001
        log.warning("成交明細（%s）寫入失敗：%s", name, e)


def _line(label: str, st: dict, day: pd.Timestamp, prepped: dict, tier: bool) -> str:
    mtm = 0.0
    for x in st["positions"]:
        close = float(prepped[x["code"]]["close"].get(day, x["entry"])) if x["code"] in prepped else x["entry"]
        mtm += x.get("side", 1) * (close - x["entry"]) * x["mult"] * x["qty"] + x["realized"]
    total = st["equity"] + mtm
    closed = st["closed"]
    win = f"｜勝率 {sum(c['pnl'] > 0 for c in closed) / len(closed):.0%}" if closed else ""
    plan = "、".join(f"{c['code']} {c['name']} {'放空 ' if c.get('side', 1) < 0 else ''}{c['qty']}口"
                    + (f"（{c.get('risk_pct', 0):.0%}）" if tier else "")
                    for c in st.get("plan", [])) or "無"
    return (f"{label}\n  權益 {total:,.0f}（{total / st['capital'] - 1:+.1%}）｜持倉 {len(st['positions'])}｜"
            f"已平倉 {len(closed)}{win}\n  明天：{plan}")


def run_variants(base_st: dict, day: pd.Timestamp, data: dict, prepped: dict, index_df: pd.DataFrame,
                 futures: dict, names: dict, rates: dict, alerts: dict, today: str, themes: dict | None,
                 mkt: bool) -> str:
    """並排模擬：config trade_paper.variants 有列的對照帳（A、T3、Q3、L）各自一個模擬帳戶，和 B 同一天結算。
    回傳比較區塊（純模擬，不下單）；沒有開任何對照帳（預設）就回空字串，報告只有 B。"""
    active = active_variants()
    if not active:
        return ""
    scores = quality_scores(day, prepped, index_df)
    lines = [f"📊 並排模擬（純模擬、不下單；B 是現行規則，{'、'.join(active)} 是對照組，累積實績後再決定要不要換）",
             _line("B 現行：每筆 2%、最多 3 檔", base_st, day, prepped, False)]
    for name, (label, p) in active.items():
        try:
            vst = load(name)
            if vst.get("last_date") != today:
                events = settle(vst, day, prepped, rates, p) if vst.get("last_date") else []
                vst["plan"] = make_plan(vst, day, prepped, futures, names, rates, alerts, mkt, themes, p, scores)
                vst["last_date"], vst["regime"] = today, "多頭" if mkt else "空頭／盤整"
                vst["last_events"] = events
                save(vst, name)
            lines.append(_line(label, vst, day, prepped, bool(p.tier_risk)))
        except Exception as e:  # noqa: BLE001 — 對照組出錯不能影響主帳戶
            log.warning("並排模擬 %s 失敗：%s", name, e)
    return "\n".join(lines)


def last_date(df: pd.DataFrame) -> str:
    ts = df.index[-1]
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Taipei")
    return f"{ts:%Y-%m-%d}"


def run_pre(env: tuple[str, str] | None = None) -> str:
    """env：overnight.build() 的（文字, 燈號），夜盤／美股／亞股的開盤前環境，放在大盤多空下面當參考（不擋單）。"""
    st = load()
    regime = st.get("regime")  # 多頭／空頭／盤整（放空打開之後），舊檔是「空頭／盤整」
    mkt = regime == "多頭"
    head = f"🌅 進出場（模擬）盤前 {now_tw():%m/%d}｜大盤：{market_text(mkt, regime, '今天')}"
    pos = "、".join(f"{x['code']} {bt.label(x['name'], x['mult'])}" + ("（空單，" if x.get("side", 1) < 0 else "（")
                    + f"停損 {x['stop']:,.1f}" + (("，開盤回補" if x.get("side", 1) < 0 else "，開盤出場") if x["exit_next"] else "") + "）"
                    for x in st.get("positions", []))
    env_lines = []
    if env and env[0]:
        env_lines = [env[0]]
        if env[1] == "red" and mkt:
            env_lines.append("⚠️ 加權日線雖是多頭，但隔夜環境偏空：下面的計劃先當候補名單，不要一開盤就追。")
        if regime == "空頭" and st.get("plan"):  # 上面的燈號是看做多的跳空下殺風險；空單怕的是開盤跳空上漲
            env_lines.append("⚠️ 上面的隔夜燈號是看做多的跳空下殺風險；放空要留意的是開盤跳空上漲，請自己對照夜盤與美股，"
                             "下面的放空計劃先當候補名單，不要一開盤就追空。")
    return "\n".join([head, *env_lines, f"持倉：{pos}" if pos else "持倉：無", "", plan_text(st, mkt, "今天", regime)])


def push(text: str | None) -> None:
    if text:
        notify.send(text, channel=CHANNEL)


def is_weekday(dt: datetime | None = None) -> bool:
    return (dt or now_tw()).weekday() < 5
