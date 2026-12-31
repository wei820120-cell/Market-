"""AI 進出場判斷（2026-12-10 使用者：進場改由 Claude 判斷，只推「進場」與「停損／停利出場」）。

分工：程式把關、Claude 判斷。
  程式（常駐監看 watch.yml 每輪呼叫 cli 的 _trade_ai_cycle）：
    1. 盤前（pre）、收盤前（mid）、盤後（post）各產生一份「決策包」：大盤燈號、隔夜環境、候選標的（附停損、口數、題材／研究）、持倉、風險額度
       → state/trade/ai_packet/<日期>-<時段>.json（最新一份另存 latest.json）
    2. 從 AI 分支（settings trade_ai.branch）讀 Claude 寫好的決策檔，逐條驗證（口數、每筆風險 2%、最多 3 檔、3 倍保證金準備、逆大盤上限），
       通過的推進出場機器人、記進「AI 模擬帳」（state/trade/paper_AI.json，和 A／T3／Q3／L 一樣是對照帳戶）
  Claude（排程的工作階段，操作手冊 knowledge/trade_ai/RUNBOOK.md）：讀決策包，逐檔判斷「進場／先等／不做」並寫下理由，寫成決策檔推到 AI 分支。
    Claude 只能決定要不要做、做幾口、不追高價；停損（−1.5ATR）、+2R 停利、風險上限由程式算，Claude 改不了。
  停損／停利：盤中監控（realtime.yml）用即時報價提醒（trade/exit_watch.py）；收盤才成立的出場（跌破 20 日線、10 天未達 +1R）照舊盤後推。

寫入的檔案各有單一寫入者（watch.yml 和 realtime.yml 會同時改 state/，realtime 衝突時以它為準）：
  這個模組寫的 state/trade/ai_*、paper_AI.json 只由 watch.yml 寫；realtime 只讀（見 exit_watch.py）。

放空（2026-12-24 使用者：像交易員可以自己進行交易、多空都做）：大盤空頭（加權收盤 < 60 日線且 20 日線 < 60 日線，和多頭濾網互為鏡像）時，
決策包多列放空候選（日線跌破、反彈、接近跌破、盤中跌破，以及選股組、研究組的放空名單）；Claude 對放空候選說 enter ＝ 放空。
停損在進場價上方（＋1.5ATR）、+2R 在下方、風險 2%／3 檔／3 倍保證金的規則和做多一樣；不追低價用 min_entry（做多是 max_entry）。
config trade_ai.shorts 可以關（關掉＝決策包只有做多、一切和以前一樣）。

機器人只提醒、不下單。整套功能預設關閉（settings trade_ai.enabled）：關閉時 route() 原樣推播、其餘函式都不動作。
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import pandas as pd

from .. import config, notify
from ..utils import ROOT, now_tw
from . import backtest as bt
from . import holidays, liquidity, paper

log = logging.getLogger(__name__)

TRADE_DIR = ROOT / "state" / "trade"
PACKET_DIR = TRADE_DIR / "ai_packet"
LISTS_DIR = TRADE_DIR / "ai_lists"
LEVELS_PATH = TRADE_DIR / "ai_levels.json"
POOL_PATH = TRADE_DIR / "ai_pool.json"
PROCESSED_PATH = TRADE_DIR / "ai_processed.json"
REVIEW_PATH = TRADE_DIR / "ai_review.json"       # Claude 盤後寫的賺賠檢討與教訓：隔天盤前結論開頭附上，決策包也帶最近幾天的
REVIEW_MAX_CHARS = 900
LESSON_MAX, LESSON_CHARS = 3, 120
REVIEW_KEEP = 60                                 # 檢討存幾天
LEDGER = "AI"                                    # paper.load("AI") → state/trade/paper_AI.json
SLOTS = ("pre", "mid", "post")
SLOT_LABEL = {"pre": "盤前", "mid": "收盤前", "post": "盤後"}
WHEN = {"pre": "今天開盤", "mid": "收盤前（現價附近）", "post": "下個交易日開盤"}
FILL = {"pre": "open", "mid": "close", "post": "open"}   # AI 帳的成交假設：開盤價／當天收盤價
SHORT_SETUPS = ("跌破", "反彈", "盤中跌破")                 # 放空的型態（突破、拉回、盤中突破的鏡像）
SETUPS_WITH_SIGNAL = ("突破", "拉回", "盤中突破") + SHORT_SETUPS
ACTIONS = ("enter", "wait", "skip", "cancel")
MAX_ITEMS = 30
PLAN_MAX_AGE_DAYS = 4                            # 等開盤的計劃超過幾個日曆天還沒成交就丟掉（遇連假）
KEEP_DECISIONS = 400          # AI 帳的決策紀錄最多留幾筆（再多就丟最舊的）

DEFAULTS = {
    "enabled": False, "mute_lists": True, "exit_alerts": True, "exit_refresh_sec": 90, "counter_regime_max": 1, "shorts": True,
    "sim_account": False,
    "branch": "claude/trade-ai-decisions", "pending_dir": "state/trade/ai_pending",
    "pre_at": "08:20", "pre_deadline": "09:10", "mid_at": "13:00", "mid_until": "13:15", "max_candidates": 25,
    "late_notices": False, "mid_deadline": "13:20", "post_deadline": "17:30",
}


# ---------------------------------------------------------------- 設定

def settings() -> dict:
    over = config.settings().get("trade_ai") or {}
    out = dict(DEFAULTS)
    for k, v in DEFAULTS.items():
        if over.get(k) is None:
            continue
        out[k] = bool(over[k]) if isinstance(v, bool) else type(v)(over[k])
    out["sim_account"] = paper.ai_sim_account()          # 和 paper.is_sim("AI") 同一個來源：決策包算口數的帳、和帳本本金／成本的判斷不會不一致
    return out


def enabled() -> bool:
    return bool(settings()["enabled"])


def muted() -> bool:
    """開著而且要把清單類推播改成存檔。"""
    cfg = settings()
    return bool(cfg["enabled"] and cfg["mute_lists"])


def sim_account(cfg: dict | None = None) -> bool:
    """AI 帳是不是獨立的純模擬帳（config trade_ai.sim_account；預設 False＝舊行為）。"""
    return bool((cfg if cfg is not None else settings()).get("sim_account"))


def basis(real_st: dict, ai_st: dict, cfg: dict | None = None) -> dict:
    """決策包與驗證拿來算口數、名額、準備金的「實單帳」。
    sim_account 關著＝真的實單帳（舊行為：AI 單當成你的單，跟實單共用名額與準備金）；
    開著＝AI 帳自己是一個獨立的純模擬帳：權益用 AI 帳的，實單持倉不占 AI 的名額與準備金、也不列在 AI 的決策包裡。"""
    if not sim_account(cfg):
        return real_st
    return {"equity": float(ai_st["equity"]), "capital": ai_st.get("capital"), "positions": []}


def _hm(now: datetime) -> str:
    return f"{now:%H:%M}"


def _num(x, nd: int = 2):
    """JSON 友善的數字：NaN／無限大／缺值一律 None。"""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if math.isfinite(v) else None


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- 清單類推播：開著時改存檔

def _workflow() -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get("GITHUB_WORKFLOW", "")) or "local"


def _prune(directory: Path, now: datetime, keep_days: int) -> None:
    """刪掉檔名開頭日期（YYYY-MM-DD）超過 keep_days 天的舊檔。"""
    cutoff = (now - pd.Timedelta(days=keep_days)).strftime("%Y-%m-%d")
    for p in directory.glob("*"):
        if re.match(r"\d{4}-\d{2}-\d{2}", p.name) and p.name[:10] < cutoff:
            try:
                p.unlink()
            except OSError:
                pass


def note(kind: str, title: str, codes, text: str, now: datetime | None = None, side: int = 1) -> None:
    """清單類推播改成存檔：state/trade/ai_lists/<日期>-<workflow>.jsonl，一行一則。
    watch 與 realtime 各寫各的檔（同一個檔兩邊改會被 realtime 的 -X theirs 蓋掉）。
    side＝-1：這是放空的名單（選股組的弱勢標的、研究組判定受傷的股票…），決策包把它們列成放空候選；做多的名單沒有這個欄位。"""
    now = now or now_tw()
    LISTS_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"ts": _hm(now), "kind": kind, "title": title, "codes": [str(c) for c in codes][:60], "text": text[:2500],
           **({"side": -1} if side < 0 else {})}
    with (LISTS_DIR / f"{now:%Y-%m-%d}-{_workflow()}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    _prune(LISTS_DIR, now, 7)


def notes_for(day: str) -> list[dict]:
    out = []
    for p in sorted(LISTS_DIR.glob(f"{day}-*.jsonl")) if LISTS_DIR.exists() else []:
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def notes_for_pre(today: str, after: str = "15:30") -> list[dict]:
    """盤前決策包的清單來源：今天的清單推播，加上前一個有存檔的日子收盤後（≥ after）存的——盤後選股組名單（16:35）、晚上研究完成的
    可卡位標的，都比昨晚盤後決策包（15:30 起）產生得晚，進不了候選池；少了這一段，它們隔天早上就沒人看了。"""
    days = sorted({p.name[:10] for p in LISTS_DIR.glob("*.jsonl") if re.match(r"\d{4}-\d{2}-\d{2}-", p.name)}) \
        if LISTS_DIR.exists() else []
    prev = [d for d in days if d < today]
    late = [n for n in notes_for(prev[-1]) if str(n.get("ts", "")) >= after] if prev else []
    return late + notes_for(today)


def route(kind: str, text: str, *, channel: str = "trade", codes=(), title: str = "", force: bool = False,
          now: datetime | None = None, short_codes=()) -> bool:
    """清單類推播的出口（取代 notify.send(…, channel="trade")）。
    功能關閉、或 force（使用者手動指令）→ 照推；開著 → 一律存檔給 AI 當候選來源，mute_lists 開著就只存檔不推（回傳 True＝當作已處理），
    mute_lists 關掉就存檔之後照推（研究組、選股組的名單照樣看得到，AI 也讀得到）。回傳 False＝推播失敗。
    codes＝這則名單裡做多的股票；short_codes＝名單裡「可放空」的股票（大盤空頭時才有），AI 決策包把它們列成放空候選。"""
    if channel == "trade" and not force and enabled():
        try:
            note(kind, title or kind, codes, text, now)
            if short_codes:
                note(kind, title or kind, short_codes, text, now, side=-1)
        except OSError as e:  # 存檔失敗不能影響其他流程
            log.warning("清單存檔失敗（%s）：%s", kind, e)
        if muted():
            return True
    return notify.send(text, channel=channel) is not False


def note_picks(kind: str, title: str, codes, text: str = "", now: datetime | None = None, side: int = 1) -> None:
    """選股組的名單（強勢標的、弱勢標的）：照樣推給選股組，另外存一份給 AI 當候選來源。AI 判斷沒開就什麼都不做；存檔失敗只記警告。"""
    if not enabled() or not codes:
        return
    try:
        note(kind, title, codes, text, now, side)
    except OSError as e:
        log.warning("選股組名單存檔失敗（%s）：%s", kind, e)


# ---------------------------------------------------------------- 名額與準備金

def exposure(real_st: dict, ai_st: dict, rates: dict | None = None, p: bt.Params | None = None) -> dict:
    """真正占用名額與準備金的部位：實單持倉＋AI 帳上你沒說「沒進」的部位＋等開盤的計劃；同一檔只算一次，實單優先。"""
    p = p or paper.PARAMS
    rates = rates or {}
    counter_codes = {x["code"] for x in ai_st.get("positions", []) + ai_st.get("plan", []) if x.get("counter")}
    held: dict[str, dict] = {}
    pending: dict[str, dict] = {}
    for x in real_st.get("positions", []):
        r = bt.reserve(x["entry"], x["mult"], x["qty"], x.get("rate") or rates.get(x["code"], p.margin_rate), p)
        held[x["code"]] = {"src": "real", "reserve": r, "counter": x["code"] in counter_codes}
    for x in ai_st.get("positions", []):
        if x.get("user_skipped") or x["code"] in held:
            continue
        r = bt.reserve(x["entry"], x["mult"], x["qty"], x.get("rate") or rates.get(x["code"], p.margin_rate), p)
        held[x["code"]] = {"src": "ai", "reserve": r, "counter": bool(x.get("counter"))}
    for x in ai_st.get("plan", []):
        if x.get("user_skipped") or x["code"] in held:
            continue
        r = bt.reserve(x["ref"], x["mult"], x["qty"], x.get("rate") or rates.get(x["code"], p.margin_rate), p)
        pending[x["code"]] = {"src": "plan", "reserve": r, "counter": bool(x.get("counter"))}
    both = list(held.values()) + list(pending.values())
    return {"held": held, "pending": pending, "n": len(both), "reserved": sum(v["reserve"] for v in both),
            "counter": sum(bool(v["counter"]) for v in both)}


# ---------------------------------------------------------------- 決策包

@dataclass
class PacketInput:
    """產生決策包需要的資料（由 cli 抓好再丟進來，這個函式本身不連網）。"""
    prepped: dict                                   # {代號: bt.prepare 後的日 K}
    futures: dict                                   # {代號: {"std":…, "mini":…}}
    names: dict
    rates: dict
    alerts: dict                                    # 處置／注意股 {代號: [文字]}
    real_st: dict
    ai_st: dict
    index_df: pd.DataFrame | None = None
    day: pd.Timestamp | None = None                 # 最新一根日 K 的日期
    themes_of: dict = field(default_factory=dict)   # {代號: [族群／題材名稱]}
    research_of: dict = field(default_factory=dict)  # {代號: [{"topic","date","file"}]}
    events_of: dict = field(default_factory=dict)   # {代號: [今天的重大事件名稱]}
    overnight: tuple[str, str] | None = None        # overnight.build() 的（文字, 燈號）
    notes: list[dict] = field(default_factory=list)  # 今天被改成存檔的清單推播（note()）
    pool: dict = field(default_factory=dict)        # 昨晚決策包的候選池 {代號: [來源]}
    pool_s: dict = field(default_factory=dict)      # 昨晚決策包的放空候選池 {代號: [來源]}
    hurt_of: dict = field(default_factory=dict)     # {代號: [{"topic","date","file"}]} 研究判定「受傷」的題材（放空候選的研究背景）
    quality: dict | None = None                     # 品質分數 {代號: 0～4}。盤後用全市場算；盤前、收盤前沿用盤後存的（只看候選池會讓排名失真）
    quotes: dict | None = None                      # 收盤前：即時報價 {代號: Quote}
    levels: dict | None = None                      # 收盤前：intraday.levels（到昨天為止的 20 日高、60 日線、ATR、均量）
    frac: float | None = None                       # 收盤前：同時段正常量比例（sector_flow.expected_fraction）
    market_open: bool | None = None                 # 收盤前：今天有沒有開盤（報價日期是不是今天）；盤前不知道＝None
    events_today: list = field(default_factory=list)
    review: dict | None = None                      # 盤後：今天的賺賠檢討資料（trade/review.py build() 的結果），Claude 據此寫檢討
    reviews: list = field(default_factory=list)     # 最近幾天 Claude 寫過的檢討與教訓（recent_reviews()），判斷前先讀
    heal: str = ""                                  # 盤前：候選池／關卡昨晚沒存好，當場重建的說明（空＝沒事）；原樣放進決策包讓 Claude 知道名單來源
    futures_note: str = ""                          # 股票期貨清單看起來不對的說明（futures_note()；空＝沒事），原樣放進決策包
    bars_fixed: str = ""                            # 日線缺前一個交易日、已用官方日行情補上的紀錄（trade/daybars.py；空＝沒補），原樣放進決策包
    bars_note: str = ""                             # 日線落後而且沒補齊的說明（trade/daybars.py；空＝沒事），原樣放進決策包


def _market(index_df: pd.DataFrame | None, shorts_on: bool = False) -> dict:
    """大盤狀態。shorts_on（config trade_ai.shorts）：多一個 ok_short（空頭濾網，多頭濾網的鏡像）、regime 分多頭／空頭／盤整三種；
    關掉就是舊的二分法（多頭／空頭／盤整三個字都不出現 ok_short）。"""
    if index_df is None or len(index_df) < 61:
        if shorts_on:
            return {"ok": False, "ok_short": False, "regime": "盤整", "note": "加權指數資料不足，一律當作盤整（不做多也不放空）"}
        return {"ok": False, "regime": "空頭／盤整", "note": "加權指數資料不足，一律當作空頭／盤整"}
    c = index_df["close"]
    ma20, ma60 = c.rolling(20).mean().iloc[-1], c.rolling(60).mean().iloc[-1]
    ok = bool(bt.market_ok(index_df).iloc[-1])
    if not shorts_on:
        return {"ok": ok, "regime": "多頭" if ok else "空頭／盤整", "index_close": _num(c.iloc[-1]), "ma20": _num(ma20),
                "ma60": _num(ma60), "rule": "加權收盤 > 60 日線，且 20 日線 > 60 日線 ＝ 多頭"}
    ok_s = bool(bt.market_ok_short(index_df).iloc[-1])
    return {"ok": ok, "ok_short": ok_s, "regime": "多頭" if ok else ("空頭" if ok_s else "盤整"), "index_close": _num(c.iloc[-1]),
            "ma20": _num(ma20), "ma60": _num(ma60),
            "rule": "加權收盤 > 60 日線，且 20 日線 > 60 日線 ＝ 多頭（做多）；加權收盤 < 60 日線，且 20 日線 < 60 日線 ＝ 空頭（可以放空）；"
                    "其他＝盤整（不開新倉）"}


def candidate(code: str, name: str, *, ref: float, atr: float, info: dict, rate: float, equity: float, reserved: float,
              p: bt.Params, setup: str = "", sources=(), themes=(), research=(), events=(), alerts=(), quality: int = 0,
              close: float | None = None, pct: float | None = None, vr: float | None = None, gap: float | None = None,
              above_ma60: bool | None = None, pace: float | None = None, live: bool = False, side: int = 1,
              val20: float | None = None) -> dict:
    """決策包裡的一檔候選：停損、+2R、一口虧損、口數都由程式算好；Claude 只決定要不要做。
    side＝-1（放空）：停損在參考價上方、+2R 在下方；gap_pct 是離 20 日低還差幾 %（做多是離 20 日高）。做多的候選不帶 side 欄位。
    val20＝20 日平均成交值（元）：低於 trade_liquidity.min_value_yi 就不做（blocked 寫流動性不足）；liq_yi 是億元，所有候選都帶，讓 Claude 看得到冷熱。"""
    stop = ref - side * p.atr_mult * atr
    floor = liquidity.min_value()
    cold = liquidity.thin(val20, floor)
    contract, mult, qty = ("", 0, 0) if cold else bt.size(equity, ref, stop, info, p, rate, reserved, side)
    m = bt.MINI if info.get("mini") else bt.STD
    dist = (ref - stop) * side
    one = dist * m
    blocked = ""
    if not qty:
        cap = equity * p.risk_pct
        blocked = (liquidity.why(val20, floor) if cold else
                   f"一口停損虧損約 {one:,.0f} 超過每筆上限 {cap:,.0f}（要做 1 口需本金約 {one / p.risk_pct:,.0f}）"
                   if one > cap else "3 倍保證金準備不足（扣掉其他持倉後）")
    return {"code": code, "name": name, "setup": setup, "sources": list(dict.fromkeys(sources)), "themes": list(themes)[:3],
            "research": list(research)[:3], "events": list(events)[:3], "alerts": list(alerts)[:3],
            "ref": _num(ref), "close": _num(close if close is not None else ref), "pct": _num(pct, 1), "vr": _num(vr, 1),
            "pace": _num(pace, 1), "gap_pct": _num(gap, 1), "above_ma60": above_ma60, "quality": int(quality), "live": live,
            "atr": _num(atr, 3), "stop": _num(stop), "target": _num(ref + p.take_r * (ref - stop)),
            "liq_yi": None if val20 is None else _num(val20 / liquidity.YI, 2),
            "one_lot_loss": _num(one, 0), "info": {k: v for k, v in info.items() if k in ("std", "mini")}, "rate": _num(rate, 4),
            "doable": bool(qty), "blocked": blocked,
            "sizing": ({"contract": contract, "mult": mult, "qty": qty, "risk": _num(dist * mult * qty, 0),
                        "margin": _num(ref * mult * qty * rate, 0), "reserve": _num(bt.reserve(ref, mult, qty, rate, p), 0)}
                       if qty else None),
            **({"side": -1, "direction": "放空"} if side < 0 else {})}


def _from_bars(code: str, d: pd.DataFrame, day: pd.Timestamp) -> dict | None:
    """日 K 最後一根的指標（訊號、離 20 日高、量比…）。資料不足回 None。"""
    if day not in d.index:
        return None
    row = d.loc[day]
    close, atr = _num(row["close"], 4), _num(row["atr"], 4)
    if not close or not atr or atr <= 0:
        return None
    i = d.index.get_loc(day)
    prev = float(d["close"].iloc[i - 1]) if isinstance(i, int) and i > 0 else close
    hh = _num(row["hh"], 4)
    return {"close": close, "atr": atr, "pct": (close / prev - 1) * 100 if prev else None,
            "vr": _num(row["vr"], 2), "gap": ((hh / close - 1) * 100) if hh else None,
            "above_ma60": bool(close > float(row["ma60"])) if pd.notna(row["ma60"]) else None,
            "setup": "突破" if row["sig_a"] else ("拉回" if row["sig_b"] else "")}


def _from_bars_short(d: pd.DataFrame, day: pd.Timestamp) -> dict | None:
    """日 K 最後一根的空方指標（跌破／反彈訊號、離 20 日低還差幾 %、是不是在 60 日線下）。資料不足回 None。"""
    if day not in d.index or "sig_a_s" not in d.columns:
        return None
    row = d.loc[day]
    close, atr = _num(row["close"], 4), _num(row["atr"], 4)
    if not close or not atr or atr <= 0:
        return None
    i = d.index.get_loc(day)
    prev = float(d["close"].iloc[i - 1]) if isinstance(i, int) and i > 0 else close
    ll = _num(row["ll"], 4)
    return {"close": close, "atr": atr, "pct": (close / prev - 1) * 100 if prev else None, "vr": _num(row["vr"], 2),
            "gap": ((close / ll - 1) * 100) if ll else None,
            "below_ma60": bool(close < float(row["ma60"])) if pd.notna(row["ma60"]) else False,
            "setup": "跌破" if row["sig_a_s"] else ("反彈" if row["sig_b_s"] else "")}


def build_packet(slot: str, now: datetime, inp: PacketInput, cfg: dict | None = None) -> dict:
    """產生決策包。slot＝pre／mid／post。候選＝今天有突破／拉回訊號、離 20 日高 3% 內且站上 60 日線、昨晚候選池、
    今天被改成存檔的清單推播點名的股票、（收盤前）盤中突破；算得出口數的才列，算不出的只列前幾檔當參考。
    大盤空頭且 trade_ai.shorts 開著：另外列放空候選（日線跌破、反彈、離 20 日低 3% 內且在 60 日線下、昨晚放空候選池、
    放空名單的股票、收盤前盤中跌破），候選帶 side＝-1。"""
    cfg = cfg or settings()
    p = paper.PARAMS
    sim = sim_account(cfg)
    inp = replace(inp, real_st=basis(inp.real_st, inp.ai_st, cfg))      # sim_account：實單帳換成 AI 帳自己（權益是 AI 帳的、實單持倉不算）
    equity = float(inp.real_st["equity"])
    exp = exposure(inp.real_st, inp.ai_st, inp.rates, p)
    shorts_on = bool(cfg.get("shorts"))
    mk = _market(inp.index_df, shorts_on)
    short_ok = shorts_on and bool(mk.get("ok_short"))
    today = f"{now:%Y-%m-%d}"
    day = inp.day
    bar_date = f"{day:%Y-%m-%d}" if day is not None else None
    date = bar_date if (slot == "post" and bar_date) else today
    want: dict[str, list[str]] = {c: list(v) for c, v in inp.pool.items()}
    want_s: dict[str, list[str]] = {c: list(v) for c, v in inp.pool_s.items()}      # 放空的來源（只有空頭才用）
    for n in inp.notes:
        if int(n.get("side", 1)) < 0:
            for c in n.get("codes", []):
                want_s.setdefault(str(c), []).append(f"放空名單·{n.get('kind', '清單')}：{str(n.get('title', ''))[:30]}")
            continue
        for c in n.get("codes", []):
            want.setdefault(str(c), []).append(f"{n.get('kind', '清單')}：{str(n.get('title', ''))[:30]}")
    quality = inp.quality
    if quality is None:
        quality = {}
        if slot == "post" and day is not None and inp.index_df is not None and len(inp.index_df) > 31:
            try:
                quality = paper.quality_scores(day, inp.prepped, inp.index_df)
            except Exception as e:  # noqa: BLE001  品質分數算不出來不影響決策包
                log.warning("品質分數失敗：%s", e)
    rows: dict[str, dict] = {}

    def add(code: str, ref: float, atr: float, **kw) -> None:
        info = inp.futures.get(code) or {}
        if not (info.get("std") or info.get("mini")):
            return
        src = list(kw.pop("sources", []))
        old = rows.get(code)
        if old:  # 同一檔多個來源：只合併來源
            if int(kw.get("side", 1)) != int(old.get("side", 1)):
                return   # 做多、放空的來源不混在一起：同一檔已經是放空（或做多）候選，另一個方向的略過（空頭時放空優先，因為放空才順大盤）
            old["sources"] = list(dict.fromkeys(old["sources"] + src))
            return
        short = int(kw.get("side", 1)) < 0
        val20 = liquidity.value_of(inp.prepped.get(code), day)
        if val20 is None:      # 日 K 沒有成交值（盤中才冒出來的標的等）：用關卡的 20 日均量 × 價格估
            val20 = liquidity.from_levels((inp.levels or {}).get(code), ref)
        rows[code] = candidate(code, inp.names.get(code, code), ref=ref, atr=atr, info=info,
                               rate=inp.rates.get(code, p.margin_rate), equity=equity, reserved=exp["reserved"], p=p,
                               themes=inp.themes_of.get(code, []), val20=val20,
                               research=(inp.hurt_of if short else inp.research_of).get(code, []),   # 放空：研究判定受傷的題材
                               events=inp.events_of.get(code, []), alerts=inp.alerts.get(code, []),
                               quality=0 if short else quality.get(code, 0), sources=src, **kw)   # 品質分數是看強勢的，放空用不到

    for code, d in inp.prepped.items():
        if day is None or code in exp["held"]:
            continue
        if short_ok:        # 空頭：先看放空（放空名單的股票以放空為主）；同一檔後面做多那一段只會把來源併進來
            ms = _from_bars_short(d, day)
            if ms:
                near_s = ms["gap"] is not None and 0 < ms["gap"] <= 3 and bool(ms["below_ma60"])
                src_s = []
                if ms["setup"]:
                    src_s.append(f"日線{ms['setup']}")
                if near_s and not ms["setup"]:
                    src_s.append("接近跌破")
                src_s += want_s.get(code, [])
                if src_s:
                    add(code, ms["close"], ms["atr"], side=-1, setup=ms["setup"] or ("接近跌破" if near_s else ""), sources=src_s,
                        close=ms["close"], pct=ms["pct"], vr=ms["vr"], gap=ms["gap"], above_ma60=not ms["below_ma60"])
        m = _from_bars(code, d, day)
        if not m:
            continue
        near = m["gap"] is not None and 0 < m["gap"] <= 3 and bool(m["above_ma60"])
        src = []
        if m["setup"]:
            src.append(f"日線{m['setup']}")
        if near and not m["setup"]:
            src.append("接近突破")
        if code in want:
            src += want[code]
        if not src:
            continue
        add(code, m["close"], m["atr"], setup=m["setup"] or ("接近突破" if near else ""), sources=src, close=m["close"],
            pct=m["pct"], vr=m["vr"], gap=m["gap"], above_ma60=m["above_ma60"])
    if slot == "mid" and inp.quotes is not None:
        _overlay_live(rows, inp, p, equity, exp, add, short_ok)
    ranked = sorted(rows.values(), key=_rank_key, reverse=True)
    if inp.market_open is False:   # 休市：報價是舊的，不列候選（Claude 只會看到「今天休市」）
        ranked = []
    cands = [c for c in ranked if c["doable"]][: int(cfg["max_candidates"])]
    blocked = [{"code": c["code"], "name": c["name"], "setup": c["setup"], "why": c["blocked"]}
               for c in ranked if not c["doable"]][:8]
    ov_text, ov_light = inp.overnight or ("", "")
    cap = equity * p.risk_pct
    packet = {
        "id": f"{date}-{slot}", "slot": slot, "slot_label": SLOT_LABEL[slot], "date": date, "applies": WHEN[slot],
        "built_at": f"{now:%Y-%m-%d %H:%M}", "bar_date": bar_date, "weekday": now.weekday() + 1,
        "market_open_today": inp.market_open, "deadline": {"pre": cfg["pre_deadline"], "mid": cfg["mid_deadline"]}.get(slot),
        "market": {**mk, "overnight": ov_text, "overnight_light": ov_light},
        "rules": {"risk_pct": p.risk_pct, "max_pos": p.max_pos, "atr_mult": p.atr_mult, "take_r": p.take_r,
                  "margin_mult": p.margin_mult, "time_stop_days": p.time_stop, "counter_regime_max": cfg["counter_regime_max"],
                  "min_value_yi": round(liquidity.min_value() / liquidity.YI, 2),
                  "exit_ma": p.exit_ma, "note": "停損＝進場價−1.5ATR、+2R 先出一半並把停損移到成本、收盤跌破 20 日線隔天出場、"
                                                "10 天未達 +1R 出場；口數與停損由程式算，決策只能決定要不要做、做幾口、不追高價",
                  **({"shorts": True, "short_note": "放空（候選有 side＝-1）：停損＝進場價＋1.5ATR（在上方）、+2R 在下方先補一半並把停損移到成本、"
                                                    "收盤站回 20 日線隔天開盤回補、10 天未達 +1R 回補；不追低價用 min_entry（做多是 max_entry）；"
                                                    "只有大盤空頭才有放空候選，放空和做多共用 3 檔名額"} if shorts_on else {})},
        "account": {"equity": _num(equity, 0), "risk_cap": _num(cap, 0), "slots_used": exp["n"], "slots_free": max(0, p.max_pos - exp["n"]),
                    "reserved": _num(exp["reserved"], 0), "margin_free": _num(max(0.0, equity - exp["reserved"]), 0),
                    "counter_used": exp["counter"], "counter_max": cfg["counter_regime_max"],
                    **({"sim": True, "note": "AI 模擬帳：獨立的純模擬帳（本金、成本照 trade_paper），口數、名額、準備金只看這個帳，不看實單持倉；機器人不下單、不用回報成交"}
                       if sim else {})},
        "positions": _positions(inp), "pending": _pending(inp.ai_st),
        "candidates": cands, "blocked": blocked, "events_today": list(inp.events_today)[:8],
        "rates": {c["code"]: c["rate"] for c in cands} | {x["code"]: inp.rates.get(x["code"], p.margin_rate)
                                                          for x in inp.real_st.get("positions", []) + inp.ai_st.get("positions", [])},
        "decision": {"path": f"{cfg['pending_dir']}/{date}-{slot}.json", "branch": cfg["branch"],
                     "runbook": "knowledge/trade_ai/RUNBOOK.md"},
        "recent_reviews": list(inp.reviews),
    }
    if slot == "post" and inp.review:
        packet["review"] = inp.review
    if inp.heal:
        packet["heal"] = inp.heal
    if inp.futures_note:
        packet["futures_note"] = inp.futures_note
    if inp.bars_fixed:
        packet["bars_fixed"] = inp.bars_fixed
    if inp.bars_note:
        packet["bars_note"] = inp.bars_note
    return packet


def futures_note(futures: dict) -> str:
    """股票期貨清單看起來不對的說明（沒事＝空字串）。正常時約五分之一的標的有小型契約；清單有一百檔以上卻一檔小型都沒有，
    多半是期交所清單抓不到、備援又缺小型資訊（2026-12-25～28 就是這樣，沒人發現）：一口風險一律用一般契約（2,000 股）算，
    被高估，候選比平常少、被擋下的比平常多。這個說明放進決策包，讓 Claude 知道少的原因不是行情。"""
    if len(futures) >= 100 and not any(v.get("mini") for v in futures.values()):
        return ("股票期貨清單裡沒有任何小型契約（正常時約五分之一的標的有）：一口風險一律用一般契約（2,000 股）算，會被高估，"
                "候選比平常少、被擋下（blocked）的比平常多，這是資料的問題，不是行情")
    return ""


def _rank_key(c: dict):
    if c.get("side", 1) < 0:   # 放空：題材、事件是做多的理由；有放空名單、研究判定受傷的才算有依據
        backed = bool(c["research"]) or any(str(x).startswith("放空名單") for x in c["sources"])
    else:
        backed = bool(c["themes"] or c["research"] or c["events"])
    return (c["setup"] in SETUPS_WITH_SIGNAL, backed, c["quality"], c.get("pace") or c.get("vr") or 0)


def _overlay_live(rows: dict, inp: PacketInput, p: bt.Params, equity: float, exp: dict, add, short_ok: bool = False) -> None:
    """收盤前：候選改用即時價重算停損與口數，並加入盤中突破（現價站上 20 日高、60 日線，量能步調達標）；
    short_ok（大盤空頭且放空開著）再加盤中跌破（現價跌破 20 日低、在 60 日線下，量能步調達標）。"""
    from . import intraday
    levels = inp.levels or {}
    frac = inp.frac or 0.0
    for code, q in (inp.quotes or {}).items():
        if not q or not getattr(q, "price", None):
            continue
        lv = levels.get(code)
        pace = intraday.pace(q, lv, frac) if lv and frac else None
        old = rows.get(code)
        if old:
            info = inp.futures.get(code) or {}
            rows[code] = candidate(code, old["name"], ref=float(q.price), atr=float(old["atr"]), info=info,
                                   rate=inp.rates.get(code, p.margin_rate), equity=equity, reserved=exp["reserved"], p=p,
                                   setup=old["setup"], sources=old["sources"], themes=old["themes"], research=old["research"],
                                   events=old["events"], alerts=old["alerts"], quality=old["quality"], close=old["close"],
                                   pct=getattr(q, "change_pct", None), vr=old["vr"], gap=old["gap_pct"],
                                   above_ma60=old["above_ma60"], pace=pace, live=True, side=int(old.get("side", 1)),
                                   val20=(None if old.get("liq_yi") is None else float(old["liq_yi"]) * liquidity.YI))
    if levels:
        for s in intraday.check(inp.quotes or {}, levels, frac):
            if s["code"] in exp["held"]:
                continue
            add(s["code"], float(s["price"]), float(s["atr"]), setup="盤中突破", sources=["盤中突破"], live=True,
                pct=s.get("pct"), pace=s.get("pace"), above_ma60=True)
        if short_ok:      # 空頭：盤中跌破 20 日低、在 60 日線下、量能步調達標
            for s in intraday.check_short(inp.quotes or {}, levels, frac):
                if s["code"] in exp["held"]:
                    continue
                add(s["code"], float(s["price"]), float(s["atr"]), side=-1, setup="盤中跌破", sources=["盤中跌破"], live=True,
                    pct=s.get("pct"), pace=s.get("pace"), above_ma60=False)       # 已經有候選的同一檔：add() 只在同方向時併來源


def _positions(inp: PacketInput) -> list[dict]:
    out, seen = [], set()
    for src, st in (("real", inp.real_st), ("ai", inp.ai_st)):
        for x in st.get("positions", []):
            if x["code"] in seen or x.get("user_skipped"):
                continue
            seen.add(x["code"])
            d = inp.prepped.get(x["code"])
            last = _num(d["close"].iloc[-1]) if d is not None and len(d) else None
            side = int(x.get("side", 1))
            out.append({"source": src, "code": x["code"], "name": bt.label(x["name"], x["mult"]), "contract": x["contract"],
                        "qty": x["qty"], "entry": _num(x["entry"]), "stop": _num(x["stop"]),
                        "target": _num(x["entry"] + side * paper.PARAMS.take_r * x["r0"]), "half_done": bool(x.get("half_done")),
                        "days": x.get("days"), "last": last,
                        "unrealized": _num(side * (last - x["entry"]) * x["mult"] * x["qty"], 0) if last else None,
                        **({"side": -1, "direction": "放空"} if side < 0 else {})})
    return out


def _pending(ai_st: dict) -> list[dict]:
    return [{"code": x["code"], "name": x["name"], "contract": x["contract"], "qty": x["qty"], "ref": x["ref"],
             "applies": x.get("applies", ""), "decision": x.get("decision"), "counter": bool(x.get("counter")),
             "user_skipped": bool(x.get("user_skipped")), **({"side": -1} if x.get("side", 1) < 0 else {})}
            for x in ai_st.get("plan", [])]


def save_packet(packet: dict) -> Path:
    path = PACKET_DIR / f"{packet['id']}.json"
    _write_json(path, packet)
    _write_json(PACKET_DIR / "latest.json", packet)
    _prune(PACKET_DIR, now_tw(), 10)
    return path


def load_packet(packet_id: str) -> dict | None:
    return _read_json(PACKET_DIR / f"{packet_id}.json", None)


def save_pool(packet: dict) -> None:
    """盤後決策包的候選池：盤前、收盤前的決策包從這些代號接著看（連同盤後用全市場算好的品質分數）。"""
    pool = {c["code"]: {"sources": [s for s in c["sources"] if not s.startswith("昨晚")][:3] + ["昨晚候選池"],
                        "quality": c["quality"], **({"side": -1} if c.get("side", 1) < 0 else {})} for c in packet["candidates"]}
    _write_json(POOL_PATH, {"asof": packet["date"], "codes": pool})


def _fresh(d: dict, max_age_days: int) -> bool:
    """存檔是不是還能用：資料日期在 max_age_days 天內；或者已經是行事曆算出的「前一個交易日」（春節等長假後第一天，
    最新一根日 K 本來就在 9 天以前，不能因為放假就把候選池、關卡丟掉）。"""
    try:
        asof = datetime.strptime(d.get("asof", ""), "%Y-%m-%d").date()
    except ValueError:
        return False
    today = now_tw().date()
    return (today - asof).days <= max_age_days or asof.isoformat() >= holidays.previous_trading_day(today)


def load_pool(max_age_days: int = 5) -> dict:
    """{代號: {"sources": [...], "quality": n}}；太舊（超過 max_age_days 天）回空。"""
    d = _read_json(POOL_PATH, {})
    return d.get("codes", {}) if _fresh(d, max_age_days) else {}


def split_pool(pool: dict) -> tuple[dict, dict]:
    """load_pool() 的結果 → （{代號: [來源]}, {代號: 品質分數}），給 PacketInput 的 pool、quality 用。放空的候選不在這裡（見 split_pool_short）。"""
    return ({c: list(v.get("sources", [])) for c, v in pool.items() if v.get("side", 1) > 0},
            {c: int(v.get("quality", 0) or 0) for c, v in pool.items() if v.get("side", 1) > 0})


def split_pool_short(pool: dict) -> dict:
    """load_pool() 的結果裡昨晚的放空候選 → {代號: [來源]}，給 PacketInput 的 pool_s 用。"""
    return {c: list(v.get("sources", [])) for c, v in pool.items() if v.get("side", 1) < 0}


def save_levels(levels: dict, asof: str) -> None:
    """盤後存下一天用的關卡（20 日高、60 日線、ATR、均量；到 asof 當天為止的日 K）：收盤前那一輪靠它找盤中突破，不必重抓全部歷史。"""
    _write_json(LEVELS_PATH, {"asof": asof, "levels": levels})


def load_levels(max_age_days: int = 5) -> dict:
    d = _read_json(LEVELS_PATH, {})
    return d.get("levels", {}) if _fresh(d, max_age_days) else {}


def heal_needed(now: datetime) -> list[str]:
    """盤前：昨晚盤後存的候選池、關卡缺了、或不是最新（最新＝行事曆算出的前一個交易日）→ 說明清單；空清單＝沒事。
    和 load_pool／load_levels 的差別：它們缺、舊、「昨晚真的沒有候選」都回空，分不出該不該重建；這裡看存檔裡的資料日期，
    「新鮮但是空的」不用重建。今天已經修復過（不論成功與否）也回空：一天最多重建一次，失敗了也不在同一個盤前時段一直重抓。"""
    today = f"{now:%Y-%m-%d}"
    if f"heal:{today}" in _read_json(PROCESSED_PATH, {}):
        return []
    expect = holidays.previous_trading_day(today)
    out = []
    for label, path in (("候選池", POOL_PATH), ("關卡", LEVELS_PATH)):
        asof = str(_read_json(path, {}).get("asof") or "")
        if not asof:
            out.append(f"{label}沒有存檔")
        elif asof < expect:
            out.append(f"{label}只到 {asof}（最新應該是 {expect}）")
    return out


def heal_note(today: str) -> str:
    """今天盤前自我修復的說明（沒修復過是空字串）。決策包的 heal 欄用它；同一個盤前時段重試時沿用，不重複重建。"""
    return str(_read_json(PROCESSED_PATH, {}).get(f"heal:{today}") or "")


def heal_record(today: str, text: str) -> None:
    processed = _read_json(PROCESSED_PATH, {})
    processed[f"heal:{today}"] = text or "ok"
    _write_json(PROCESSED_PATH, processed)


# ---------------------------------------------------------------- 決策檔

def parse_decision(text: str) -> dict:
    """決策檔 → 整理過的 dict；格式不對丟 ValueError（內容一律當不可信的資料，長度與型別都限制）。"""
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ValueError("決策檔要是 JSON 物件")
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})-(pre|mid|post)", str(d.get("id", "")))
    if not m:
        raise ValueError(f"id 格式要是 YYYY-MM-DD-pre／mid／post：{str(d.get('id'))[:30]!r}")
    items = d.get("decisions", [])
    if not isinstance(items, list):
        raise ValueError("decisions 要是清單")
    out = []
    for it in items[:MAX_ITEMS]:
        if not isinstance(it, dict):
            raise ValueError("decisions 裡每一項要是物件")
        code = str(it.get("code", "")).strip().upper()
        if not re.fullmatch(r"[0-9A-Z]{4,8}", code):
            raise ValueError(f"代號格式不對：{code[:12]!r}")
        action = str(it.get("action", "")).strip().lower()
        if action not in ACTIONS:
            raise ValueError(f"action 要是 {'／'.join(ACTIONS)}：{action[:12]!r}")
        row = {"code": code, "action": action, "reason": str(it.get("reason", "")).strip()[:300]}
        if it.get("qty") not in (None, ""):
            row["qty"] = max(1, int(it["qty"]))
        for key in ("max_entry", "min_entry"):        # 不追高價（做多）、不追低價（放空）
            if it.get(key) not in (None, ""):
                row[key] = float(it[key])
                if not math.isfinite(row[key]) or row[key] <= 0:
                    raise ValueError(f"{key} 要是正數：{it[key]!r}")
        pref = str(it.get("contract", "auto")).lower()
        row["contract"] = pref if pref in ("mini", "std", "auto") else "auto"
        out.append(row)
    review, lessons = "", []
    if m.group(2) == "post":        # 賺賠檢討只有盤後的決策檔才有（其他時段寫了也不收）
        review = str(d.get("review") or "").strip()[:REVIEW_MAX_CHARS]
        raw = d.get("lessons")
        if isinstance(raw, list):
            lessons = [s for s in (str(x).strip()[:LESSON_CHARS] for x in raw[:LESSON_MAX]) if s]
    return {"id": m.group(0), "date": m.group(1), "slot": m.group(2), "rev": max(1, int(d.get("rev", 1))),
            "summary": str(d.get("summary", "")).strip()[:600], "decisions": out, "review": review, "lessons": lessons}


def is_stale(dec_id: str, now: datetime) -> bool:
    """決策已經過時：盤前、收盤前的決策只在當天 13:30 前有意義；盤後的決策給下一個交易日，放寬到 4 個日曆天。"""
    date, slot = dec_id[:10], dec_id[11:]
    d = datetime.strptime(date, "%Y-%m-%d").date()
    if slot == "post":
        return (now.date() - d).days > PLAN_MAX_AGE_DAYS
    return now.date() > d or (now.date() == d and _hm(now) > "13:30")


@dataclass
class Result:
    accepted: list = field(default_factory=list)      # 通過驗證、要記進 AI 帳的計劃項目
    rejected: list = field(default_factory=list)      # [{"code","name","why"}] 被程式規則擋下
    cancels: list = field(default_factory=list)       # [{"code","name","reason"}] 取消等開盤的計劃
    waits: list = field(default_factory=list)         # [{"code","name","reason"}]
    skips: list = field(default_factory=list)
    notes: list = field(default_factory=list)         # 口數被調整等說明
    late: str = ""                                    # 盤前決策太晚收到（開盤進場時機已過）的說明；有值時進場一律作廢


def validate(dec: dict, packet: dict, real_st: dict, ai_st: dict, cfg: dict | None = None) -> Result:
    """逐條驗證：Claude 的決策不能超過程式的風險規則（口數、每筆風險、檔數、3 倍保證金、逆大盤名額）。"""
    cfg = cfg or settings()
    p = paper.PARAMS
    res = Result()
    cands = {c["code"]: c for c in packet.get("candidates", [])}
    exp = exposure(basis(real_st, ai_st, cfg), ai_st, packet.get("rates", {}), p)
    equity = float(packet["account"]["equity"])
    regime_ok = bool(packet["market"]["ok"])
    regime_short = bool(packet["market"].get("ok_short"))        # 大盤空頭（放空才算順大盤）；放空關掉的決策包沒有這個欄位
    slots_left = p.max_pos - exp["n"]
    counter_left = int(cfg["counter_regime_max"]) - exp["counter"]
    reserved = exp["reserved"]
    plan_by_code = {x["code"]: x for x in ai_st.get("plan", [])}
    for it in dec["decisions"]:
        code, c = it["code"], cands.get(it["code"])
        name = (c or {}).get("name") or plan_by_code.get(code, {}).get("name") or code
        row = {"code": code, "name": name, "reason": it["reason"]}
        if it["action"] == "wait":
            res.waits.append(row)
        elif it["action"] == "skip":
            res.skips.append(row)
        elif it["action"] == "cancel":
            if code in plan_by_code:
                res.cancels.append(row)
                old = exp["pending"].get(code)
                if old:  # 取消的計劃釋出名額與準備金，後面的進場可以用
                    slots_left, reserved, counter_left = slots_left + 1, reserved - old["reserve"], counter_left + (1 if old["counter"] else 0)
            else:
                res.notes.append(f"{name} 沒有等開盤的計劃可取消")
        else:
            why = _check_entry(it, c, code, exp, regime_ok, slots_left, counter_left, p)
            if why:
                res.rejected.append({**row, "why": why})
                continue
            replace = exp["pending"].get(code)   # 同一檔再次進場＝更新計劃：先釋出舊計劃的名額與準備金
            s_left, r_left, c_left = slots_left, reserved, counter_left
            if replace:
                s_left, r_left, c_left = s_left + 1, r_left - replace["reserve"], c_left + (1 if replace["counter"] else 0)
            side = int(c.get("side", 1))
            ref = float(c["ref"])
            stop = ref - side * p.atr_mult * float(c["atr"])
            info = _pick_info(c["info"], it["contract"])
            if not info:
                res.rejected.append({**row, "why": f"沒有{'小型' if it['contract'] == 'mini' else '一般'}股期契約"})
                continue
            contract, mult, qty = bt.size(equity, ref, stop, info, p, c.get("rate") or p.margin_rate, r_left, side)
            if not qty:
                res.rejected.append({**row, "why": c.get("blocked") or "依 2% 風險與 3 倍保證金規則算不出 1 口"})
                continue
            want = it.get("qty") or qty
            final = min(want, qty)
            if want > qty:
                res.notes.append(f"{name} 想做 {want} 口，依風險／準備金上限調成 {qty} 口")
            counter = (not regime_ok) if side > 0 else (not regime_short)
            if counter and c_left <= 0:
                res.rejected.append({**row, "why": (f"大盤空頭／盤整，逆大盤名額已用完（最多 {cfg['counter_regime_max']} 檔）" if side > 0
                                                    else f"大盤不是空頭，放空算逆大盤，名額已用完（最多 {cfg['counter_regime_max']} 檔）")})
                continue
            if side > 0 and it.get("max_entry") and it["max_entry"] < ref:
                res.rejected.append({**row, "why": f"不追高價 {it['max_entry']:,.2f} 低於參考價 {ref:,.2f}"})
                continue
            if side < 0 and it.get("min_entry") and it["min_entry"] > ref:
                res.rejected.append({**row, "why": f"不追低價 {it['min_entry']:,.2f} 高於參考價 {ref:,.2f}"})
                continue
            rate = c.get("rate") or p.margin_rate
            item = {"code": code, "name": name, "setup": c.get("setup") or "AI", "theme": (c.get("themes") or [""])[0],
                    "atr": float(c["atr"]), "close": float(c["close"]), "vr": c.get("vr") or 0, "info": info, "contract": contract,
                    "mult": mult, "qty": final, "risk_pct": p.risk_pct, "score": c.get("quality", 0), "stop_est": stop,
                    "target_est": ref + p.take_r * (ref - stop), "margin_est": ref * mult * final * rate,
                    "risk_est": (ref - stop) * side * mult * final,
                    "src": "AI", "ref": ref, "fill": FILL[packet["slot"]], "applies": WHEN[packet["slot"]],
                    "decision": dec["id"], "reason": it["reason"], "max_entry": it.get("max_entry"), "counter": counter,
                    "plan_date": packet["date"], "rate": rate,
                    **({"side": -1, "min_entry": it.get("min_entry")} if side < 0 else {})}
            res.accepted.append(item)
            slots_left, reserved, counter_left = s_left - 1, r_left + bt.reserve(ref, mult, final, rate, p), c_left - (1 if counter else 0)
    return res


def _pick_info(info: dict, pref: str) -> dict:
    if pref == "mini":
        return {"mini": info["mini"]} if info.get("mini") else {}
    if pref == "std":
        return {"std": info["std"]} if info.get("std") else {}
    return info


def _check_entry(it: dict, c: dict | None, code: str, exp: dict, regime_ok: bool, slots_left: int, counter_left: int,
                 p: bt.Params) -> str:
    """進場決策過不過得了關；過得了回空字串，否則回原因。"""
    if c is None:
        return "不在決策包的候選名單裡（只能從候選裡挑）"
    if not c.get("doable"):
        return c.get("blocked") or "依規則算不出口數"
    if code in exp["held"]:
        return "已持有（實單或 AI 帳）"
    if any("處置" in a for a in c.get("alerts", [])):
        return "處置股，規則不做"
    pending = exp["pending"].get(code)
    if slots_left <= 0 and not pending:
        return f"持倉與等開盤的計劃已滿 {p.max_pos} 檔"
    return ""


def apply(ai_st: dict, res: Result, packet: dict, dec: dict, now: datetime) -> None:
    """把驗證結果記進 AI 帳：新計劃（同代號取代舊的）、取消、決策紀錄。"""
    plan = ai_st.setdefault("plan", [])
    drop = {x["code"] for x in res.accepted} | {x["code"] for x in res.cancels}
    ai_st["plan"] = [x for x in plan if x["code"] not in drop] + res.accepted
    log_ = ai_st.setdefault("decisions", [])
    stamp = f"{now:%Y-%m-%d %H:%M}"
    for kind, rows in (("enter", res.accepted), ("cancel", res.cancels), ("wait", res.waits), ("skip", res.skips)):
        for r in rows:
            log_.append({"at": stamp, "id": dec["id"], "code": r["code"], "name": r["name"], "action": kind,
                         "reason": r.get("reason", ""), "ref": r.get("ref")})
    for r in res.rejected:
        log_.append({"at": stamp, "id": dec["id"], "code": r["code"], "name": r["name"], "action": "rejected",
                     "reason": r.get("reason", ""), "why": r["why"]})
    del log_[:-KEEP_DECISIONS]


# ---------------------------------------------------------------- 推播文字

def _entry_text(x: dict, counter_max: int) -> str:
    short = x.get("side", 1) < 0
    lines = [f"{'🟣 放空' if short else '🟢 進場'}｜{bt.label(x['name'], x['mult'])}（{x['code']}）{x['contract']} {x['qty']} 口"
             + (f"｜{x['setup']}" if x.get("setup") else "") + (f"〔{x['theme']}〕" if x.get("theme") else ""),
             f"時機：{x['applies']}｜參考價 {x['ref']:,.2f}" + ((f"，不追低過 {x['min_entry']:,.2f}" if x.get("min_entry") else "") if short
                                                              else (f"，不追高過 {x['max_entry']:,.2f}" if x.get("max_entry") else "")),
             (f"停損約 {x['stop_est']:,.2f}（＋1.5ATR，在進場價上方，依實際成交價重算）｜+2R 約 {x['target_est']:,.2f} 先補一半、停損移到成本" if short
              else f"停損約 {x['stop_est']:,.2f}（−1.5ATR，依實際成交價重算）｜+2R 約 {x['target_est']:,.2f} 先出一半、停損移到成本"),
             f"最大虧損約 {x['risk_est']:,.0f}｜保證金約 {x['margin_est']:,.0f}（準備 3 倍 {x['margin_est'] * paper.PARAMS.margin_mult:,.0f}）"]
    if x.get("counter"):
        lines.append(f"⚠️ 逆大盤單：大盤不是空頭，放空算逆大盤，最多同時 {counter_max} 檔" if short
                     else f"⚠️ 逆大盤單：大盤空頭／盤整，逆大盤最多同時 {counter_max} 檔")
    if x.get("reason"):
        lines.append(f"理由：{x['reason']}")
    return "\n".join(lines)


def _names(rows: list[dict], limit: int = 6) -> str:
    return "、".join(f"{r['name']}" + (f"（{r['reason'][:40]}）" if r.get("reason") else "") for r in rows[:limit])


def _positions_line(packet: dict) -> str:
    ps = packet.get("positions") or []
    if not ps:
        return "持倉：無"
    return "持倉：" + "、".join(f"{x['name']} {x['qty']} 口（停損 {x['stop']:,.2f}）" for x in ps)


def _regime_label(mk: dict) -> str:
    """推播上的大盤標籤。放空開著的決策包分多頭／空頭／盤整三種；沒開的維持舊的二分法。"""
    if mk.get("ok"):
        return "🟢 多頭"
    if "ok_short" not in mk:
        return "🔴 空頭／盤整"
    return "🔴 空頭（可放空）" if mk["ok_short"] else "🟡 盤整（不開新倉）"


def format_message(packet: dict, dec: dict, res: Result, cfg: dict | None = None, review: dict | None = None) -> str | None:
    """要推進出場機器人的文字。盤前每天一定有一則（連「今天不進場」也說）；收盤前、盤後只有進場或取消時才推。
    review＝前一個交易日 Claude 盤後寫的賺賠檢討（pending_review()）：只附在盤前這則的開頭，不另外多推一則。"""
    cfg = cfg or settings()
    slot, mk = packet["slot"], packet["market"]
    if slot != "pre" and not (res.accepted or res.cancels):
        return None
    date = packet["date"]
    regime = _regime_label(mk)
    if slot == "pre":
        head = f"🌅 AI 進出場判斷（試行）盤前 {date[5:7]}/{date[8:]}｜大盤：{regime}"
    elif slot == "mid":
        head = f"⏱ AI 進出場判斷（試行）收盤前 {packet['built_at'][11:]}｜大盤：{regime}"
    else:
        head = f"🌙 AI 進出場判斷（試行）盤後 {date[5:7]}/{date[8:]}｜明天開盤的計劃｜大盤：{regime}"
    lines = [head]
    if slot == "pre" and review:
        lines.append(_review_text(review))
    ov = (mk.get("overnight") or "").splitlines()
    if slot == "pre" and ov:
        lines.append(ov[0])
    if slot == "pre":
        n = len(res.accepted)
        lines.append("結論：" + (res.late or (f"今天進 {n} 檔" if n else "今天不進場")) + (f"｜先等 {len(res.waits)} 檔" if res.waits else "")
                     + (f"｜不做 {len(res.skips)} 檔" if res.skips else ""))
    if dec.get("summary"):
        lines.append(dec["summary"])
    for x in res.accepted:
        lines += ["", _entry_text(x, int(cfg["counter_regime_max"]))]
    if res.cancels:
        lines += ["", "❌ 取消先前的計劃：" + _names(res.cancels)]
    extra = []
    if res.waits:
        extra.append("先等：" + _names(res.waits))
    if res.skips:
        extra.append("不做：" + _names(res.skips, 4))
    if res.rejected:
        extra.append("⛔ 依風險規則擋下：" + "、".join(f"{r['name']}（{r['why'][:50]}）" for r in res.rejected[:5]))
    extra += res.notes[:4]
    if slot == "pre":
        extra.append(_positions_line(packet))
    if extra:
        lines += [""] + extra
    if res.accepted and (packet.get("account") or {}).get("sim"):
        lines += ["", "🧪 AI 模擬帳（純模擬）的單：機器人不下單、不用回報成交；盤前、盤後的單用開盤價、收盤前的單用當天收盤價模擬成交｜明細請傳「明細 AI」"]
    elif res.accepted:
        n_short = sum(1 for x in res.accepted if x.get("side", 1) < 0)
        tail = []
        if n_short < len(res.accepted):
            tail.append("成交後回報：名稱 價位 口數｜沒進場請回覆：沒進 名稱（之後不再提醒它的停損停利）")
        if n_short:   # 放空只記在 AI 模擬帳（實單帳只記做多），沒有「回報成交」這回事
            tail.append("🟣 放空是 AI 模擬帳的單（機器人不下單；實單帳只記做多，放空不用回報成交）"
                        + ("｜沒進場請回覆：沒進 名稱（之後不再提醒它的停損停利）" if n_short == len(res.accepted) else ""))
        lines += [""] + tail
    return "\n".join(lines)


# ---------------------------------------------------------------- 賺賠檢討（Claude 盤後寫、隔天盤前結論開頭附上）

def save_review(dec: dict, now: datetime) -> bool:
    """盤後決策檔裡的檢討（review）與教訓（lessons）存起來。同一天以 rev 大的為準；已經附過的不會因為改版再附一次。回傳有沒有存。"""
    if dec.get("slot") != "post" or not (dec.get("review") or dec.get("lessons")):
        return False
    store = _read_json(REVIEW_PATH, {})
    rows = store.setdefault("reviews", {})
    old = rows.get(dec["date"]) or {}
    if int(old.get("rev", 0)) > dec["rev"]:
        return False
    rows[dec["date"]] = {"text": dec["review"], "lessons": dec["lessons"], "rev": dec["rev"], "saved": f"{now:%Y-%m-%d %H:%M}",
                         "shown": old.get("shown", "")}
    for d in sorted(rows)[:-REVIEW_KEEP]:
        del rows[d]
    _write_json(REVIEW_PATH, store)
    return True


def recent_reviews(n: int = 3, before: str | None = None) -> list[dict]:
    """最近 n 天的檢討與教訓（舊→新），放進決策包讓 Claude 判斷前先讀。"""
    rows = _read_json(REVIEW_PATH, {}).get("reviews", {})
    return [{"date": d, "text": rows[d].get("text", ""), "lessons": list(rows[d].get("lessons") or [])}
            for d in sorted(k for k in rows if not before or k < before)[-n:]]


def pending_review(today: str, max_age_days: int = 7) -> dict | None:
    """今天盤前結論要附的檢討：今天之前、還沒附過的最新一份（超過 max_age_days 天的不附）。"""
    rows = _read_json(REVIEW_PATH, {}).get("reviews", {})
    cutoff = (pd.Timestamp(today) - pd.Timedelta(days=max_age_days)).strftime("%Y-%m-%d")
    ds = [d for d, r in rows.items() if cutoff <= d < today and not r.get("shown") and (r.get("text") or r.get("lessons"))]
    return {"date": max(ds), **rows[max(ds)]} if ds else None


def mark_review_shown(upto: str, by: str) -> None:
    """upto（含）以前還沒附過的檢討都標成已附：只附最新一份，更舊的不補發。"""
    store = _read_json(REVIEW_PATH, {})
    hit = [r for d, r in store.get("reviews", {}).items() if d <= upto and not r.get("shown")]
    for r in hit:
        r["shown"] = by
    if hit:
        _write_json(REVIEW_PATH, store)


def _review_text(rv: dict) -> str:
    d = rv["date"]
    s = f"📝 {d[5:7]}/{d[8:]} 賺賠檢討（AI 盤後寫的）：{rv['text']}" if rv.get("text") else f"📝 {d[5:7]}/{d[8:]} 賺賠檢討："
    if rv.get("lessons"):
        s += "\n教訓：" + "；".join(rv["lessons"])
    return s


# ---------------------------------------------------------------- 讀 AI 分支、發布

def fetch_pending(branch: str, directory: str, runner=subprocess.run, now: datetime | None = None,
                  keep_days: int = 6) -> dict[str, str]:
    """從 AI 分支讀決策檔 {路徑: 文字}（只讀檔名日期在 keep_days 天內的）。只讀 git 物件、不動工作樹
    （工作樹裡的 state/ 會被 save() 提交進 main）。分支還不存在、斷線都回空（下一輪再試）。"""
    now = now or now_tw()
    cutoff = (now - pd.Timedelta(days=keep_days)).strftime("%Y-%m-%d")
    try:
        shallow = runner(["git", "rev-parse", "--is-shallow-repository"], cwd=ROOT, capture_output=True, text=True, timeout=15)
        depth = ["--depth=1"] if shallow.stdout.strip() == "true" else []   # Actions 的 checkout 是淺的：只抓最新一個提交就夠
        r = runner(["git", "fetch", "-q", *depth, "origin", branch], cwd=ROOT, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            log.info("AI 分支 %s 讀不到（可能還沒建立）：%s", branch, (r.stderr or "").strip()[:120])
            return {}
        ls = runner(["git", "ls-tree", "-r", "--name-only", "FETCH_HEAD", directory.rstrip("/") + "/"], cwd=ROOT,
                    capture_output=True, text=True, timeout=30)
        out = {}
        for path in sorted(ls.stdout.split()):
            m = re.search(r"(\d{4}-\d{2}-\d{2})-(pre|mid|post)\.json$", path)
            if not m or m.group(1) < cutoff:
                continue
            sh = runner(["git", "show", f"FETCH_HEAD:{path}"], cwd=ROOT, capture_output=True, text=True, timeout=30)
            if sh.returncode == 0:
                out[path] = sh.stdout
        return out
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("讀 AI 分支失敗：%s", e)
        return {}


def mark_late(res: Result, dec: dict, now: datetime, cfg: dict) -> None:
    """盤前決策超過 pre_deadline 才處理：開盤進場的時機已過（AI 帳也不能假裝開盤成交），進場一律作廢，
    改成一則說明；取消、先等、不做照常。收盤前那一輪會再看。"""
    if dec["slot"] != "pre" or dec["date"] != f"{now:%Y-%m-%d}" or _hm(now) <= cfg["pre_deadline"]:
        return
    res.late = f"{_hm(now)} 才收到，已過 {cfg['pre_deadline']}，開盤的進場作廢（收盤前那一輪會再看）"
    for x in res.accepted:
        res.rejected.append({"code": x["code"], "name": x["name"], "reason": x["reason"], "why": "盤前判斷太晚才收到，開盤時機已過"})
    res.accepted = []


def publish_files(files: dict[str, str], now: datetime, send=None, cfg: dict | None = None) -> list[str]:
    """逐份處理決策檔：解析 → 對照決策包驗證 → 推播 → 記進 AI 帳。推播失敗就不記，下一輪再試。回傳這次推出去的文字。"""
    from . import real
    send = send or (lambda t: notify.send(t, channel="trade"))
    cfg = cfg or settings()
    processed = _read_json(PROCESSED_PATH, {})
    sent = []
    for path in sorted(files):
        try:
            dec = parse_decision(files[path])
        except (ValueError, TypeError, OverflowError) as e:
            key = f"bad:{path}:{len(files[path])}"
            if key not in processed:
                log.warning("AI 決策檔 %s 格式不對，略過：%s", path, e)
                processed[key] = f"{now:%Y-%m-%d %H:%M}"
            continue
        if processed.get(dec["id"], 0) >= dec["rev"]:
            continue
        packet = load_packet(dec["id"])
        if is_stale(dec["id"], now) or not packet:
            log.info("AI 決策 %s 過時或找不到對應的決策包，略過", dec["id"])
            processed[dec["id"]] = dec["rev"]
            continue
        ai_st = paper.load(LEDGER)
        res = validate(dec, packet, real.load(), ai_st, cfg)
        mark_late(res, dec, now, cfg)
        apply(ai_st, res, packet, dec, now)
        rv = pending_review(dec["date"]) if dec["slot"] == "pre" else None     # 盤前結論開頭附上前一個交易日的檢討
        text = format_message(packet, dec, res, cfg, rv)
        if text and send(text) is False:
            log.warning("AI 決策 %s 推播失敗，下一輪再試", dec["id"])
            continue
        paper.save(ai_st, LEDGER)
        if dec["slot"] == "post":
            save_review(dec, now)
        if rv and text:
            mark_review_shown(rv["date"], dec["id"])
        processed[dec["id"]] = dec["rev"]
        if text:
            sent.append(text)
    _write_json(PROCESSED_PATH, _prune_processed(processed, now))
    return sent


def _prune_processed(processed: dict, now: datetime, keep_days: int = 30) -> dict:
    """處理紀錄只留 keep_days 天內的（鍵裡有日期 YYYY-MM-DD 的才判斷；沒有日期的留著）。"""
    cutoff = (now - pd.Timedelta(days=keep_days)).strftime("%Y-%m-%d")
    out = {}
    for k, v in processed.items():
        m = re.search(r"\d{4}-\d{2}-\d{2}", k)
        if not m or m.group(0) >= cutoff:
            out[k] = v
    return out


def run_publish(now: datetime, send=None, fetch=None) -> list[str]:
    """讀 AI 分支上的決策檔並發布。回傳這次推出去的文字；功能關閉就什麼都不做。"""
    cfg = settings()
    if not cfg["enabled"]:
        return []
    files = (fetch or fetch_pending)(cfg["branch"], cfg["pending_dir"])
    return publish_files(files, now, send, cfg) if files else []


def deadline_notice(now: datetime, send=None, is_open=None) -> str | None:
    """盤前結論到 pre_deadline 還沒收到 → 推一則說明（一天一次），不要讓人以為「沒訊息＝今天沒機會」。
    is_open：回傳今天有沒有開盤的函式（True／False／None＝不知道）；確定休市就不提醒。"""
    cfg = settings()
    today = f"{now:%Y-%m-%d}"
    if not cfg["enabled"] or now.weekday() >= 5 or not (cfg["pre_deadline"] <= _hm(now) < "13:30"):
        return None
    processed = _read_json(PROCESSED_PATH, {})
    if processed.get(f"{today}-pre") or processed.get(f"notice:{today}"):
        return None
    if is_open is not None and is_open() is False:
        processed[f"notice:{today}"] = "休市"      # 記下來，今天不再問
        _write_json(PROCESSED_PATH, processed)
        return None
    packet = load_packet(f"{today}-pre")
    regime = ""
    if packet:
        regime = "｜大盤：" + _regime_label(packet["market"])
    text = (f"⏰ AI 盤前判斷到 {cfg['pre_deadline']} 還沒有結論{regime}\n"
            "（排程的 Claude 工作階段可能還沒跑完或沒跑）今天先不要依 AI 進場；已持有的停損、停利提醒照常。")
    if (send or (lambda t: notify.send(t, channel="trade")))(text) is False:
        return None
    processed[f"notice:{today}"] = _hm(now)
    _write_json(PROCESSED_PATH, processed)
    return text


LATE_SLOTS = (
    ("mid", "mid_deadline", "13:30",
     "⏰ AI 收盤前判斷到 {t} 還沒有結論（排程的 Claude 工作階段可能還沒跑完或沒跑）\n"
     "今天收盤前先不要依 AI 進場；已持有的停損、停利提醒照常。"),
    ("post", "post_deadline", "23:59",
     "⏰ AI 盤後檢討到 {t} 還沒有收到（排程的 Claude 工作階段可能沒跑）\n"
     "明天盤前結論不會附今天的檢討；AI 帳的結算、停損停利提醒照常，不受影響。"),
)


def late_notices(now: datetime, send=None, is_open=None) -> list[str]:
    """收盤前、盤後的 AI 判斷到截止時間還沒收到 → 各推一則說明（每個時段一天一次）。預設關閉（trade_ai.late_notices）：
    多推的訊息要使用者同意才開。盤前那一則是 deadline_notice（一直都有）。
    只在「決策包已經產生、Claude 的決策檔卻沒來」時提醒——決策包沒產生是系統的事、不是 Claude 沒跑，不在這裡說。
    is_open：回傳今天有沒有開盤的函式（True／False／None＝不知道）；確定休市就不提醒。回傳這次推出去的文字。"""
    cfg = settings()
    if not cfg["enabled"] or not cfg["late_notices"] or now.weekday() >= 5:
        return []
    today, hm = f"{now:%Y-%m-%d}", _hm(now)
    processed = _read_json(PROCESSED_PATH, {})
    sent_texts, dirty = [], False
    for slot, key, until, template in LATE_SLOTS:
        marker = f"notice:{today}:{slot}"
        if not (cfg[key] <= hm < until) or processed.get(f"{today}-{slot}") or processed.get(marker):
            continue
        if not load_packet(f"{today}-{slot}"):
            continue
        if is_open is not None and is_open() is False:
            processed[marker], dirty = "休市", True            # 記下來，今天不再問
            continue
        text = template.format(t=cfg[key])
        if (send or (lambda t: notify.send(t, channel="trade")))(text) is False:
            continue                                               # 推播失敗：不記，下一輪再試
        processed[marker], dirty = hm, True
        sent_texts.append(text)
    if dirty:
        _write_json(PROCESSED_PATH, _prune_processed(processed, now))
    return sent_texts


# ---------------------------------------------------------------- AI 模擬帳（和 paper 的對照帳戶同一套成交與出場規則）

def _new_position(x: dict, entry: float, qty: int, mult: int, contract: str, stop: float, day: pd.Timestamp,
                  st: dict | None = None) -> dict:
    side = int(x.get("side", 1))       # 1＝做多、-1＝放空（做多的持倉不加 side 欄位，檔案格式和以前一樣）
    c = paper._cost(entry, mult, qty, st)      # st＝AI 帳；純模擬帳（sim）照 trade_paper 的成本，不是 sim 就是回測預設（和以前一樣）
    return {"code": x["code"], "name": x["name"], "setup": x.get("setup") or "AI", "contract": contract, "mult": mult,
            "qty": qty, "qty0": qty, "entry_date": str(day.date()), "entry": entry, "stop": stop, "r0": (entry - stop) * side,
            "realized": -c, "half_done": False, "days": 0, "exit_next": "", "src": "AI", "decision": x.get("decision"),
            "reason": x.get("reason", ""), "entry_reason": x.get("reason", ""),      # 平倉時 reason 會被改成出場原因，進場理由另存給檢討用
            "counter": bool(x.get("counter")), "user_skipped": bool(x.get("user_skipped")), "rate": x.get("rate"),
            "fills": [paper.fill_rec("in", day, entry, qty, mult, st, why=x.get("reason", ""))],      # 成交明細（trade/statement.py）
            **({"side": -1} if side < 0 else {})}


def _fill(st: dict, x: dict, entry: float, day: pd.Timestamp, rates: dict, p: bt.Params) -> tuple[dict | None, str]:
    """成交一個計劃：照實際成交價重算停損與口數，不超過 Claude 決定的口數。回傳（持倉或 None, 事件文字）。"""
    side = int(x.get("side", 1))
    stop = entry - side * p.atr_mult * x["atr"]
    rate = x.get("rate") or rates.get(x["code"], p.margin_rate)
    used = sum(bt.reserve(y["entry"], y["mult"], y["qty"], rates.get(y["code"], p.margin_rate), p) for y in st["positions"])
    contract, mult, qty = bt.size(st["equity"], entry, stop, x["info"], p, rate, used, side)
    qty = min(qty, x["qty"])
    label = f"{x['code']} {x['name']}"
    if not qty:
        return None, f"⏭ {label} 成交價 {entry:,.1f}，風險或 3 倍保證金準備金不足、算不出 1 口，放棄"
    pos = _new_position(x, entry, qty, mult, contract, stop, day, st)
    if side < 0:
        return pos, f"🟣 AI 帳放空 {label}｜{contract} {qty} 口 @ {entry:,.1f}｜停損 {stop:,.1f}（進場價上方）｜{x.get('setup') or 'AI'}"
    return pos, f"🟢 AI 帳進場 {label}｜{contract} {qty} 口 @ {entry:,.1f}｜停損 {stop:,.1f}｜{x.get('setup') or 'AI'}"


def settle_ledger(day: pd.Timestamp, prepped: dict, rates: dict, today: str, p: bt.Params | None = None) -> list[str]:
    """盤後結算 AI 帳：成交等開盤的計劃（開盤價）與收盤前的計劃（當天收盤價），再用日 K 處理停損、+2R、20 日線與時間停損。
    出場規則直接用 paper.settle（和 B 與其他對照帳戶相同）。回傳事件文字。"""
    p = p or paper.PARAMS
    st = paper.load(LEDGER)
    if st.get("last_date") == today:
        return []
    events, plan = [], st.get("plan", [])
    old_cut = (day - pd.Timedelta(days=PLAN_MAX_AGE_DAYS)).strftime("%Y-%m-%d")
    open_items, close_items = [], []
    for x in plan:
        if x.get("plan_date", today) < old_cut:
            events.append(f"⌛ {x['code']} {x['name']} 的計劃超過 {PLAN_MAX_AGE_DAYS} 天沒成交，丟掉")
        elif x.get("fill") == "close":
            if x.get("plan_date") == today:
                close_items.append(x)
            else:  # 收盤前的進場只在當天有意義，隔天才結算到就作廢
                events.append(f"⌛ {x['code']} {x['name']} 收盤前的計劃已過期（{x.get('plan_date')}），沒有成交")
        else:
            open_items.append(x)
    st["plan"] = []
    held = {x["code"] for x in st["positions"]}
    for x in open_items:
        d = prepped.get(x["code"])
        if x["code"] in held or d is None or day not in d.index:
            continue
        o = float(d.loc[day, "open"])
        if x.get("side", 1) > 0 and x.get("max_entry") and o > x["max_entry"]:
            events.append(f"⏭ {x['code']} {x['name']} 開盤 {o:,.1f} 高於不追高價 {x['max_entry']:,.1f}，放棄（AI 帳）")
            continue
        if x.get("side", 1) < 0 and x.get("min_entry") and o < x["min_entry"]:
            events.append(f"⏭ {x['code']} {x['name']} 開盤 {o:,.1f} 低於不追低價 {x['min_entry']:,.1f}，放棄（AI 帳）")
            continue
        if x.get("side", 1) < 0 and p.short_lock and bt.locked_down(d.loc[day], paper._prev_close(d, day)):
            events.append(f"⏭ {x['code']} {x['name']} 開盤跌停鎖死，放不到空，放棄（AI 帳）")
            continue
        if paper.slot_full(st, x.get("setup") or "AI", p):
            events.append(f"⏭ {x['code']} {x['name']} 持倉已滿 {p.max_pos} 檔，放棄（AI 帳）")
            continue
        pos, ev = _fill(st, x, o, day, rates, p)
        events.append(ev)
        if pos:
            st["positions"].append(pos)
            held.add(x["code"])
    events += paper.settle(st, day, prepped, rates, p)          # 出場規則與 B 相同（計劃已清空，這裡只處理持倉）
    for x in close_items:                                       # 收盤前進場：用當天收盤價成交，從隔天起才算停損與出場
        d = prepped.get(x["code"])
        if x["code"] in held or d is None or day not in d.index or paper.slot_full(st, x.get("setup") or "AI", p):
            continue
        if x.get("side", 1) < 0 and p.short_lock and bt.locked_down(d.loc[day], paper._prev_close(d, day)):
            events.append(f"⏭ {x['code']} {x['name']} 今天跌停鎖死，放不到空，放棄（AI 帳）")
            continue
        pos, ev = _fill(st, x, float(d.loc[day, "close"]), day, rates, p)
        events.append(ev)
        if pos:
            st["positions"].append(pos)
    st["last_date"] = today
    paper.save(st, LEDGER)
    paper.write_statement(LEDGER, st, day, prepped)
    return events


def ledger_section(events: list[str], day: pd.Timestamp, prepped: dict) -> str:
    """盤後報告附的 AI 帳摘要。"""
    st = paper.load(LEDGER)
    mtm = 0.0
    for x in st["positions"]:
        d = prepped.get(x["code"])
        close = float(d["close"].get(day, x["entry"])) if d is not None else x["entry"]
        mtm += x.get("side", 1) * (close - x["entry"]) * x["mult"] * x["qty"] + x["realized"]
    total = st["equity"] + mtm
    closed = st["closed"]
    win = f"｜勝率 {sum(c['pnl'] > 0 for c in closed) / len(closed):.0%}" if closed else ""
    plan = "、".join(f"{x['code']} {x['name']} {'放空 ' if x.get('side', 1) < 0 else ''}{x['qty']}口"
                    for x in st.get("plan", []) if not x.get("user_skipped")) or "無"
    lines = ["🤖 AI 模擬帳（試行，和 B 對照）"] + events
    lines.append(f"權益 {total:,.0f}（{total / st['capital'] - 1:+.1%}）｜持倉 {len(st['positions'])}｜已平倉 {len(closed)}{win}｜等開盤的計劃：{plan}")
    return "\n".join(lines)


def skip(st: dict, code: str) -> int:
    """使用者回覆「沒進 名稱」：AI 帳上這檔的持倉／等開盤計劃標成沒進（不再提醒停損停利、不占名額；AI 帳照樣記錄供對照）。"""
    n = 0
    for x in st.get("positions", []) + st.get("plan", []):
        if x["code"] == code and not x.get("user_skipped"):
            x["user_skipped"] = True
            n += 1
    return n
