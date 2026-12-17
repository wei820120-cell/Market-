"""讓獲利奔跑回測：現行規則 vs 不賣、晚賣、賣一半後新高加回（使用者 2026-12-17 問「賺錢的話為什麼不加碼」，上線前先回測）。

只是回測：不接進模擬帳、盤前計劃、盤中提醒、實單、AI 判斷，也不動任何推播。進場、停損、部位大小、出場均線都和現行 B 一樣
（大盤濾網、突破／拉回、停損 −1.5ATR、每筆風險 2%、最多 3 檔、3 倍保證金準備金、跌破 20 日線隔天開盤出、10 天沒到 +1R 時間停損），
每一組只改「漲到停利點之後」的做法，所以和現行的差別都來自這一個改動：

  現行  漲到 +2R 先賣一半、停損移到成本，剩下的等跌破 20 日線
  A     漲到 +2R 不賣，只把停損移到成本，全部等跌破 20 日線
  B     漲到 +3R 才賣一半（停損也到那時才移到成本）
  C     同現行；賣一半之後，收盤再創 20 日新高 → 隔天開盤加回一部分（每筆只加一次）。
        口數上限：已賣的口數、保證金空間，以及「最壞情況（整筆在停損價＝成本出場）這筆單的總損益仍 ≥ 0」
  C2    同 C，但不設「已鎖定獲利」這個上限（口數只受已賣口數與保證金限制），看上限讓加碼量縮小了多少

限制：用股票價格代替期貨價格；股期標的用目前清單（有存活者偏差）；日 K 看不到盤中順序，同一天碰到停損就當作先停損；
停損價成交，跳空跌破停損時用開盤價（C 的「最壞不虧」不含跳空）；成本用回測預設（手續費每口單邊 50、期交稅十萬分之二、滑價 0.1%）。
"""
from __future__ import annotations

import bisect
import math
from statistics import stdev

from . import backtest as bt

VARIANTS: dict[str, dict] = {
    "現行 +2R 賣一半": {},
    "A +2R 不賣": {"take_frac": 0.0},
    "B +3R 才賣一半": {"take_r": 3.0},
    "C 新高加回（鎖定獲利為上限）": {"addback": True},
    "C2 新高加回（不設獲利上限）": {"addback": True, "addback_lock": False},
}


def stats(res: dict) -> dict:
    """從一次回測結果算出比較表要的數字。前後半段是同一條權益曲線對半切（不是各自重跑）；
    單筆虧損占權益 ＝ 這筆損益 ÷ 進場前一個交易日的權益（含未實現）。"""
    trades, curve = res["trades"], res["curve"]
    dates = [d for d, _ in curve]
    vals = [float(v) for _, v in curve]
    mid = len(vals) // 2
    first = (vals[mid] / vals[0] - 1) * 100 if len(vals) > 1 and vals[0] else 0.0
    second = (vals[-1] / vals[mid] - 1) * 100 if len(vals) > 1 and vals[mid] else 0.0
    last_of_year: dict[str, float] = {}
    for d, v in zip(dates, vals):
        last_of_year[d[:4]] = v
    yearly, prev = {}, vals[0] if vals else 0.0
    for y in sorted(last_of_year):
        yearly[y] = round((last_of_year[y] / prev - 1) * 100, 1) if prev else 0.0
        prev = last_of_year[y]
    losses = []
    for t in trades:
        i = bisect.bisect_left(dates, t["entry_date"]) - 1
        eq = vals[i] if i >= 0 else float(res["起始資金"])
        losses.append(t["pnl"] / eq if eq > 0 else 0.0)
    rs = [t["r"] for t in trades]
    se = stdev(rs) / math.sqrt(len(rs)) if len(rs) >= 2 else 0.0
    dd = res["最大回撤%"]
    return {
        "報酬%": res["報酬率%"], "年化%": res["年化%"], "最大回撤%": dd,
        "年化÷回撤": round(res["年化%"] / abs(dd), 2) if dd else None,
        "筆數": res["交易筆數"], "勝率%": res["勝率%"], "平均R": res["平均R"], "平均R標準誤": round(se, 2),
        "前半段%": round(first, 1), "後半段%": round(second, 1), "逐年%": yearly,
        "到達停利點筆數": sum(bool(t["half_done"]) for t in trades),
        "保本出場筆數": int(res["出場原因"].get("保本出場", 0)),
        "加回筆數": sum(t["adds"] >= 1 for t in trades),
        "最差單筆%": round(min(losses) * 100, 2) if losses else 0.0,
        "虧損超過2%筆數": sum(x < -0.02 for x in losses), "虧損超過3%筆數": sum(x < -0.03 for x in losses),
        "出場原因": res["出場原因"], "期間": res["期間"],
    }


def compare(data: dict, futures: dict, index_df, rates: dict, capital: float) -> list[dict]:
    """每一組各跑一次，回傳比較表的列（策略名稱＋stats）。"""
    rows = []
    for name, kw in VARIANTS.items():
        res = bt.run(data, futures, index_df, bt.Params(capital=capital, exit_ma="ma20", **kw), rates)
        rows.append({"策略": name, **stats(res)})
    return rows


def _table(rows: list[dict], cols: list[str]) -> list[str]:
    def cell(r, c):
        v = r.get(c)
        if c == "平均R":
            return f"{v:+.2f}±{r['平均R標準誤']:.2f}"
        if isinstance(v, float):
            return f"{v:g}"
        return "" if v is None else str(v)
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(cell(r, c) for c in cols) + " |" for r in rows]
    return out


def to_markdown(rows: list[dict], meta: dict) -> str:
    years = sorted({y for r in rows for y in r["逐年%"]})
    yearly = [{"策略": r["策略"], **{y: r["逐年%"].get(y, "") for y in years}} for r in rows]
    lines = [
        f"# 讓獲利奔跑回測（範圍 {meta.get('範圍', '')}，本金 {meta.get('本金', 0):,.0f}）", "",
        f"期間 {rows[0]['期間'] if rows else ''}；標的 {meta.get('標的數', 0)} 檔（目前有股票期貨的清單，有存活者偏差）；"
        "成本用回測預設（手續費每口單邊 50、期交稅十萬分之二、滑價 0.1%）。只改『漲到停利點之後』，進場與其他出場規則和現行 B 相同。", "",
        "## 比較（前後半段是同一條權益曲線對半切；平均R 後面是標準誤）", "",
        *_table(rows, ["策略", "報酬%", "年化%", "最大回撤%", "年化÷回撤", "筆數", "勝率%", "平均R", "前半段%", "後半段%"]), "",
        "## 風險與出場細節", "",
        *_table(rows, ["策略", "到達停利點筆數", "保本出場筆數", "加回筆數", "最差單筆%", "虧損超過2%筆數", "虧損超過3%筆數"]), "",
        "## 逐年報酬%（同一條權益曲線，第一年是從回測起點算）", "",
        *_table(yearly, ["策略", *years]), "",
        "## 出場原因", "",
        *[f"- {r['策略']}：" + "、".join(f"{k} {v}" for k, v in r["出場原因"].items()) for r in rows], "",
        "A：漲到 +2R 不賣，只把停損移到成本。B：+3R 才賣一半。C：賣一半後再創 20 日新高就加回，口數上限是已賣口數、保證金空間、"
        "以及最壞情況（整筆在成本出場）總損益仍 ≥ 0；C2 不設最後這個上限。",
    ]
    return "\n".join(lines)
