"""績效總覽（「績效」指令、每天盤後寫一份 state/trade/performance.md）。

三個帳各算一份：實單（你回報的成交）、模擬帳 B、AI 模擬帳。全部用既有的平倉紀錄算（不連網、不下單、不推播——
只有你打「績效」才回、其餘時間是盤後更新的檔案）：
  筆數、勝率、平均 R ± 標準誤、獲利因子、每筆平均損益、平均賺／賠、累計損益、最大回撤（已平倉損益曲線）、
  做多與放空分開、按進場型態、按出場原因；AI 帳對 B 帳的平均 R 差；試行期判定。

「老實」是這份報告的重點：交易筆數少的時候，平均 R、勝率都會大起大落，所以每個帳都附誤差範圍（平均 R ± 2 個標準誤，
約 95%），樣本不到門檻（預設 30 筆）一律寫「還不能下結論」，不拿幾筆交易的好壞下判斷。
R＝損益 ÷ 原始風險（停損距離 × 股數 × 口數）；損益已扣手續費、期交稅、滑價；只算已平倉，未平倉的浮動損益看「持倉」「明細」。
"""
from __future__ import annotations

import logging
import math
from datetime import datetime
from pathlib import Path

from .. import config
from ..utils import ROOT, now_tw
from . import backtest as bt
from . import paper, review

log = logging.getLogger(__name__)

PATH = ROOT / "state" / "trade" / "performance.md"
DEFAULTS = {"enabled": True, "min_trades": 30}
Z = 2.0                                            # 誤差範圍用 2 個標準誤（約 95%）
SHOW_GROUPS = 6                                    # 每種分組最多列幾組


def settings() -> dict:
    over = config.settings().get("trade_performance") or {}
    out = dict(DEFAULTS)
    for k, v in DEFAULTS.items():
        if over.get(k) is None:
            continue
        out[k] = bool(over[k]) if isinstance(v, bool) else type(v)(over[k])
    return out


def enabled() -> bool:
    return bool(settings()["enabled"])


# ---------------------------------------------------------------- 算

def rows_of(st: dict, src: str, p: bt.Params | None = None) -> list[dict]:
    """帳戶的全部平倉紀錄 → review.closed_row（沒有日 K，只算價格、損益、R、出場原因）。依出場日排序（同一天維持記錄的順序）。"""
    p = p or paper.PARAMS
    rows = [review.closed_row(x, None, p, src) for x in st.get("closed", [])]
    return sorted(rows, key=lambda r: str(r.get("exit_date") or ""))


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _se(xs: list[float]) -> float | None:
    """平均的標準誤（樣本標準差 ÷ √n）。少於 2 筆算不出來。"""
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
    return math.sqrt(var / len(xs))


def summarize(rows: list[dict], capital: float | None = None) -> dict:
    """一組平倉紀錄的成績。capital＝起始本金：給了才算最大回撤的比例。"""
    n = len(rows)
    if not n:
        return {"n": 0}
    pnl = [float(r["pnl"] or 0) for r in rows]
    wins, losses = [v for v in pnl if v > 0], [v for v in pnl if v <= 0]
    rs = [float(r["r"]) for r in rows if r.get("r") is not None]
    gross_win, gross_loss = sum(wins), -sum(losses)
    curve, total = [float(capital or 0.0)], float(capital or 0.0)
    for v in pnl:
        total += v
        curve.append(total)
    dd, dd_pct = review.max_drawdown(curve)
    return {"n": n, "wins": len(wins), "win_rate": len(wins) / n, "r_n": len(rs), "avg_r": _mean(rs), "se_r": _se(rs),
            "profit_factor": gross_win / gross_loss if gross_loss > 0 else None, "no_loss": gross_loss <= 0,
            "avg_win": _mean(wins), "avg_loss": _mean(losses), "expectancy": sum(pnl) / n, "total_pnl": sum(pnl),
            "best": max(pnl), "worst": min(pnl), "max_dd": dd, "max_dd_pct": dd_pct if capital else None}


def grouped(rows: list[dict], key) -> list[tuple[str, dict]]:
    """依 key(row) 分組，各組的成績，筆數多的在前。"""
    buckets: dict[str, list[dict]] = {}
    for r in rows:
        buckets.setdefault(str(key(r)), []).append(r)
    return sorted(((k, summarize(v)) for k, v in buckets.items()), key=lambda kv: (-kv[1]["n"], kv[0]))


def side_of(r: dict) -> str:
    return "放空" if int(r.get("side", 1)) < 0 else "做多"


