"""強勢股交易員 S 帳（2026-12-31 使用者：再開一個 50 萬帳戶的交易員，做選股組強勢標的的股票期貨；強勢標的要有加碼策略，
風險可以放大一點，不然波動大一下就停損、賺不到一小波段）。

純模擬、不下單，和模擬帳 B 一樣：機器人只記帳與提醒。帳戶檔 state/trade/paper_S.json，config/settings.yaml 的 trade_strong 設定
（enabled 預設關：關著時整套完全不動作，B 帳、AI 帳、實單帳都不受影響）。

和 B 帳（trade/paper.py）的差別——B 是「一套規則、只在大盤多頭做多／大盤空頭放空」，S 是「只做領漲股的多單」：
  ・標的：相對強勢——多頭排列（收盤 > 20 日線 > 60 日線）、近 120 日漲幅在全體前 20%（rs_min）、近 20 日漲幅比加權指數多（rel_min）；
    大盤盤整時照樣收這種領漲股的多單（bear_long），不像 B 一樣整個停手；大盤空頭（bear_block）不開新倉——2026-12-31 回測：領漲股在空頭
    5 年平均 -0.32R、10 年 -0.12R，盤整約 0。進場訊號還是日 K 的突破／拉回。
    選股組強勢標的名單上的股票（今天盤中各份名單、昨晚盤後那份）同一天好幾檔都合格時排前面（list_first）；名單沒有歷史，沒辦法回測，
    所以預設只當排序加分；list_only 打開＝只做名單上的（名單上多數沒有股票期貨，機會會很少）。
  ・流動性：20 日平均成交值要夠（min_value_yi，另外還要過 trade_liquidity 的全域下限），口數另外不超過成交值的一定比例（cap_value_pct）。
  ・風險放大：每筆風險 risk_pct（預設 3%，B 是 2%）、停損放寬到 atr_mult×ATR（預設 3，B 是 1.5）：強勢股一天震幅大，停太近一洗就出場
    （回測：3 天內被停損的比例 1.5 ATR 26%、2.5 ATR 7.7%、3 ATR 3.7%；每筆平均 R 差不多，但組合的報酬與回撤在 5 年、10 年都比較好）。
  ・出場：+2R 不先賣一半（half_out），讓利潤跑；收盤跌破 20 日線隔天開盤出場，或移動停損（trail_atr）。
  ・分批與加碼（scale）：先進一部分（init_frac）當試單，確認走強再補：breakout＝漲到試單價 + add_r×R 就補（突破一直追，預設）；
    pullback＝漲過 pb_min_r×R 之後拉回到 10 日線附近、收盤站穩，隔天開盤補；補完停損拉到試單價（成本）以上。空字串＝一次進滿。
    （回測：兩種補法差不多，分批比一次進滿的回撤小；突破補在 10 年期的每筆平均 R 比較高。）
結算邏輯直接用回測引擎 trade/backtest.py 的 _strong_day／_strong_add（同一份程式，不是照抄），進場與選股的規則也和引擎 run() 逐筆對照
（tests/test_trade_strong_ledger.py：同一份資料，帳本和引擎的每一筆進出場日、價位、口數、損益、原因、期末權益都一樣）。

限制（寫在報告裡也要老實說）：
  ・流動性只看現貨成交值：期貨自己的成交量、未平倉量、買賣價差我們拿不到，股票期貨比現貨冷門，現貨夠熱不保證期貨好成交。
  ・模擬用股價代替期貨價、固定滑價比例；強勢股突破時的追價滑價在真實行情會比較大。
  ・回測區間的平均成績很不穩（單次回測的平均 R 誤差幾乎和平均一樣大），README 有每個選項的結果與誤差範圍。
"""
from __future__ import annotations

import logging
import math

import pandas as pd

from .. import config
from . import backtest as bt
from . import liquidity, paper

log = logging.getLogger(__name__)

LEDGER = "S"
TITLE = "強勢股交易員 S"
LIST_KIND = "選股組強勢標的"

