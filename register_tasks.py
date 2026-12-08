"""자동 실행 작업(작업 스케줄러)을 한 번에 등록합니다. 이미 등록된 것은 건드리지 않아요.
  python register_tasks.py           빠진 작업만 등록
  python register_tasks.py --print   실행하지 않고 등록 명령만 보기
등록되는 작업: 평일 08:55 장중 감시 / 12:00 중간 보고 / 16:00 정기 점검, 금요일 16:30 설정 점검 / 17:00 주간 리포트,
코드이터: PC 가 켜진 동안 쉬지 않고 탐색 / 금요일 16:15 고르기·적용"""
import base64
import subprocess
import sys

import config

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
# (작업 이름, 실행 파일, 요일, 시각, 절전 해제, 놓친 실행 보충, 설명)
TASKS = [
    ("AITrader", "run_auto.bat", WEEKDAYS, "16:00", True, True, "평일 16:00 정기 점검"),
    ("AITraderMidday", "run_report.bat", WEEKDAYS, "12:00", True, False, "평일 12:00 중간 보고"),
    ("AITraderMonitor", "run_monitor.bat", WEEKDAYS, "08:55", True, True, "평일 08:55 장중 5분 감시"),
    ("AITraderUpdate", "run_daily_update.bat", WEEKDAYS, "09:00", True, True, "평일 09:00 전체 점검 (데이터 갱신 + 백테스트 + 대시보드 올리기, 매매 없음)"),
    ("AITraderAdvisor", "run_advisor.bat", ("Friday",), "16:30", False, True, "금요일 16:30 설정 점검"),
    ("AITraderWeekly", "run_weekly.bat", ("Friday",), "17:00", False, True, "금요일 17:00 주간 리포트"),
    ("AITraderAIBacktest", "run_ai_backtest_auto.bat", WEEKDAYS, "18:00", True, True, "평일 18:00 AI 모델별 백테스트 (남은 시간에만: 다음 평일 08:30 에 멈추고 이어서 함)"),
    ("AITraderMonthly", "run_monthly.bat", WEEKDAYS, "17:10", False, True, "평일 17:10 월간 리포트 (그 달 마지막 평일에만 발송)"),
]


# 선택 작업 (python register_tasks.py --us 로 함께 등록)
OPTIONAL = [
    ("AITraderMonitorUS", "run_monitor_us.bat", WEEKDAYS, "22:25", True, True, "평일 22:25 미국 장중 감시 (새벽까지)"),
]

# 반복 작업: (작업 이름, 실행 파일, 몇 분마다, 설명)
REPEAT_TASKS = [
    ("AITraderApprove", "run_approve.bat", 10, "10분마다 설정 제안 승인·거절 답장 확인"),
]

# 코드이터: PC 를 켜면(로그인 2분 뒤) 시작해서 쉬지 않고 탐색(4시간마다 스스로 끝나고, 15분마다 확인해서 꺼져 있으면 다시 시작) + 금요일 16:15 적용(탐색은 그동안 잠깐 쉼). 이미 있으면 지우고 새로 등록(시각 변경 반영)
CE_TASKS = {
    "AITraderCodeEaterScout": "PC 가 켜진 동안 코드이터 쉬지 않고 탐색 (15분마다 확인, 창 없이 조용히)",
    "AITraderCodeEaterWeekly": "금요일 16:15 코드이터 고르기·적용 (버전 상승 + 알림)",
    "AITraderMaster": "마스터: PC 가 켜진 동안 디스코드 DM 대화('마스터 ...')·문제 알림·평일 17:30 총괄 보고 (15분마다 확인, 창 없이 조용히)",
}
CE_PS = r"""
foreach ($n in 'AITraderCodeEaterScout','AITraderCodeEaterWeekly','AITraderMaster') { Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue }
$p = @{AllowStartIfOnBatteries = $true; DontStopIfGoingOnBatteries = $true; StartWhenAvailable = $true; MultipleInstances = 'IgnoreNew'}
$s1 = New-ScheduledTaskSettingsSet @p -ExecutionTimeLimit ([TimeSpan]::Zero)
$a1 = New-ScheduledTaskAction -Execute 'pythonw.exe' -Argument 'codeeater.py --scout' -WorkingDirectory $d
$t1a = New-ScheduledTaskTrigger -AtLogOn
$t1a.Delay = 'PT2M'
$t1b = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName AITraderCodeEaterScout -Action $a1 -Trigger @($t1a,$t1b) -Settings $s1 | Out-Null
Write-Output 'AITraderCodeEaterScout registered'
$s2 = New-ScheduledTaskSettingsSet @p -WakeToRun
$a2 = New-ScheduledTaskAction -Execute "$d\run_codeeater.bat" -WorkingDirectory $d
$t2 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Friday -At '16:15'
Register-ScheduledTask -TaskName AITraderCodeEaterWeekly -Action $a2 -Trigger $t2 -Settings $s2 | Out-Null
Write-Output 'AITraderCodeEaterWeekly registered'
$a3 = New-ScheduledTaskAction -Execute 'pythonw.exe' -Argument 'master.py --chat' -WorkingDirectory $d
$t3a = New-ScheduledTaskTrigger -AtLogOn
$t3a.Delay = 'PT3M'
$t3b = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName AITraderMaster -Action $a3 -Trigger @($t3a,$t3b) -Settings $s1 | Out-Null
Write-Output 'AITraderMaster registered'
"""


FIX_MONITOR = """$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$t1 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At '08:55'
$t2 = New-ScheduledTaskTrigger -AtLogOn
$t2.Delay = 'PT1M'
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 8) -MultipleInstances IgnoreNew
Set-ScheduledTask -TaskName AITraderMonitor -Trigger @($t1,$t2) -Settings $s | Out-Null
Write-Output 'fixed'"""


