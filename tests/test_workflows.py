"""盤後報告的保險：watch.yml 的 ensure_daily 與 daily-report.yml 開頭的「排程補跑檢查」。

起因（2026-12-01）：daily-report 排程台北 15:40，但 GitHub 這幾週一直拖到半夜才跑（10/27 起越拖越晚，11/30 的拖到隔天 04:28），
選股組的盤後強勢標的與 XQ 匯入檔跟著晚 9～13 小時才到。常駐監看每輪檢查，16:35 後還沒有今天的執行就補啟動；
補跑之後遲到的排程不能再跑一次（會重複推播）。這裡沒辦法真的在 GitHub 上跑，用 bash 搭配假的 gh、date 驗證腳本的判斷。
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
TW = timezone(timedelta(hours=8))


def load(name: str) -> dict:
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def steps(name: str) -> list[dict]:
    return next(iter(load(name)["jobs"].values()))["steps"]


def script_of(name: str, step_name: str) -> str:
    s = next(s for s in steps(name) if step_name in (s.get("name") or ""))
    return s["run"]


def subst(script: str, **values) -> str:
    """把 ${{ ... }} 換成測試用的值（沒指定的換成 X）。"""
    def one(m):
        expr = m.group(0)
        for k, v in values.items():
            if k in expr:
                return str(v)
        return "X"
    return re.sub(r"\$\{\{.*?\}\}", one, script)


def test_cron_runs_after_the_institutional_data_is_published():
    cron = load("daily-report.yml")[True]["schedule"][0]["cron"]
    minute, hour = cron.split()[:2]
    taipei = (int(hour) + 8) * 60 + int(minute)
    assert taipei >= 16 * 60 + 30                  # 收盤後留一段資料整理的時間；三大法人更晚才公布，daily 開跑後會等（見 test_daily_institutional）
    assert cron.split()[4] == "1-5"


def test_daily_report_job_timeout_covers_waiting_for_institutional_data():
    job = next(iter(load("daily-report.yml")["jobs"].values()))
    assert job["timeout-minutes"] >= 90                    # 等三大法人最多 60 分鐘，再加報告本身約 5～25 分鐘


def test_daily_report_steps_after_the_gate_are_all_guarded():
    st = steps("daily-report.yml")
    names = [s.get("name") or s.get("uses") or "" for s in st]
    gi = names.index("排程補跑檢查")
    assert st[gi]["id"] == "gate" and gi == 1 and "checkout" in names[0]                   # 檢查要在 checkout 之後（要讀 reports/latest.md）
    for s in st[gi + 1:]:
        assert "steps.gate.outputs.skip" in str(s.get("if")), s
    assert load("daily-report.yml")["permissions"].get("actions") == "read"                # gh run list 需要
    assert load("daily-report.yml")["permissions"].get("contents") == "write"


def test_workflow_scripts_are_valid_bash():
    for name in ("watch.yml", "daily-report.yml"):
        for s in steps(name):
            if "run" in s:
                r = subprocess.run(["bash", "-n"], input=subst(s["run"]), text=True, capture_output=True)
                assert r.returncode == 0, (name, s.get("name"), r.stderr)


# ---------------------------------------------------------------- 開頭的「排程補跑檢查」

def run_gate(tmp_path, event: str, report_age_hours: float | None, running: int = 0) -> str:
    """回傳腳本寫進 GITHUB_OUTPUT 的 skip 值。report_age_hours＝reports/latest.md 的『產生時間』距現在幾小時（None＝沒有這個檔）。"""
    (tmp_path / "reports").mkdir(exist_ok=True)
    latest = tmp_path / "reports" / "latest.md"
    if report_age_hours is not None:
        gen = datetime.now(TW) - timedelta(hours=report_age_hours)
        latest.write_text(f"# 盤後情報 {gen:%Y-%m-%d}\n\n_產生時間 {gen:%Y-%m-%d %H:%M} (台北)_\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text('#!/bin/sh\nif [ "$1" = run ]; then echo "$GH_N"; fi\n', encoding="utf-8")
    gh.chmod(0o755)
    out = tmp_path / "out.txt"
    out.write_text("", encoding="utf-8")
    script = subst(script_of("daily-report.yml", "排程補跑檢查"), **{"github.event_name": event, "github.run_id": "123"})
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(out), "GH_N": str(running), "GH_TOKEN": "x"}
    r = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
    m = re.search(r"^skip=(\w+)$", out.read_text(encoding="utf-8"), re.M)
    assert m, out.read_text(encoding="utf-8")
    return m.group(1)


def test_gate_skips_a_late_schedule_after_the_report_was_made(tmp_path):
    assert run_gate(tmp_path, "schedule", report_age_hours=3) == "true"            # 16:35 補跑過、凌晨才到的排程：不再跑
    assert run_gate(tmp_path, "schedule", report_age_hours=15.5) == "true"
    assert run_gate(tmp_path, "schedule", report_age_hours=17) == "false"          # 超過 16 小時：那是上一個交易日的報告，要跑
    assert run_gate(tmp_path, "schedule", report_age_hours=None) == "false"        # 沒有報告檔


def test_gate_skips_when_another_run_is_in_progress_but_never_blocks_manual_runs(tmp_path):
    assert run_gate(tmp_path, "schedule", report_age_hours=30, running=1) == "true"     # 補跑的那一次還在跑、報告還沒存
    assert run_gate(tmp_path, "schedule", report_age_hours=30, running=0) == "false"
    assert run_gate(tmp_path, "workflow_dispatch", report_age_hours=1, running=1) == "false"   # 手動執行與補啟動不檢查
    assert run_gate(tmp_path, "workflow_dispatch", report_age_hours=None) == "false"


def test_gate_survives_a_garbled_report_timestamp(tmp_path):
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "latest.md").write_text("_產生時間 2026-13-45 99:99 (台北)_\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text('#!/bin/sh\necho 0\n', encoding="utf-8")
    (bin_dir / "gh").chmod(0o755)
    out = tmp_path / "out.txt"
    out.write_text("", encoding="utf-8")
    script = subst(script_of("daily-report.yml", "排程補跑檢查"), **{"github.event_name": "schedule", "github.run_id": "1"})
    r = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, text=True, capture_output=True,
                       env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(out), "GH_TOKEN": "x"})
    assert r.returncode == 0 and "skip=false" in out.read_text(encoding="utf-8")              # 時間讀不懂就照常跑，不能讓檢查本身卡住報告


# ---------------------------------------------------------------- watch.yml 的 ensure_daily

def run_ensure_daily(tmp_path, dow: int, hm: str, runs_today: int, ref: str = "main") -> list[str]:
    """回傳 ensure_daily 呼叫了哪些 gh workflow 指令。dow＝星期幾（1～7）、hm＝台北時間 HHMM、runs_today＝今天 15:30 之後 daily-report 的執行數。"""
    script = subst(script_of("watch.yml", "監看（約"), **{"default_branch": "main", "inputs.minutes": "345"})
    prefix = script[:script.index("end=$((")]                                    # 只留函式定義，不進入無窮迴圈
    log = tmp_path / "gh.log"
    log.write_text("", encoding="utf-8")
    stubs = f'''
git() {{ :; }}
date() {{
  case "$*" in
    "+%u") echo "{dow}" ;;
    "+%H%M") echo "{hm}" ;;
    "+%F") echo "2026-12-02" ;;
    *) command date "$@" ;;
  esac
}}
gh() {{
  if [ "$1" = "run" ]; then echo "{runs_today}"; return 0; fi
  echo "$*" >> "{log}"
}}
export GITHUB_REF_NAME="{ref}"
'''
    r = subprocess.run(["bash", "-c", stubs + prefix + "\nensure_daily\n"], cwd=tmp_path, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line]


def test_ensure_daily_dispatches_on_weekday_evenings_without_a_run_today(tmp_path):
    assert run_ensure_daily(tmp_path, 3, "1640", 0) == ["workflow run daily-report.yml --ref main"]
    assert run_ensure_daily(tmp_path, 5, "2359", 0) == ["workflow run daily-report.yml --ref main"]
    assert run_ensure_daily(tmp_path, 3, "1635", 0) == ["workflow run daily-report.yml --ref main"]


def test_ensure_daily_stays_quiet_when_it_is_too_early_or_already_ran_or_not_a_weekday(tmp_path):
    assert run_ensure_daily(tmp_path, 3, "1634", 0) == []          # 三大法人還沒公布
    assert run_ensure_daily(tmp_path, 3, "0030", 0) == []          # 過了午夜：交給遲到的排程
    assert run_ensure_daily(tmp_path, 3, "1640", 1) == []          # 今天已經有執行（排程準時、或之前補啟動過）
    assert run_ensure_daily(tmp_path, 6, "1640", 0) == []          # 週六
    assert run_ensure_daily(tmp_path, 7, "1640", 0) == []          # 週日
    assert run_ensure_daily(tmp_path, 3, "1640", 0, ref="claude/funny-goodall-fft1u6") == []     # 只在預設分支補啟動


def test_ensure_daily_is_called_in_every_watch_loop_round():
    script = script_of("watch.yml", "監看（約")
    loop = script[script.index("while ["):]
    assert re.search(r"^\s+ensure_realtime\n\s+ensure_night\n\s+ensure_daily\n", loop, re.M)
    assert "workflow: daily-report" not in script and load("watch.yml")["permissions"].get("actions") == "write"


# ---------------------------------------------------------------- watch.yml 的 ensure_realtime、realtime.yml 開頭的排程檢查

def run_ensure_realtime(tmp_path, dow: int, hm: str, runs_today: int, ref: str = "main") -> tuple[list[str], str]:
    """回傳 (ensure_realtime 呼叫的 gh workflow 指令, 傳給 gh run list 的參數)。dow＝星期幾（1～7）、hm＝台北時間 HHMM、runs_today＝『今天』的 realtime 執行數。"""
    script = subst(script_of("watch.yml", "監看（約"), **{"default_branch": "main", "inputs.minutes": "345"})
    prefix = script[:script.index("end=$((")]
    log = tmp_path / "gh.log"
    runlog = tmp_path / "run_args.log"
    log.write_text("", encoding="utf-8")
    runlog.write_text("", encoding="utf-8")
    stubs = f'''
git() {{ :; }}
date() {{
  case "$*" in
    "+%u") echo "{dow}" ;;
    "+%H%M") echo "{hm}" ;;
    "+%F") echo "2026-12-02" ;;
    *) command date "$@" ;;
  esac
}}
gh() {{
  if [ "$1" = "run" ]; then echo "$*" >> "{runlog}"; echo "{runs_today}"; return 0; fi
  echo "$*" >> "{log}"
}}
export GITHUB_REF_NAME="{ref}"
'''
    r = subprocess.run(["bash", "-c", stubs + prefix + "\nensure_realtime\n"], cwd=tmp_path, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
    cmds = [line for line in log.read_text(encoding="utf-8").splitlines() if line]
    return cmds, runlog.read_text(encoding="utf-8")


def test_ensure_realtime_dispatches_on_weekday_mornings_without_a_run_today(tmp_path):
    assert run_ensure_realtime(tmp_path, 3, "0840", 0)[0] == ["workflow run realtime.yml --ref main"]
    assert run_ensure_realtime(tmp_path, 5, "1320", 0)[0] == ["workflow run realtime.yml --ref main"]


def test_ensure_realtime_counts_only_runs_created_since_0800_taipei(tmp_path):
    _, args = run_ensure_realtime(tmp_path, 3, "0840", 0)
    assert "2026-12-02T00:00:00Z" in args          # 08:00 +0800 ＝ 00:00Z；昨天排程拖到 00:31 才跑的那一場不能算今天的
    assert "2026-12-01T16:00:00Z" not in args       # 以前用 00:00 起算（＝前一天 16:00Z），會把那一場算進去而擋住補啟動


def test_ensure_realtime_stays_quiet_when_early_late_already_ran_or_not_a_weekday(tmp_path):
    assert run_ensure_realtime(tmp_path, 3, "0835", 0)[0] == []                # 還沒到 08:36
    assert run_ensure_realtime(tmp_path, 3, "1321", 0)[0] == []                # 過了 13:20
    assert run_ensure_realtime(tmp_path, 3, "0840", 1)[0] == []                # 今天已經有執行
    assert run_ensure_realtime(tmp_path, 6, "0840", 0)[0] == []                # 週六
    assert run_ensure_realtime(tmp_path, 3, "0840", 0, ref="claude/funny-goodall-fft1u6")[0] == []   # 只在預設分支補啟動


def run_realtime_gate(tmp_path, event: str, hm: str) -> str:
    """回傳 realtime.yml 開頭的排程檢查寫進 GITHUB_OUTPUT 的 skip 值（沒寫＝不略過，回傳 false）。"""
    script = subst(script_of("realtime.yml", "排程補跑檢查"), **{"github.event_name": event})
    out = tmp_path / "out.txt"
    out.write_text("", encoding="utf-8")
    stubs = f'''
date() {{
  case "$*" in
    "+%H%M") echo "{hm}" ;;
    *) command date "$@" ;;
  esac
}}
'''
    r = subprocess.run(["bash", "-e", "-c", stubs + script], cwd=tmp_path, env={**os.environ, "GITHUB_OUTPUT": str(out)}, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
    return "true" if "skip=true" in out.read_text(encoding="utf-8") else "false"


def test_realtime_gate_skips_schedules_that_arrive_after_the_close_or_before_0800(tmp_path):
    assert run_realtime_gate(tmp_path, "schedule", "0031") == "true"           # 2026-12-02：前一天的排程拖到半夜才跑，會空轉到逾時
    assert run_realtime_gate(tmp_path, "schedule", "0759") == "true"
    assert run_realtime_gate(tmp_path, "schedule", "1335") == "true"
    assert run_realtime_gate(tmp_path, "schedule", "1653") == "true"           # 2026-11-30：拖到下午四點多才跑
    assert run_realtime_gate(tmp_path, "schedule", "0800") == "false"
    assert run_realtime_gate(tmp_path, "schedule", "0835") == "false"          # 準時的排程
    assert run_realtime_gate(tmp_path, "schedule", "1334") == "false"


def test_realtime_gate_never_blocks_manual_runs(tmp_path):
    for hm in ("0031", "0840", "1500"):
        assert run_realtime_gate(tmp_path, "workflow_dispatch", hm) == "false"


def test_realtime_steps_after_the_gate_are_all_guarded():
    st = steps("realtime.yml")
    names = [s.get("name") or s.get("uses") or "" for s in st]
    gi = names.index(next(n for n in names if "排程補跑檢查" in n))
    assert st[gi]["id"] == "gate"
    for s in st[gi + 1:]:
        assert "steps.gate.outputs.skip" in str(s.get("if")), s