# 設定的預設值（config/settings.yaml 的 trade_strong 缺的欄位用這裡；壞值也用這裡，不丟錯）。
# 預設值照 2026-12-31 的雲端回測（README「強勢股交易員」）挑的。
DEFAULTS: dict = {
    "enabled": False,
    "risk_pct": 0.03,        # 每筆風險（占權益）
    "max_pos": 4,            # 最多同時幾檔
    "atr_mult": 3.0,         # 停損＝進場價 − atr_mult × ATR
    "margin_mult": 3.0,      # 每口準備幾倍原始保證金
    "half_out": False,       # 漲到 +2R 要不要先賣一半
    "trail_atr": 0.0,        # >0＝移動停損（最高價 − trail_atr×ATR，只往上）；0＝不用
    "exit_ma": "ma20",       # 收盤跌破這條線，隔天開盤出場
    "time_stop": 10,         # 持有幾天還沒到 +1R（而且沒補過碼）就出場
    "scale": "breakout",     # 分批：""＝一次進滿、"pullback"＝拉回補、"breakout"＝突破補
    "init_frac": 0.5,        # 第一批佔滿額的比例
    "add_frac": 0.5,         # 每次補的比例
    "max_adds": 1,           # 最多補幾次
    "add_r": 1.0,            # 突破補：每漲幾 R 補一次
    "pb_ma": "ma10",         # 拉回補：拉回到這條均線附近
    "pb_min_r": 1.0,         # 拉回補：先漲過幾 R 才算「漲過再拉回」
    "rs_min": 0.8,           # 近 120 日漲幅百分位下限
    "rel_min": 0.0,          # 近 20 日漲幅要比加權指數多多少（0.03＝多 3 個百分點）
    "rs_trend": True,        # 要不要求個股自己多頭排列
    "bear_long": True,       # 大盤不是多頭（空頭／盤整）時也收領漲股的多單
    "bear_block": True,      # 但大盤「空頭」不開新倉（只有盤整才收）；回測領漲股在空頭是賠的
    "rank_by": "rs",         # 候選多過名額時的排序：rs＝漲幅百分位、vr＝量比
    "min_value_yi": 2.0,     # S 帳自己的 20 日平均成交值下限（億元）
    "cap_value_pct": 0.0,    # 口數上限：名目金額 ≤ 20 日均成交值 × 此比例；0＝不限
    "long_lock": True,       # 開盤一字漲停買不到就放棄
    "list_first": True,      # 選股組強勢標的名單上的股票同一天好幾檔合格時排前面（名單沒有歷史，沒辦法回測）
    "list_only": False,      # True＝只做選股組強勢標的名單上的（名單要 AI 進出場判斷開著才會存檔；沒有名單就整天不動）
}
_CHOICES = {"exit_ma": ("ma10", "ma20", "ma60"), "scale": ("", "pullback", "breakout"), "pb_ma": ("ma10", "ma20"),
            "rank_by": ("rs", "vr")}
_BOOLS = ("enabled", "half_out", "rs_trend", "bear_long", "bear_block", "long_lock", "list_first", "list_only")
_INTS = ("max_pos", "time_stop", "max_adds")
_LIMITS = {"risk_pct": (0.001, 0.2), "max_pos": (1, 20), "atr_mult": (0.5, 10.0), "margin_mult": (1.0, 10.0), "trail_atr": (0.0, 10.0),
           "time_stop": (1, 60), "init_frac": (0.1, 1.0), "add_frac": (0.1, 1.0), "max_adds": (0, 5), "add_r": (0.2, 5.0),
           "pb_min_r": (0.0, 5.0), "rs_min": (0.0, 1.0), "rel_min": (-1.0, 1.0), "min_value_yi": (0.0, 1e6),
           "cap_value_pct": (0.0, 1.0)}


def _bool(v, default: bool) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(v) if isinstance(v, (bool, int, float)) else default


