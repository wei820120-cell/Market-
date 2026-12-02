"""XQ 策略雷達的 XS 腳本（tools/xq_xs/）。XS 在這裡跑不起來，只做幾項不用 XQ 就能檢查的事：
括號與 begin/end 成對、程式碼（不含註解與字串）裡沒有全形字元、input 預設值和選股組的門檻一致、一定有 ret = 1。
"""
from __future__ import annotations

import re
from pathlib import Path

from market_intel.analysis import picks

XS_DIR = Path(__file__).resolve().parent.parent / "tools" / "xq_xs"
FILES = ["picks_radar.xs", "picks_radar_min.xs"]


def read(name: str) -> str:
    return (XS_DIR / name).read_text(encoding="utf-8")


def code_only(text: str) -> str:
    """去掉 // 註解與雙引號字串，只留程式碼。"""
    out = []
    for line in text.splitlines():
        line = re.sub(r'"[^"]*"', '""', line)
        line = line.split("//", 1)[0]
        out.append(line)
    return "\n".join(out)


def inputs(text: str) -> dict[str, float]:
    return {m.group(1): float(m.group(2)) for m in re.finditer(r'^input:\s*(\w+)\(\s*([\d.]+)\s*,', text, re.M)}


def test_scripts_exist_and_end_with_a_ret():
    for f in FILES:
        t = read(f)
        assert re.search(r"then\s+ret\s*=\s*1;", code_only(t)), f


def test_code_has_no_fullwidth_characters_outside_comments_and_strings():
    for f in FILES:
        bad = [ch for ch in code_only(read(f)) if ord(ch) > 127]
        assert not bad, (f, bad[:5])


def test_parentheses_and_blocks_are_balanced_and_statements_end_with_semicolons():
    for f in FILES:
        code = code_only(read(f))
        assert code.count("(") == code.count(")"), f
        assert code.count("[") == code.count("]"), f
        assert len(re.findall(r"\bbegin\b", code, re.I)) == len(re.findall(r"\bend\b", code, re.I)), f
        for line in code.splitlines():
            s = line.strip()
            if s:
                assert s.endswith(";"), (f, s)


def test_main_script_defaults_match_the_picks_rules():
    d = inputs(read("picks_radar.xs"))
    assert d["PctMin"] == picks.STRONG_PCT                       # 強勢保留名額的漲幅門檻
    assert d["PaceMin"] == picks.CONFIRM_RATIO                   # 量能達標（盤中名單的 min_ratio 也是 1.5）
    assert d["LimitPct"] == picks.GROUP_BOOST["lock_pct"]        # 視為漲停
    assert d["BaseDays"] == 5                                    # 盤後的量比用前 5 日均額


def test_main_script_uses_the_documented_fields_and_the_daily_frequency():
    t = read("picks_radar.xs")
    for needle in ('GetField("估計量", "D")', 'GetField("收盤價", "D")[1]', 'GetField("成交量", "D")', 'GetField("漲停價", "D")',
                   "Average(GetField(", "settotalbar("):
        assert needle in t, needle
    mn = read("picks_radar_min.xs")
    assert "估計量" not in code_only(mn) and "漲停價" not in code_only(mn)     # 最小版不能依賴這兩個欄位


def test_every_input_is_used_in_the_main_script():
    t = read("picks_radar.xs")
    code = code_only(t)
    for name in inputs(t):
        assert len(re.findall(rf"\b{name}\b", code)) >= 2, name       # 宣告一次、至少用一次
