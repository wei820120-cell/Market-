"""XQ 策略雷達的 XS 腳本（tools/xq_xs/）。XS 在這裡跑不起來，只做幾項不用 XQ 就能檢查的事：
括號與 begin/end 成對、程式碼（不含註解與字串）裡沒有全形字元、每行以分號結尾、input 預設值和選股組的門檻一致、一定有 ret = 1 與警示訊息。
"""
from __future__ import annotations

import re
from pathlib import Path

from market_intel import xq
from market_intel.analysis import picks

XS_DIR = Path(__file__).resolve().parent.parent / "tools" / "xq_xs"
TEST_XS, EARLY_XS, STRONG_XS, LIMIT_XS = "0_編譯測試.xs", "1_早期雷達.xs", "2_強勢雷達.xs", "3_漲停雷達.xs"
FILES = [TEST_XS, EARLY_XS, STRONG_XS, LIMIT_XS]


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


def test_scripts_exist_and_fire_a_ret_with_a_message():
    for f in FILES:
        code = code_only(read(f))
        assert re.search(r"\bret\s*=\s*1;", code), f
        assert re.search(r"\bretmsg\s*=\s*text\(", code, re.I), f         # 警示腳本不能用 OutputField，要看到數字只能靠 retmsg
        assert "outputfield" not in code.lower(), f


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


def test_defaults_match_the_picks_rules_and_the_three_radars_are_ordered():
    early, strong, lim = inputs(read(EARLY_XS)), inputs(read(STRONG_XS)), inputs(read(LIMIT_XS))
    assert strong["PctMin"] == picks.STRONG_PCT                  # 強勢保留名額的漲幅門檻
    assert strong["PaceMin"] == picks.CONFIRM_RATIO              # 量能達標（盤中名單的 min_ratio 也是 1.5）
    assert strong["BaseDays"] == early["BaseDays"] == 5          # 盤後的量比用前 5 日均額
    assert lim["LimitPct"] == picks.GROUP_BOOST["lock_pct"]      # 視為漲停
    assert early["PctMin"] < strong["PctMin"] and early["PaceMin"] < strong["PaceMin"]      # 早期雷達的門檻比強勢雷達低，才會先跳
    assert early["MinNowYi"] == strong["MinNowYi"] and early["MinEstYi"] == strong["MinEstYi"]


def test_scripts_use_the_documented_fields_and_the_daily_frequency():
    for f in (EARLY_XS, STRONG_XS):
        t = read(f)
        for needle in ('GetField("估計量", "D")', 'GetField("Close", "D")[1]', 'GetField("Volume", "D")', "Average(GetField(", "settotalbar(", "numtostr("):
            assert needle in t, (f, needle)
    t = read(LIMIT_XS)
    assert 'GetField("漲停價", "D")' in t and 'GetField("Close", "D")[1]' in t
    mn = code_only(read(TEST_XS))
    assert "估計量" not in mn and "漲停價" not in mn and "Average(GetField(" in mn      # 測試版不依賴這兩個欄位，用來分辨編譯錯誤出在哪


def test_every_input_is_used_in_every_script():
    for f in FILES:
        t = read(f)
        code = code_only(t)
        for name in inputs(t):
            assert len(re.findall(rf"\b{name}\b", code)) >= 2, (f, name)       # 宣告一次、至少用一次


def test_readme_mentions_every_script_and_the_watchlist():
    t = read("README.md")
    for f in FILES:
        assert f in t, f
    assert "題材清單_核心.csv" in t and "K棒內單次觸發" in t and "逐筆洗價" in t


def test_scripts_say_single_trigger_per_bar_not_once_after_start():
    """12/3 查到論壇對「啟動後只觸發一次」的說法矛盾（可能整個雷達只跳一次）；日頻率的「K棒內單次觸發」＝每檔每天一次。"""
    for f in (EARLY_XS, STRONG_XS, LIMIT_XS):
        t = read(f)
        assert "觸發設定選「K棒內單次觸發」" in t, f
        assert "觸發設定選「啟動後只觸發一次」" not in t, f
    assert "不要選「啟動後只觸發一次」" in read("README.md")


def test_core_watchlist_matches_the_curated_themes():
    import yaml
    themes = yaml.safe_load((XS_DIR.parent.parent / "config" / "themes.yaml").read_text(encoding="utf-8"))["tw"]
    codes = xq.theme_codes(themes)
    csv = (XS_DIR / "watchlists" / "題材清單_核心.csv").read_bytes().decode("ascii")
    assert csv.split("\r\n")[:-1] == [f"{c}.TW" for c in codes]           # 檔案和 config/themes.yaml 同步（改了題材要重產：python -m market_intel xq-themes）
    assert len(codes) == len(set(codes)) and 100 <= len(codes) <= 200