def settings() -> dict:
    """trade_strong 設定：缺的、壞的（不是數字、超出合理範圍、選項不在清單）欄位一律用 DEFAULTS，不丟錯。"""
    over = config.settings().get("trade_strong") or {}
    if not isinstance(over, dict):
        over = {}
    out = dict(DEFAULTS)
    for k, default in DEFAULTS.items():
        v = over.get(k)
        if v is None:
            continue
        if k in _BOOLS:
            out[k] = _bool(v, default)
        elif k in _CHOICES:
            s = "" if v is None else str(v).strip().lower()
            if s in _CHOICES[k]:
                out[k] = s
            else:
                log.warning("trade_strong.%s 的設定值 %r 不在 %s 裡，改用預設 %r", k, v, list(_CHOICES[k]), default)
        else:
            try:
                x = float(v)
            except (TypeError, ValueError):
                log.warning("trade_strong.%s 的設定值 %r 不是數字，改用預設 %s", k, v, default)
                continue
            lo, hi = _LIMITS[k]
            if not math.isfinite(x) or not lo <= x <= hi:
                log.warning("trade_strong.%s 的設定值 %s 超出合理範圍 [%s, %s]，改用預設 %s", k, x, lo, hi, default)
                continue
            out[k] = int(x) if k in _INTS else x
    return out


def enabled() -> bool:
    return bool(settings()["enabled"])


def floor() -> float:
    """S 帳的流動性下限（元）：自己的 min_value_yi 和全域 trade_liquidity 取比較高的那個。"""
    return max(float(settings()["min_value_yi"]) * liquidity.YI, liquidity.min_value())


def params(cfg: dict | None = None) -> bt.Params:
    """S 帳用的回測引擎參數（strong 模式、只做多）。本金與交易成本照 trade_paper（純模擬帳共用），和 B 一樣。"""
    c = cfg or settings()
    sim = paper.settings()
    return bt.Params(capital=sim["capital"], risk_pct=c["risk_pct"], max_pos=int(c["max_pos"]), atr_mult=c["atr_mult"],
                     margin_mult=c["margin_mult"], exit_ma=c["exit_ma"], time_stop=int(c["time_stop"]), strong=True,
                     half_out=c["half_out"], trail_atr=c["trail_atr"], scale=c["scale"], init_frac=c["init_frac"],
                     add_frac=c["add_frac"], max_adds=int(c["max_adds"]), add_r=c["add_r"], pb_ma=c["pb_ma"], pb_min_r=c["pb_min_r"],
                     bear_long=c["bear_long"], bear_block=c["bear_block"], rs_all=True, rs_min=c["rs_min"], rel_min=c["rel_min"], rs_trend=c["rs_trend"],
                     rank_by=c["rank_by"], min_value=max(c["min_value_yi"] * liquidity.YI, liquidity.min_value()),
                     cap_value_pct=c["cap_value_pct"], long_lock=c["long_lock"], longs=True, shorts=False,
                     breakout_n=paper.PARAMS.breakout_n, vol_ratio=paper.PARAMS.vol_ratio,
                     fee=sim["fee_per_side"], tax=sim["tax_rate"], slip=sim["slippage"])


# ---------------------------------------------------------------- 帳戶

def load() -> dict:
    return paper.load(LEDGER)


def save(st: dict) -> None:
    paper.save(st, LEDGER)


def to_trade(x: dict) -> bt.Trade:
    """帳戶裡的一筆持倉 → 回測引擎的 Trade（讓 _strong_day／_strong_add 直接算這一天）。"""
    return bt.Trade(code=x["code"], setup=x.get("setup", ""), contract=x["contract"], mult=int(x["mult"]), qty=int(x["qty"]),
                    entry_date=x["entry_date"], entry=float(x["entry"]), stop=float(x["stop"]), half_done=bool(x.get("half_done")),
                    realized=float(x["realized"]), days=int(x["days"]), r0=float(x["r0"]), qty0=int(x["qty0"]),
                    exit_next=x.get("exit_next") or "", adds=int(x.get("adds", 0)), unit=int(x.get("unit") or x["qty0"]),
                    base=float(x["base"]), bought=int(x["bought"]), peak=float(x["peak"]), add_next=bool(x.get("add_next")))


