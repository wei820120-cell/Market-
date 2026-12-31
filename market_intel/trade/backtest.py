"""股票期貨波段策略回測（預設只做多；Params.shorts 打開可以多空都做，見檔尾說明）。

規則（和進出場機器人用同一套）：
- 大盤濾網：加權指數收盤 > 60 日均線，且 20 日均線 > 60 日均線 → 多頭，才開新倉；否則「空頭／盤整，先不要下單」
- 標的：有股票期貨或小型股票期貨的股票（優先用小型股期，口數算得出來才做）
- 進場型態（訊號日收盤判斷，隔天開盤進場）
  A 突破：收盤創 20 日新高、量比（今日量 ÷ 前 20 日均量）≥ 1.5、收盤 > 60 日均線
  B 拉回：20 日均線 > 60 日均線且向上，近 10 日內創過 20 日新高，今日最低碰到 20 日均線 ±1% 內且收在均線之上
- 停損：進場價 − 1.5 × ATR(14)
- 出場：漲到 +2R 先出一半，停損移到成本；剩下收盤跌破 10 日均線隔天開盤出場；10 個交易日內沒到 +1R 就出場
- 資金：每筆風險 2% 權益；最多同時 3 檔；口數 ＝ 風險金額 ÷（停損距離 × 每口股數）；
  每口準備 3 倍原始保證金，所有持倉的準備金合計不得超過權益（口數會再依此往下調）
- 成本：手續費每口單邊 50 元、期交稅 十萬分之二（單邊）、滑價 0.1%（單邊）

做空（Params.shorts=True，預設關閉；使用者 2026-12-17 要求多空都做，上線前先回測，目前只有回測用、沒有接進實際流程）是上面規則的鏡像：
- 大盤濾網：加權收盤 < 60 日均線，且 20 日均線 < 60 日均線 → 空頭，才開新的空單（和多頭濾網不可能同時成立）
- 進場型態：跌破（收盤跌破前 20 日低、量比 ≥ 1.5、收盤 < 60 日線）／反彈（20 日線 < 60 日線且向下，近 10 日內跌破過前低，今日最高碰到 20 日線下 1% 內、收在均線下）
- 停損：進場價 + 1.5 × ATR(14)；跌到 +2R 先回補一半、停損移到成本；收盤站回 20 日線或 10 天沒到 +1R → 隔天開盤回補
- 漲停鎖死（日 K 近似：開＝高＝低且漲 ≥ 9.4%）回補不到、順延；跌停鎖死放不到空（Params.short_lock 關閉＝樂觀對照）
- 目前不支援和加減碼（pyramid）、盤中突破（intraday）一起用

注意：用股票價格代替期貨價格（忽略正逆價差、轉倉）；股期標的用目前清單（有存活者偏差）。結果只是參考。
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..analysis.indicators import atr, sma

log = logging.getLogger(__name__)

STD, MINI = 2000, 100


def label(name: str, mult: int) -> str:
    """持倉顯示名稱：小型契約（每口 100 股）加「小型」，例如「小型金像電」；一般契約維持原名。
    避免小型股期的持倉、提醒被看成現股或一般契約。"""
    return f"小型{name}" if mult == MINI and not name.startswith("小型") else name
FEE, TAX, SLIP = 50.0, 0.00002, 0.001
BASE_SETUPS = ("突破", "拉回", "盤中突破")  # 現行進場型態；其他（領先、補漲…）都算「額外訊號」
SHORT_SETUPS = ("跌破", "反彈")             # 空方進場型態（突破／拉回的鏡像）；Params.shorts 打開才會有


@dataclass
class Params:
    capital: float = 100_000
    risk_pct: float = 0.02
    max_pos: int = 3
    atr_mult: float = 1.5
    breakout_n: int = 20
    vol_ratio: float = 1.5
    take_r: float = 2.0
    time_stop: int = 10
    margin_rate: float = 0.2025  # 沒有個別比例時用最高級距估
    pyramid: bool = False        # 試單＋加減碼模式
    trial_risk: float = 0.01     # 試單風險（權益比例）
    add_levels: tuple = (1.0, 2.0)  # 漲到 +1R、+2R 各加碼一次（口數同試單），停損拉到成本、+1R
    reduce_ma: str = "ma10"      # 加減碼模式：跌破這條線先減碼一半，跌破 exit_ma 全出（空字串＝不減碼）
    add_stops: tuple = (0.0, 1.0)  # 第 k 次加碼後停損＝試單價 + add_stops[k-1]×R（-1＝維持原停損）
    ma_exit_from: int = 2        # 持有第幾天起才檢查「收盤跌破均線」（2＝進場隔天起；1＝進場當天就檢查）
    min_score: int = 0           # 進場門檻：品質分數（0～4）低於此值的訊號不做
    one_lot_risk: float = 0.0    # 例外：2% 算不出 1 口時，只要 1 口的停損虧損 ≤ 權益 × 此比例，仍允許做 1 口（0＝不允許）
    one_lot_min_score: int = 0   # 例外只給品質分數 ≥ 此值的標的
    tier_risk: tuple = ()        # 依品質分數（0～4）決定每筆風險；空＝一律用 risk_pct。分數＝離52週高10%內＋站上向上200日線＋相對強度前20%＋大盤強勢
    margin_mult: float = 3.0     # 波段單每口準備 3 倍原始保證金（承擔波動），準備金合計不得超過權益
    exit_ma: str = "ma10"        # 移動停利均線：ma10 / ma20
    setups: tuple = ("突破", "拉回")
    trend_filter: bool = False   # 個股也要 20MA > 60MA 才做突破
    intraday: bool = False       # 盤中突破就進場（日 K 近似：價格碰到前 20 日高就以「前高或開盤價」成交），不等收盤確認、隔天開盤
    intraday_min_rs: float = 0.0  # 盤中進場只做前一天近 120 日漲幅排名 ≥ 此百分位的股票（0＝不限）；盤中看不到全天量，用這個代替量能確認
    extra_first: bool = False    # 額外訊號（領先、補漲…）排在現行突破／拉回前面；預設排後面，只補空位
    extra_slots: int = 0         # 額外訊號專用的持倉數（另外加在 max_pos 之外，彼此不佔位）；0＝和突破／拉回共用 max_pos
    shorts: bool = False         # 做空：大盤空頭（收盤 < 60 日線且 20 日線 < 60 日線）時，用鏡像的「跌破／反彈」訊號放空；預設只做多
    longs: bool = True           # 做多；False＝只做空（回測比較用）
    short_slots: int = 0         # 空方專用的持倉數（另外加在 max_pos 之外，彼此不佔位）；0＝空方和多方共用 max_pos
    short_lock: bool = True      # 空方遇到漲停鎖死（日 K 近似：開＝高＝低且漲 ≥ 9.4%）回補不到：當天不動作、順延；跌停鎖死放空不進。False＝樂觀假設（對照用）
    # ---- 以下是 2026-12-31 加的（流動性、空頭時的相對強勢多單、強勢股模式）；預設全部關閉，關閉時結果和加之前逐筆相同 ----
    min_value: float = 0.0       # 流動性濾網：訊號日前 20 日平均成交值（元，收盤價×成交股數）低於此值不做；0＝不限。多空、額外訊號都適用
    cap_value_pct: float = 0.0   # 容量上限：一檔部位的名目金額 ≤ 20 日平均成交值 × 此比例（口數往下調，調到 0 就不做）；0＝不限
    long_lock: bool = False      # 多方進場那天開盤一字漲停鎖死（日 K 近似）買不到：放棄這筆。False＝樂觀假設（舊回測都是這樣）
    bear_long: bool = False      # 大盤不是多頭（空頭或盤整）時，仍收「相對強勢」的多單（門檻見 rs_min／rel_min／rs_trend）；False＝大盤不是多頭就不開多單
    bear_block: bool = False     # bear_long 開著時，大盤「空頭」（收盤 < 60 日線且 20 日線 < 60 日線）不開新多單，只有「盤整」才收領漲股（2026-12-31 回測：領漲股在空頭 5 年平均 -0.32R、10 年 -0.12R）；False＝空頭、盤整都收
    extra_any: bool = False      # 額外訊號（run 的 extra）在任何大盤階段都收（預設只有大盤多頭才收）；逆勢強勢訊號的研究回測用
    rs_all: bool = False         # 多頭時也只收「相對強勢」的多單（強勢股模式用：任何大盤階段都只做領漲股）
    rs_min: float = 0.8          # 相對強勢：近 120 日漲幅在全體標的的百分位 ≥ 此值
    rel_min: float = 0.0         # 相對強勢：近 20 日漲幅比加權指數多至少這個比例（0.03＝多 3 個百分點）
    rs_trend: bool = True        # 相對強勢：個股自己要多頭排列（收盤 > 20 日線 > 60 日線）
    rank_by: str = "vr"          # 訊號多過名額時的排序：vr＝量比（舊做法）、rs＝近 120 日漲幅百分位（領漲股優先）
    ctx: bool = False            # 進場時記錄背景（大盤階段、20 日均成交值、相對強度、乖離、跳空…）到 Trade.ctx，只用來事後分析
    strong: bool = False         # 強勢股模式（只做多）：可以分批進場（scale）、+2R 不賣一半（half_out）、移動停損（trail_atr）；不能和 pyramid、intraday、shorts 一起用
    half_out: bool = True        # 強勢股模式：False＝漲到 +take_r 也不先賣一半（讓利潤跑，靠移動停損與均線出場）
    trail_atr: float = 0.0       # 強勢股模式：>0＝移動停損 ＝ 進場後最高價 − trail_atr × ATR，只往上拉；0＝不用
    scale: str = ""              # 強勢股模式的分批進場：""＝一次進滿；"breakout"＝試單後漲到 +add_r×R 再補（突破加碼）；"pullback"＝試單後漲過 pb_min_r×R、拉回到 pb_ma 均線附近收回再補（拉回加碼）
    init_frac: float = 0.5       # 分批進場：第一批佔滿額口數的比例（滿額＝照風險算出的口數）
    add_frac: float = 0.5        # 分批進場：每次補的口數佔滿額的比例；補到滿額為止
    max_adds: int = 1            # 分批進場：最多補幾次
    add_r: float = 1.0           # 突破加碼：第 k 次補在 試單價 + k×add_r×R（盤中觸價，成交價 ＝ max(開盤, 觸價)）
    pb_ma: str = "ma10"          # 拉回加碼：最低碰到這條均線 +1% 內、收盤在均線之上，隔天開盤補
    pb_min_r: float = 1.0        # 拉回加碼：進場後最大浮盈至少到這個 R，才算「漲過再拉回」
    # ---- 交易成本（模擬帳要用自己的手續費、期交稅、滑價時才給；None＝用回測預設 FEE／TAX／SLIP，所有舊回測不受影響）----
    fee: float | None = None     # 每口單邊手續費（元）
    tax: float | None = None     # 期交稅率（契約價值的比例）
    slip: float | None = None    # 滑價（每邊契約價值的比例）


@dataclass
class Trade:
    code: str
    setup: str
    contract: str
    mult: int
    qty: int
    entry_date: str
    entry: float
    stop: float
    exit_date: str = ""
    exit: float = 0.0
    pnl: float = 0.0
    r: float = 0.0
    reason: str = ""
    half_done: bool = False
    realized: float = 0.0
    days: int = 0
    r0: float = 0.0          # 每股初始風險（進場價 − 初始停損）
    qty0: int = 0            # 初始口數
    exit_next: str = ""      # 收盤觸發、隔天開盤要出場的原因
    adds: int = 0            # 已加碼次數
    unit: int = 0            # 每次加碼口數（＝試單口數）
    base: float = 0.0        # 試單進場價（算加碼價位用）
    reduced: bool = False    # 已減碼一半
    reduce_next: bool = False
    feat: dict = field(default_factory=dict)  # 進場前一天的品質條件（只用來事後分析，不影響進出場）
    side: int = 1            # 1＝做多、-1＝做空（空方：停損在進場價上方、賺的是跌價）
    locked_days: int = 0     # 空方被漲停鎖死、延後回補的天數
    # 強勢股模式（Params.strong）專用；其他模式這幾欄不動
    bought: int = 0          # 已買進的總口數（試單＋已補的）；和 qty0（計劃的滿額口數）比，決定還能補多少
    peak: float = 0.0        # 進場後的最高價（移動停損、「漲過再拉回」用）
    add_next: bool = False   # 前一天收盤確認了拉回加碼，今天開盤補
    ctx: dict = field(default_factory=dict)  # 進場背景（Params.ctx 打開才有；只用來事後分析）


FACTORS = {
    "f_hi": "離 52 週高點 10% 內",
    "f_200": "站上 200 日線且 200 日線向上",
    "f_rs": "近 120 日漲幅排名前 20%",
    "f_vcp": "波動收斂（10 日均振幅 < 50 日均振幅 80%）",
    "f_vol2": "突破量比 ≥ 2",
    "f_tight": "低波動（ATR < 股價 3.5%）",
    "f_mkt": "大盤強勢（站上 20 日線且 20 日線上升）",
}


QUALITY = ("f_hi", "f_200", "f_rs", "f_mkt")  # 回測證明有加分的四項


def prepare(df: pd.DataFrame, p: Params) -> pd.DataFrame:
    d = df.copy()
    d["ma10"], d["ma20"], d["ma60"] = sma(d["close"], 10), sma(d["close"], 20), sma(d["close"], 60)
    d["atr"] = atr(d)
    d["hh"] = d["high"].shift(1).rolling(p.breakout_n).max()
    d["vr"] = d["volume"] / d["volume"].shift(1).rolling(20).mean()
    new_high = d["close"] > d["hh"]
    tr = pd.concat([d["high"] - d["low"], (d["high"] - d["close"].shift(1)).abs(),
                    (d["low"] - d["close"].shift(1)).abs()], axis=1).max(axis=1)
    ma200 = sma(d["close"], 200)
    d["f_hi"] = d["close"] >= 0.9 * d["high"].rolling(252, min_periods=200).max()
    d["f_200"] = (d["close"] > ma200) & (ma200 > ma200.shift(20))
    d["f_vcp"] = tr.rolling(10).mean() < 0.8 * tr.rolling(50).mean()
    d["f_vol2"] = d["vr"] >= 2.0
    d["f_tight"] = d["atr"] < 0.035 * d["close"]
    d["ret120"] = d["close"] / d["close"].shift(120) - 1
    d["ret20"] = d["close"] / d["close"].shift(20) - 1
    d["val20"] = (d["close"] * d["volume"]).rolling(20).mean()   # 20 日平均成交值（元）：流動性濾網、容量上限用
    d["sig_a"] = new_high & (d["vr"] >= p.vol_ratio) & (d["close"] > d["ma60"])
    recent_high = new_high.rolling(10).max().fillna(0).astype(bool)
    d["sig_b"] = ((d["ma20"] > d["ma60"]) & (d["ma20"] > d["ma20"].shift(5)) & recent_high
                  & (d["low"] <= d["ma20"] * 1.01) & (d["close"] > d["ma20"]) & ~new_high)
    # 空方訊號（上面兩個的鏡像）：跌破前 20 日低＋放量＋在 60 日線下；反彈到 20 日線附近收不過去
    d["ll"] = d["low"].shift(1).rolling(p.breakout_n).min()
    new_low = d["close"] < d["ll"]
    d["sig_a_s"] = new_low & (d["vr"] >= p.vol_ratio) & (d["close"] < d["ma60"])
    recent_low = new_low.rolling(10).max().fillna(0).astype(bool)
    d["sig_b_s"] = ((d["ma20"] < d["ma60"]) & (d["ma20"] < d["ma20"].shift(5)) & recent_low
                    & (d["high"] >= d["ma20"] * 0.99) & (d["close"] < d["ma20"]) & ~new_low)
    return d


def market_ok(index_df: pd.DataFrame) -> pd.Series:
    c = index_df["close"]
    return (c > sma(c, 60)) & (sma(c, 20) > sma(c, 60))


def market_ok_short(index_df: pd.DataFrame) -> pd.Series:
    """大盤空頭（多頭濾網的鏡像）：加權收盤 < 60 日均線，且 20 日均線 < 60 日均線 → 才開新的空單。"""
    c = index_df["close"]
    return (c < sma(c, 60)) & (sma(c, 20) < sma(c, 60))


def _flat_bar(row, prev_close: float, sign: int) -> bool:
    """日 K 近似的『一字鎖死』：開＝高＝低（沒有成交空間）而且相對前一天收盤漲／跌 ≥ 9.4%。sign＝1 漲停、-1 跌停。"""
    try:
        hi, lo = float(row["high"]), float(row["low"])
        pc = float(prev_close)
    except (TypeError, ValueError):
        return False
    if not pc or math.isnan(pc) or math.isnan(hi) or math.isnan(lo) or hi - lo > 1e-9 * max(hi, 1.0):
        return False
    return sign * (hi / pc - 1) >= 0.094


def locked_up(row, prev_close: float) -> bool:
    """漲停鎖死：放空的人這天回補不到。"""
    return _flat_bar(row, prev_close, 1)


def locked_down(row, prev_close: float) -> bool:
    """跌停鎖死：這天放不到空。"""
    return _flat_bar(row, prev_close, -1)


def size(equity: float, entry: float, stop: float, info: dict, p: Params, rate: float | None = None,
         reserved: float = 0.0, side: int = 1, max_notional: float = 0.0) -> tuple[str, int, int]:
    """回傳（契約, 每口股數, 口數）。先試小型股期，再試一般股期；算不出 1 口就不做。

    口數同時受兩個限制：風險（停損虧損 ≤ 權益 2%）、準備金（每口 3 倍原始保證金，加上已持倉的準備金 ≤ 權益）。
    side＝-1（放空）：停損在進場價上方，每股風險＝停損 − 進場價。
    max_notional＞0：容量上限，部位名目金額（價格 × 每口股數 × 口數）不得超過這個值（流動性差的股票不要一次放太多）。
    """
    risk = equity * p.risk_pct
    dist = (entry - stop) * side
    rate = p.margin_rate if rate is None else rate
    room = equity - reserved
    for key, mult in (("mini", MINI), ("std", STD)):
        c = info.get(key)
        if not c or dist <= 0:
            continue
        qty = int(risk // (dist * mult))
        per = entry * mult * rate * p.margin_mult
        if qty < 1 and p.one_lot_risk and dist * mult <= equity * p.one_lot_risk:
            qty = 1
        if per > 0:
            qty = min(qty, int(room // per))
        if max_notional > 0 and entry * mult > 0:
            qty = min(qty, int(max_notional // (entry * mult)))
        if qty >= 1:
            return c, mult, qty
    return "", 0, 0


def reserve(entry: float, mult: int, qty: int, rate: float, p: Params) -> float:
    """這筆持倉要準備的資金：原始保證金 × 3。"""
    return entry * mult * qty * rate * p.margin_mult


def cost(price: float, mult: int, qty: int, fee: float | None = None, tax: float | None = None,
         slip: float | None = None) -> float:
    """一次成交（進場或出場各算一次）的交易成本：每口手續費 ＋ 契約價值 ×（期交稅 ＋ 滑價）。
    fee／tax／slip 不給就用上面的回測預設（FEE、TAX、SLIP）；模擬帳（trade/paper.py）帶自己的設定。"""
    f = FEE if fee is None else fee
    t = TAX if tax is None else tax
    s = SLIP if slip is None else slip
    return qty * (f + price * mult * (t + s))


def pcost(p: Params, price: float, mult: int, qty: int) -> float:
    """依這組參數的成本設定（Params.fee／tax／slip，沒給＝回測預設）算一次成交的成本。引擎裡每一處成本都走這裡，
    模擬帳（trade/paper.py、trade/strong.py）用自己的手續費、期交稅、滑價時，和回測才能逐筆對得上。"""
    return cost(price, mult, qty, p.fee, p.tax, p.slip)


def slots_full(open_t: list[Trade], setup: str, p: Params) -> bool:
    """這個訊號現在有沒有位置（True＝沒位置，不進）。
    空方有專用名額（short_slots）就只和空方比，不佔也不被多方占；否則所有持倉共用 max_pos（空方有專用名額時，多方只算多單）。
    額外訊號（領先、補漲…）有專用名額（extra_slots）時，額外訊號和突破／拉回／跌破／反彈各算各的。"""
    base_setups = BASE_SETUPS + SHORT_SETUPS
    n_short = sum(t.side < 0 for t in open_t)
    if setup in SHORT_SETUPS and p.short_slots:
        return n_short >= p.short_slots
    n_pool = len(open_t) - (n_short if p.short_slots else 0)
    if p.extra_slots:
        n_extra = sum(t.setup not in base_setups for t in open_t)
        return (n_extra >= p.extra_slots) if setup not in base_setups else (n_pool - n_extra >= p.max_pos)
    return n_pool >= p.max_pos


def _short_day(t: Trade, row, p: Params, prev_close: float) -> tuple[float | None, str]:
    """空方一天的出場判斷（多方 run() 裡那一段的鏡像），回傳（出場價, 原因）；沒出場回（None, ""）。

    順序：漲停鎖死（回補不到）→ 開盤回補前一天收盤觸發的出場 → 盤中停損（跳空漲過停損價就用開盤價）
    → 跌到 +2R 先回補一半、停損移到成本 → 收盤站回均線／時間停損（隔天開盤回補）。
    漲停鎖死那天整天成交不了：已排好的出場順延；鎖死價碰到停損價，停損單排著、等下一個能成交的開盤補（用開盤價，不管開在停損價上下）；
    收盤的判斷（站回均線、時間停損）照做，一樣下一個能成交的開盤補。
    """
    if p.short_lock and locked_up(row, prev_close):
        t.locked_days += 1
        if not t.exit_next:
            if row["high"] >= t.stop:
                t.exit_next = "保本出場" if t.half_done else "停損"
            elif t.days >= p.ma_exit_from and row["close"] > row[p.exit_ma]:
                t.exit_next = "站回均線"
            elif t.days >= p.time_stop and not t.half_done and row["close"] > t.entry - t.r0:
                t.exit_next = "時間停損"
        return None, ""
    if t.exit_next:
        return float(row["open"]), t.exit_next
    if row["high"] >= t.stop:
        return max(float(row["open"]), t.stop), ("保本出場" if t.half_done else "停損")
    goal = t.entry - p.take_r * t.r0
    if not t.half_done and row["low"] <= goal:
        target = min(float(row["open"]), goal)
        half = t.qty // 2
        if half >= 1:
            t.realized += (t.entry - target) * t.mult * half - pcost(p, target, t.mult, half)
            t.qty -= half
        t.half_done, t.stop = True, t.entry
    if t.days >= p.ma_exit_from and row["close"] > row[p.exit_ma]:
        t.exit_next = "站回均線"
    elif t.days >= p.time_stop and not t.half_done and row["close"] > t.entry - t.r0:
        t.exit_next = "時間停損"
    return None, ""


def run(data: dict[str, pd.DataFrame], futures: dict[str, dict], index_df: pd.DataFrame,
        p: Params | None = None, rates: dict[str, float] | None = None,
        extra: dict | None = None) -> dict:
    """extra：額外的進場訊號 {訊號日: [(分數, 代號, 型態名稱)]}，訊號日收盤產生、隔天開盤進場（和突破／拉回同一套出場與部位規則）。"""
    p = p or Params()
    rates = rates or {}
    extra = extra or {}
    if p.shorts and (p.pyramid or p.intraday):
        raise ValueError("做空目前只支援收盤訊號、隔天開盤進場的一般模式（不支援加減碼 pyramid、盤中突破 intraday）")
    if p.strong and (p.pyramid or p.intraday or p.shorts):
        raise ValueError("強勢股模式只做多，不能和加減碼 pyramid、盤中突破 intraday、做空 shorts 一起用")
    prepped = {c: prepare(df, p) for c, df in data.items() if len(df) > 80}
    mkt = market_ok(index_df)
    mkt_s = market_ok_short(index_df) if p.shorts else None
    mkt_bear = mkt_s if mkt_s is not None else (market_ok_short(index_df) if (p.ctx or p.bear_block) else None)   # 標示進場背景的大盤階段、bear_block 判斷空頭
    prevc = {c: d["close"].shift(1) for c, d in prepped.items()} if (p.shorts or p.long_lock or p.ctx) else {}   # 漲停／跌停鎖死判斷要前一天收盤
    ic = index_df["close"]
    mkt_strong = (ic > sma(ic, 20)) & (sma(ic, 20) > sma(ic, 20).shift(10))
    idx_ret20 = ic / ic.shift(20) - 1
    rs_rank = pd.DataFrame({c: d["ret120"] for c, d in prepped.items()}).rank(axis=1, pct=True)

    def liquid(code: str, day) -> bool:
        """流動性濾網：訊號日 20 日平均成交值 ≥ min_value（算不出來＝不做）。min_value＝0 一律放行。"""
        if not p.min_value:
            return True
        v = prepped[code]["val20"].get(day, np.nan)
        return bool(v >= p.min_value)

    def strong_rel(code: str, row, day) -> bool:
        """這檔夠不夠「相對強勢」：多頭排列（rs_trend 打開時）、近 120 日漲幅百分位 ≥ rs_min、近 20 日漲幅比加權指數多 rel_min。
        大盤不是多頭時（bear_long）一定要過；rs_all 打開時多頭也要過。"""
        if p.rs_trend and not (row["close"] > row["ma20"] > row["ma60"]):
            return False
        rs = rs_rank[code].get(day, np.nan)
        rel = row["ret20"] - idx_ret20.get(day, np.nan)
        return bool(rs >= p.rs_min and rel >= p.rel_min)

    def regime_at(day) -> str:
        return "多頭" if bool(mkt.get(day, False)) else ("空頭" if mkt_bear is not None and bool(mkt_bear.get(day, False)) else "盤整")
    dates = sorted(set().union(*[set(d.index) for d in prepped.values()]) & set(mkt.index))
    equity = p.capital
    open_t: list[Trade] = []
    closed: list[Trade] = []
    curve = []
    shifted = {c: d.shift(1) for c, d in prepped.items()} if p.intraday else {}
    rs_prev = rs_rank.shift(1)
    idx_ret20_prev = idx_ret20.shift(1)
    pending: list[tuple] = []  # 隔天開盤要進場的（代號, 型態）；盤中進場多一個成交價
    for i, day in enumerate(dates):
        # 1) 開盤進場（盤中突破模式：再加上今天碰到前 20 日高的）
        todo = list(pending)
        if p.intraday and i > 0 and bool(mkt.get(dates[i - 1], False)):
            hits = []
            for code, d in prepped.items():
                if day not in d.index:
                    continue
                row, pv = d.loc[day], shifted[code].loc[day]
                hh = row["hh"]
                if math.isnan(hh) or row["high"] <= hh or math.isnan(pv["atr"]) or not pv["close"] > pv["ma60"]:
                    continue
                rs = float(rs_prev[code].get(day, 0) or 0)
                if rs < p.intraday_min_rs:
                    continue
                px = max(float(row["open"]), float(hh))
                if px <= hh * 1.03:  # 開盤就跳空高過突破價 3% 以上不追
                    hits.append((rs, code, "盤中突破", px))
            todo += [(c, s, px) for _, c, s, px in sorted(hits, reverse=True)]
        for item in todo:
            code, setup, *fill = item
            if any(t.code == code for t in open_t):
                continue
            side = -1 if setup in SHORT_SETUPS else 1
            if slots_full(open_t, setup, p):
                continue
            d = prepped[code]
            if day not in d.index:
                continue
            row = d.loc[day]
            entry = float(fill[0]) if fill else float(row["open"])
            a = float(d["atr"].shift(1).get(day, np.nan))
            if not entry or math.isnan(a):
                continue
            if side < 0 and p.short_lock and locked_down(row, prevc[code].get(day, np.nan)):
                continue  # 一開盤就跌停鎖死，放不到空
            if side > 0 and p.long_lock and locked_up(row, prevc[code].get(day, np.nan)):
                continue  # 一開盤就漲停鎖死，買不到
            stop = entry - side * p.atr_mult * a
            used = sum(reserve(t.entry, t.mult, t.qty, rates.get(t.code, p.margin_rate), p) for t in open_t)
            prev = d.shift(1).loc[day]
            feat = {k: bool(prev[k]) for k in ("f_hi", "f_200", "f_vcp", "f_vol2", "f_tight")}
            feat["f_rs"] = bool(rs_rank[code].shift(1).get(day, 0) >= 0.8)
            feat["f_mkt"] = bool(mkt_strong.shift(1).get(day, False))
            if p.min_score and sum(feat[k] for k in QUALITY) < p.min_score:
                continue
            pp = Params(**{**p.__dict__, "risk_pct": p.trial_risk}) if p.pyramid else p
            if p.tier_risk:
                score = sum(feat[k] for k in QUALITY)
                pp = Params(**{**pp.__dict__, "risk_pct": p.tier_risk[min(score, len(p.tier_risk) - 1)]})
            if p.one_lot_risk:
                ok = sum(feat[k] for k in QUALITY) >= p.one_lot_min_score
                pp = Params(**{**pp.__dict__, "one_lot_risk": p.one_lot_risk if ok else 0.0})
            cap = 0.0
            if p.cap_value_pct:   # 容量上限：名目金額 ≤ 20 日均成交值 × 比例；算不出均成交值就當作沒有容量（不做）
                v20 = float(prev["val20"])
                cap = p.cap_value_pct * v20 if v20 == v20 else 1e-9
            contract, mult, qty = size(equity, entry, stop, futures.get(code, {}), pp,
                                       rates.get(code, p.margin_rate), used, side, cap)
            if not qty:
                continue
            q_full, unit = qty, qty   # q_full＝照風險算出的滿額口數；強勢股分批進場時，第一批只下一部分，其餘等補碼條件
            if p.strong and p.scale and q_full >= 2:
                qty = max(1, int(q_full * p.init_frac))
                unit = max(1, int(round(q_full * p.add_frac)))
            entry_cost = pcost(p, entry, mult, qty)  # 記在這筆的損益裡，出場時一起結算
            t_new = Trade(code, setup, contract, mult, qty, str(day.date()), entry, stop,
                          realized=-entry_cost, r0=(entry - stop) * side, qty0=q_full, unit=unit, base=entry, feat=feat,
                          side=side, bought=qty, peak=entry)
            if p.ctx:   # 進場背景（訊號日收盤時已知的東西＋開盤跳空），只用來事後分析
                pc = float(prev["close"])
                t_new.ctx = {"regime": regime_at(dates[i - 1] if i > 0 else day),
                             "val20": float(prev["val20"]) / 1e8, "rs": float(rs_prev[code].get(day, np.nan)),
                             "ret20": float(prev["ret20"]), "rel20": float(prev["ret20"] - idx_ret20_prev.get(day, np.nan)),
                             "vr": float(prev["vr"]), "ext20": float(pc / prev["ma20"] - 1), "gap": float(entry / pc - 1),
                             "atr_pct": float(a / pc), "trend": bool(pc > prev["ma20"] > prev["ma60"]),
                             "locked": bool(locked_up(row, prevc[code].get(day, np.nan)))}
            open_t.append(t_new)
        pending = []
        # 2) 出場：開盤執行前一天收盤觸發的出場 → 盤中停損 → +2R 先出一半 → 收盤檢查均線、時間停損
        for t in list(open_t):
            d = prepped[t.code]
            if day not in d.index:
                continue
            row = d.loc[day]
            t.days += 1
            px, reason = None, ""
            if p.pyramid:
                px, reason = _pyramid_day(t, row, p, rates, open_t, equity)
            elif p.strong:
                px, reason = _strong_day(t, row, p, rates, open_t, equity)
            elif t.side < 0:
                px, reason = _short_day(t, row, p, prevc[t.code].get(day, np.nan))
            elif t.exit_next:
                px, reason = float(row["open"]), t.exit_next
            elif row["low"] <= t.stop:
                px, reason = min(float(row["open"]), t.stop), ("保本出場" if t.half_done else "停損")
            else:
                if not t.half_done and row["high"] >= t.entry + p.take_r * t.r0:
                    target = max(float(row["open"]), t.entry + p.take_r * t.r0)
                    half = t.qty // 2
                    if half >= 1:
                        t.realized += (target - t.entry) * t.mult * half - pcost(p, target, t.mult, half)
                        t.qty -= half
                    t.half_done, t.stop = True, t.entry
                if t.days >= p.ma_exit_from and row["close"] < row[p.exit_ma]:
                    t.exit_next = "跌破均線"
                elif t.days >= p.time_stop and not t.half_done and row["close"] < t.entry + t.r0:
                    t.exit_next = "時間停損"
            if px is not None:
                t.pnl = t.realized + t.side * (px - t.entry) * t.mult * t.qty - pcost(p, px, t.mult, t.qty)
                t.r = t.pnl / (t.r0 * t.mult * t.qty0) if t.r0 > 0 else 0
                t.exit, t.reason, t.exit_date = px, reason, str(day.date())
                equity += t.pnl
                open_t.remove(t)
                closed.append(t)
        # 3) 收盤找訊號（大盤多頭才開新的多單；大盤空頭且開了做空才開新的空單）
        long_ok = p.longs and bool(mkt.get(day, False))
        bear_day = mkt_bear is not None and bool(mkt_bear.get(day, False))
        bear_ok = p.longs and p.bear_long and not long_ok and not (p.bear_block and bear_day)   # 大盤不是多頭（空頭／盤整）：只收「相對強勢」的多單（bear_block：空頭不收）
        short_ok = p.shorts and bool(mkt_s.get(day, False))
        extra_ok = long_ok or (p.extra_any and bool(extra.get(day)))     # 額外訊號：預設只有大盤多頭才收；extra_any＝任何大盤階段
        if long_ok or short_ok or bear_ok or extra_ok:
            cands = []
            for code, d in prepped.items():
                if day in d.index:
                    row = d.loc[day]
                    if not liquid(code, day):
                        continue
                    take_long = ((long_ok and (not p.rs_all or strong_rel(code, row, day)))
                                 or (bear_ok and strong_rel(code, row, day)))
                    if take_long:
                        score = float(row["vr"])
                        if p.rank_by == "rs":
                            rsv = rs_rank[code].get(day, np.nan)
                            score = 0.0 if rsv != rsv else float(rsv)
                        if row["sig_a"] and "突破" in p.setups and (not p.trend_filter or row["ma20"] > row["ma60"]):
                            cands.append((score, code, "突破"))
                        elif row["sig_b"] and "拉回" in p.setups:
                            cands.append((score * 0.5, code, "拉回"))
                    if short_ok:
                        if row["sig_a_s"] and "突破" in p.setups:
                            cands.append((float(row["vr"]), code, "跌破"))
                        elif row["sig_b_s"] and "拉回" in p.setups:
                            cands.append((float(row["vr"]) * 0.5, code, "反彈"))
            base = [(c, s) for _, c, s in sorted(cands, reverse=True)]
            more = [(c, s) for _, c, s in sorted((x for x in extra.get(day, []) if x[1] in prepped and liquid(x[1], day)), reverse=True)] if extra_ok else []
            if p.extra_slots:  # 兩邊各自取前幾名（同一檔以突破／拉回為主）
                base = base[:p.max_pos * 2]
                taken = {c for c, _ in base}
                more = [(c, s) for c, s in more if c not in taken][:p.extra_slots * 2]
                merged = base + more
            else:
                merged = (more + base) if p.extra_first else (base + more)
            seen_codes: set[str] = set()
            pending = []
            for c, s in merged:  # 同一檔只留排最前面的那個型態
                if c not in seen_codes:
                    seen_codes.add(c)
                    pending.append((c, s))
            if not p.extra_slots:
                pending = pending[:p.max_pos * 2]
        mtm = sum(t.side * (float(prepped[t.code]["close"].get(day, t.entry)) - t.entry) * t.mult * t.qty + t.realized
                  for t in open_t)
        curve.append((day, equity + mtm))
    return summarize(closed, curve, p, mkt, mkt_s)


def run_daytrade(data: dict[str, pd.DataFrame], futures: dict[str, dict], index_df: pd.DataFrame,
                 p: Params | None = None, rates: dict[str, float] | None = None, hold_locked: bool = True,
                 min_quality: int = 0, stop_atr: float = 1.0) -> dict:
    """當沖版（日 K 近似）：盤中突破前 20 日高就進場，收盤全出；收盤漲停鎖住（近似：漲幅 ≥ 9.5% 且收在最高附近）才留倉，隔天開盤出。

    近似與限制：只有日 K，看不到盤中順序，同一天碰到停損就當作先停損；成交價假設在突破價（跳空就用開盤價，開盤高過突破價 3% 以上不追）；
    不用當天的量（盤中看不到全天量），改用前一天的條件（品質分數、站上 60 日線、大盤多頭）。當沖只準備 1 倍原始保證金。
    """
    p = p or Params()
    rates = rates or {}
    pp = Params(**{**p.__dict__, "margin_mult": 1.0})
    prepped = {c: prepare(df, p) for c, df in data.items() if len(df) > 80}
    prev = {c: d.shift(1) for c, d in prepped.items()}
    mkt = market_ok(index_df).shift(1)
    ic = index_df["close"]
    mkt_strong = ((ic > sma(ic, 20)) & (sma(ic, 20) > sma(ic, 20).shift(10))).shift(1)
    rs_rank = pd.DataFrame({c: d["ret120"] for c, d in prepped.items()}).rank(axis=1, pct=True).shift(1)
    dates = sorted(set().union(*[set(d.index) for d in prepped.values()]) & set(index_df.index))
    equity = p.capital
    held: list[Trade] = []
    closed: list[Trade] = []
    curve = []

    def settle(t: Trade, px: float, day, reason: str):
        nonlocal equity
        t.pnl = t.realized + (px - t.entry) * t.mult * t.qty - pcost(p, px, t.mult, t.qty)
        t.r = t.pnl / (t.r0 * t.mult * t.qty0) if t.r0 > 0 else 0
        t.exit, t.reason, t.exit_date = px, reason, str(day.date())
        equity += t.pnl
        closed.append(t)

    for day in dates:
        for t in list(held):  # 昨天留倉的，今天開盤出
            d = prepped[t.code]
            if day in d.index:
                t.days += 1
                settle(t, float(d.loc[day, "open"]), day, "漲停鎖住留倉，隔天開盤出")
                held.remove(t)
        if not bool(mkt.get(day, False)):
            curve.append((day, equity))
            continue
        cands = []
        for code, d in prepped.items():
            if day not in d.index:
                continue
            row, pv = d.loc[day], prev[code].loc[day]
            hh = float(row["hh"]) if not math.isnan(row["hh"]) else None
            if hh is None or math.isnan(pv["atr"]) or not pv["close"] > pv["ma60"] or row["high"] <= hh:
                continue
            entry = max(float(row["open"]), hh)
            if entry > hh * 1.03:
                continue
            feat = {"f_hi": bool(pv["f_hi"]), "f_200": bool(pv["f_200"]),
                    "f_rs": bool(rs_rank[code].get(day, 0) >= 0.8), "f_mkt": bool(mkt_strong.get(day, False))}
            q = sum(feat.values())
            if q < min_quality:
                continue
            cands.append((float(rs_rank[code].get(day, 0) or 0), q, code, entry, feat))
        for _, q, code, entry, feat in sorted(cands, reverse=True)[:p.max_pos]:
            d, row = prepped[code], prepped[code].loc[day]
            stop = entry - stop_atr * float(prev[code].loc[day, "atr"])
            contract, mult, qty = size(equity, entry, stop, futures.get(code, {}), pp, rates.get(code, p.margin_rate), 0.0)
            if not qty:
                continue
            t = Trade(code, "當沖突破", contract, mult, qty, str(day.date()), entry, stop,
                      realized=-pcost(p, entry, mult, qty), r0=entry - stop, qty0=qty, unit=qty, base=entry, feat=feat)
            if row["low"] <= stop:
                settle(t, stop, day, "當沖停損")
                continue
            pc = float(prev[code].loc[day, "close"])
            locked = row["close"] >= pc * 1.095 and row["close"] >= row["high"] * 0.995
            if locked and hold_locked:
                held.append(t)
            else:
                settle(t, float(row["close"]), day, "當沖收盤出")
        mtm = sum((float(prepped[t.code]["close"].get(day, t.entry)) - t.entry) * t.mult * t.qty + t.realized for t in held)
        curve.append((day, equity + mtm))
    return summarize(closed, curve, p, market_ok(index_df))


def _pyramid_day(t: Trade, row, p: Params, rates: dict, open_t: list, equity: float) -> tuple:
    """加減碼模式的一天：開盤先執行前一天的減碼／出場 → 盤中停損 → 加碼 → 收盤檢查均線。回傳（出場價, 原因）。"""
    if t.exit_next:
        return float(row["open"]), t.exit_next
    if t.reduce_next and t.qty >= 2:
        half = t.qty // 2
        px = float(row["open"])
        t.realized += (px - t.entry) * t.mult * half - pcost(p, px, t.mult, half)
        t.qty -= half
        t.reduced, t.reduce_next = True, False
    if row["low"] <= t.stop:
        return min(float(row["open"]), t.stop), ("停損" if t.adds == 0 else "加碼後停損")
    for k, lvl in enumerate(p.add_levels, start=1):
        if t.adds >= k or t.reduced:
            continue
        price = t.base + lvl * t.r0
        if row["high"] < price:
            break
        fill = max(float(row["open"]), price)
        rate = rates.get(t.code, p.margin_rate)
        used = sum(reserve(x.entry, x.mult, x.qty, rates.get(x.code, p.margin_rate), p) for x in open_t)
        add = min(t.unit, int((equity - used) // max(1e-9, fill * t.mult * rate * p.margin_mult)))
        if add < 1:
            break
        t.entry = (t.entry * t.qty + fill * add) / (t.qty + add)
        t.qty += add
        t.qty0 += add
        t.realized -= pcost(p, fill, t.mult, add)
        t.adds = k
        t.stop = max(t.stop, t.base + p.add_stops[min(k, len(p.add_stops)) - 1] * t.r0)
    if t.days > 1 and row["close"] < row[p.exit_ma]:
        t.exit_next = "跌破20日線"
    elif p.reduce_ma and t.days > 1 and not t.reduced and t.adds >= 1 and row["close"] < row[p.reduce_ma]:
        t.reduce_next = True
    elif t.days >= p.time_stop and t.adds == 0 and row["close"] < t.base + t.r0:
        t.exit_next = "時間停損"
    return None, ""


def _strong_add(t: Trade, fill: float, p: Params, rates: dict, open_t: list, equity: float, rec: list | None = None) -> bool:
    """強勢股模式補一批：口數＝每批口數，但不超過計劃的滿額口數（t.qty0）、也不超過準備金還剩的額度。
    補得到才更新均價、成本、加碼次數，並把停損拉到 試單價 + add_stops[第幾次補]×R（只往上）。回傳有沒有補。
    成交價在新停損以下就不補（補了馬上被停損，等於攤平；拉回加碼遇到跳空下殺會碰到）。
    rec 有給（模擬帳記帳用）：補成功時加一筆 ("add", 成交價, 口數)；回測不給，行為不變。"""
    new_stop = t.base + p.add_stops[min(t.adds + 1, len(p.add_stops)) - 1] * t.r0
    if fill <= new_stop:
        return False
    rate = rates.get(t.code, p.margin_rate)
    used = sum(reserve(x.entry, x.mult, x.qty, rates.get(x.code, p.margin_rate), p) for x in open_t)
    room = int((equity - used) // max(1e-9, fill * t.mult * rate * p.margin_mult))
    add = min(t.unit, t.qty0 - t.bought, room)
    if add < 1:
        return False
    t.entry = (t.entry * t.qty + fill * add) / (t.qty + add)
    t.qty += add
    t.bought += add
    t.realized -= pcost(p, fill, t.mult, add)
    t.adds += 1
    t.stop = max(t.stop, new_stop)
    if rec is not None:
        rec.append(("add", fill, add))
    return True


def _strong_day(t: Trade, row, p: Params, rates: dict, open_t: list, equity: float,
                rec: list | None = None) -> tuple[float | None, str]:
    """強勢股模式（只做多）的一天，回傳（出場價, 原因）；沒出場回（None, ""）。
    順序：開盤先執行前一天收盤觸發的出場 → 前一天確認的拉回加碼（用開盤價補）→ 盤中停損（跳空跌破用開盤價）
    → 突破加碼（盤中觸價，成交價 max(開盤, 觸價)）→ 漲到 +take_r 先賣一半（half_out 才有）→ 更新最高價與移動停損
    → 收盤檢查：拉回加碼條件（隔天開盤補）、跌破均線（隔天開盤出）、時間停損。
    不分批（scale＝""）、half_out、不移動停損時，和一般模式逐筆相同（回測有對照測試）；差別只在分批、不賣一半、移動停損這三個選項。
    同一天同時碰到停損和補碼價位：先算停損（日 K 看不到先後，保守）。
    rec 有給（模擬帳記帳用）：當天補碼、先賣一半各加一筆 ("add", 成交價, 口數)、("half", 成交價, 賣出口數；1 口不分批＝0)，順序就是發生順序；回測不給，行為不變。"""
    if t.exit_next:
        return float(row["open"]), t.exit_next
    if t.add_next:
        t.add_next = False
        if not t.half_done and float(row["open"]) > t.stop:       # 開盤已經跳空跌破停損：不補，等下面的停損出場
            _strong_add(t, float(row["open"]), p, rates, open_t, equity, rec)
    if row["low"] <= t.stop:
        return min(float(row["open"]), t.stop), ("保本出場" if t.half_done else ("停損" if t.stop < t.base else "移動停損"))
    if p.scale == "breakout" and not t.half_done:
        while t.adds < p.max_adds and t.bought < t.qty0:
            price = t.base + (t.adds + 1) * p.add_r * t.r0
            if row["high"] < price or not _strong_add(t, max(float(row["open"]), price), p, rates, open_t, equity, rec):
                break
    if p.half_out and not t.half_done and row["high"] >= t.base + p.take_r * t.r0:
        target = max(float(row["open"]), t.base + p.take_r * t.r0)
        half = t.qty // 2
        if half >= 1:
            t.realized += (target - t.entry) * t.mult * half - pcost(p, target, t.mult, half)
            t.qty -= half
        t.half_done, t.stop = True, max(t.stop, t.entry)
        if rec is not None:
            rec.append(("half", target, half if half >= 1 else 0))
    t.peak = max(t.peak, float(row["high"]))
    if p.trail_atr and row["atr"] == row["atr"]:
        t.stop = max(t.stop, t.peak - p.trail_atr * float(row["atr"]))
    if (p.scale == "pullback" and not t.half_done and t.adds < p.max_adds and t.bought < t.qty0
            and t.peak - t.base >= p.pb_min_r * t.r0
            and row["low"] <= row[p.pb_ma] * 1.01 and row["close"] > row[p.pb_ma]):
        t.add_next = True
    if t.days >= p.ma_exit_from and row["close"] < row[p.exit_ma]:
        t.exit_next, t.add_next = "跌破均線", False
    elif t.days >= p.time_stop and not t.half_done and t.adds == 0 and row["close"] < t.base + t.r0:
        t.exit_next, t.add_next = "時間停損", False
    return None, ""


def summarize(closed: list[Trade], curve: list, p: Params, mkt: pd.Series, mkt_s: pd.Series | None = None) -> dict:
    eq = pd.Series([v for _, v in curve], index=[d for d, _ in curve])
    dd = (eq / eq.cummax() - 1).min() if len(eq) else 0
    wins = [t for t in closed if t.pnl > 0]
    by_setup = {}
    for s in dict.fromkeys(["突破", "拉回"] + sorted({t.setup for t in closed})):
        ts = [t for t in closed if t.setup == s]
        if ts:
            by_setup[s] = {"筆數": len(ts), "勝率": round(sum(t.pnl > 0 for t in ts) / len(ts) * 100, 1),
                           "平均R": round(float(np.mean([t.r for t in ts])), 2),
                           "總損益": round(sum(t.pnl for t in ts))}
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 0.1) if len(eq) else 1
    double = next((d for d, v in eq.items() if v >= p.capital * 2), None)
    return {
        "期間": f"{eq.index[0].date()} ~ {eq.index[-1].date()}" if len(eq) else "",
        "起始資金": p.capital, "期末權益": round(float(eq.iloc[-1])) if len(eq) else p.capital,
        "報酬率%": round((float(eq.iloc[-1]) / p.capital - 1) * 100, 1) if len(eq) else 0,
        "年化%": round(((float(eq.iloc[-1]) / p.capital) ** (1 / years) - 1) * 100, 1) if len(eq) else 0,
        "最大回撤%": round(float(dd) * 100, 1),
        "交易筆數": len(closed), "勝率%": round(len(wins) / len(closed) * 100, 1) if closed else 0,
        "平均R": round(float(np.mean([t.r for t in closed])), 2) if closed else 0,
        "平均持有天數": round(float(np.mean([t.days for t in closed])), 1) if closed else 0,
        "翻倍日期": str(double.date()) if double is not None else "未翻倍",
        "大盤多頭天數比例%": round(float(mkt.reindex(eq.index).fillna(False).mean()) * 100, 1) if len(eq) else 0,
        **({"大盤空頭天數比例%": round(float(mkt_s.reindex(eq.index).fillna(False).mean()) * 100, 1) if len(eq) else 0}
           if mkt_s is not None else {}),
        "各型態": by_setup,
        "出場原因": pd.Series([t.reason for t in closed]).value_counts().to_dict() if closed else {},
        "trades": [t.__dict__ for t in closed],
        "curve": [(str(d.date()), round(v)) for d, v in curve],
    }


def save(result: dict, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
