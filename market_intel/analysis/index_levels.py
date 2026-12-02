"""大盤均線位置與季線提醒（2026-12-02 使用者：這波反彈上來到季線會減碼，要有推播提醒）。

背景
- 系統原本只把「加權指數 > 60 日線且 20 日線 > 60 日線」當成進場濾網（trade/backtest.market_ok），沒有任何地方告訴你「反彈離季線還有多遠」。
- 股癌 EP719（12/2）也說：他提早減碼，即使後面真的跳上季線再給一段，那一段也不是他要賺的；使用者的做法是反彈到季線附近減碼。
  所以要的是：一路追蹤「離季線還差多少」，在接近、觸及、站上、跌破、觸及後回落這幾個節點各提醒一次。

做法
- 季線＝加權指數的 60 日均線（settings.yaml index_levels.ma 可改）。盤中用「到昨天為止的收盤（59 筆）＋現在的指數」估當天的均線，
  盤後用「最近 60 個收盤」。同時算 5／20／60／120／240 日線與季線的 5 日斜率（季線下彎代表壓力每天往下移）。
- 提醒分級：指數在季線下方時，離季線還差 approach_pct（預設 5／3／1.5／0.5 %）各提醒一次——一次跳過好幾級只報最近的那一級；
  離季線又拉開到 reset_pct（預設 7 %）以外才重新計（反彈失敗再來一次會重新提醒）。
  另外：盤中最高價碰到季線（touch）、站上（above）、跌破（below）、碰到之後從高點回落（reject）各一天一次。
- 只是提醒，不下單、不改任何選股分數。
"""
from __future__ import annotations

from typing import Sequence

from .. import config

DEFAULTS = {"enabled": True, "ma": 60, "approach_pct": [5.0, 3.0, 1.5, 0.5], "reset_pct": 7.0, "touch_tol_pct": 0.15,
            "reject_pct": 1.0, "start": "09:05", "note": "反彈到季線附近＝你說的減碼區"}
MA_NAMES = {5: "週線", 10: "10日線", 20: "月線", 60: "季線", 120: "半年線", 240: "年線"}
LEVEL_DAYS = (5, 20, 60, 120, 240)


def settings() -> dict:
    return {**DEFAULTS, **{k: v for k, v in ((config.settings().get("index_levels") or {}).items()) if v is not None}}


def ma_name(n: int) -> str:
    return MA_NAMES.get(int(n), f"{int(n)}日線")


# ---------------------------------------------------------------- 計算

def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def compute(closes: Sequence[float], price: float | None = None, high: float | None = None, ma: int = 60) -> dict | None:
    """closes＝到「昨天」為止的收盤（舊到新）；price＝現在的指數（盤中）。沒有 price 就把 closes 的最後一筆當成最新收盤。
    回傳 {price, high, ma{天數: 均線}, ma_days, dist_pct（要漲多少才到均線，負數＝已經在上面）, pts（差幾點）, below, slope（均線 5 日變化點數）,
    slope_day（每天平均點數）, deduct（明天會被扣掉的收盤，對照現在的指數可看均線明天往上或往下）}；資料不夠算均線回 None。"""
    cs = [float(c) for c in closes if c is not None]
    if price is not None:                 # 盤中：closes 不含今天，今天用現在的指數
        series_tail = lambda n: cs[-(n - 1):] + [float(price)] if n > 1 else [float(price)]         # noqa: E731
        last = float(price)
    else:
        series_tail = lambda n: cs[-n:]                                                             # noqa: E731
        last = cs[-1] if cs else None
    if last is None or len(cs) < ma:
        return None
    mas: dict[int, float] = {}
    for n in sorted(set(LEVEL_DAYS) | {int(ma)}):
        tail = series_tail(n)
        if len(tail) >= n:
            mas[n] = _mean(tail)
    if int(ma) not in mas:
        return None
    m = mas[int(ma)]
    # 5 日前的同一條均線（斜率）：把最後 5 筆拿掉再算
    prior = cs[:-5] if price is None else cs[:-4]       # 盤中：closes 少一天，往前推 4 筆剛好是 5 個交易日前
    slope = None
    if len(prior) >= int(ma):
        slope = m - _mean(prior[-int(ma):])
    deduct = (cs[-(int(ma) - 1)] if price is not None else cs[-int(ma)]) if len(cs) >= int(ma) else None
    hi = float(high) if high is not None else None
    return {"price": last, "high": hi, "ma": mas, "ma_days": int(ma), "level": m, "dist_pct": (m / last - 1) * 100, "pts": m - last,
            "below": last < m, "slope": slope, "slope_day": None if slope is None else slope / 5, "deduct": deduct}


# ---------------------------------------------------------------- 狀態（跨天記住提醒到哪一級）