def sync(x: dict, t: bt.Trade) -> None:
    """引擎算完這一天，把會變的欄位寫回帳戶的持倉。"""
    x.update(qty=int(t.qty), entry=float(t.entry), stop=float(t.stop), half_done=bool(t.half_done), realized=float(t.realized),
             days=int(t.days), exit_next=t.exit_next, adds=int(t.adds), bought=int(t.bought), peak=float(t.peak),
             add_next=bool(t.add_next))


def _label(x: dict) -> str:
    return f"{x['code']} {bt.label(x['name'], x['mult'])}"


def settle(st: dict, day: pd.Timestamp, prepped: dict, rates: dict, p: bt.Params | None = None) -> list[str]:
    """用當天日 K 結算：開盤成交昨天的計劃（先進第一批）、再逐檔跑引擎的一天（補碼、停損、出場）。回傳要推播的事件。
    計劃的口數只是參考，成交那天照實際開盤價與當時的權益、準備金重算（和回測引擎一樣）。"""
    p = p or params()
    events: list[str] = []
    for plan in st.get("plan", []):
        code = plan["code"]
        if len(st["positions"]) >= p.max_pos or any(x["code"] == code for x in st["positions"]):
            continue
        d = prepped.get(code)
        if d is None or day not in d.index:
            continue
        row = d.loc[day]
        entry, a = float(row["open"]), float(plan["atr"])
        if not entry or a != a:
            continue
        name = f"{code} {plan['name']}"
        if p.long_lock and bt.locked_up(row, paper._prev_close(d, day)):
            events.append(f"⏭ {name} 開盤一字漲停鎖死，買不到，放棄")
            continue
        stop = entry - p.atr_mult * a
        rate = rates.get(code, p.margin_rate)
        used = sum(bt.reserve(x["entry"], x["mult"], x["qty"], rates.get(x["code"], p.margin_rate), p) for x in st["positions"])
        cap = 0.0
        if p.cap_value_pct:
            v20 = plan.get("val20")
            cap = p.cap_value_pct * float(v20) if v20 is not None and v20 == v20 else 1e-9
        contract, mult, full = bt.size(st["equity"], entry, stop, plan["info"], p, rate, used, 1, cap)
        if not full:
            events.append(f"⏭ {name} 開盤 {entry:,.1f}，風險或 {p.margin_mult:g} 倍保證金準備金不足、算不出 1 口，放棄")
            continue
        qty, unit = full, full
        if p.scale and full >= 2:
            qty = max(1, int(full * p.init_frac))
            unit = max(1, int(round(full * p.add_frac)))
        c = bt.pcost(p, entry, mult, qty)
        pos = {"code": code, "name": plan["name"], "setup": plan["setup"], "contract": contract, "mult": mult, "qty": qty, "qty0": full,
               "entry_date": str(day.date()), "entry": entry, "stop": stop, "r0": entry - stop, "realized": -c, "half_done": False,
               "days": 0, "exit_next": "", "base": entry, "bought": qty, "unit": unit, "peak": entry, "adds": 0, "add_next": False}
        pos["fills"] = [paper.fill_rec("in", day, entry, qty, mult, st, why=entry_why(plan, st.get("regime")))]
        st["positions"].append(pos)
        part = f"（滿額 {full} 口，先進 {qty} 口，其餘等補碼）" if qty < full else ""
        events.append(f"🟢 S 模擬進場 {code} {bt.label(plan['name'], mult)}｜{contract} {qty} 口{part} @ {entry:,.1f}"
                      f"｜停損 {stop:,.1f}｜{plan['setup']}")
    st["plan"] = []
    trades = {x["code"]: to_trade(x) for x in st["positions"]}
    open_t = list(trades.values())
    for x in list(st["positions"]):
        d = prepped.get(x["code"])
        if d is None or day not in d.index:
            continue
        row = d.loc[day]
        t = trades[x["code"]]
        t.days += 1
        before_exit, before_add = t.exit_next, t.add_next
        rec: list = []
        px, reason = bt._strong_day(t, row, p, rates, open_t, st["equity"], rec)
        sync(x, t)
        label = _label(x)
        for kind, price, q in rec:
            if kind == "add":
                x.setdefault("fills", []).append(paper.fill_rec("add", day, price, q, x["mult"], st))
                events.append(f"➕ S 補碼 {label} {q} 口 @ {price:,.1f}｜共 {x['qty']} 口，均價 {x['entry']:,.1f}，停損拉到 {x['stop']:,.1f}")
            elif q >= 1:
                x.setdefault("fills", []).append(paper.fill_rec("half", day, price, q, x["mult"], st))
                events.append(f"🎯 S {label} 到 +{p.take_r:g}R {price:,.1f}，先出 {q} 口，停損移到成本")
            else:
                events.append(f"🎯 S {label} 到 +{p.take_r:g}R {price:,.1f}，只有 1 口不分批，停損移到成本")
        if px is None:
            if t.exit_next and not before_exit:
                why = {"跌破均線": f"收盤跌破 {p.exit_ma[2:]} 日線", "時間停損": f"持有 {t.days} 天未達 +1R"}.get(t.exit_next, t.exit_next)
                events.append(f"⚠️ S {label} {why}，明天開盤出場")
            elif t.add_next and not before_add:
                events.append(f"👀 S {label} 漲過再拉回 {p.pb_ma[2:]} 日線附近、收盤站穩，明天開盤補碼")
            continue
        x.setdefault("fills", []).append(paper.fill_rec("out", day, px, x["qty"], x["mult"], st))
        pnl = t.realized + (px - t.entry) * t.mult * t.qty - bt.pcost(p, px, t.mult, t.qty)
        r = pnl / (t.r0 * t.mult * t.qty0) if t.r0 > 0 else 0
        st["equity"] += pnl
        st["positions"].remove(x)
        open_t.remove(t)
        st["closed"].append({**x, "exit_date": str(day.date()), "exit": px, "pnl": round(pnl), "r": round(r, 2), "reason": reason})
        events.append(f"{'🔴' if pnl < 0 else '✅'} S 模擬出場 {label} @ {px:,.1f}（{reason}）｜損益 {pnl:+,.0f}（{r:+.1f}R）")
    return events