def interval(sm: dict) -> tuple[float, float] | None:
    """平均 R 的誤差範圍（平均 ± Z 個標準誤）。算不出來回 None。"""
    if sm.get("avg_r") is None or sm.get("se_r") is None:
        return None
    return sm["avg_r"] - Z * sm["se_r"], sm["avg_r"] + Z * sm["se_r"]


def verdict(sm: dict, min_trades: int | None = None) -> str:
    """試行期判定：樣本不夠就明說還不能下結論；夠了才看誤差範圍有沒有跨過 0。"""
    min_trades = int(settings()["min_trades"]) if min_trades is None else min_trades
    n = sm.get("n", 0)
    if not n:
        return "還沒有平倉紀錄，沒有成績可看"
    iv = interval(sm)
    if iv is None:
        return f"只有 {n} 筆，算不出誤差範圍，還不能下結論"
    rng = f"平均 R {sm['avg_r']:+.2f}，誤差範圍約 {iv[0]:+.2f}～{iv[1]:+.2f}"
    if n < min_trades:
        return f"樣本 {n} 筆，不到 {min_trades} 筆，還不能下結論（{rng}）"
    if iv[0] > 0:
        return f"樣本 {n} 筆：平均 R 明顯大於 0（{rng}）"
    if iv[1] < 0:
        return f"樣本 {n} 筆：平均 R 明顯小於 0（{rng}）"
    return f"樣本 {n} 筆：看不出平均 R 和 0 有差別（{rng}）"


def compare(ai: dict, base: dict, min_trades: int | None = None, a_label: str = "AI", b_label: str = "B") -> str:
    """AI 帳對 B 帳（a_label／b_label 可以換成別的帳，例如 S 對 B）：平均 R 的差與誤差範圍。兩邊都要有算得出標準誤的樣本；樣本不夠只說差多少、不下結論。"""
    min_trades = int(settings()["min_trades"]) if min_trades is None else min_trades
    if not ai.get("n") or not base.get("n"):
        return f"{a_label} 帳或 {b_label} 帳還沒有平倉紀錄，沒辦法比"
    if ai.get("avg_r") is None or base.get("avg_r") is None or ai.get("se_r") is None or base.get("se_r") is None:
        return f"{a_label} {ai['n']} 筆、{b_label} {base['n']} 筆，有一邊算不出誤差範圍，沒辦法比"
    diff = ai["avg_r"] - base["avg_r"]
    se = math.hypot(ai["se_r"], base["se_r"])
    lo, hi = diff - Z * se, diff + Z * se
    head = (f"{a_label} 比 {b_label} 每筆平均 R {diff:+.2f}（誤差範圍約 {lo:+.2f}～{hi:+.2f}；"
            f"{a_label} {ai['n']} 筆、{b_label} {base['n']} 筆）")
    if min(ai["n"], base["n"]) < min_trades:
        return head + "：樣本不夠，還不能說誰比較好"
    if lo > 0:
        return head + f"：{a_label} 明顯比較好"
    if hi < 0:
        return head + f"：{a_label} 明顯比較差"
    return head + "：看不出差別"


# ---------------------------------------------------------------- 文字

def _money(v, sign: bool = True) -> str:
    return "—" if v is None else (f"{v:+,.0f}" if sign else f"{v:,.0f}")


def _pf(sm: dict) -> str:
    if sm.get("profit_factor") is not None:
        return f"{sm['profit_factor']:.2f}"
    return "沒有虧損" if sm.get("no_loss") else "—"


def _group_line(label: str, items: list[tuple[str, dict]]) -> str:
    parts = []
    for k, g in items[:SHOW_GROUPS]:
        r = "" if g.get("avg_r") is None else f"、平均 R {g['avg_r']:+.2f}"
        parts.append(f"{k} {g['n']} 筆（{_money(g['total_pnl'])}{r}）")
    more = f"…另 {len(items) - SHOW_GROUPS} 種" if len(items) > SHOW_GROUPS else ""
    return f"{label}：" + "、".join(parts) + more


