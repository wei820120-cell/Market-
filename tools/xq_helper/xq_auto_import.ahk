#Requires AutoHotkey v2.0
#SingleInstance Force

; XQ 自選股「自動匯入」小幫手：選股機器人傳來的 xq_picks_*.csv → 照你錄過的步驟點 XQ 的「匯入」
; 說明與使用步驟：README.md
; 熱鍵：Ctrl+Alt+R 開始／結束錄製　Ctrl+Alt+F 錄製中手動插入「選檔」步驟
;       Ctrl+Alt+I 匯入最新的檔案　Ctrl+Alt+T 看錄到的步驟　Ctrl+Alt+Q 結束小幫手
; 注意：這個程式沒有在 XQ 上實測過；第一次請在休市時段試，並先確認 XQ 的清單是專門放選股用的清單（匯入是「加入」，不會清掉原有的）。

CoordMode("Mouse", "Screen")
SetTitleMatchMode(2)           ; 視窗標題「包含」比對
FileEncoding("UTF-8")

; ===== 設定（可以改）=====
WatchDir    := EnvGet("USERPROFILE") "\Downloads\Telegram Desktop"   ; Telegram Desktop 預設的下載資料夾
FilePattern := "xq_picks_*.csv"
StepsFile   := A_ScriptDir "\xq_steps.txt"
AutoImport  := false     ; true＝新檔案到了倒數 10 秒自動匯入（Esc 取消）；false＝只提示，按 Ctrl+Alt+I 才匯入
PollMs      := 5000
; =========================

recording := false
busy := false            ; 倒數或匯入進行中（這時 Esc 可以中止）
abort := false
checking := false
fileHwnd := 0            ; 錄製時手動標記的「選檔」視窗
steps := []
lastSeen := FindNewest() ; 啟動時已經在資料夾裡的舊檔案不處理

if LoadSteps()
    TrayTip("已載入 " steps.Length " 個匯入步驟；新檔案到了會提示。熱鍵：Ctrl+Alt+I 匯入、Ctrl+Alt+R 重新錄製。", "XQ 小幫手")
else
    TrayTip("還沒有錄製匯入步驟。請看 README：先按 Ctrl+Alt+R，在 XQ 手動匯入一次，再按 Ctrl+Alt+R 結束。", "XQ 小幫手")
SetTimer(CheckNew, PollMs)

; ---------- 熱鍵（放在最後面；函式定義在下面） ----------
^!r::ToggleRecord()
^!i::ImportNewest(true)
^!t::ShowSteps()
^!q::ExitApp()

#HotIf recording
~LButton::RecordClick()
^!f::AddFileStep()
#HotIf busy
Esc::SetAbort()
#HotIf

; ---------- 函式 ----------

SetAbort() {
    global abort
    abort := true
}

FindNewest() {
    newest := ""
    newestT := ""
    pattern := WatchDir "\" FilePattern
    Loop Files pattern {
        if (newestT = "" || A_LoopFileTimeModified > newestT) {
            newest := A_LoopFileFullPath
            newestT := A_LoopFileTimeModified
        }
    }
    return newest
}

CountLines(f) {
    n := 0
    Loop Read f {
        if (Trim(A_LoopReadLine) != "")
            n++
    }
    return n
}

CheckNew() {
    global lastSeen, checking
    if (checking || recording || busy)
        return
    f := FindNewest()
    if (f = "" || f = lastSeen)
        return
    checking := true
    try {
        s1 := FileGetSize(f)
        Sleep(1000)
        if (FileGetSize(f) != s1)       ; 還在寫入，下一輪再看
            return
        lastSeen := f
        n := CountLines(f)
        SplitPath(f, &name)
        if AutoImport {
            if AutoCountdown(name, n)
                ImportNewest(false)
        } else {
            TrayTip("收到新的選股名單 " name "（" n " 檔）。按 Ctrl+Alt+I 匯入 XQ。", "XQ 小幫手")
        }
    } finally {
        checking := false
    }
}