def entry_why(plan: dict, regime: str | None = None) -> str:
    """進場理由（成交明細用）：型態、領漲程度、名單、題材、當時大盤。"""
    parts = [str(plan.get("setup") or "")]
    if plan.get("rs") is not None:
        parts.append(f"近 120 日漲幅前 {max(1, round((1 - float(plan['rs'])) * 100))}%")
    if plan.get("rel20") is not None:
        parts.append(f"近 20 日比大盤多 {float(plan['rel20']) * 100:+.0f} 個百分點")
    if plan.get("val20_yi") is not None:
        parts.append(f"20 日均成交值 {float(plan['val20_yi']):.1f} 億")
    if plan.get("src"):
        parts.append(str(plan["src"]))
    if plan.get("theme"):
        parts.append(f"題材 {plan['theme']}")
    if regime:
        parts.append(f"計劃當時大盤 {regime}")
    return "｜".join(x for x in parts if x)


# ---------------------------------------------------------------- 計劃

def rs_ranks(prepped: dict, day: pd.Timestamp) -> dict[str, float]:
    """這一天全體標的近 120 日漲幅的百分位（0～1，越大越強）；和引擎的 rank(axis=1, pct=True) 同一個算法。"""
    vals = {c: d["ret120"].get(day, float("nan")) for c, d in prepped.items() if day in d.index}
    s = pd.Series(vals, dtype=float).rank(pct=True)
    return {c: float(v) for c, v in s.items() if v == v}


def regime_of(index_df: pd.DataFrame, day: pd.Timestamp) -> str:
    if bool(bt.market_ok(index_df).get(day, False)):
        return "多頭"
    return "空頭" if bool(bt.market_ok_short(index_df).get(day, False)) else "盤整"


