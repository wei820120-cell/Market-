"""AI 進出場判斷的「真實資料乾跑」：用真的 Yahoo／期交所／證交所資料把整條管線從頭跑一遍，不推播、不碰 state/。

為什麼要有：AI 判斷的程式一直是用合成資料測的，只有真實資料才會冒出來的問題（缺檔、日 K 異常、型別、數字對不上、
訊息太長、候選池／關卡缺了）要等線上跑到才知道。這支程式在 GitHub Actions 上用真實資料先跑一遍，把能對的帳都對一遍：

  ① 環境：上市櫃清單、股票期貨名單、保證金比例、加權指數、處置股、盤前環境、即時報價
  ② 全市場日 K 的資料品質（缺檔、過舊、NaN、零量、單日異常跳動）
  ③ 指標沒有偷看未來（截斷歷史重算和完整歷史算出來的指標一致——下面的重播靠這一點）
  ④ 盤後決策包（全市場、真資料）：欄位、嚴格 JSON、大小、每檔候選的停損／口數／風險／保證金算式
  ⑤ 決策檔從頭走一遍（publish_files：解析 → 驗證 → 推播文字 → 記進 AI 帳），含重複發布與改版
  ⑥ 多頭日、空頭日、盤整日各抽一天，確認做多與放空的候選算式都走得到
  ⑦ 重播最近 N 個交易日：每天盤前、收盤前、盤後各產生決策包、機械式決策、發布、結算，逐日檢查帳本不變式
     （權益＝本金＋已實現損益、每筆平倉損益＝成交價差−成本、口數／名額／逆大盤名額／準備金都沒超過）
  ⑧ 出場提醒（exit_watch）、成交明細、賺賠檢討在重播結束時的帳上算得出來
  ⑨ 盤前、收盤前的決策包用「線上用的那支程式」建一次（真的報價與盤前環境）
  ⑩ 休市日行事曆（config/market_holidays.yaml）對照加權指數真實的日 K 日期；盤前自我修復（冷啟動、同一個早上重試、隔天不重建）
     與休市日的盤前決策包，用真資料各跑一遍

重播用的「決策」是機械式的（取排名最前面的候選），目的只是驗證管線——成交、成本、權益、保證金對得起來——
不是 AI 判斷的績效，也不是策略的回測；重播的帳不代表任何實際成績。

全部存檔寫到暫存資料夾（state/ 不動）、推播改成記在記憶體裡，只有報告與少量樣本寫進 --out。
用法：python -m market_intel.trade.ai_dryrun --out research/ai_dryrun --days 15
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import math
import platform
import shutil
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from unittest import mock

import pandas as pd

from .. import notify
from ..utils import TW_TZ, now_tw

log = logging.getLogger("market_intel.ai_dryrun")

SAMPLE_CANDIDATES = 8                  # 寫進樣本檔的候選數（整份決策包太大，不進版本庫）
TELEGRAM_LIMIT = 4096                  # 單則訊息的字數上限（notify.send 超過會自動切段，這裡只是提醒一則訊息有多長）
PACKET_WARN_KB = 120                   # 決策包超過這個大小，排程的 Claude 讀一份要花的字元就偏多了
CAUSAL_COLS = ("close", "ma20", "ma60", "atr", "hh", "ll", "vr", "sig_a", "sig_b", "sig_a_s", "sig_b_s")
EVENT_KINDS = (("🟢", "做多進場"), ("🟣", "放空進場"), ("✅", "賺錢出場"), ("🔴", "賠錢出場"), ("🎯", "到 +2R"),
               ("⚠️", "明天出場的警示"), ("⏭", "放棄進場"), ("⌛", "計劃過期"))     # settle_ledger／paper.settle 回傳的事件文字開頭


# ---------------------------------------------------------------- 報告

@dataclass
class Step:
    name: str
    ok: bool = True
    sec: float = 0.0
    facts: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    error: str = ""

    def fact(self, text: str) -> None:
        self.facts.append(text)

    def problem(self, text: str) -> None:
        self.problems.append(text)


class Report:
    def __init__(self) -> None:
        self.steps: list[Step] = []
        self.meta: dict = {}
        self.samples: dict[str, str] = {}      # {檔名: 文字}，寫進 --out

    @contextlib.contextmanager
    def step(self, name: str):
        s = Step(name)
        t0 = time.time()
        try:
            yield s
        except Exception as e:  # noqa: BLE001  一個步驟壞了不能讓後面的步驟都沒跑
            s.ok = False
            s.error = f"{type(e).__name__}: {e}"
            s.facts.append("例外追蹤：\n" + "".join(traceback.format_exc(limit=8).splitlines(keepends=True)[-14:]))
            log.exception("乾跑步驟失敗：%s", name)
        finally:
            s.sec = time.time() - t0
            self.steps.append(s)

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.steps)

    @property
    def problems(self) -> list[str]:
        return [f"{s.name.split(' ')[0]} {p}" for s in self.steps for p in s.problems]

    def markdown(self) -> str:
        bad = [s for s in self.steps if not s.ok]
        probs = self.problems
        verdict = ("✅ 全部步驟跑完，沒有發現問題" if not bad and not probs
                   else f"⚠️ {len(bad)} 個步驟出錯、{len(probs)} 項需要看一下")
        lines = ["# AI 進出場判斷：真實資料乾跑", "",
                 f"- 結論：**{verdict}**",
                 *[f"- {k}：{v}" for k, v in self.meta.items()], "",
                 "重播的決策是機械式的（取排名最前面的候選），只驗證管線與帳務對得起來，**不代表 AI 判斷的績效，也不是策略回測**。", "",
                 "| 步驟 | 結果 | 秒 | 問題 |", "|---|---|---|---|"]
        for s in self.steps:
            lines.append(f"| {s.name} | {'✅' if s.ok and not s.problems else ('❌' if not s.ok else '⚠️')} | {s.sec:.1f} | {len(s.problems) or ''} |")
        if probs or bad:
            lines += ["", "## 需要看的問題", ""]
            lines += [f"- ❌ {s.name}：{s.error}" for s in bad]
            lines += [f"- ⚠️ {p}" for p in probs]
        for s in self.steps:
            lines += ["", f"## {s.name}", ""]
            lines += [f"- {f}" if "\n" not in f else f"```\n{f}\n```" for f in s.facts]
            lines += [f"- ⚠️ {p}" for p in s.problems]
            if s.error:
                lines.append(f"- ❌ {s.error}")
        return "\n".join(lines) + "\n"

    def as_json(self) -> dict:
        return {"meta": self.meta, "ok": self.ok, "problems": self.problems,
                "steps": [{"name": s.name, "ok": s.ok, "sec": round(s.sec, 2), "facts": s.facts, "problems": s.problems,
                           "error": s.error, "data": s.data} for s in self.steps]}


# ---------------------------------------------------------------- 資料來源（測試時換成假的）

class Source:
    """真實資料來源（連網）。每個方法都包現成的函式，不另外寫抓取邏輯：乾跑看的就是線上用的那一套。"""

    def listings(self) -> dict:
        from .. import cli
        return cli._listings()

    def futures(self) -> dict:
        from ..fetchers import stock_futures
        return stock_futures.load_stock_futures()

    def rates(self) -> dict:
        from .. import cli
        return cli._margin_rates()

    def histories(self, codes: list[str], listings: dict) -> dict:
        from .. import cli
        return cli._yahoo_histories(codes, listings, range_="1y")

    def index(self) -> pd.DataFrame:
        from ..fetchers import yahoo
        return yahoo.fetch_chart("^TWII", range_="1y")[0]

    def alerts(self) -> dict:
        from ..fetchers import tw_daily
        return tw_daily.load_alerts()

    def overnight(self) -> tuple:
        from .. import overnight
        return overnight.build()

    def context(self, today: str) -> dict:
        from .. import cli
        return cli._ai_context(today)

    def quotes(self, codes: list[str], listings: dict) -> dict:
        from ..fetchers import tw_realtime
        return tw_realtime.fetch_quotes(codes, listings)

    def market_open(self, now: datetime):
        from .. import cli
        return cli._market_open_today(now)

    live_builders = True      # slot_packet 是線上用的那支程式（假來源改成 False；步驟 ⑩ 的自我修復只在這種來源上測）

    def slot_packet(self, slot: str, now: datetime) -> dict | None:
        from .. import cli
        return cli._ai_slot_packet(slot, now)


# ---------------------------------------------------------------- 隔離：存檔導到暫存資料夾、推播記在記憶體

@contextlib.contextmanager
def isolated(root: Path, outbox: list, clock: dict | None = None):
    """進出場相關的存檔一律寫到 root（不碰真的 state/）、notify.send 改成記進 outbox（不推播）。
    clock＝{"now": datetime}：給的話 ai_judge／paper 的 now_tw 改成讀它（重播要讓『現在』跟著重播的日期走：
    決策包的清理、候選池新鮮度、帳本開始日都用 now_tw，不改的話重播的舊日期會被當成過期清掉）。"""
    from . import ai_judge, exit_watch, paper, real, review, statement
    t = Path(root) / "trade"
    t.mkdir(parents=True, exist_ok=True)
    settings0 = ai_judge.settings
    with contextlib.ExitStack() as es:
        for obj, attr, val in ((statement, "DIR", t), (paper, "STATE", t / "paper.json"), (real, "STATE", t / "real.json"),
                               (ai_judge, "TRADE_DIR", t), (ai_judge, "PACKET_DIR", t / "ai_packet"), (ai_judge, "LISTS_DIR", t / "ai_lists"),
                               (ai_judge, "LEVELS_PATH", t / "ai_levels.json"), (ai_judge, "POOL_PATH", t / "ai_pool.json"),
                               (ai_judge, "PROCESSED_PATH", t / "ai_processed.json"), (ai_judge, "REVIEW_PATH", t / "ai_review.json"),
                               (exit_watch, "STATE_PATH", t / "exit_alerts.json"), (review, "LOG_PATH", t / "review_log.json")):
            es.enter_context(mock.patch.object(obj, attr, val))
        es.enter_context(mock.patch.object(ai_judge, "settings", lambda: {**settings0(), "enabled": True}))
        es.enter_context(mock.patch.object(notify, "send", lambda text, channel="market": outbox.append(text) or True))
        if clock is not None:
            es.enter_context(mock.patch.object(ai_judge, "now_tw", lambda: clock["now"]))
            es.enter_context(mock.patch.object(paper, "now_tw", lambda: clock["now"]))
        yield t


def at(day, hh: int, mm: int) -> datetime:
    ts = pd.Timestamp(day)
    return datetime(ts.year, ts.month, ts.day, hh, mm, tzinfo=TW_TZ)


def _ds(ts) -> str:
    return f"{pd.Timestamp(ts):%Y-%m-%d}"


# ---------------------------------------------------------------- 純函式的檢查（有單元測試）

def audit_history(data: dict, last_day, min_bars: int = 81, jump: float = 0.11, look: int = 120) -> dict:
    """全市場日 K 的資料品質。last_day＝加權指數最後一根的日期；回傳各類問題的代號清單（jump、stale 附說明）。
    jump＝最近 look 根裡單日漲跌超過這個比例（台股漲跌幅 10%，超過多半是還原權值／分割／資料錯）。"""
    out: dict[str, list] = {"short": [], "stale": [], "nan": [], "zero_vol": [], "bad_bar": [], "jump": [], "unsorted": [], "dup": []}
    last = _ds(last_day)
    for code, df in sorted(data.items()):
        if df is None or not len(df):
            out["short"].append(code)
            continue
        if len(df) < min_bars:
            out["short"].append(code)
        if not df.index.is_monotonic_increasing:
            out["unsorted"].append(code)
        if df.index.has_duplicates:
            out["dup"].append(code)
        if _ds(df.index[-1]) < last:
            out["stale"].append(f"{code}（最後一根 {_ds(df.index[-1])}）")
        tail = df.tail(90)
        px = tail[["open", "high", "low", "close"]]
        if px.isna().any().any():
            out["nan"].append(code)
        if (tail["volume"].tail(20).fillna(0) <= 0).any():
            out["zero_vol"].append(code)
        bad = (tail["high"] < tail["low"]) | (tail["close"] > tail["high"] * 1.0001) | (tail["close"] < tail["low"] * 0.9999) | (px <= 0).any(axis=1)
        if bad.any():
            out["bad_bar"].append(code)
        ret = df["close"].pct_change().tail(look).abs()
        if len(ret.dropna()) and ret.max() > jump:
            out["jump"].append(f"{code}（{_ds(ret.idxmax())} {ret.max():.1%}）")
    return out


def calendar_problems(bar_days: list[str], cal: dict) -> dict:
    """休市日行事曆對加權指數真實的日 K 日期（Yahoo，只看日 K 涵蓋的區間）：
    phantom＝行事曆列了休市、可是那天有 K 棒（行事曆寫錯）；unlisted＝週一到週五沒有 K 棒、行事曆也沒列（颱風假之類的臨時休市，或行事曆漏列；
    只看行事曆涵蓋的年份，start＝從哪天起算）；listed＝行事曆列了、也真的沒有 K 棒的天數。"""
    days = sorted({str(d)[:10] for d in bar_days})
    if not days:
        return {"first": None, "last": None, "bars": 0, "start": None, "phantom": [], "unlisted": [], "listed": 0}
    first, last, have = days[0], days[-1], set(days)
    start = max(first, f"{min(cal)[:4]}-01-01") if cal else first      # 行事曆從它最早那一年的 1/1 起才算有負責；更早的日子不判漏列
    weekdays = [f"{d:%Y-%m-%d}" for d in pd.bdate_range(first, last)]
    return {"first": first, "last": last, "bars": len(days), "start": start,
            "phantom": [d for d in sorted(cal) if first <= d <= last and d in have],
            "unlisted": [d for d in weekdays if d >= start and d not in have and d not in cal],
            "listed": sum(1 for d in cal if first <= d <= last and d not in have)}


def next_open_day(day, cal: dict) -> str:
    """day 之後第一個週一到週五、行事曆沒列休市的日子。"""
    d = pd.Timestamp(day)
    for _ in range(40):
        d += pd.Timedelta(days=1)
        if d.weekday() < 5 and f"{d:%Y-%m-%d}" not in cal:
            break
    return f"{d:%Y-%m-%d}"


def _same(x, y) -> bool:
    if pd.isna(x) and pd.isna(y):
        return True
    if pd.isna(x) or pd.isna(y):
        return False
    if isinstance(x, (bool,)) or str(type(x)).endswith("bool_'>"):
        return bool(x) == bool(y)
    return abs(float(x) - float(y)) <= 1e-9 * max(1.0, abs(float(x)))


def causal_problems(data: dict, params, codes: list[str], cuts=(3, 20, 60), min_rows: int = 90) -> list[str]:
    """指標有沒有偷看未來：把日 K 截到倒數第 k 根再算，最後一根的指標要和完整歷史算出來同一天的指標一樣。重播（每天只給當時看得到的）靠這個。"""
    from . import backtest as bt
    bad = []
    for code in codes:
        df = data.get(code)
        if df is None:
            continue
        full = bt.prepare(df, params)
        for k in cuts:
            n = len(df) - k
            if n < min_rows:
                continue
            part = bt.prepare(df.iloc[:n], params)
            a, b = full.iloc[n - 1], part.iloc[-1]
            for c in CAUSAL_COLS:
                if c in full.columns and not _same(a[c], b[c]):
                    bad.append(f"{code} 倒數第 {k} 根的 {c}：完整歷史算 {a[c]!r}、截斷後算 {b[c]!r}（指標用到了未來的資料）")
    return bad


def check_packet(packet: dict, p, cfg: dict) -> tuple[list[str], int]:
    """決策包的內容檢查。回傳（問題清單, 嚴格 JSON 的字元數）。"""
    bad: list[str] = []
    for k in ("id", "slot", "date", "market", "account", "candidates", "positions", "pending", "rules", "decision"):
        if k not in packet:
            bad.append(f"決策包缺欄位 {k}")
    try:
        size = len(json.dumps(packet, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as e:
        bad.append(f"決策包不能轉成嚴格 JSON（NaN、無限大或不認得的型別）：{e}")
        size = 0
    cands = packet.get("candidates", [])
    if len(cands) > int(cfg["max_candidates"]):
        bad.append(f"候選 {len(cands)} 檔超過上限 {cfg['max_candidates']}")
    codes = [c["code"] for c in cands]
    if len(codes) != len(set(codes)):
        bad.append("候選代號重複")
    acct = packet.get("account") or {}
    equity = float(acct.get("equity") or 0)
    cap = equity * max(p.risk_pct, p.one_lot_risk or 0.0)
    if acct and acct.get("slots_free") != max(0, p.max_pos - int(acct.get("slots_used", 0))):
        bad.append(f"名額對不上：已用 {acct.get('slots_used')}、空 {acct.get('slots_free')}、上限 {p.max_pos}")
    for c in cands:
        code, side = c["code"], int(c.get("side", 1))
        ref, stop, tgt, atr = (float(c[k]) for k in ("ref", "stop", "target", "atr"))
        if not (ref > 0 and atr > 0):
            bad.append(f"{code} 參考價或 ATR 不是正數（ref {ref}、atr {atr}）")
            continue
        if side > 0 and not stop < ref < tgt:
            bad.append(f"{code} 做多但停損／參考價／目標順序不對：{stop}／{ref}／{tgt}")
        if side < 0 and not tgt < ref < stop:
            bad.append(f"{code} 放空但目標／參考價／停損順序不對：{tgt}／{ref}／{stop}")
        want_stop = ref - side * p.atr_mult * atr
        if abs(stop - want_stop) > max(0.011, 2e-3 * ref):
            bad.append(f"{code} 停損 {stop} 和 參考價∓{p.atr_mult}ATR（{want_stop:.2f}）對不上")
        z = c.get("sizing")
        if not c.get("doable") or not z:
            bad.append(f"{code} 列在候選裡卻算不出口數")
            continue
        qty, mult = int(z["qty"]), int(z["mult"])
        # 風險＝停損距離（ATR 倍數）× 股數 × 口數。決策包顯示的 ATR 只留 3 位小數、價格留 2 位，低價股乘上股數誤差會超過 1%（真資料乾跑踩過：
        # 農林 8.94 元、17 口，用顯示的停損價算差 1%），所以拿 ATR 算，容許 ATR 四捨五入的誤差
        risk = p.atr_mult * atr * mult * qty
        slack = 1 + mult * qty * (p.atr_mult * 0.0005 + 0.0001)
        if qty < 1:
            bad.append(f"{code} 口數 {qty}")
        if abs(risk - float(z["risk"])) > slack:
            bad.append(f"{code} 風險 {z['risk']} 和 {p.atr_mult}ATR×股數×口數（{risk:,.0f}）對不上")
        if float(z["risk"]) > cap * 1.0001 + 1:
            bad.append(f"{code} 風險 {z['risk']} 超過每筆上限 {cap:,.0f}")
        rate = c.get("rate")
        if rate is None or not 0 < float(rate) < 1:
            bad.append(f"{code} 保證金比例 {rate!r} 不合理")
            continue
        margin = ref * mult * qty * float(rate)
        if abs(margin - float(z["margin"])) > 1 + 0.01 * margin:
            bad.append(f"{code} 保證金 {z['margin']} 和 價×股數×口數×比例（{margin:,.0f}）對不上")
        if float(z["reserve"]) + 1 < float(z["margin"]):
            bad.append(f"{code} 準備金 {z['reserve']} 小於保證金 {z['margin']}")
    return bad, size


def closed_problems(x: dict, fee_per_side: float | None = None) -> list[str]:
    """一筆平倉紀錄的帳：損益＝（各次出場價 − 進場價）× 股數 × 口數 − 各次成交的手續費、期交稅、滑價；口數進出一致；R＝損益 ÷ 初始風險。"""
    fills = x.get("fills") or []
    code = x.get("code")
    if not fills or any(f.get("fee") is None for f in fills):
        return []                                   # 舊格式的紀錄沒有成本明細
    bad = []
    side, entry, mult = int(x.get("side", 1)), float(x["entry"]), int(x["mult"])
    ins = [f for f in fills if f["k"] == "in"]
    outs = [f for f in fills if f["k"] == "out"]
    if len(ins) != 1 or len(outs) != 1:
        bad.append(f"{code} 成交明細的進場 {len(ins)} 筆、最後出場 {len(outs)} 筆（各應該 1 筆）")
        return bad
    if abs(float(ins[0]["px"]) - entry) > 1e-9:
        bad.append(f"{code} 進場成交價 {ins[0]['px']} ≠ 進場價 {entry}")
    gross = sum(side * (float(f["px"]) - entry) * mult * int(f["q"]) for f in fills if f["k"] in ("half", "out"))
    cost = sum(float(f["fee"]) + float(f["tax"]) + float(f["slip"]) for f in fills)
    if abs(gross - cost - float(x["pnl"])) > 1.5 + 0.01 * len(fills):
        bad.append(f"{code} 損益 {x['pnl']} ≠ 價差 {gross:,.1f} − 成本 {cost:,.1f}")
    q_out = sum(int(f["q"]) for f in fills if f["k"] in ("half", "out"))
    if q_out != int(x["qty0"]) or int(ins[0]["q"]) != int(x["qty0"]):
        bad.append(f"{code} 口數對不上：進 {ins[0]['q']}、出 {q_out}、原始 {x['qty0']}")
    if fee_per_side is not None:
        for f in fills:
            if abs(float(f["fee"]) - int(f["q"]) * fee_per_side) > 0.011:
                bad.append(f"{code} {f['k']} 手續費 {f['fee']} ≠ {f['q']} 口 × {fee_per_side}")
                break
    denom = float(x["r0"]) * mult * int(x["qty0"])
    if denom > 0 and x.get("r") is not None and abs(float(x["r"]) - float(x["pnl"]) / denom) > 0.006 + 0.5 / denom:
        bad.append(f"{code} R {x['r']} ≠ 損益 ÷ 初始風險（{float(x['pnl']) / denom:.2f}）")
    return bad


def check_ledger(st: dict, p, cfg: dict, rates: dict, fee_per_side: float | None = None) -> tuple[list[str], dict]:
    """AI 帳的不變式。回傳（問題清單, 摘要數字）。"""
    from . import ai_judge
    bad: list[str] = []
    closed = st.get("closed", [])
    eq_expect = float(st["capital"]) + sum(float(x["pnl"]) for x in closed)
    if abs(float(st["equity"]) - eq_expect) > 0.5 * len(closed) + 1:
        bad.append(f"權益 {st['equity']:,.0f} ≠ 本金 + 已實現損益（{eq_expect:,.0f}）")
    codes = [x["code"] for x in st["positions"]]
    if len(codes) != len(set(codes)):
        bad.append("持倉代號重複")
    if len(st["positions"]) > p.max_pos:
        bad.append(f"持倉 {len(st['positions'])} 檔超過上限 {p.max_pos}")
    for x in st["positions"]:
        side = int(x.get("side", 1))
        if not 1 <= int(x["qty"]) <= int(x["qty0"]):
            bad.append(f"{x['code']} 口數 {x['qty']}／原始 {x['qty0']} 不合理")
        if float(x["r0"]) <= 0:
            bad.append(f"{x['code']} 初始風險 r0 = {x['r0']}")
        if x.get("half_done"):
            if abs(float(x["stop"]) - float(x["entry"])) > 1e-9:
                bad.append(f"{x['code']} 已先出一半，停損應該在成本 {x['entry']}，現在是 {x['stop']}")
        elif side * (float(x["entry"]) - float(x["stop"])) <= 0:
            bad.append(f"{x['code']} 停損 {x['stop']} 在{'下' if side > 0 else '上'}方的方向不對（進場 {x['entry']}）")
        fills = x.get("fills") or []
        if not fills or fills[0].get("k") != "in":
            bad.append(f"{x['code']} 持倉沒有進場成交明細")
    plan_codes = [x["code"] for x in st.get("plan", [])]
    if len(plan_codes) != len(set(plan_codes)):
        bad.append("等開盤的計劃代號重複")
    exp = ai_judge.exposure({"positions": []}, st, rates, p)
    if exp["n"] > p.max_pos:
        bad.append(f"持倉＋計劃 {exp['n']} 檔超過上限 {p.max_pos}")
    if exp["counter"] > int(cfg["counter_regime_max"]):
        bad.append(f"逆大盤 {exp['counter']} 檔超過上限 {cfg['counter_regime_max']}")
    for x in closed:
        bad += closed_problems(x, fee_per_side)
    util = (exp["reserved"] / float(st["equity"])) if float(st["equity"]) > 0 else math.inf
    if util > 1.0 + 1e-9:
        bad.append(f"準備金 {exp['reserved']:,.0f} 超過權益 {st['equity']:,.0f}（{util:.0%}）")
    return bad, {"n_pos": len(st["positions"]), "n_plan": len(st.get("plan", [])), "n_closed": len(closed), "reserve_util": util}


def mech_decision(packet: dict, i: int) -> dict:
    """機械式決策：取排名最前面的候選照單進場（有空位才進），再配幾個先等／不做／取消，把各種動作都走一遍。
    i＝重播第幾天，用來錯開特殊情形：每 5 天故意要求超過上限的口數（驗證會調回）、每 3 天設不追高／不追低價、每 4 天取消一個等開盤的計劃。"""
    slot, acct = packet["slot"], packet["account"]
    cands = [c for c in packet["candidates"] if c.get("live")] if slot == "mid" else list(packet["candidates"])
    chosen = cands[: min(int(acct["slots_free"]), {"pre": 1, "mid": 1, "post": 2}[slot])]
    items = []
    for n, c in enumerate(chosen):
        it = {"code": c["code"], "action": "enter", "reason": f"乾跑機械式決策：{c.get('setup') or '候選'}，排名第 {n + 1}"}
        if n == 0 and i % 5 == 0 and c.get("sizing"):
            it["qty"] = int(c["sizing"]["qty"]) + 1
        if n == 0 and i % 3 == 0:
            if int(c.get("side", 1)) < 0:
                it["min_entry"] = round(float(c["ref"]) * 0.99, 2)
            else:
                it["max_entry"] = round(float(c["ref"]) * 1.01, 2)
        items.append(it)
    rest = [c for c in cands if c not in chosen][:2]
    if rest:
        items.append({"code": rest[0]["code"], "action": "wait", "reason": "乾跑：先等"})
    if len(rest) > 1:
        items.append({"code": rest[1]["code"], "action": "skip", "reason": "乾跑：不做"})
    if slot == "pre" and packet.get("pending") and i % 4 == 1:
        items.append({"code": packet["pending"][0]["code"], "action": "cancel", "reason": "乾跑：取消"})
    out = {"id": packet["id"], "rev": 1, "summary": f"乾跑機械式決策（{slot}）", "decisions": items}
    if slot == "post":
        out.update(review=f"乾跑 {packet['date']} 的賺賠檢討", lessons=["乾跑教訓一", "乾跑教訓二"])
    return out


def synth_quotes(prepped: dict, day, frac: float) -> dict:
    """用 day 當天的日 K 合成『收盤前』的即時報價：價＝收盤、量＝全天量 × 同時段正常量比例（量能步調就等於當天量比）。"""
    from ..fetchers.tw_realtime import Quote
    out = {}
    for code, d in prepped.items():
        if day not in d.index:
            continue
        r = d.loc[day]
        i = d.index.get_loc(day)
        prev = float(d["close"].iloc[i - 1]) if isinstance(i, int) and i > 0 else float(r["close"])
        out[code] = Quote(code=code, name=code, market="tse", price=float(r["close"]), prev_close=prev, open=float(r["open"]),
                          high=float(r["high"]), low=float(r["low"]), volume_lots=float(r["volume"]) / 1000 * frac, time="13:08:00",
                          date=f"{pd.Timestamp(day):%Y%m%d}")
    return out


# ---------------------------------------------------------------- 乾跑本體

class DryRun:
    def __init__(self, out: Path, source: Source | None = None, days: int = 15, now: datetime | None = None):
        self.out = Path(out)
        self.src = source or Source()
        self.days = max(5, int(days))
        self.now = now or now_tw()
        self.rep = Report()
        self.ctx: dict = {}
        self.min_listings, self.min_usable = 1500, 150        # 太少代表資料沒抓全（測試用的小宇宙會把它調低）
        self.outbox: list[str] = []
        self.tmp = Path(tempfile.mkdtemp(prefix="ai_dryrun_"))

    # -------- 共用
    def need(self, *keys: str) -> None:
        """這一步要用前面步驟留下的資料；缺了就說是哪一步沒做完（前面失敗），不要丟一個看不懂的 KeyError。"""
        miss = [k for k in keys if k not in self.ctx]
        if miss:
            raise RuntimeError(f"缺少前面步驟的資料（{'、'.join(miss)}）：前面的步驟失敗了，這一步跳過")

    def iso(self, name: str):
        """isolated(...)，而且時鐘固定在這次乾跑的「現在」（self.now）。
        ai_judge／paper 的新鮮度與清理（候選池與關卡 5 天、決策包 10 天）都讀 now_tw：測試把 now 固定在某一天，真實日期卻一天天往後走，
        不固定的話，過幾天剛存好的候選池、決策包就被當成過期清掉（2026-12-30 起 ④ 讀回候選池 0 檔，日報的測試步驟變紅）。
        線上真實資料的乾跑 now＝執行當下，行為和以前一樣。"""
        return isolated(self.tmp / name, self.outbox, {"now": self.now})

    def inp(self, day, ai_st: dict, idx, **extra):
        from . import ai_judge, real
        c = self.ctx
        return ai_judge.PacketInput(prepped=c["prepped"], futures=c["futures"], names=c["names"], rates=c["rates"],
                                    alerts=extra.pop("alerts", {}), real_st=real.load(), ai_st=ai_st, index_df=idx, day=day, **extra)

    def run(self) -> Report:
        t0 = time.time()
        self.rep.meta = {"執行時間": f"{self.now:%Y-%m-%d %H:%M} 台北", "Python": platform.python_version(), "pandas": pd.__version__,
                         "重播天數": self.days}
        for step in (self.step_env, self.step_history, self.step_causal, self.step_post_packet, self.step_publish, self.step_regimes,
                     self.step_replay, self.step_tail, self.step_live_builders, self.step_calendar_heal):
            try:
                step()
            except Exception:  # noqa: BLE001  步驟自己已經記錄；這裡只防漏網
                log.exception("乾跑中斷")
        self.rep.meta["總耗時"] = f"{time.time() - t0:.0f} 秒"
        self.write()
        shutil.rmtree(self.tmp, ignore_errors=True)
        return self.rep

    # -------- ① 環境
    def step_env(self) -> None:
        with self.rep.step("① 環境與資料來源") as s:
            src, c = self.src, self.ctx
            took: dict[str, float] = {}

            def timed(label, fn, *a):
                t0 = time.time()
                try:
                    return fn(*a)
                finally:
                    took[label] = time.time() - t0
            listings = timed("上市櫃清單", src.listings)
            s.fact(f"上市櫃清單 {len(listings)} 檔")
            if len(listings) < self.min_listings:
                s.problem(f"上市櫃清單只有 {len(listings)} 檔（正常約 2000 檔以上），可能抓不全")
            futures = timed("股票期貨名單", src.futures)
            usable = sorted(k for k, v in futures.items() if k in listings and not k.startswith("00") and (v.get("std") or v.get("mini")))
            s.fact(f"股票期貨名單 {len(futures)} 檔；上市櫃股票且有契約 {len(usable)} 檔（決策包的全市場範圍）")
            if len(usable) < self.min_usable:
                s.problem(f"可做股票期貨的標的只有 {len(usable)} 檔，偏少")
            rates = timed("保證金比例", src.rates)
            covered = sum(1 for k in usable if k in rates)
            s.fact(f"保證金比例 {len(rates)} 檔，涵蓋可做標的 {covered}/{len(usable)}")
            if usable and covered < 0.9 * len(usable):
                s.problem(f"保證金比例只涵蓋 {covered}/{len(usable)} 檔：缺的用預設比例算口數與準備金（期交所資料抓不到？）")
            vals = [v for v in rates.values() if v]
            if vals:
                s.fact(f"比例範圍 {min(vals):.3f}～{max(vals):.3f}")
                if min(vals) <= 0 or max(vals) >= 1:
                    s.problem(f"保證金比例範圍不合理：{min(vals)}～{max(vals)}")
            index_df = timed("加權指數日K", src.index)
            s.fact(f"加權指數日 K {len(index_df)} 根，最後一根 {_ds(index_df.index[-1])}，收盤 {float(index_df['close'].iloc[-1]):,.2f}")
            if len(index_df) < 200:
                s.problem(f"加權指數只有 {len(index_df)} 根日 K（要 200 根以上才夠算 60 日線與重播）")
            alerts = timed("處置注意股", src.alerts)
            s.fact(f"處置／注意股 {len(alerts)} 檔" + (f"，例：{next(iter(alerts.items()))}" if alerts else ""))
            ov = timed("盤前環境", src.overnight)
            ok_ov = isinstance(ov, tuple) and len(ov) == 2 and all(isinstance(x, str) for x in ov)
            s.fact(f"盤前環境：{'有資料' if ok_ov and ov[0] else '沒有資料'}（燈號 {ov[1] if ok_ov else '?'}）")
            if not ok_ov:
                s.problem(f"overnight.build() 回傳的型別不是（文字, 燈號）：{type(ov)}")
            try:
                q = timed("即時報價", src.quotes, usable[:30], listings)
                dates = sorted({getattr(x, 'date', '') for x in q.values()})
                s.fact(f"即時報價（前 30 檔）{len(q)} 檔，報價日期 {dates}")
                if usable and not q:
                    s.problem("即時報價一檔都沒抓到")
            except Exception as e:  # noqa: BLE001
                s.problem(f"即時報價失敗：{type(e).__name__}: {e}")
            s.fact(f"今天有沒有開盤（加權即時報價的日期）：{timed('是否開盤', src.market_open, self.now)}")
            s.fact("各來源耗時：" + "、".join(f"{k} {v:.0f} 秒" for k, v in took.items()))
            slow = [f"{k} {v:.0f} 秒" for k, v in took.items() if v > 120]
            if slow:
                s.problem("有來源慢到超過 2 分鐘（盤前決策包 08:20 起算，會拖到排程的 Claude 讀不到）：" + "、".join(slow))
            c.update(listings=listings, futures=futures, usable=usable, rates=rates, index_df=index_df, alerts=alerts,
                     names={k: (v.get("name") or k) for k, v in listings.items()})

    # -------- ② 全市場日 K
    def step_history(self) -> None:
        from . import backtest as bt
        from . import paper
        c = self.ctx
        with self.rep.step("② 全市場日 K 與資料品質") as s:
            self.need("usable", "listings", "index_df")
            t0 = time.time()
            data = self.src.histories(c["usable"], c["listings"])
            s.fact(f"抓 {len(c['usable'])} 檔、回 {len(data)} 檔，{time.time() - t0:.0f} 秒")
            missing = sorted(set(c["usable"]) - set(data))
            if missing:
                s.fact(f"沒抓到的：{', '.join(missing[:20])}{'…' if len(missing) > 20 else ''}（{len(missing)} 檔）")
            if len(data) < 0.9 * len(c["usable"]):
                s.problem(f"日 K 只回 {len(data)}/{len(c['usable'])} 檔（缺 {len(missing)} 檔）")
            last = c["index_df"].index[-1]
            a = audit_history(data, last)
            few = max(3, int(0.03 * len(data)))            # 新上市（日 K 不夠）、還原權值或資料錯造成的單日大跳動，少數幾檔是資料的特性，超過 3% 才當問題
            for key, label, limit in (("short", "日 K 不足 81 根（新上市，不會進決策包）", few), ("stale", "最後一根比加權指數舊", few),
                                      ("nan", "最近 90 根有 NaN", 0), ("zero_vol", "最近 20 天有零量", few), ("bad_bar", "K 棒不合理（高<低、收盤在高低之外、價≤0）", 0),
                                      ("jump", "最近 120 根有單日漲跌超過 11%（台股漲跌幅 10%，多半是還原權值或資料錯）", few),
                                      ("unsorted", "日期沒排序", 0), ("dup", "日期重複", 0)):
                if a[key]:
                    s.fact(f"{label}：{len(a[key])} 檔，例：{'、'.join(a[key][:6])}" + ("" if len(a[key]) > limit else "（少數，不算問題）"))
                    if len(a[key]) > limit:
                        s.problem(f"{label}：{len(a[key])} 檔（{'、'.join(a[key][:5])}…）")
            bars = pd.Series([len(df) for df in data.values()])
            s.fact(f"日 K 根數：中位數 {int(bars.median())}、最少 {int(bars.min())}、最多 {int(bars.max())}")
            t0 = time.time()
            prepped = {k: bt.prepare(df, paper.PARAMS) for k, df in data.items() if df is not None and len(df) > 80}
            s.fact(f"指標計算（bt.prepare）{len(prepped)} 檔，{time.time() - t0:.1f} 秒")
            have = sum(1 for d in prepped.values() if last in d.index)
            s.fact(f"最新一天（{_ds(last)}）有 K 棒的 {have}/{len(prepped)} 檔")
            if prepped and have < 0.85 * len(prepped):
                s.problem(f"最新一天只有 {have}/{len(prepped)} 檔有 K 棒（日期對不上，或 Yahoo 還沒更新）：結算與決策包會漏掉大半")
            c.update(data=data, prepped=prepped, last_day=last)

    # -------- ③ 指標沒有偷看未來
    def step_causal(self) -> None:
        from . import paper
        c = self.ctx
        with self.rep.step("③ 指標沒有偷看未來（重播的前提）") as s:
            self.need("prepped", "data")
            codes = sorted(c["prepped"])[:: max(1, len(c["prepped"]) // 12)][:12]
            bad = causal_problems(c["data"], paper.PARAMS, codes)
            s.fact(f"抽 {len(codes)} 檔、各截 3 個位置比對 {len(CAUSAL_COLS)} 個指標：{'全部一致' if not bad else f'{len(bad)} 處不一致'}")
            for b in bad[:10]:
                s.problem(b)

    # -------- ④ 盤後決策包（全市場、真資料）
    def step_post_packet(self) -> None:
        from . import ai_judge, intraday, paper, real
        c = self.ctx
        with self.rep.step("④ 盤後決策包（全市場、真資料）") as s, self.iso("post") as t:
            self.need("prepped", "last_day", "index_df", "alerts")
            day = c["last_day"]
            now = at(day, 16, 10)
            paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
            inp = self.inp(day, paper.load(ai_judge.LEDGER), c["index_df"], alerts=c["alerts"], **self.src.context(f"{now:%Y-%m-%d}"))
            t0 = time.time()
            packet = ai_judge.build_packet("post", now, inp)
            dt = time.time() - t0
            ai_judge.save_packet(packet)
            bad, size = check_packet(packet, paper.PARAMS, ai_judge.settings())
            mk, acct = packet["market"], packet["account"]
            cands = packet["candidates"]
            n_s = sum(1 for x in cands if int(x.get("side", 1)) < 0)
            s.fact(f"{packet['id']}：大盤 {mk.get('regime')}（加權 {mk.get('index_close')}、20 日 {mk.get('ma20')}、60 日 {mk.get('ma60')}）；"
                   f"權益 {acct['equity']:,.0f}、每筆風險上限 {acct['risk_cap']:,.0f}、空位 {acct['slots_free']}；產生 {dt:.2f} 秒")
            s.fact(f"候選 {len(cands)} 檔（做多 {len(cands) - n_s}、放空 {n_s}）；算不出口數的參考 {len(packet['blocked'])} 檔；"
                   f"嚴格 JSON {size / 1024:.1f} KB")
            if size > PACKET_WARN_KB * 1024:
                s.problem(f"決策包 {size / 1024:.0f} KB 偏大（超過 {PACKET_WARN_KB} KB），排程的 Claude 每個時段都要讀一份")
            for x in cands[:6]:
                z = x["sizing"]
                s.fact(f"{x['code']} {x['name']}｜{'放空' if x.get('side', 1) < 0 else '做多'} {x.get('setup') or '—'}｜參考 {x['ref']}、停損 {x['stop']}、目標 {x['target']}"
                       f"｜{z['contract']} {z['qty']} 口、風險 {z['risk']:,.0f}、保證金 {z['margin']:,.0f}｜來源 {'、'.join(x['sources'][:2])}")
            for b in bad[:12]:
                s.problem(b)
            if not cands and mk.get("ok") is not None:
                s.fact("今天沒有候選（可能真的沒有訊號；重播那一步會看更多天）")
            ai_judge.save_pool(packet)
            ai_judge.save_levels(intraday.levels(c["data"]), _ds(day))
            pool, lv = ai_judge.load_pool(), ai_judge.load_levels()
            s.fact(f"候選池存檔 {len(pool)} 檔、關卡存檔 {len(lv)} 檔（讀回來的數字）")
            if len(pool) != len(cands):
                s.problem(f"候選池讀回 {len(pool)} 檔 ≠ 決策包候選 {len(cands)} 檔（池太舊或存檔有誤）")
            if len(lv) < 0.8 * len(c["prepped"]):
                s.problem(f"關卡只有 {len(lv)}/{len(c['prepped'])} 檔（收盤前找盤中突破會漏）")
            self.rep.samples["post_packet_sample.json"] = json.dumps({**packet, "candidates": cands[:SAMPLE_CANDIDATES]}, ensure_ascii=False, indent=1)
            c["post_packet"] = packet

    # -------- ⑤ 決策檔從頭走一遍
    def step_publish(self) -> None:
        from . import ai_judge, paper
        c = self.ctx
        with self.rep.step("⑤ 決策檔：解析 → 驗證 → 推播文字 → 記進 AI 帳") as s, self.iso("publish"):
            packet = c.get("post_packet")
            if not packet:
                s.problem("沒有盤後決策包可用（④ 失敗）")
                return
            cfg = ai_judge.settings()
            ai_judge.save_packet(packet)
            paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
            cands = packet["candidates"]
            if not cands:
                s.fact("盤後決策包沒有候選，改用空決策走一遍")
            items = [{"code": x["code"], "action": "enter", "reason": "乾跑：照單進場"} for x in cands[:3]]
            if cands[3:4]:
                items.append({"code": cands[3]["code"], "action": "wait", "reason": "乾跑：先等"})
            if cands[4:5]:
                items.append({"code": cands[4]["code"], "action": "skip", "reason": "乾跑：不做"})
            items += [{"code": "9999", "action": "enter", "reason": "不在候選名單裡（要被擋下）"},
                      {"code": "2330", "action": "cancel", "reason": "沒有這個計劃（要說沒得取消）"}]
            if cands:
                items[0] = {**items[0], "qty": int(cands[0]["sizing"]["qty"]) + 3}
            dec = {"id": packet["id"], "rev": 1, "summary": "乾跑", "decisions": items, "review": "乾跑檢討", "lessons": ["乾跑教訓"]}
            path = f"{cfg['pending_dir']}/{packet['id']}.json"
            now = at(c["last_day"], 16, 20)
            sent: list[str] = []
            out = ai_judge.publish_files({path: json.dumps(dec, ensure_ascii=False)}, now, send=lambda x: sent.append(x) or True)
            st = paper.load(ai_judge.LEDGER)
            n_enter = min(3, len(cands))
            s.fact(f"發布 {len(items)} 項決策 → 推出 {len(out)} 則（{'、'.join(f'{len(x)} 字' for x in out) or '無'}）、AI 帳計劃 {len(st['plan'])} 檔、決策紀錄 {len(st['decisions'])} 筆")
            if len(st["plan"]) > n_enter:
                s.problem(f"計劃 {len(st['plan'])} 檔多於送出的進場 {n_enter} 檔")
            for x in out:
                if len(x) > TELEGRAM_LIMIT:
                    s.fact(f"一則訊息 {len(x)} 字，超過 Telegram 單則 {TELEGRAM_LIMIT} 字（notify.send 會自動切段）")
            if cands and not out:
                s.problem("有進場決策卻沒有推播文字（驗證全部擋下？）")
            why = [r for r in st["decisions"] if r["action"] == "rejected"]
            s.fact("被擋下的：" + ("、".join(f"{r['code']}：{r['why'][:40]}" for r in why[:6]) or "無"))
            if not any(r["code"] == "9999" for r in why):
                s.problem("不在候選名單裡的 9999 沒有被擋下")
            # 重複發布：同一份、同一版不能再記一次
            again = ai_judge.publish_files({path: json.dumps(dec, ensure_ascii=False)}, now, send=lambda x: sent.append(x) or True)
            st2 = paper.load(ai_judge.LEDGER)
            if again or len(st2["plan"]) != len(st["plan"]) or len(st2["decisions"]) != len(st["decisions"]):
                s.problem("同一份決策檔重複發布又記了一次（processed 沒擋住）")
            else:
                s.fact("同一份決策檔再發布一次：沒有重複記錄")
            # 改版：rev 2 全部取消
            if st["plan"]:
                rev2 = {"id": packet["id"], "rev": 2, "summary": "乾跑改版", "decisions": [
                    {"code": x["code"], "action": "cancel", "reason": "乾跑：改版全取消"} for x in st["plan"]]}
                out2 = ai_judge.publish_files({path: json.dumps(rev2, ensure_ascii=False)}, now, send=lambda x: sent.append(x) or True)
                st3 = paper.load(ai_judge.LEDGER)
                s.fact(f"改版（rev 2）取消全部計劃：推出 {len(out2)} 則、剩計劃 {len(st3['plan'])} 檔")
                if st3["plan"]:
                    s.problem(f"改版取消後還剩 {len(st3['plan'])} 檔計劃")
            bad, _ = check_ledger(paper.load(ai_judge.LEDGER), paper.PARAMS, cfg, c["rates"])
            for b in bad:
                s.problem("帳本：" + b)
            if out:
                self.rep.samples["publish_message_sample.txt"] = out[0]

    # -------- ⑥ 多空各抽一天
    def step_regimes(self) -> None:
        from . import ai_judge, paper
        from . import backtest as bt
        c = self.ctx
        with self.rep.step("⑥ 多頭日、空頭日、盤整日各抽一天（兩個方向的候選算式）") as s, isolated(self.tmp / "regimes", self.outbox):
            self.need("prepped", "index_df")
            idx = c["index_df"]
            ok, oks = bt.market_ok(idx), bt.market_ok_short(idx)
            valid = pd.Series(False, index=idx.index)
            valid.iloc[70:] = True
            picks = {"多頭": idx.index[(ok & valid).to_numpy()], "空頭": idx.index[(oks & valid).to_numpy()],
                     "盤整": idx.index[(~ok & ~oks & valid).to_numpy()]}
            cfg = ai_judge.settings()
            for name, days in picks.items():
                if not len(days):
                    s.fact(f"{name}：這一年裡沒有這種日子，略過")
                    continue
                day = days[-1]
                paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
                packet = ai_judge.build_packet("post", at(day, 16, 10), self.inp(day, paper.load(ai_judge.LEDGER), idx[idx.index <= day]))
                bad, size = check_packet(packet, paper.PARAMS, cfg)
                cands = packet["candidates"]
                n_s = sum(1 for x in cands if int(x.get("side", 1)) < 0)
                s.fact(f"{name}日 {_ds(day)}：判定 {packet['market']['regime']}；候選 {len(cands)} 檔（做多 {len(cands) - n_s}、放空 {n_s}）、{size / 1024:.1f} KB")
                if name != "空頭" and n_s:
                    s.problem(f"{name}日 {_ds(day)} 出現放空候選（只有空頭才該有）")
                if packet["market"]["regime"] != name:
                    s.problem(f"{_ds(day)} 預期 {name}，決策包判成 {packet['market']['regime']}")
                for b in bad[:6]:
                    s.problem(f"{name}日 {_ds(day)}：{b}")

    # -------- ⑦ 重播
    def _replay_slot(self, name: str, i: int, now_build: datetime, now_pub: datetime, day, idx, clock: dict, acc: dict, **extra) -> dict:
        """重播的一個時段：產生決策包 → 檢查 → 機械式決策 → 發布（和線上同一條 publish_files）。"""
        from . import ai_judge, paper
        p, cfg = paper.PARAMS, ai_judge.settings()
        clock["now"] = now_build
        packet = ai_judge.build_packet(name, now_build, self.inp(day, paper.load(ai_judge.LEDGER), idx, **extra))
        ai_judge.save_packet(packet)
        bad, _ = check_packet(packet, p, cfg)
        acc["bad"].extend(f"{packet['id']} {b}" for b in bad)
        dec = mech_decision(packet, i)
        clock["now"] = now_pub
        sent = ai_judge.publish_files({f"{cfg['pending_dir']}/{packet['id']}.json": json.dumps(dec, ensure_ascii=False)},
                                      now_pub, send=lambda x: self.outbox.append(x) or True)
        log_ = [r for r in paper.load(ai_judge.LEDGER).get("decisions", []) if r.get("id") == packet["id"]]   # 用決策編號對：決策紀錄有筆數上限，前後筆數相減到上限就永遠是 0
        acc["msgs"][name] += len(sent)
        acc["longest"] = max([acc["longest"]] + [len(x) for x in sent])
        acc["enter"] += sum(1 for r in log_ if r["action"] == "enter")
        acc["rejected"] += sum(1 for r in log_ if r["action"] == "rejected")
        acc["cancel"] += sum(1 for r in log_ if r["action"] == "cancel")
        if dec["decisions"] and not log_:
            acc["bad"].append(f"{packet['id']} 有 {len(dec['decisions'])} 項決策但發布後帳上沒有任何紀錄（被當成過時或找不到決策包？）")
        if name == "pre" and not sent:
            acc["bad"].append(f"{packet['id']} 盤前每天一定要有一則結論，這天沒有推播文字")
        return packet

    def step_replay(self) -> None:
        from . import ai_judge, intraday, paper
        from ..analysis import sector_flow
        c = self.ctx
        clock = {"now": self.now}
        with self.rep.step("⑦ 重播（盤前／收盤前／盤後 × 發布 × 結算 × 帳務檢查）") as s, isolated(self.tmp / "replay", self.outbox, clock) as t:
            self.need("prepped", "index_df", "rates")
            idx_all, prepped = c["index_df"], c["prepped"]
            n = min(self.days, max(0, len(idx_all) - 100))
            s.name = f"⑦ 重播最近 {n} 個交易日（盤前／收盤前／盤後 × 發布 × 結算 × 帳務檢查）"
            p, cfg = paper.PARAMS, ai_judge.settings()
            days = list(idx_all.index[-(n + 1):])
            paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
            fee = paper.settings()["fee_per_side"]
            acc = {"msgs": {"pre": 0, "mid": 0, "post": 0}, "longest": 0, "bad": [], "enter": 0, "rejected": 0, "cancel": 0}
            kinds: dict[str, int] = {}
            rows, ledger_bad = [], []
            cand_l = cand_s = 0
            for i in range(1, len(days)):
                D, prev = days[i], days[i - 1]
                today = _ds(D)
                idx_prev, idx_D = idx_all[idx_all.index <= prev], idx_all[idx_all.index <= D]
                self._replay_slot("pre", i, at(D, 8, 33), at(D, 8, 40), prev, idx_prev, clock, acc)
                levels = intraday.levels({k: d.loc[:prev] for k, d in prepped.items() if prev in d.index})
                frac = sector_flow.expected_fraction(at(D, 13, 8))
                self._replay_slot("mid", i, at(D, 13, 8), at(D, 13, 12), prev, idx_prev, clock, acc, levels=levels, frac=frac,
                                  market_open=True, quotes=synth_quotes(prepped, D, frac))
                clock["now"] = at(D, 15, 30)
                events = ai_judge.settle_ledger(D, prepped, c["rates"], today)
                for e in events:
                    k = next((n for pre, n in EVENT_KINDS if e.startswith(pre)), "其他")
                    kinds[k] = kinds.get(k, 0) + 1
                post = self._replay_slot("post", i, at(D, 16, 10), at(D, 16, 20), D, idx_D, clock, acc)
                st = paper.load(ai_judge.LEDGER)
                bad, info = check_ledger(st, p, cfg, c["rates"], fee)
                ledger_bad += [f"{today} {b}" for b in bad if f"{today} {b}" not in ledger_bad and b not in {x.split(' ', 1)[1] for x in ledger_bad}]
                n_s = sum(1 for x in post["candidates"] if int(x.get("side", 1)) < 0)
                cand_s += n_s
                cand_l += len(post["candidates"]) - n_s
                rows.append({"date": today, "regime": post["market"]["regime"], "cl": len(post["candidates"]) - n_s, "cs": n_s,
                             "ev": len(events), "eq": float(st["equity"]), "pos": info["n_pos"], "plan": info["n_plan"],
                             "util": info["reserve_util"]})
            st = paper.load(ai_judge.LEDGER)
            cl = st["closed"]
            if not rows:
                s.problem("沒有可重播的日子（加權指數日 K 不足 100 根）")
            else:
                m = acc["msgs"]
                s.fact(f"重播 {len(rows)} 個交易日（{rows[0]['date']} → {rows[-1]['date']}）：推播文字 盤前 {m['pre']}／收盤前 {m['mid']}／盤後 {m['post']} 則，最長 {acc['longest']} 字")
            s.fact(f"候選合計 做多 {cand_l}／放空 {cand_s}；進場決策 {acc['enter']}、被擋下 {acc['rejected']}、取消 {acc['cancel']}")
            s.fact("結算事件：" + ("、".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])) or "無"))
            wins, losses = sum(1 for x in cl if x["pnl"] > 0), sum(1 for x in cl if x["pnl"] <= 0)
            cost = sum(float(f["fee"]) + float(f["tax"]) + float(f["slip"]) for x in cl for f in x.get("fills", []) if f.get("fee") is not None)
            s.fact(f"結束時：權益 {st['equity']:,.0f}（本金 {st['capital']:,.0f}）、持倉 {len(st['positions'])}、等開盤 {len(st['plan'])}、已平倉 {len(cl)}"
                   + (f"（勝 {wins}、敗 {losses}；合計損益 {sum(x['pnl'] for x in cl):+,.0f}；成本合計 {cost:,.0f}）" if cl else ""))
            utils = [r["util"] for r in rows]
            if utils:
                s.fact(f"準備金占權益：平均 {sum(utils) / len(utils):.0%}、最高 {max(utils):.0%}")
            covered = {"做多進場": kinds.get("做多進場", 0), "放空進場": kinds.get("放空進場", 0), "到 +2R 先出一半": kinds.get("到 +2R", 0),
                       "平倉": kinds.get("賺錢出場", 0) + kinds.get("賠錢出場", 0)}
            miss = [k for k, v in covered.items() if not v]
            if rows and miss:
                s.fact(f"這段期間沒有走到的路徑：{'、'.join(miss)}（沒有候選、被擋下、或還沒到出場）；加長重播天數可以多走到一些")
            if rows and (cand_l + cand_s) > 0 and acc["enter"] > 0 and not (kinds.get("做多進場", 0) or kinds.get("放空進場", 0)):
                s.problem("有候選、也有進場決策，卻沒有任何成交")
            s.fact("最後幾天：" + "｜".join(f"{r['date'][5:]} {r['regime']} 候選{r['cl']}多{r['cs']}空 事件{r['ev']} 權益{r['eq']:,.0f} 持{r['pos']}計{r['plan']}" for r in rows[-6:]))
            problems = list(dict.fromkeys(acc["bad"] + ledger_bad))
            for b in problems[:25]:
                s.problem(b)
            if len(problems) > 25:
                s.problem(f"…還有 {len(problems) - 25} 項問題（只列前 25 項）")
            self.ctx["replay_state"] = st
            self.rep.samples["replay_AI.json"] = json.dumps(st, ensure_ascii=False, indent=1, default=str)
            stmt = t / "statement_AI.md"
            if stmt.exists():
                self.rep.samples["replay_statement_AI.md"] = stmt.read_text(encoding="utf-8")
            elif rows:
                s.problem("結算後沒有寫成交明細檔 statement_AI.md")
            s.data["rows"] = rows

    # -------- ⑧ 出場提醒、明細、檢討
    def step_tail(self) -> None:
        from . import exit_watch, paper, review, statement
        from ..fetchers.tw_realtime import Quote
        c = self.ctx
        st = c.get("replay_state")
        with self.rep.step("⑧ 出場提醒、成交明細、賺賠檢討（重播結束時的帳）") as s, isolated(self.tmp / "tail", self.outbox):
            if not st:
                s.problem("沒有重播的帳本可用（⑦ 失敗）")
                return
            day, prepped = c["last_day"], c["prepped"]
            # 出場提醒：拿重播結束時的持倉（沒有就用最近一筆平倉紀錄還原成持倉）各做一個「剛好碰到停損」與「剛好到 +2R」的報價
            pos = [x for x in st["positions"] if x["qty"] > 0]
            if not pos and st["closed"]:
                x = dict(st["closed"][-1])
                for k in ("exit_date", "exit", "pnl", "r", "reason"):
                    x.pop(k, None)
                x.update(qty=int(x["qty0"]), half_done=False, stop=float(x["entry"]) - int(x.get("side", 1)) * float(x["r0"]), realized=0.0)
                pos = [x]
                s.fact("重播結束時沒有持倉，用最近一筆平倉紀錄還原成持倉來測提醒")
            if pos:
                for kind in ("stop", "target"):
                    qs = {}
                    for x in pos:
                        sd = int(x.get("side", 1))
                        px = float(x["stop"]) - sd * 0.01 if kind == "stop" else float(x["entry"]) + sd * (float(x["r0"]) * paper.PARAMS.take_r + 0.01)
                        qs[x["code"]] = Quote(code=x["code"], name=x["name"], market="tse", price=px, prev_close=px, open=px, high=px, low=px,
                                              volume_lots=1.0, time="10:00:00", date=f"{day:%Y%m%d}")
                    rs = exit_watch.rows({"positions": []}, {"positions": pos, "plan": [], "sim": True}, qs)
                    w = exit_watch.ExitWatch(f"{day:%Y-%m-%d}", confirm_sec=15, path=self.tmp / "exit_watch.json")
                    now = at(day, 10, 0)
                    w.check(rs, qs, now)
                    due = w.check(rs, qs, now + pd.Timedelta(seconds=20))
                    word = "停損" if kind == "stop" else "停利"
                    want = len(rs) if kind == "stop" else sum(1 for x in pos if not x.get("half_done"))      # 已經出一半的部位沒有「+2R 先出一半」可提醒
                    if len(due) != want:
                        s.problem(f"出場提醒（{word}）：{len(rs)} 個部位應該觸發 {want} 則，實際 {len(due)} 則")
                    for a in due:
                        if word not in a["text"].split("\n")[0]:
                            s.problem(f"{word}提醒的標題不對：{a['text'].splitlines()[0][:60]}")
                    if due:
                        self.rep.samples.setdefault(f"exit_alert_{kind}_sample.txt", due[0]["text"])
                direction = "放空" if any(int(x.get("side", 1)) < 0 for x in pos) else "做多"
                s.fact(f"出場提醒：{len(pos)} 個部位各測停損、停利（{direction}方向）")
            else:
                s.fact("重播沒有任何持倉或平倉紀錄，出場提醒沒有測到")
            closes = statement.closes_of(st, day, prepped)
            text = statement.render(st, "AI", closes)
            s.fact(f"成交明細文字 {len(text)} 字、最近 5 筆版 {len(statement.render(st, 'AI', closes, last=5))} 字")
            summ = statement.summary(st, closes)
            wr = "—" if summ["win_rate"] is None else f"{summ['win_rate']:.0%}"
            s.fact(f"明細總覽：已平倉 {summ['n']} 筆、勝率 {wr}、手續費 {summ['fee']:,.0f}／期交稅 {summ['tax']:,.0f}／滑價 {summ['slip']:,.0f}")
            rv = review.build(day, {"capital": 100000.0, "equity": 100000.0, "positions": [], "closed": []}, st, prepped)
            rtext = review.text(rv) or ""
            new = ((rv.get("accounts") or {}).get("ai") or {}).get("closed_new", [])
            s.fact(f"賺賠檢討：{len(rtext)} 字、AI 帳列 {len(new)} 筆新平倉")

    # -------- ⑨ 盤前、收盤前用線上那支程式建一次
    def step_live_builders(self) -> None:
        from . import ai_judge, paper
        c = self.ctx
        with self.rep.step("⑨ 盤前、收盤前的決策包（線上用的那支程式、真的報價與盤前環境）") as s, \
                isolated(self.tmp / "live", self.outbox):
            if "post_packet" not in c:
                s.problem("沒有盤後決策包（④ 失敗）：候選池與關卡不存在，盤前、收盤前只會看到持倉")
            else:  # 把 ④ 存的候選池與關卡搬進來，模擬「昨晚盤後存好了」
                for name in ("ai_pool.json", "ai_levels.json"):
                    src = self.tmp / "post" / "trade" / name
                    if src.exists():
                        shutil.copy(src, ai_judge.TRADE_DIR / name)
            paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
            for slot in ("pre", "mid"):
                now = now_tw()
                t0 = time.time()
                packet = self.src.slot_packet(slot, now)
                if packet is None:
                    s.fact(f"{slot}：此來源不提供")
                    continue
                bad, size = check_packet(packet, paper.PARAMS, ai_judge.settings())
                mk = packet["market"]
                s.fact(f"{packet['id']}：產生 {time.time() - t0:.0f} 秒、{size / 1024:.1f} KB、大盤 {mk.get('regime')}、候選 {len(packet['candidates'])} 檔、"
                       f"今天有開盤={packet.get('market_open_today')}、盤前環境 {'有' if mk.get('overnight') else '無'}")
                for b in bad[:8]:
                    s.problem(f"{slot}：{b}")
                self.rep.samples[f"{slot}_packet_sample.json"] = json.dumps({**packet, "candidates": packet["candidates"][:SAMPLE_CANDIDATES]},
                                                                            ensure_ascii=False, indent=1)

    # -------- ⑩ 休市日行事曆對真實日 K、盤前自我修復
    def step_calendar_heal(self) -> None:
        from .. import cli
        from . import ai_judge, holidays, paper
        c = self.ctx
        with self.rep.step("⑩ 休市日行事曆（對照加權指數的真實日 K）與盤前自我修復（真資料）") as s:
            self.need("index_df", "last_day", "usable")
            cal = holidays.load()
            if not cal:
                s.problem("休市日行事曆（config/market_holidays.yaml）讀不到或是空的")
            r = calendar_problems([_ds(d) for d in c["index_df"].index], cal)
            s.fact(f"行事曆 {len(cal)} 天休市；加權指數日 K {r['bars']} 根（{r['first']} → {r['last']}），區間內行事曆列的 {r['listed']} 天都沒有 K 棒"
                   + (f"；行事曆從 {r['start']} 起才有資料，更早的平日不判漏列" if r["start"] and r["start"] > r["first"] else ""))
            for d in r["phantom"]:
                s.problem(f"行事曆把 {d}（{cal[d]}）列成休市，可是加權指數那天有 K 棒：行事曆寫錯了")
            if r["unlisted"]:
                s.fact(f"週一到週五沒有 K 棒、行事曆也沒列：{'、'.join(r['unlisted'])}（颱風假等臨時休市，或行事曆漏列；請對一下證交所公告）")
                if len(r["unlisted"]) > 3:
                    s.problem(f"行事曆沒列的無 K 棒平日有 {len(r['unlisted'])} 天，可能漏列：{'、'.join(r['unlisted'][:6])}…")
            last = _ds(c["last_day"])
            sim_day = next_open_day(last, cal)
            expect = holidays.previous_trading_day(sim_day, None)
            s.fact(f"下一個交易日 {sim_day}；行事曆算出它的前一個交易日是 {expect}，加權指數最後一根日 K 是 {last}")
            if expect != last:
                s.problem(f"行事曆算出的前一個交易日（{expect}）和加權指數最後一根日 K（{last}）不同：盤前會誤判候選池過舊、或漏判")
            if not getattr(self.src, "live_builders", False):
                s.fact("此來源不提供線上的決策包建構，自我修復沒有測（離線測試另外覆蓋）")
                return
            sim_now = at(sim_day, 8, 35)
            clock = {"now": sim_now}
            with isolated(self.tmp / "heal", self.outbox, clock), mock.patch.object(cli, "now_tw", lambda: sim_now):
                paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
                # (a) 冷啟動：候選池、關卡都沒有 → 盤前當場用全市場日 K 重建
                t0 = time.time()
                pk = self.src.slot_packet("pre", sim_now)
                took = time.time() - t0
                heal = pk.get("heal", "")
                s.fact(f"冷啟動（沒有候選池與關卡）：盤前決策包 {took:.0f} 秒；heal＝{heal[:140] or '（空）'}")
                if "當場重建" not in heal or "失敗" in heal:
                    s.problem(f"冷啟動沒有重建成功：{heal or '決策包沒有 heal 欄'}")
                pool = json.loads(ai_judge.POOL_PATH.read_text(encoding="utf-8")) if ai_judge.POOL_PATH.exists() else {}
                lv = json.loads(ai_judge.LEVELS_PATH.read_text(encoding="utf-8")) if ai_judge.LEVELS_PATH.exists() else {}
                s.fact(f"重建後：候選池 {len(pool.get('codes', {}))} 檔（資料到 {pool.get('asof')}）、關卡 {len(lv.get('levels', {}))} 檔（資料到 {lv.get('asof')}）")
                if pool.get("asof") != last or lv.get("asof") != last:
                    s.problem(f"重建的候選池／關卡資料日期不是最後一根日 K（{last}）：池 {pool.get('asof')}、關卡 {lv.get('asof')}")
                if len(lv.get("levels", {})) < 0.9 * len(c["usable"]):
                    s.problem(f"重建的關卡只有 {len(lv.get('levels', {}))} 檔（全市場 {len(c['usable'])} 檔）")
                bad, size = check_packet(pk, paper.PARAMS, ai_judge.settings())
                for b in bad[:8]:
                    s.problem(f"冷啟動盤前：{b}")
                s.fact(f"盤前決策包 {pk['id']}：候選 {len(pk['candidates'])} 檔、{size / 1024:.1f} KB、大盤 {pk['market'].get('regime')}")
                if any(x["code"] not in pool.get("codes", {}) for x in pk["candidates"]):
                    s.fact("有候選不在重建的候選池裡（來自今天的清單推播或持倉，正常）")
                if (ai_judge.PACKET_DIR / f"{last}-post.json").exists():
                    s.problem("重建用的盤後決策包被存了檔（Claude 會讀到不該讀的檔）")
                # (b) 同一個早上重試：不重抓全市場
                t0 = time.time()
                again = self.src.slot_packet("pre", sim_now)
                s.fact(f"同一個早上再建一次：{time.time() - t0:.0f} 秒、heal 說明{'相同' if again.get('heal') == heal else '不同'}")
                if again.get("heal") != heal:
                    s.problem("同一個早上重試，heal 說明變了（應該沿用，不重建）")
                # (c) 隔天：存檔都是新的 → 不重建
                processed = json.loads(ai_judge.PROCESSED_PATH.read_text(encoding="utf-8"))
                processed.pop(f"heal:{sim_day}", None)
                ai_judge.PROCESSED_PATH.write_text(json.dumps(processed, ensure_ascii=False), encoding="utf-8")
                t0 = time.time()
                fresh = self.src.slot_packet("pre", sim_now)
                s.fact(f"候選池、關卡都是新的：{time.time() - t0:.0f} 秒、{'沒有 heal 欄（正確）' if 'heal' not in fresh else 'heal＝' + fresh['heal']}")
                if "heal" in fresh:
                    s.problem(f"候選池、關卡都是最新的卻又重建了：{fresh['heal']}")
            # (d) 休市日：行事曆列了休市 → 標今天休市、沒有候選、不重建
            closed = next((d for d in sorted(cal) if d > sim_day), None)
            if closed:
                cnow = at(closed, 8, 35)
                with isolated(self.tmp / "heal_closed", self.outbox, {"now": cnow}), mock.patch.object(cli, "now_tw", lambda: cnow):
                    paper.save(paper.new_ledger(ai_judge.LEDGER), ai_judge.LEDGER)
                    t0 = time.time()
                    cp = self.src.slot_packet("pre", cnow)
                    s.fact(f"休市日 {closed}（{cal[closed]}）：盤前決策包 {time.time() - t0:.0f} 秒、今天有開盤={cp.get('market_open_today')}、"
                           f"候選 {len(cp['candidates'])} 檔、{'沒有 heal 欄（正確）' if 'heal' not in cp else 'heal＝' + cp['heal']}")
                    if cp.get("market_open_today") is not False or cp["candidates"] or "heal" in cp:
                        s.problem(f"休市日 {closed} 的盤前決策包應該標休市、沒有候選、也不重建")
            else:
                s.fact("行事曆裡沒有之後的休市日，休市日的盤前決策包沒測")

    # -------- 輸出
    def write(self) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "report.md").write_text(self.rep.markdown(), encoding="utf-8")
        (self.out / "report.json").write_text(json.dumps(self.rep.as_json(), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        for name, text in self.rep.samples.items():
            (self.out / name).write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AI 進出場判斷的真實資料乾跑（不推播、不動 state/）")
    ap.add_argument("--out", default="research/ai_dryrun", help="報告與樣本寫到哪個資料夾")
    ap.add_argument("--days", type=int, default=15, help="重播最近幾個交易日")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    rep = DryRun(Path(args.out), days=args.days).run()
    print(rep.markdown())
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