AutoCountdown(name, n) {
    global busy, abort
    busy := true
    abort := false
    Loop 10 {
        if abort
            break
        left := 11 - A_Index
        ToolTip("新的選股名單 " name "（" n " 檔）— " left " 秒後自動匯入 XQ，按 Esc 取消")
        Sleep(1000)
    }
    ToolTip()
    busy := false
    return !abort
}

ToggleRecord() {
    global recording, steps, fileHwnd
    if busy
        return
    if !recording {
        steps := []
        fileHwnd := 0
        recording := true
        TrayTip("開始錄製：請在 XQ 手動做一次完整的匯入（點清單分頁 → 修改商品 → 匯入 → 選檔 → 確定）。做完再按 Ctrl+Alt+R 結束。", "XQ 小幫手")
    } else {
        recording := false
        if (steps.Length = 0) {
            MsgBox("沒有錄到任何步驟，請再試一次。", "XQ 小幫手")
            return
        }
        SaveSteps()
        TrayTip("已存好 " steps.Length " 個步驟。之後按 Ctrl+Alt+I 就會照著做。", "XQ 小幫手")
    }
}

; 判斷是不是 Windows 的「開啟檔案」對話框：視窗類別 #32770，而且有檔名下拉框（ComboBoxEx32）或 DirectUI 檢視，
; 或標題剛好是「開啟／Open」之類。XQ 自己的小視窗（標題常有「匯入」「選擇」）不能算。
IsFileDialog(hwnd) {
    try {
        id := "ahk_id " hwnd
        if (WinGetClass(id) != "#32770")
            return false
        if RegExMatch(WinGetTitle(id), "i)^(開啟|Open|選擇檔案|選取檔案|Choose File|Select File)")
            return true
        for ctl in ["ComboBoxEx32", "DUIViewWndClassName"] {
            try {
                if ControlGetHwnd(ctl, id)
                    return true
            }
        }
    }
    return false
}

FindFileDialog() {
    for hwnd in WinGetList("ahk_class #32770") {
        if IsFileDialog(hwnd)
            return hwnd
    }
    return 0
}

AddFileStep() {
    global steps, fileHwnd
    fileHwnd := WinExist("A")
    if (fileHwnd && (steps.Length = 0 || steps[steps.Length]["kind"] != "file")) {
        try {
            id := "ahk_id " fileHwnd
            steps.Push(Map("kind", "file", "exe", WinGetProcessName(id), "cls", WinGetClass(id), "title", WinGetTitle(id), "x", 0, "y", 0))
        }
    }
    TrayTip("已插入「選檔」步驟。這個視窗裡接下來的點擊不會被記錄，照平常選檔、按「開啟」即可。", "XQ 小幫手")
}

RecordClick() {
    global steps
    MouseGetPos(&mx, &my, &hwnd)
    try {
        id := "ahk_id " hwnd
        cls := WinGetClass(id)
        exe := WinGetProcessName(id)
        title := WinGetTitle(id)
        WinGetPos(&wx, &wy, , , id)
    } catch {
        return
    }
    if (hwnd = fileHwnd || IsFileDialog(hwnd)) {      ; 檔案對話框：不記座標，只記一個「選檔」步驟
        if (steps.Length = 0 || steps[steps.Length]["kind"] != "file")
            steps.Push(Map("kind", "file", "exe", exe, "cls", cls, "title", title, "x", 0, "y", 0))
        return
    }
    steps.Push(Map("kind", "click", "exe", exe, "cls", cls, "title", title, "x", mx - wx, "y", my - wy))
}

; 步驟存成純文字：每行一步，欄位用 Tab 分隔（kind, exe, cls, title, x, y），UTF-8
Clean(v) {
    return StrReplace(StrReplace(StrReplace(v, "`t", " "), "`r", " "), "`n", " ")
}

SaveSteps() {
    out := ""
    for s in steps
        out .= s["kind"] "`t" Clean(s["exe"]) "`t" Clean(s["cls"]) "`t" Clean(s["title"]) "`t" s["x"] "`t" s["y"] "`n"
    fh := FileOpen(StepsFile, "w", "UTF-8")
    fh.Write(out)
    fh.Close()
}