def make_plan(st: dict, day: pd.Timestamp, prepped: dict, futures: dict, names: dict, rates: dict, alerts: dict,
              index_df: pd.DataFrame, p: bt.Params | None = None, themes: dict | None = None,
              listed: dict | None = None, list_first: bool = False, list_only: bool = False) -> list[dict]:
    """今天收盤的訊號 → 明天的計劃。條件（和回測引擎的強勢股模式一樣）：
    大盤多頭：突破／拉回訊號 + 相對強勢；大盤不是多頭：bear_long 開著才收，同樣要相對強勢；20 日平均成交值 ≥ 下限；不是處置股、沒持有。
    排序：分數（領漲百分位或量比）高的先；list_first 開著時，選股組強勢標的名單上的股票排在前面。取前 max_pos×2 檔（成交那天才看空位與口數）。
    口數算不出 1 口的留在計劃裡但 qty＝0（成交那天用開盤價重算，可能就做得了），報告把它們列在「做不了」；流動性不夠的記在 st["thin"]。"""
    p = p or params()
    themes, listed = themes or {}, listed or {}
    st["blocked"], st["thin"] = [], []
    mkt = bool(bt.market_ok(index_df).get(day, False))
    if not mkt and not p.bear_long:
        return []
    if not mkt and p.bear_block and bool(bt.market_ok_short(index_df).get(day, False)):
        return []                  # 大盤空頭：領漲股回測也是賠的，不開新倉（盤整才收）
    held = {x["code"] for x in st["positions"]}
    ranks = rs_ranks(prepped, day)
    ic = index_df["close"]
    idx20 = float((ic / ic.shift(20) - 1).get(day, float("nan")))
    cands = []
    for code, d in prepped.items():
        if day not in d.index or code in held or any("處置" in a for a in alerts.get(code, [])):
            continue
        row = d.loc[day]
        sig_a = bool(row["sig_a"]) and "突破" in p.setups
        sig_b = bool(row["sig_b"]) and "拉回" in p.setups
        val = d["val20"].get(day, float("nan"))
        if p.min_value and not val >= p.min_value:
            if row["sig_a"] or row["sig_b"]:
                st["thin"].append({"code": code, "name": names.get(code, code), "setup": "突破" if row["sig_a"] else "拉回", "side": 1,
                                   "val": None if val != val else round(float(val))})
            continue
        if not (sig_a or sig_b):
            continue
        rs = ranks.get(code, float("nan"))
        rel = float(row["ret20"]) - idx20
        if p.rs_trend and not (row["close"] > row["ma20"] > row["ma60"]):
            continue
        if not (rs >= p.rs_min and rel >= p.rel_min):
            continue
        score = float(row["vr"]) if p.rank_by != "rs" else (0.0 if rs != rs else rs)
        if sig_a:
            cands.append((score, code, "突破", rs, rel, val, row))
        elif sig_b:
            cands.append((score * 0.5, code, "拉回", rs, rel, val, row))
    cands.sort(key=lambda c: (c[0], c[1], c[2]), reverse=True)
    if list_first and listed:      # 名單上的先、同一組裡維持原本的排序
        cands = [c for c in cands if c[1] in listed] + [c for c in cands if c[1] not in listed]
    if list_only:                  # 只做名單上的（沒有名單＝今天沒東西可做）
        cands = [c for c in cands if c[1] in listed]
    used = sum(bt.reserve(x["entry"], x["mult"], x["qty"], rates.get(x["code"], p.margin_rate), p) for x in st["positions"])
    out, seen = [], set()
    for score, code, setup, rs, rel, val, row in cands:
        if code in seen:
            continue
        seen.add(code)
        close, a = float(row["close"]), float(row["atr"])
        stop = close - p.atr_mult * a
        info = futures.get(code, {})
        cap = (p.cap_value_pct * float(val) if val == val else 1e-9) if p.cap_value_pct else 0.0
        contract, mult, full = bt.size(st["equity"], close, stop, info, p, rates.get(code, p.margin_rate), used, 1, cap)
        qty = max(1, int(full * p.init_frac)) if (p.scale and full >= 2) else full
        item = {"code": code, "name": names.get(code, code), "setup": setup, "theme": themes.get(code, ""), "atr": a, "close": close,
                "vr": float(row["vr"]), "rs": rs, "ret20": float(row["ret20"]), "rel20": rel, "val20": float(val),
                "val20_yi": float(val) / liquidity.YI, "info": info, "contract": contract, "mult": mult, "qty": qty, "qty_full": full,
                "stop_est": stop, "target_est": close + p.take_r * (close - stop),
                "margin_est": paper.margin(close, mult, qty, rates.get(code, p.margin_rate)),
                "risk_est": (close - stop) * mult * full, "side": 1}
        if code in listed:
            item["src"] = f"📌{listed[code]}"
        out.append(item)
        if len(out) >= p.max_pos * 2:
            break
    for c in out:
        if not c["qty"]:
            m = bt.MINI if (c["info"] or {}).get("mini") else bt.STD
            one = (c["close"] - c["stop_est"]) * m
            cap_risk = st["equity"] * p.risk_pct
            c["why_blocked"] = ((f"一口停損虧損約 {one:,.0f} 超過每筆上限 {cap_risk:,.0f}（要做 1 口需本金約 {one / p.risk_pct:,.0f}）"
                                 if one > cap_risk else "準備金或成交值容量不足（扣掉其他持倉後）") if c["info"] else "沒有股票期貨")
            st["blocked"].append({k: c[k] for k in ("code", "name", "setup", "why_blocked")})
    return out


