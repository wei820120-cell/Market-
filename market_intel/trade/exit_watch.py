"""盤中即時停損／停利提醒（2026-12-10 使用者：停損停利出場要即時推播給我）。

跑在盤中監控（realtime.yml → cli.cmd_realtime），每一輪用現成的即時報價檢查：
  ・實單持倉（state/trade/real.json，你回報成交後才有）
  ・AI 模擬帳上沒被「沒進」取消的部位（state/trade/paper_AI.json）──你忘了回報成交也不會漏掉停損
  ・等開盤的 AI 計劃：用今天的開盤價當成本、停損＝開盤價 − 1.5ATR（開盤價高過「不追高價」的不盯）
AI 帳的放空單（side＝-1，大盤空頭時 AI 判斷放空）方向相反：停損在進場價上方（現價 ≥ 停損就提醒回補）、+2R 在下方、等開盤的計劃停損＝開盤價 ＋ 1.5ATR
（開盤價低過「不追低價」的不盯）。實單只有做多。
碰到停損推 🔴、到 +2R 推 🎯（先出一半、停損移到成本）。同一檔同一個關卡一天只推一次；推播失敗不算推過，過一分鐘重試。
報價要連續兩輪（約 15 秒以上）都符合才推：MIS 沒成交時會用買賣中價，單一筆怪報價不該讓你收到一則錯的「請出場」。

realtime.yml 只在收盤才把 state/ 提交回 repo，而且和 watch.yml 同時改到同一個檔案時以它為準，所以這裡：
  ・持倉檔只讀不寫（開盤後每隔 exit_refresh_sec 秒用 git 重讀 main 上最新的持倉：你剛回報的成交、剛發布的 AI 進場）
  ・自己只寫 state/trade/exit_alerts.json（當天已推過的關卡）
收盤才成立的出場（跌破 20 日線、10 天未達 +1R）仍由 cli 的盤後檢查（real.daily_check）推。機器人只提醒、不下單。
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from ..utils import ROOT
from . import backtest as bt
from . import paper

log = logging.getLogger(__name__)

STATE_PATH = ROOT / "state" / "trade" / "exit_alerts.json"
REFRESH_FILES = ("state/trade/real.json", "state/trade/paper_AI.json")
BE_KEEP_DAYS = 45                                   # 「停損已移到成本」的記錄留幾天（部位早就出場了就不用留）


def be_key(contract: str, entry: float) -> str:
    return f"{contract}|{entry:.4f}"


def _row(src: str, x: dict, entry: float, stop: float, r0: float, qty: int, half_done: bool, be: dict, side: int = 1,
         sim: bool = False) -> dict:
    # 只有 1 口的部位沒辦法「先出一半」：策略 B 回測在 +2R 時照樣把停損移到成本，這裡用 be 記住這件事
    moved = be_key(x["contract"], entry) in be
    be_stop = (max(stop, entry) if side > 0 else min(stop, entry)) if moved else stop     # 放空：停損在上方，移到成本＝往下移
    return {"src": src, "code": x["code"], "name": x["name"], "label": bt.label(x["name"], x["mult"]), "contract": x["contract"],
            "qty": qty, "entry": entry, "stop": be_stop, "r0": r0,
            "half_done": half_done or moved, "bkey": be_key(x["contract"], entry), **({"side": -1} if side < 0 else {}),
            **({"sim": True} if sim else {})}


def rows(real_st: dict, ai_st: dict, quotes: dict, p: bt.Params | None = None, be: dict | None = None) -> list[dict]:
    """要盯的部位。同一檔實單優先（它有真實的成交價），其次 AI 帳的持倉，最後才是等開盤的計劃。"""
    p, be = p or paper.PARAMS, be or {}
    out, seen = [], set()
    for x in real_st.get("positions", []):
        if x["qty"] > 0:
            out.append(_row("real", x, x["entry"], x["stop"], x["r0"], x["qty"], bool(x.get("half_done")), be))
            seen.add(x["code"])
    for x in ai_st.get("positions", []):
        if x["qty"] > 0 and not x.get("user_skipped") and x["code"] not in seen:
            out.append(_row("ai", x, x["entry"], x["stop"], x["r0"], x["qty"], bool(x.get("half_done")), be, int(x.get("side", 1)),
                            bool(ai_st.get("sim"))))
            seen.add(x["code"])
    for x in ai_st.get("plan", []):
        if x.get("user_skipped") or x["code"] in seen or x.get("fill") == "close":
            continue
        side = int(x.get("side", 1))
        q = quotes.get(x["code"])
        o = float(q.open) if q is not None and q.open else None
        if not o:
            continue                                # 還沒開盤
        if side > 0 and x.get("max_entry") and o > x["max_entry"]:
            continue                                # 開盤高過不追高價（AI 帳也會放棄）
        if side < 0 and x.get("min_entry") and o < x["min_entry"]:
            continue                                # 放空：開盤低過不追低價（AI 帳也會放棄）
        stop = o - side * p.atr_mult * x["atr"]
        out.append(_row("plan", x, o, stop, (o - stop) * side, x["qty"], False, be, side, bool(ai_st.get("sim"))))
    return out


def tracked_codes(real_st: dict, ai_st: dict) -> list[str]:
    """要抓即時報價的代號：實單、AI 帳上沒說「沒進」的持倉、還沒成交的開盤計劃（開盤後才知道要不要盯）。"""
    out = [x["code"] for x in real_st.get("positions", []) if x["qty"] > 0]
    out += [x["code"] for x in ai_st.get("positions", []) if x["qty"] > 0 and not x.get("user_skipped")]
    out += [x["code"] for x in ai_st.get("plan", []) if not x.get("user_skipped") and x.get("fill") != "close"]
    return list(dict.fromkeys(out))


def _tag(r: dict) -> str:
    short = r.get("side", 1) < 0
    if r.get("sim"):    # AI 模擬帳是純模擬：不用回報、沒有「沒進」
        return (f"（AI 模擬帳，依 AI 帳的{'放空價' if short else '進場價'} {r['entry']:,.2f} 計）" if r["src"] == "ai"
                else f"（AI 模擬帳，{'放空' if short else '進場'}依今天開盤價 {r['entry']:,.2f} 計）")
    if r["src"] == "ai":
        return (f"（AI 進場追蹤，依 AI 帳的{'放空價' if short else '進場價'} {r['entry']:,.2f} 計；你沒進場請回覆：沒進 {r['name']}）")
    if r["src"] == "plan":
        return (f"（AI {'放空' if short else '進場'}，依今天開盤價 {r['entry']:,.2f} 計；你沒進場請回覆：沒進 {r['name']}）")
    return ""


def stop_text(r: dict, price: float, now: datetime) -> str:
    short = r.get("side", 1) < 0
    head = ("🔴 保本回補" if r["half_done"] else "🔴 停損回補") if short else ("🔴 保本出場" if r["half_done"] else "🔴 停損")
    lines = [f"{head} {now:%H:%M}｜{r['label']} {r['contract']} {'（空單）' if short else ''}現價 {price:,.2f} 已碰到"
             f"{'保本價' if r['half_done'] else '停損'} {r['stop']:,.2f}"
             f"（{'放空價' if short else '成本'} {r['entry']:,.2f}）" + ("，+2R 已到過、停損已移到成本" if r["half_done"] else ""),
             (f"請回補 {r['qty']} 口（模擬空單；機器人不會下單，也不用回報）" if short
              else f"請出場 {r['qty']} 口（AI 模擬帳；機器人不會下單，也不用回報）" if r.get("sim")
              else f"請出場 {r['qty']} 口｜出場後回報：賣 {r['name']} 價位 {r['qty']}口")]
    if _tag(r):
        lines.append(_tag(r))
    return "\n".join(lines)


def target_text(r: dict, price: float, now: datetime, take_r: float) -> str:
    short = r.get("side", 1) < 0
    tgt = r["entry"] + (-1 if short else 1) * take_r * r["r0"]
    half = max(1, r["qty"] // 2)
    if short:
        act = (f"建議先回補 {half} 口（共 {r['qty']} 口），剩下停損移到成本 {r['entry']:,.2f}" if r["qty"] >= 2
               else f"只有 1 口不分批，停損移到成本 {r['entry']:,.2f}")
        lines = [f"🎯 停利回補 {now:%H:%M}｜{r['label']} {r['contract']} （空單）現價 {price:,.2f} 到 +2R {tgt:,.2f}（放空價 {r['entry']:,.2f}）",
                 f"{act}｜模擬空單，機器人不會下單、也不用回報"]
    else:
        act = (f"建議先出 {half} 口（共 {r['qty']} 口），剩下停損移到成本 {r['entry']:,.2f}" if r["qty"] >= 2
               else f"只有 1 口不分批，停損移到成本 {r['entry']:,.2f}")
        lines = [f"🎯 停利 {now:%H:%M}｜{r['label']} {r['contract']} 現價 {price:,.2f} 到 +2R {tgt:,.2f}（成本 {r['entry']:,.2f}）",
                 f"{act}｜" + ("AI 模擬帳，機器人不會下單、也不用回報" if r.get("sim") else f"出場後回報：賣 {r['name']} 價位 {half}口")]
    if _tag(r):
        lines.append(_tag(r))
    return "\n".join(lines)


class ExitWatch:
    """一天一個：記今天推過哪些關卡、哪些條件剛出現（等下一輪確認）、推播失敗的重試時間。"""

    def __init__(self, day: str, sent: dict | None = None, be: dict | None = None, confirm_sec: float = 15,
                 retry_sec: float = 60, path: Path | None = None, p: bt.Params | None = None):
        self.day, self.sent, self.be = day, dict(sent or {}), dict(be or {})
        self.confirm_sec, self.retry_sec = confirm_sec, retry_sec
        self.first: dict[str, datetime] = {}
        self.retry_at: dict[str, datetime] = {}
        self.path = path
        self.p = p or paper.PARAMS

    @classmethod
    def load(cls, day: str, **kw) -> "ExitWatch":
        try:
            d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        cut = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=BE_KEEP_DAYS)).strftime("%Y-%m-%d")
        be = {k: v for k, v in (d.get("be") or {}).items() if isinstance(v, str) and v >= cut}
        return cls(day, d.get("sent") if d.get("date") == day else {}, be, **kw)

    def save(self) -> None:
        path = self.path or STATE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"date": self.day, "sent": self.sent, "be": self.be}, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")

    def check(self, rs: list[dict], quotes: dict, now: datetime) -> list[dict]:
        """現在該推的提醒 [{key, text, bkey?}]：條件連續成立 confirm_sec 秒以上、今天還沒推過、不在重試等待中。"""
        due, live = [], set()
        for r in rs:
            q = quotes.get(r["code"])
            if q is None or q.price is None:
                continue
            price = float(q.price)
            move = None
            side = r.get("side", 1)         # 放空：停損在上方（現價 ≥ 停損）、+2R 在下方（現價 ≤ 放空價 − 2R）
            if side * (price - r["stop"]) <= 0:
                kind, text = "stop", stop_text(r, price, now)
            elif not r["half_done"] and side * (price - r["entry"]) >= self.p.take_r * r["r0"]:
                kind, text = "target", target_text(r, price, now, self.p.take_r)
                move = r["bkey"] if r["qty"] < 2 else None   # 1 口不能分批：記下「停損已移到成本」，之後跌回成本要提醒保本出場
            else:
                continue
            key = f"{self.day}:{r['code']}:{kind}"
            live.add(key)
            if key in self.sent or self.retry_at.get(key, now) > now:
                continue
            first = self.first.setdefault(key, now)
            if (now - first).total_seconds() >= self.confirm_sec:
                due.append({"key": key, "text": text, "bkey": move})
        for k in [k for k in self.first if k not in live]:
            del self.first[k]                       # 條件消失了（怪報價）：重新計時
        return due

    def run(self, rs: list[dict], quotes: dict, now: datetime, send) -> int:
        """檢查並推播。回傳這一輪推出去幾則。"""
        n = 0
        for a in self.check(rs, quotes, now):
            if send(a["text"]) is False:
                self.retry_at[a["key"]] = now + timedelta(seconds=self.retry_sec)
                log.warning("停損／停利提醒推播失敗，%d 秒後重試：%s", self.retry_sec, a["key"])
                continue
            self.sent[a["key"]] = f"{now:%H:%M:%S}"
            if a.get("bkey"):
                self.be[a["bkey"]] = self.day
            self.first.pop(a["key"], None)
            self.save()
            n += 1
        return n


def refresh(runner=subprocess.run, ref: str | None = None, cwd: Path = ROOT) -> dict[str, dict] | None:
    """用 git 讀 main 上最新的持倉檔（{路徑: 內容}）。連不上、檔案壞掉就略過（沿用手上的）。"""
    ref = ref or os.environ.get("GITHUB_REF_NAME") or "main"
    try:
        r = runner(["git", "fetch", "-q", "origin", ref], cwd=cwd, capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return None
        out = {}
        for path in REFRESH_FILES:
            s = runner(["git", "show", f"FETCH_HEAD:{path}"], cwd=cwd, capture_output=True, text=True, timeout=15)
            if s.returncode == 0:
                try:
                    out[path] = json.loads(s.stdout)
                except ValueError:
                    pass
        return out
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("重讀最新持倉失敗（沿用目前的）：%s", e)
        return None