FIX_TASKS = """$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun -MultipleInstances IgnoreNew
foreach ($n in 'AITrader','AITraderMidday','AITraderAdvisor','AITraderWeekly','AITraderMonthly','AITraderUpdate','AITraderMonitorUS') {
  if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) { Set-ScheduledTask -TaskName $n -Settings $s | Out-Null; Write-Output "$n fixed" }
}
if (Get-ScheduledTask -TaskName AITraderMidday -ErrorAction SilentlyContinue) {
  $tm = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At '12:00'
  Set-ScheduledTask -TaskName AITraderMidday -Trigger $tm | Out-Null; Write-Output "AITraderMidday 12:00 으로 변경"
}
$s2 = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
if (Get-ScheduledTask -TaskName AITraderApprove -ErrorAction SilentlyContinue) { Set-ScheduledTask -TaskName AITraderApprove -Settings $s2 | Out-Null; Write-Output "AITraderApprove fixed (10분마다라서 절전 해제는 끔)" }
"""


def build_script():
    d = str(config.BASE_DIR).replace("'", "''")
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "$ProgressPreference = 'SilentlyContinue'",   # '모듈을 준비하는 중' 같은 진행 표시가 오류처럼 보이지 않게
        f"$d = '{d}'",
        "Unregister-ScheduledTask -TaskName AITraderCodeEater -Confirm:$false -ErrorAction SilentlyContinue",   # 예전(D드라이브 연결 방식) 작업 삭제
        "function Reg($name, $bat, $days, $time, $wake, $avail) {",
        "  if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Write-Output \"$name already\"; return }",
        "  $a = New-ScheduledTaskAction -Execute \"$d\\$bat\" -WorkingDirectory $d",
        "  $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At $time",
        "  $p = @{AllowStartIfOnBatteries = $true; DontStopIfGoingOnBatteries = $true; WakeToRun = $true; StartWhenAvailable = $true}",
        "  $s = New-ScheduledTaskSettingsSet @p",
        "  Register-ScheduledTask -TaskName $name -Action $a -Trigger $t -Settings $s | Out-Null",
        "  Write-Output \"$name registered\"",
        "}",
        "function RegEvery($name, $bat, $min) {",
        "  if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Write-Output \"$name already\"; return }",
        "  $a = New-ScheduledTaskAction -Execute 'pythonw.exe' -Argument 'advisor.py --poll' -WorkingDirectory $d",
        "  $t = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes $min) -RepetitionDuration (New-TimeSpan -Days 3650)",
        "  $s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        "  Register-ScheduledTask -TaskName $name -Action $a -Trigger $t -Settings $s | Out-Null",
        "  Write-Output \"$name registered\"",
        "}",
    ]
    for name, bat, mins, _ in REPEAT_TASKS:
        lines.append(f"RegEvery '{name}' '{bat}' {mins}")
    tasks = list(TASKS) + (OPTIONAL if "--us" in sys.argv else [])
    for name, bat, days, time, wake, avail, _ in tasks:
        dd = ",".join(f"'{x}'" for x in days)
        lines.append(f"Reg '{name}' '{bat}' @({dd}) '{time}' ${str(wake).lower()} ${str(avail).lower()}")
    lines.append(CE_PS)
    return "\n".join(lines)


def real_error(returncode, err):
    """PowerShell 의 진행 표시(CLIXML)는 오류가 아니므로 걸러냅니다."""
    if returncode != 0:
        return True
    return bool(err) and (not err.startswith("#< CLIXML") or 'S="Error"' in err)


def main():
    d = str(config.BASE_DIR).replace("'", "''")
    fix_tasks = f"$d = '{d}'\n" + FIX_TASKS + CE_PS + "Write-Output 'fixed'"
    script = FIX_MONITOR if "--fix-monitor" in sys.argv else fix_tasks if "--fix-tasks" in sys.argv else build_script()
    if "--print" in sys.argv:
        print(script)
        return
    if not sys.platform.startswith("win"):
        print("이 도구는 윈도우에서만 작업을 등록할 수 있어요. (--print 로 명령만 볼 수 있어요)")
        return
    enc = base64.b64encode(script.encode("utf-16le")).decode()
    r = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc], capture_output=True)
    out = r.stdout.decode("cp949", "replace")
    err = r.stderr.decode("cp949", "replace").strip()
    desc = {t[0]: t[6] for t in TASKS + OPTIONAL}
    desc.update({t[0]: t[3] for t in REPEAT_TASKS})
    desc.update(CE_TASKS)
    if "--fix-tasks" in sys.argv and "fixed" in out:
        print("모든 자동 작업을 고쳤어요: 배터리로 켜져 있어도 실행, 절전 중이면 깨워서 실행, 놓친 실행은 켜자마자 실행.")
        print(out.strip())
        return
    if "--fix-monitor" in sys.argv and "fixed" in out:
        print("장중 감시 작업을 고쳤어요: 평일 08:55 + 로그인 1분 뒤에도 시작, 놓친 실행은 켜자마자 실행, 중복 실행 방지.")
        return
    for ln in out.splitlines():
        parts = ln.strip().split()
        if len(parts) == 2 and parts[0] in desc:
            print(f"{'새로 등록' if parts[1] == 'registered' else '이미 등록됨'}: {parts[0]} ({desc[parts[0]]})")
    if real_error(r.returncode, err):
        print("등록 중 오류가 났어요:", err[:300])
        print("PowerShell 을 '관리자 권한으로 실행'해서 다시 시도해 보세요.")
    else:
        print("\n확인: python check_setup.py")


if __name__ == "__main__":
    main()
