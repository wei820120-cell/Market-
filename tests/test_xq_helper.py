"""tools/xq_helper/xq_auto_import.ahk 的結構檢查。

這個環境沒有 AutoHotkey、也沒有 XQ，腳本沒辦法真的執行；這裡只擋「改壞了結構」的錯：
編碼／換行、括號配對、熱鍵與函式有沒有定義、預設值是不是安全、和 README／選股機器人送出的檔名對得上。
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path

from market_intel import cli

HELPER = Path(__file__).resolve().parent.parent / "tools" / "xq_helper"
AHK = HELPER / "xq_auto_import.ahk"
README = HELPER / "README.md"

# 腳本裡用到的 AutoHotkey v2 內建函式／類別（拼錯函式名稱時，會在 test_every_called_function_is_defined 被抓到）
BUILTINS = {
    "CoordMode", "SetTitleMatchMode", "FileEncoding", "EnvGet", "TrayTip", "SetTimer", "Trim", "FileGetSize",
    "Sleep", "SplitPath", "ToolTip", "MsgBox", "WinGetClass", "WinGetTitle", "RegExMatch", "ControlGetHwnd",
    "WinGetList", "WinExist", "WinGetProcessName", "MouseGetPos", "WinGetPos", "Map", "StrReplace", "FileOpen",
    "FileExist", "FileRead", "StrSplit", "InStr", "StrLen", "Integer", "Error", "WinActivate", "ControlSetText",
    "ControlSend", "ControlClick", "WinWait", "WinWaitActive", "MouseClick", "ExitApp",
}
KEYWORDS = {"if", "for", "while", "loop", "return", "catch", "try", "else", "finally", "throw", "switch"}


def _text() -> str:
    return AHK.read_text(encoding="utf-8-sig")


def _code() -> str:
    """去掉字串和註解之後的程式碼（AHK v2：字串用雙引號、跳脫字元是反引號、註解以分號開頭）。"""
    s, out, i, n = _text(), [], 0, 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            i += 1
            while i < n and s[i] != '"':
                i += 2 if s[i] == "`" else 1
            i += 1
        elif ch == ";" and (i == 0 or s[i - 1] in " \t\n"):
            while i < n and s[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _defined_functions() -> set[str]:
    return set(re.findall(r"^([A-Za-z_]\w*)\([^)]*\)\s*\{\s*$", _code(), re.M))


def test_file_is_utf8_with_bom_and_crlf_and_requires_v2():
    raw = AHK.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                       # AutoHotkey 讀中文字串最保險
    assert raw.count(b"\n") == raw.count(b"\r\n")                # 沒有單獨的 LF
    assert _text().splitlines()[0].strip() == "#Requires AutoHotkey v2.0"


def test_brackets_are_balanced():
    code = _code()
    for a, b in ("{}", "()", "[]"):
        assert code.count(a) == code.count(b), f"{a}{b} 不成對"


def test_hotkeys_are_defined_with_the_documented_keys():
    code = _code()
    for line in ("^!r::ToggleRecord()", "^!i::ImportNewest(true)", "^!t::ShowSteps()", "^!q::ExitApp()",
                 "~LButton::RecordClick()", "^!f::AddFileStep()", "Esc::SetAbort()"):
        assert re.search(rf"^{re.escape(line)}\s*$", code, re.M), line
    # 記錄點擊與手動插入選檔步驟只能在錄製中、Esc 只能在匯入或倒數中，其他時候不能攔截使用者的按鍵
    assert re.search(r"#HotIf recording\s+~LButton::RecordClick\(\)\s+\^!f::AddFileStep\(\)", code)
    assert re.search(r"#HotIf busy\s+Esc::SetAbort\(\)\s+#HotIf\s*$", code, re.M)


def test_every_called_function_is_defined():
    code = _code()
    defined = _defined_functions()
    assert {"CheckNew", "ImportNewest", "RunSteps", "RecordClick", "SaveSteps", "LoadSteps", "FindNewest"} <= defined
    # 方法呼叫（steps.Push(...)、fh.Write(...)）前面有「.」，不算
    called = {m for m in re.findall(r"(?<![.\w])([A-Za-z_]\w*)\(", code) if m.lower() not in KEYWORDS}
    unknown = called - defined - BUILTINS
    assert not unknown, f"沒定義也不是已知內建函式：{sorted(unknown)}"
    # 計時器掛的函式也要存在
    assert re.search(r"SetTimer\(CheckNew, PollMs\)", code)


def test_defaults_are_safe():
    code = _code()
    assert re.search(r"^AutoImport\s*:=\s*false\b", code, re.M)  # 預設不自動：新檔案只提示，按熱鍵才匯入
    assert re.search(r"^PollMs\s*:=\s*\d{4,}\b", code, re.M)
    assert "Esc::SetAbort()" in code                              # 隨時可以中止
    # 匯入前預設要確認（熱鍵版）
    assert "ImportNewest(confirm := true)" in code and "YesNo" in _text()


def test_watch_pattern_matches_the_files_the_bot_sends():
    m = re.search(r'^FilePattern\s*:=\s*"([^"]+)"', _text(), re.M)
    assert m
    pattern = m.group(1)
    # 選股機器人實際的檔名：cli._xq_deliver 寫 xq_picks_{tag}.csv，tag 有盤前／盤中／盤後三種
    src = Path(cli.__file__).read_text(encoding="utf-8")
    assert 'f"xq_picks_{tag}.csv"' in src
    for tag in ("20261201_pre", "20261201_0915", "20261201_close"):
        assert fnmatch.fnmatch(f"xq_picks_{tag}.csv", pattern)
    assert fnmatch.fnmatch("xq_picks_20261201_pre (1).csv", pattern)       # Telegram 遇到同名檔會加 (1)
    assert not fnmatch.fnmatch("other.csv", pattern)


def test_readme_matches_the_script():
    doc = README.read_text(encoding="utf-8")
    for key in ("Ctrl+Alt+R", "Ctrl+Alt+I", "Ctrl+Alt+T", "Ctrl+Alt+F", "Ctrl+Alt+Q", "Esc"):
        assert key in doc, key
    assert "AutoImport" in doc and "WatchDir" in doc
    assert "沒有在 XQ 上實測過" in doc                              # 沒驗證過的東西要講清楚
    steps_name = re.search(r'^StepsFile\s*:=\s*A_ScriptDir\s*"\\([^"]+)"', _text(), re.M).group(1)
    assert steps_name in doc
    # 腳本檔頭的熱鍵說明也要和實際熱鍵一致
    head = "\n".join(_text().splitlines()[:9])
    for key in ("Ctrl+Alt+R", "Ctrl+Alt+F", "Ctrl+Alt+I", "Ctrl+Alt+T", "Ctrl+Alt+Q"):
        assert key in head, key