# ---------------------------------------------------------------- 報告

def plan_text(st: dict, regime: str, when: str = "明天", p: bt.Params | None = None) -> str:
    p = p or params()
    free = max(0, p.max_pos - len(st["positions"]))
    rows = [c for c in st.get("plan", []) if c.get("qty")]
    head = f"📋 S {when}計劃（領漲股的突破／拉回，開盤進場；空位 {free} 檔）"
    if not rows:
        what = {"多頭": "沒有符合條件的領漲股", "空頭": "大盤空頭，沒有符合條件的領漲股", "盤整": "大盤盤整，沒有符合條件的領漲股"}.get(regime, "沒有符合條件的標的")
        if regime != "多頭" and not p.bear_long:
            what = f"大盤{regime}，不開新倉"
        elif regime == "空頭" and p.bear_block:
            what = "大盤空頭，不開新倉（回測領漲股在空頭是賠的，盤整才收）"
        if st.get("list_note"):
            what += f"（{st['list_note']}）"
        lines = [f"📋 S {when}計劃：{what}" + ("（持倉已滿）" if not free else "")]
    else:
        lines = [head]
        for c in rows:
            part = f"先進 {c['qty']} 口（滿額 {c['qty_full']} 口）" if c["qty"] < c["qty_full"] else f"{c['qty']} 口"
            lines.append(f"・{c['code']} {c['name']}" + (f"〔{c['theme']}〕" if c.get("theme") else "")
                         + f"｜{c['setup']}｜{c['contract']} {part}｜參考價 {c['close']:,.1f}｜停損約 {c['stop_est']:,.1f}"
                         f"｜滿額最大虧損約 {c['risk_est']:,.0f}｜前 {max(1, round((1 - c['rs']) * 100))}% 領漲、近 20 日比大盤多 {c['rel20'] * 100:+.0f} 點"
                         f"｜20 日均成交值 {c['val20_yi']:.1f} 億" + (f"｜{c['src']}" if c.get("src") else ""))
    blocked = [c for c in st.get("plan", []) if not c.get("qty")]
    if blocked:
        lines += ["", "👀 領漲股有訊號，但口數算不出來（成交那天用開盤價重算，可能就做得了）"]
        for c in blocked[:4]:
            lines.append(f"・{c['code']} {c['name']}｜{c['setup']}｜{c.get('why_blocked', '')}")
    return "\n".join(lines) + paper.thin_text(st, floor=p.min_value)


def regime_note(regime: str, p: bt.Params) -> str:
    """大盤階段後面的括號：這個階段 S 會不會開新倉。"""
    if regime == "多頭":
        return ""
    if not p.bear_long or (regime == "空頭" and p.bear_block):
        return "（不開新倉）"
    return "（照樣收領漲股的多單）"


