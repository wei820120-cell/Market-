"""台股休市日行事曆（config/market_holidays.yaml）。

只回答一個問題：「這天證交所有沒有公告休市？」——有列＝休市（回原因）；沒列＝不知道（不是開市）。
颱風假等臨時休市沒辦法事先列，所以沒列的日子一律維持原本的判斷（看加權指數報價的日期、或排程 Claude 自己判斷）。
檔案不存在、壞掉都當成沒有行事曆（回空），不影響任何原本的行為。
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from ..utils import ROOT

log = logging.getLogger("market_intel.holidays")
PATH = ROOT / "config" / "market_holidays.yaml"
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def day_str(day) -> str:
    """字串（YYYY-MM-DD）、date、datetime、pandas Timestamp 都收，回 YYYY-MM-DD。"""
    if isinstance(day, str):
        return day[:10]
    return f"{day:%Y-%m-%d}"


def load(path: Path | None = None) -> dict[str, str]:
    """{"2026-12-25": "行憲紀念日", ...}。不是日期的鍵、不是週一到週五的日子（休市日表不用列週末）都略過並記警告。"""
    path = path or PATH
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        log.warning("休市日行事曆讀不到或格式壞了（當成沒有行事曆）：%s", e)
        return {}
    if not isinstance(raw, dict):
        log.warning("休市日行事曆要是『日期: 原因』的對照表（當成沒有行事曆）")
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        key = day_str(k) if isinstance(k, (date, datetime)) else str(k).strip()
        if not _DAY.fullmatch(key):
            log.warning("休市日行事曆：%r 不是 YYYY-MM-DD，略過", k)
            continue
        try:
            wd = datetime.strptime(key, "%Y-%m-%d").weekday()
        except ValueError:
            log.warning("休市日行事曆：%s 不是真的日期，略過", key)
            continue
        if wd >= 5:
            log.warning("休市日行事曆：%s 是週末，不用列，略過", key)
            continue
        out[key] = str(v).strip() if v is not None else "休市"
    return out


def closed(day, path: Path | None = None) -> str | None:
    """休市的原因（行事曆有列才有）；沒列回 None（＝不知道，不是開市）。"""
    return load(path).get(day_str(day))


def is_closed(day, path: Path | None = None) -> bool:
    return closed(day, path) is not None


def previous_trading_day(day, path: Path | None = None) -> str:
    """day 的前一個交易日（YYYY-MM-DD）：往前找第一個週一到週五、而且行事曆沒列休市的日子。
    只認行事曆有列的休市日；颱風假等臨時休市事先列不出來，那天會被當成交易日（多算一天，用在「資料至少要新到哪天」是偏嚴的方向）。"""
    cal = load(path)
    d = datetime.strptime(day_str(day), "%Y-%m-%d").date()
    for _ in range(40):
        d -= timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in cal:
            break
    return d.isoformat()