LoadSteps() {
    global steps
    steps := []
    if !FileExist(StepsFile)
        return false
    txt := FileRead(StepsFile, "UTF-8")
    Loop Parse txt, "`n", "`r" {
        if (Trim(A_LoopField) = "")
            continue
        p := StrSplit(A_LoopField, "`t")
        if (p.Length < 6)
            continue
        steps.Push(Map("kind", p[1], "exe", p[2], "cls", p[3], "title", p[4], "x", p[5], "y", p[6]))
    }
    return steps.Length > 0
}

ShowSteps() {
    if (steps.Length = 0 && !LoadSteps()) {
        MsgBox("還沒有錄製步驟。", "XQ 小幫手")
        return
    }
    txt := ""
    for i, s in steps {
        if (s["kind"] = "file")
            txt .= i ". 選檔：把最新的 xq_picks 檔路徑填進檔名欄並按 Enter`n"
        else
            txt .= i ". 點 " s["exe"] "（" s["title"] "）視窗內 (" s["x"] ", " s["y"] ")`n"
    }
    MsgBox(txt, "錄到的步驟")
}

StepCriteria(s) {
    t := s["title"]
    useTitle := (t != "" && !InStr(t, "XQ全球贏家") && StrLen(t) <= 40)
    return (useTitle ? t " " : "") "ahk_class " s["cls"] " ahk_exe " s["exe"]
}

RunSteps(path) {
    global busy, abort
    busy := true
    abort := false
    ok := true
    msg := ""
    try {
        for i, s in steps {
            if abort
                throw Error("已按 Esc 中止")
            if (s["kind"] = "file") {
                hwnd := 0
                Loop 40 {                    ; 最多等 8 秒
                    hwnd := FindFileDialog()
                    if hwnd
                        break
                    Sleep(200)
                }
                if !hwnd
                    throw Error("等不到『選檔』視窗（第 " i " 步）")
                WinActivate("ahk_id " hwnd)
                Sleep(300)
                ControlSetText(path, "Edit1", "ahk_id " hwnd)
                Sleep(200)
                ControlSend("{Enter}", "Edit1", "ahk_id " hwnd)
                Sleep(900)
                if WinExist("ahk_id " hwnd) {      ; Enter 沒有關掉視窗 → 改按「開啟」按鈕
                    try ControlClick("Button1", "ahk_id " hwnd)
                    Sleep(900)
                }
            } else {
                crit := StepCriteria(s)
                if !WinWait(crit, , 8)
                    throw Error("找不到視窗（第 " i " 步）：" crit)
                WinActivate(crit)
                if !WinWaitActive(crit, , 3)
                    throw Error("無法切到視窗（第 " i " 步）")
                WinGetPos(&wx, &wy, , , crit)
                MouseClick("Left", wx + Integer(s["x"]), wy + Integer(s["y"]), 1, 0)
                Sleep(450)
            }
        }
    } catch as e {
        ok := false
        msg := e.Message
    }
    busy := false
    if !ok
        MsgBox("匯入中斷：" msg "`n`n請改用手動匯入，或重新錄製（Ctrl+Alt+R）。", "XQ 小幫手")
    return ok
}

ImportNewest(confirm := true) {
    if (busy || recording)
        return
    f := FindNewest()
    if (f = "") {
        MsgBox("找不到 " FilePattern "。請確認 Telegram Desktop 有下載選股機器人傳來的檔案，資料夾：`n" WatchDir, "XQ 小幫手")
        return
    }
    if (steps.Length = 0 && !LoadSteps()) {
        MsgBox("還沒有錄製匯入步驟。請先按 Ctrl+Alt+R，在 XQ 手動匯入一次，再按 Ctrl+Alt+R 結束（見 README）。", "XQ 小幫手")
        return
    }
    SplitPath(f, &name)
    if confirm {
        if (MsgBox("要把 " name "（" CountLines(f) " 檔）匯入 XQ 嗎？`n`n匯入過程中請不要動滑鼠；Esc 可中止。", "XQ 小幫手", "YesNo Icon?") != "Yes")
            return
    }
    if RunSteps(f)
        TrayTip("已照步驟匯入，請看一下 XQ 的清單。", "XQ 小幫手")
}
