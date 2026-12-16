"""多空都做回測（使用者 2026-12-17：改成多空都做、保證金提高到 50 萬；上線前先回測）。

比較「現行只做多、10 萬」和各種多空／資金組合。空方是多方規則的鏡像（見 trade/backtest.py 檔頭）：
大盤空頭（收盤 < 60 日線且 20 日線 < 60 日線）才開新空單；跌破前 20 日低＋放量＋在 60 日線下，或反彈到 20 日線附近收不過去，隔天開盤放空；
停損＝進場價＋1.5ATR；跌到 +2R 先回補一半、停損移到成本；收盤站回 20 日線、或 10 天沒到 +1R 就隔天開盤回補；漲停鎖死回補不到。

只做報告：結果寫到 research/longshort_backtest_<資料範圍>.md 與 research/backtest/longshort_<資料範圍>.json，不接進任何實際流程
（模擬帳、盤前計劃、盤中提醒、實單、AI 判斷都還只做多）。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import backtest as bt

SMALL, BIG = 100_000, 500_000     # 現行本金／使用者要的本金（保證金帳戶資金）
MAIN = "D 多空合計最多 3 檔、50 萬"   # 季度明細、最差空單看這一組
SHORT_ONLY = "C 只做空、50 萬"        # 空單不和多單搶位、不受多單影響的那一組：型態與出場原因拆解也看它

SCENARIOS: dict[str, dict] = {
    "A 現行：只做多、10 萬": {"capital": SMALL},
    "B 只做多、50 萬": {"capital": BIG},
    SHORT_ONLY: {"capital": BIG, "longs": False, "shorts": True},
    "D 多空合計最多 3 檔、50 萬": {"capital": BIG, "shorts": True},
    "E 多空各最多 3 檔（空方專用名額）、50 萬": {"capital": BIG, "shorts": True, "short_slots": 3},
    "F 多空合計最多 5 檔、50 萬": {"capital": BIG, "shorts": True, "max_pos": 5},
    "G 多空合計最多 3 檔、10 萬": {"capital": SMALL, "shorts": True},
    "H 同 D，但不處理漲停鎖死（樂觀對照）": {"capital": BIG, "shorts": True, "short_lock": False},
}


def side_stats(trades: list[dict], side: int) -> dict | None:
    """一個方向（1 多、-1 空）的成績。沒有交易回 None。"""
    ts = [t for t in trades if int(t.get("side", 1)) == side]
    if not ts:
        return None
    wins = [t for t in ts if t["pnl"] > 0]
    loss = [t for t in ts if t["pnl"] <= 0]
    streak = best = 0
    for t in sorted(ts, key=lambda x: (x["exit_date"], x["entry_date"])):
        streak = streak + 1 if t["pnl"] <= 0 else 0
        best = max(best, streak)
    worst = min(ts, key=lambda x: x["r"])
    rs = [t["r"] for t in ts]
    return {
        "筆數": len(ts), "勝率%": round(len(wins) / len(ts) * 100, 1),
        "平均R": round(float(np.mean(rs)), 2),
        "平均R標準誤": round(float(np.std(rs, ddof=1) / np.sqrt(len(rs))), 2) if len(rs) > 1 else None,   # 平均R ± 2 個標準誤以內，和 0 分不出來
        "平均賺R": round(float(np.mean([t["r"] for t in wins])), 2) if wins else 0.0,
        "平均賠R": round(float(np.mean([t["r"] for t in loss])), 2) if loss else 0.0,
        "總損益": round(sum(t["pnl"] for t in ts)),
        "最差一筆R": round(float(worst["r"]), 2),
        "最差一筆": f"{worst['code']} {worst['entry_date']}→{worst['exit_date']} {worst['pnl']:+,.0f}（{worst['reason']}）",
        "最大連虧": best,
        "平均持有天數": round(float(np.mean([t["days"] for t in ts])), 1),
        "漲停鎖死延後": sum(1 for t in ts if t.get("locked_days", 0) > 0),
    }


def windows(curve: list) -> dict:
    """用同一條權益曲線切：前半段、後半段、最近 60 個交易日的報酬%（持倉跨段的損益算在當時的曲線上）。"""
    out: dict = {"前半段%": None, "後半段%": None, "近60日%": None}
    if len(curve) < 3:
        return out
    eq = pd.Series([v for _, v in curve], index=pd.to_datetime([d for d, _ in curve]))
    cut = len(eq) // 2
    out["前半段%"] = round((eq.iloc[cut] / eq.iloc[0] - 1) * 100, 1)
    out["後半段%"] = round((eq.iloc[-1] / eq.iloc[cut] - 1) * 100, 1)
    if len(eq) > 61:
        out["近60日%"] = round((eq.iloc[-1] / eq.iloc[-61] - 1) * 100, 1)
    return out


def quarterly(trades: list[dict]) -> pd.DataFrame:
    """依出場季度的損益：多單、空單各自合計。"""
    rows: dict[str, dict] = {}
    for t in trades:
        q = str(pd.Timestamp(t["exit_date"]).to_period("Q"))
        r = rows.setdefault(q, {"季度": q, "多單筆數": 0, "多單損益": 0, "空單筆數": 0, "空單損益": 0})
        key = "空單" if int(t.get("side", 1)) < 0 else "多單"
        r[f"{key}筆數"] += 1
        r[f"{key}損益"] += round(t["pnl"])
    df = pd.DataFrame(sorted(rows.values(), key=lambda r: r["季度"]))
    if not df.empty:
        df["合計"] = df["多單損益"] + df["空單損益"]
    return df


def worst_shorts(trades: list[dict], n: int = 5) -> pd.DataFrame:
    ts = sorted((t for t in trades if int(t.get("side", 1)) < 0), key=lambda t: t["pnl"])[:n]
    return pd.DataFrame([{"代號": t["code"], "型態": t["setup"], "進場": t["entry_date"], "出場": t["exit_date"],
                          "損益": round(t["pnl"]), "R": round(t["r"], 2), "原因": t["reason"], "鎖死延後天數": t.get("locked_days", 0)}
                         for t in ts])


def breakdown(trades: list[dict], key: str, label: str) -> pd.DataFrame:
    """依型態（setup）或出場原因（reason）分組，空單、多單分開：筆數、勝率、平均R、總損益（筆數多的排前面）。"""
    rows = []
    for side, name in ((-1, "空單"), (1, "多單")):
        ts = [t for t in trades if int(t.get("side", 1)) == side]
        for k in sorted({t[key] for t in ts}, key=lambda k: (-sum(1 for t in ts if t[key] == k), str(k))):
            g = [t for t in ts if t[key] == k]
            rows.append({"方向": name, label: k, "筆數": len(g), "勝率%": round(sum(t["pnl"] > 0 for t in g) / len(g) * 100, 1),
                         "平均R": round(float(np.mean([t["r"] for t in g])), 2), "總損益": round(sum(t["pnl"] for t in g))})
    return pd.DataFrame(rows)


def run_scenarios(data: dict, futures: dict, index_df: pd.DataFrame, rates: dict | None = None,
                  scenarios: dict[str, dict] | None = None) -> dict:
    """逐個情境回測。回傳 {"table": [...], "sides": {情境: {1: {...}, -1: {...}}}, "trades": {情境: [...]}, "regime": {...}}。"""
    scenarios = scenarios or SCENARIOS
    table, sides, trades = [], {}, {}
    regime: dict = {}
    for name, kw in scenarios.items():
        p = bt.Params(**{"exit_ma": "ma20", **kw})
        res = bt.run(data, futures, index_df, p, rates)
        win = windows(res["curve"])
        sd = {s: side_stats(res["trades"], s) for s in (1, -1)}
        table.append({"策略": name, "起始資金": int(p.capital), "報酬%": res["報酬率%"], "年化%": res["年化%"], "最大回撤%": res["最大回撤%"],
                      "筆數": res["交易筆數"], "多單": (sd[1] or {}).get("筆數", 0), "空單": (sd[-1] or {}).get("筆數", 0),
                      "勝率%": res["勝率%"], "平均R": res["平均R"], **win, "翻倍": res["翻倍日期"]})
        sides[name] = sd
        trades[name] = res["trades"]
        if "大盤空頭天數比例%" in res and not regime:
            regime = {"多頭%": res["大盤多頭天數比例%"], "空頭%": res["大盤空頭天數比例%"], "期間": res["期間"]}
    if regime:
        regime["其他（盤整）%"] = round(100 - regime["多頭%"] - regime["空頭%"], 1)
    return {"table": table, "sides": sides, "trades": trades, "regime": regime}


NOTES = [
    "空方是多方規則的鏡像：大盤空頭濾網（加權收盤 < 60 日線且 20 日線 < 60 日線）、跌破前 20 日低＋量比 ≥ 1.5＋收在 60 日線下（鏡像突破）、"
    "反彈到 20 日線 ±1% 內收不過去（鏡像拉回）、停損＝進場價＋1.5ATR、跌到 +2R 先回補一半並把停損移到成本、收盤站回 20 日線隔天開盤回補、"
    "10 個交易日沒到 +1R 回補、每筆風險 2%、每口準備 3 倍原始保證金。成本（手續費、期交稅、滑價 0.1%）和多方相同。",
    "資金欄是「保證金帳戶資金」（每筆風險＝資金 × 2%、準備金合計不超過資金）；50 萬情境每筆風險約 1 萬元，10 萬情境約 2 千元。",
    "漲停鎖死（日 K 近似：開＝高＝低且漲 ≥ 9.4%）當天空單回補不到，整天不動作、順延到下一個能成交的日子；跌停鎖死放不到空。"
    "H 列是不處理鎖死的樂觀版，和 D 比就看得出鎖死的影響。日 K 看不到盤中順序，同一天碰到停損就當作先停損。",
    "存活者偏差：標的是『現在有股票期貨』的名單回頭套；多方和空方的偏差方向不同（會下市、被剔除的股票是最大的空方贏家，也是多方的地雷），不能假設互相抵銷。",
    "股價用未還原的日 K 代替期貨價：除息日股價跳降，在回測裡會讓空單多賺一小段（實際股票期貨會調整契約）；多單則相反。持有 10 天左右的單子跨到除息日的機率不高，但這個偏差是偏向空方的。",
    "沒有算到的風險：個股連續漲停鎖死好幾天的軋空（日 K 近似只抓得到一部分）、期貨流動性不足造成的滑價、處置股／全額交割股限制、轉倉。",
    "樣本期間只有近幾年，空頭行情的次數很少（看上面的『大盤空頭天數比例』），空方成績主要來自少數幾段下跌，樣本量小，不能當成穩定的優勢。",
    "『報酬%』受複利路徑影響很大：前面空單賺賠不同、帳戶資金就不同，後面每筆的口數和能做的標的跟著不同，同樣是多單，最後的損益可以差好幾倍"
    "（看『多單、空單各自的成績』的總損益，不要拿合計報酬直接說空單有沒有貢獻）。比較有沒有優勢，看『平均R』和它的標準誤：平均R 落在 ±2 個標準誤以內，就和 0 分不出來。",
    "10 萬本金的結果特別不穩：1 口算得出來的標的有限，帳戶資金一變動，能做的標的就跟著變，結果像抽籤，不能直接拿來和 50 萬比。",
]


def markdown(res: dict, range_: str, stamp: str, md_table) -> str:
    """報告全文。md_table＝DataFrame → Markdown 表格的函式（cli._md_table）。"""
    table = pd.DataFrame(res["table"])
    lines = [f"# 多空都做回測（{stamp}，資料範圍 {range_}）", "",
             "使用者 2026-12-17 要求「改成多空都做、保證金提高到 50 萬」，上線前先回測（本檔只是回測，**沒有接進任何實際流程**）。", ""]
    reg = res.get("regime") or {}
    if reg:
        lines += [f"回測期間 {reg['期間']}：大盤多頭 {reg['多頭%']}% 的日子、大盤空頭 {reg['空頭%']}% 的日子、其他（盤整）{reg['其他（盤整）%']}%。", ""]
    lines += ["規則與限制：", ""] + [f"- {n}" for n in NOTES] + ["", "## 情境比較（同一批標的、同一段期間）", "",
                                                         "前半段／後半段／近 60 日都是同一條權益曲線切出來的報酬%（持倉跨段的損益算在當時的曲線上）。", "",
                                                         md_table(table), ""]
    lines += ["## 多單、空單各自的成績", ""]
    rows = []
    for name, sd in res["sides"].items():
        for s, label in ((1, "多單"), (-1, "空單")):
            if sd.get(s):
                rows.append({"策略": name, "方向": label, **{k: v for k, v in sd[s].items()}})
    lines += [md_table(pd.DataFrame(rows)) if rows else "沒有交易。", ""]
    main = res["trades"].get(MAIN)
    if main:
        q = quarterly(main)
        lines += [f"## 依季度損益：{MAIN}", "", md_table(q) if not q.empty else "沒有交易。", ""]
        w = worst_shorts(main)
        lines += [f"## 最差的 5 筆空單：{MAIN}", "", md_table(w) if not w.empty else "沒有空單。", ""]
    for name in (SHORT_ONLY, MAIN):      # 型態、出場原因拆開看（事後分組，只用來看哪裡賺賠，不能拿來挑參數）
        ts = res["trades"].get(name)
        if ts:
            for key, label in (("setup", "型態"), ("reason", "出場原因")):
                b = breakdown(ts, key, label)
                lines += [f"## 依{label}：{name}", "", md_table(b) if not b.empty else "沒有交易。", ""]
    return "\n".join(lines)


def jsonable(res: dict) -> dict:
    """存成 JSON 的內容（不含逐筆交易，檔案才不會太大）。"""
    return {"table": res["table"], "regime": res.get("regime", {}),
            "sides": {k: {str(s): v for s, v in sd.items() if v} for k, sd in res["sides"].items()}}