def account_text(title: str, st: dict, rows: list[dict], min_trades: int, md: bool = False) -> list[str]:
    """一個帳戶的績效段落。"""
    cap = float(st.get("capital") or 0) or None
    sm = summarize(rows, cap)
    eq = float(st.get("equity") or 0)
    opened = sum(1 for x in st.get("positions", []) if x.get("qty", 0) > 0)
    head = f"本金 {cap:,.0f}｜已實現權益 {eq:,.0f}（{eq / cap - 1:+.1%}）" if cap else f"已實現權益 {eq:,.0f}"
    lines = [f"### {title}" if md else f"【{title}】", head + f"｜已平倉 {sm['n']} 筆、持倉 {opened} 檔、等開盤 {len(st.get('plan', []))} 檔"]
    if not sm["n"]:
        return lines + ["還沒有平倉紀錄"]
    r_text = "—" if sm["avg_r"] is None else (f"{sm['avg_r']:+.2f}" + (f" ± {Z * sm['se_r']:.2f}" if sm["se_r"] is not None else ""))
    lines.append(f"勝率 {sm['win_rate']:.0%}（{sm['wins']} 勝 {sm['n'] - sm['wins']} 敗）｜平均 R {r_text}｜獲利因子 {_pf(sm)}")
    lines.append(f"平均賺 {_money(sm['avg_win'])}／平均賠 {_money(sm['avg_loss'])}｜每筆平均 {_money(sm['expectancy'])}｜累計損益 {_money(sm['total_pnl'])}"
                 f"｜最大回撤 {_money(sm['max_dd'], False)}" + ("" if sm["max_dd_pct"] is None else f"（{sm['max_dd_pct']:.1%}）"))
    lines.append(_group_line("多空", grouped(rows, side_of)))
    lines.append(_group_line("型態", grouped(rows, lambda r: r.get("setup") or "未標")))
    lines.append(_group_line("出場", grouped(rows, lambda r: r.get("reason") or "出場")))
    lines.append("判定：" + verdict(sm, min_trades))
    return lines


def accounts(real_st: dict | None = None, b_st: dict | None = None, ai_st: dict | None = None, ai_on: bool | None = None,
             s_st: dict | None = None, s_on: bool | None = None) -> list[tuple[str, str, dict]]:
    """要列的帳戶（代號, 標題, 帳本）。AI 判斷沒開、而且 AI 帳還沒有任何記錄就不列；強勢股交易員 S 同理（trade_strong 沒開、帳也沒有記錄就不列）。"""
    from . import real
    out = [("real", "實單（你回報的成交）", real_st if real_st is not None else real.load()),
           ("B", "模擬帳 B", b_st if b_st is not None else paper.load())]
    ai = ai_st if ai_st is not None else paper.load("AI")
    if ai_on is None:
        from . import ai_judge
        ai_on = ai_judge.enabled()
    if ai_on or review._used(ai):
        out.append(("AI", "AI 模擬帳", ai))
    s = s_st if s_st is not None else paper.load("S")
    if s_on is None:
        from . import strong
        s_on = strong.enabled()
    if s_on or review._used(s):
        out.append(("S", "強勢股交易員 S", s))
    return out


def render(accts: list[tuple[str, str, dict]] | None = None, now: datetime | None = None, md: bool = False) -> str:
    """績效總覽全文。accts＝accounts() 的結果（測試或手動指定）；沒給就讀現在的帳（實單、B、AI、強勢股交易員 S）。"""
    accts = accts if accts is not None else accounts()
    now = now or now_tw()
    min_trades = int(settings()["min_trades"])
    lines = [f"📊 績效總覽（{now:%Y-%m-%d %H:%M} 更新）" if not md else f"# 📊 績效總覽（{now:%Y-%m-%d %H:%M} 更新）"]
    sums: dict[str, dict] = {}
    for key, title, st in accts:
        rows = rows_of(st, key)
        sums[key] = summarize(rows, float(st.get("capital") or 0) or None)
        lines += [""] + account_text(title, st, rows, min_trades, md)
    if "AI" in sums and "B" in sums:
        lines += ["", ("### " if md else "") + "AI 對 B（同樣的 50 萬純模擬、同樣的成本）", compare(sums["AI"], sums["B"], min_trades)]
    if "S" in sums and "B" in sums:
        lines += ["", ("### " if md else "") + "S 對 B（同樣的 50 萬純模擬、同樣的成本；S 是領漲股多單、風險 3%、停損 2.5ATR、分批加碼，B 是 2%、1.5ATR）",
                  compare(sums["S"], sums["B"], min_trades, "S", "B")]
    lines += ["", "R＝損益 ÷ 原始風險；損益已扣手續費、期交稅、滑價；只算已平倉（未平倉看「持倉」「明細」）。"
                  f"誤差範圍＝平均 R ± {Z:g} 個標準誤（約 95%）；樣本不到 {min_trades} 筆不下結論——筆數少時數字大起大落是正常的。"]
    return "\n".join(lines)


def reply(**kw) -> str:
    """「績效」指令的回覆。"""
    return render(**kw)


def write(path: Path | None = None, **kw) -> Path | None:
    """盤後把完整績效寫成 Markdown 檔（state/trade/performance.md）。功能關閉回 None；失敗只記警告。"""
    if not enabled():
        return None
    path = path or PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(md=True, **kw) + "\n", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log.warning("績效總覽寫入失敗：%s", e)
        return None
    return path
