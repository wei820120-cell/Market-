"""流動性濾網（使用者 2026-12-31：模擬帳 B 放空了成交量很小的股票〔南紡、潤泰全〕，要避免）。

模擬帳 B、AI 判斷的決策包、強勢股交易員（trade/strong.py）共用同一組規則，設定在 config/settings.yaml 的 trade_liquidity：
  min_value_yi：訊號日前 20 日平均成交值（億元）低於這個數字的股票不做；0 或沒設定＝不限（舊行為）。

成交值＝收盤價 × 成交股數（現貨）的 20 日平均（trade/backtest.py 的 prepare() 算的 val20，不含訊號日隔天）。
股票期貨本身的成交量、未平倉量這裡看不到：期貨比現貨冷門，現貨成交值太低的標的期貨一定更難成交；
現貨成交值夠大，也不保證期貨好成交——這是下限，不是保證。算不出成交值（資料不足、沒有成交量）一律當作不夠，不做。
已經持有的部位不受影響（照原本的停損與出場規則走）；這個濾網只擋新的進場。
"""
from __future__ import annotations

import math

import pandas as pd

from .. import config

YI = 1e8


def min_value() -> float:
    """config trade_liquidity.min_value_yi（億）→ 元；沒設定、壞值、負數、無限大＝0＝不限。"""
    v = (config.settings().get("trade_liquidity") or {}).get("min_value_yi")
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x * YI if math.isfinite(x) and x > 0 else 0.0


def value_of(d: pd.DataFrame | None, day=None) -> float | None:
    """prepare() 之後的日 K 在 day（沒給＝最後一根）的 20 日平均成交值（元）；算不出來回 None。"""
    if d is None or "val20" not in d.columns or not len(d):
        return None
    try:
        v = float(d["val20"].iloc[-1] if day is None else d["val20"].get(day))
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def from_levels(lv: dict | None, price: float | None) -> float | None:
    """決策包的關卡（intraday.levels 的 avg_lots：20 日均量〔張〕）× 現價 × 1000 股；兩個都有才算得出來。"""
    if not lv or not lv.get("avg_lots") or not price:
        return None
    return float(lv["avg_lots"]) * 1000 * float(price)


def thin(val: float | None, floor: float | None = None) -> bool:
    """成交值低於下限（或算不出來）。下限 0＝不限，一律 False。floor 沒給就讀設定。"""
    floor = min_value() if floor is None else floor
    if not floor:
        return False
    return val is None or not val >= floor


def yi(val: float | None) -> str:
    return "不明" if val is None else f"{val / YI:.2f} 億"


def why(val: float | None, floor: float | None = None) -> str:
    """決策包／報告上的說明。"""
    floor = min_value() if floor is None else floor
    return f"流動性不足：20 日均成交值{'算不出來' if val is None else '約 ' + yi(val)}，低於下限 {floor / YI:g} 億（太冷門，進出會滑價，股票期貨更難成交）"