def next_events(lv: dict, state: dict, cfg: dict | None = None, today: str = "") -> list[dict]:
    """這一輪該提醒什麼：回傳 [{"kind", "tier"?}]，並就地更新 state（呼叫端負責存檔）。
    state＝{"tiers": 已經提醒過的接近級距, "day": 日期, "sent": 今天已提醒的種類, "was_above": 上一輪指數在均線之上嗎, "above_today": 今天曾經在均線之上}。
    規則：
    - approach：指數在均線下方、離均線還差的 % 進到某一級（approach_pct）以內，那一級只提醒一次；一次跳過好幾級只報最近的那一級；
      離均線又拉開到 reset_pct 以外、或站上均線，已提醒的級距作廢（反彈失敗再來會重新提醒）；剛從上面跌破均線時不算「反彈接近」。
    - touch：今天的最高價碰到均線（含 touch_tol_pct 的誤差）；reject：碰到之後從最高點回落 reject_pct 以上；各一天一次。
    - above／below：從下面站上去、從上面跌破的那一輪各報一次（長期都在均線上方不會天天報）。"""
    cfg = cfg or settings()
    if not lv:
        return []
    if state.get("day") != today:
        state["day"], state["sent"], state["above_today"] = today, [], False
    sent: list[str] = state.setdefault("sent", [])
    tiers: list[float] = state.setdefault("tiers", [])
    prev_above = state.get("was_above")
    levels = sorted(float(x) for x in cfg["approach_pct"])
    out: list[dict] = []
    below, dist = lv["below"], lv["dist_pct"]
    tol = float(cfg["touch_tol_pct"])
    if prev_above is True and below:                      # 剛從上面跌破：不是反彈接近，級距全部當作已經過了
        tiers[:] = list(levels)
        if "below" not in sent:
            sent.append("below")
            out.append({"kind": "below"})
    elif prev_above is False and not below and "above" not in sent:
        sent.append("above")
        out.append({"kind": "above"})
    if (below and dist > float(cfg["reset_pct"])) or not below:
        tiers.clear()
    if below:
        crossed = [t for t in levels if dist <= t and t not in tiers]
        if crossed:
            tiers.extend(crossed)
            out.append({"kind": "approach", "tier": crossed[0]})
        hi = lv.get("high")
        # 今天本來就在均線之上、後來才跌下來的：最高價當然碰過均線，那不是「反彈碰到」，不報 touch／reject
        if hi is not None and hi >= lv["level"] * (1 - tol / 100) and not state.get("above_today"):
            if "touch" not in sent:
                sent.append("touch")
                out.append({"kind": "touch"})
            if "reject" not in sent and (hi / lv["price"] - 1) * 100 >= float(cfg["reject_pct"]):
                sent.append("reject")
                out.append({"kind": "reject"})
    if not below:
        state["above_today"] = True
    state["was_above"] = not below
    return out


# ---------------------------------------------------------------- 文字

def _pts(v: float) -> str:
    return f"{v:+,.0f}"


def context_line(lv: dict) -> str:
    """一行：加權、各條均線、離季線。盤前、盤後、提醒共用。"""
    n = lv["ma_days"]
    parts = [f"加權 {lv['price']:,.0f}"]
    for d in (20, n, 240):
        if d in lv["ma"] and (d != 20 or n != 20):
            parts.append(f"{ma_name(d)} {lv['ma'][d]:,.0f}")
    rel = (f"距{ma_name(n)} 還差 +{lv['dist_pct']:.1f}%（{lv['pts']:,.0f} 點）" if lv["below"]
           else f"在{ma_name(n)}之上 {-lv['dist_pct']:.1f}%（{-lv['pts']:,.0f} 點）")
    parts.append(rel)
    return "｜".join(parts)


def slope_note(lv: dict) -> str:
    if lv.get("slope_day") is None:
        return ""
    n = ma_name(lv["ma_days"])
    if lv["slope_day"] < -1:
        return f"{n}還在下彎（近 5 日每天約 {lv['slope_day']:,.0f} 點，壓力每天往下移）"
    if lv["slope_day"] > 1:
        return f"{n}上揚（近 5 日每天約 +{lv['slope_day']:,.0f} 點）"
    return f"{n}走平"


def message(ev: dict, lv: dict, chg_pct: float | None = None, cfg: dict | None = None) -> str:
    """一個提醒事件的推播文字。"""
    cfg = cfg or settings()
    n = ma_name(lv["ma_days"])
    hi = lv.get("high")
    head = {
        "approach": f"📍 大盤反彈接近{n}（級距 {ev.get('tier', 0):g}%）｜還差 {lv['dist_pct']:.1f}%（約 {lv['pts']:,.0f} 點）",
        "touch": f"🚧 加權盤中碰到{n} {lv['level']:,.0f}" + (f"（最高 {hi:,.0f}）" if hi else ""),
        "above": f"✅ 加權站上{n} {lv['level']:,.0f}",
        "below": f"⚠️ 加權跌破{n} {lv['level']:,.0f}",
        "reject": f"↩️ 加權碰到{n}後回落" + (f"（最高 {hi:,.0f}，現在 {lv['price']:,.0f}）" if hi else ""),
    }[ev["kind"]]
    others = "｜".join(f"{ma_name(d)} {lv['ma'][d]:,.0f}" for d in (20, 240) if d in lv["ma"] and d != lv["ma_days"])
    chg = f"（{chg_pct:+.2f}%）" if chg_pct is not None else ""
    lines = [head, f"加權 {lv['price']:,.0f}{chg}｜{n} {lv['level']:,.0f}" + (f"｜{others}" if others else "")]
    sl = slope_note(lv)
    if sl:
        lines.append(sl)
    if ev["kind"] in ("approach", "touch"):
        lines.append(f"💬 {cfg.get('note') or '反彈到季線附近是減碼區'}；只是提醒，不是進出場訊號")
    elif ev["kind"] == "above":
        lines.append("💬 站上要看收盤能不能守住；守不住就是碰到季線回落")
    elif ev["kind"] == "reject":
        lines.append("💬 碰到季線沒過：反彈遇到壓力，減碼的理由更明確；要不要動由你決定")
    elif ev["kind"] == "below":
        lines.append("💬 剛從上面跌破：這次不算「反彈接近」，等離季線拉開再回來才會重新提醒")
    return "\n".join(lines)
