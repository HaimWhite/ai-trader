"""놓친 점검 따라잡기 작업(AITraderCatchup)을 등록해요: python register_catchup.py
PC 로그인 3분 뒤와 1시간마다 catchup.py 를 조용히 돌려서, 주말·평일 중간에 PC 를 켜도 대시보드 자료가 알아서 갱신돼요."""
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
PY = Path(sys.executable)
PYW = PY.with_name("pythonw.exe")
if not PYW.exists():
    PYW = PY

PS = f"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Unregister-ScheduledTask -TaskName AITraderCatchup -Confirm:$false -ErrorAction SilentlyContinue
$p = @{{AllowStartIfOnBatteries = $true; DontStopIfGoingOnBatteries = $true; StartWhenAvailable = $true; MultipleInstances = 'IgnoreNew'}}
$s = New-ScheduledTaskSettingsSet @p -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$a = New-ScheduledTaskAction -Execute '{str(PYW)}' -Argument 'catchup.py' -WorkingDirectory '{str(D)}'
$t1 = New-ScheduledTaskTrigger -AtLogOn
$t1.Delay = 'PT3M'
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName AITraderCatchup -Action $a -Trigger @($t1,$t2) -Settings $s | Out-Null
Write-Output 'AITraderCatchup registered'
"""


def main():
    if not sys.platform.startswith("win"):
        print("Windows 에서만 돼요.")
        return
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", PS], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    print(r.stdout.strip())
    if r.returncode != 0 or (r.stderr and "CLIXML" not in r.stderr):
        print("오류:", (r.stderr or "").strip()[:600])
        print("PowerShell 을 '관리자 권한으로 실행'해서 다시 해 보세요.")
        return
    print("등록했어요. 지금 상태 확인: python catchup.py --check")


if __name__ == "__main__":
    main()