def report(st: dict, day: pd.Timestamp, events: list[str], regime: str, prepped: dict, p: bt.Params | None = None) -> str:
    p = p or params()
    eq, mtm = st["equity"], 0.0
    lines = [f"📈 {TITLE}（模擬 {st['capital'] / 10000:g} 萬）盤後 {day:%m/%d}", f"大盤：{regime}" + regime_note(regime, p)]
    if events:
        lines += ["", "【今天】"] + events
    if st["positions"]:
        lines += ["", "【持倉】"]
        for x in st["positions"]:
            close = float(prepped[x["code"]]["close"].get(day, x["entry"])) if x["code"] in prepped else x["entry"]
            u = (close - x["entry"]) * x["mult"] * x["qty"] + x["realized"]
            mtm += u
            more = f"（滿額 {x['qty0']}，已補 {x.get('adds', 0)} 次）" if x["qty0"] != x["qty"] or x.get("adds") else ""
            lines.append(f"・{_label(x)} {x['contract']} {x['qty']} 口{more}｜成本 {x['entry']:,.1f} 現價 {close:,.1f}"
                         f"｜未實現 {u:+,.0f}｜停損 {x['stop']:,.1f}｜第 {x['days']} 天")
    total = eq + mtm
    closed = st["closed"]
    wins = [c for c in closed if c["pnl"] > 0]
    lines += ["", f"💰 權益 {total:,.0f}（已實現 {eq:,.0f}）｜起始 {st['capital']:,.0f}｜報酬 {total / st['capital'] - 1:+.1%}",
              f"已平倉 {len(closed)} 筆，勝率 {len(wins) / len(closed):.0%}" if closed else "已平倉 0 筆"]
    if st.get("sim"):
        lines.append(paper.cost_note())
    lines += ["", plan_text(st, regime, "明天", p)]
    return "\n".join(lines)


# ---------------------------------------------------------------- 每天一次

def listed_codes(today: str) -> dict[str, str]:
    """選股組強勢標的名單上的股票 {代號: 標題}：今天盤中各份名單、加上昨晚盤後那份（AI 進出場判斷開著才有存檔；沒存檔就是空的）。失敗回空。"""
    out: dict[str, str] = {}
    try:
        from . import ai_judge
        for n in ai_judge.notes_for_pre(today):
            if n.get("kind") == LIST_KIND and int(n.get("side", 1)) > 0:
                for c in n.get("codes", []):
                    out.setdefault(str(c), "選股組強勢標的")
    except Exception as e:  # noqa: BLE001 — 名單讀不到只是少一點加分
        log.warning("讀選股組強勢標的名單失敗：%s", e)
    return out


def run_post(day: pd.Timestamp, today: str, prepped: dict, index_df: pd.DataFrame, futures: dict, names: dict, rates: dict,
             alerts: dict, themes: dict | None = None) -> str:
    """盤後：S 帳結算今天、排明天的計劃，回傳要附在盤後報告後面的文字。沒開（trade_strong.enabled）、今天已結算過：回空字串。
    出任何錯都不能影響其他帳：呼叫端另外包 try，這裡不吞錯。"""
    cfg = settings()
    if not cfg["enabled"]:
        return ""
    st = load()
    if st.get("last_date") == today:
        return ""
    p = params(cfg)
    events = settle(st, day, prepped, rates, p) if st.get("last_date") else []
    regime = regime_of(index_df, day)
    listed = listed_codes(today)
    st["plan"] = make_plan(st, day, prepped, futures, names, rates, alerts, index_df, p, themes, listed, cfg["list_first"], cfg["list_only"])
    st["list_note"] = (f"只做選股組強勢標的名單上的（今天名單 {len(listed)} 檔）" if cfg["list_only"] else "")
    st["last_date"], st["regime"], st["last_events"] = today, regime, events
    msg = report(st, day, events, regime, prepped, p)
    save(st)
    paper.write_statement(LEDGER, st, day, prepped)
    return "━━━━ 強勢股交易員 S（對照用的模擬帳）━━━━\n" + msg
