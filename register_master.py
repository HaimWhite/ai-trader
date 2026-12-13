"""관리자(master.py) 자동 시작 작업만 따로 등록하고 바로 켜 봐요: python register_master.py
PC 로그인 3분 뒤와 5분마다 확인해서, 꺼져 있으면 다시 켜요 (창 없이 조용히)."""
import subprocess
import sys
import time
from pathlib import Path

D = Path(__file__).resolve().parent
PY = Path(sys.executable)
PYW = PY.with_name("pythonw.exe")
if not PYW.exists():
    PYW = PY   # pythonw 가 없으면 python 으로 (창이 잠깐 보일 수 있어요)

PS = f"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Unregister-ScheduledTask -TaskName AITraderMaster -Confirm:$false -ErrorAction SilentlyContinue
$p = @{{AllowStartIfOnBatteries = $true; DontStopIfGoingOnBatteries = $true; StartWhenAvailable = $true; MultipleInstances = 'IgnoreNew'}}
$s = New-ScheduledTaskSettingsSet @p -ExecutionTimeLimit ([TimeSpan]::Zero)
$a = New-ScheduledTaskAction -Execute '{str(PYW)}' -Argument 'master.py --chat' -WorkingDirectory '{str(D)}'
$t1 = New-ScheduledTaskTrigger -AtLogOn
$t1.Delay = 'PT3M'
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName AITraderMaster -Action $a -Trigger @($t1,$t2) -Settings $s | Out-Null
Write-Output 'AITraderMaster registered'
Start-ScheduledTask -TaskName AITraderMaster
Write-Output 'AITraderMaster started'
"""


def main():
    if not sys.platform.startswith("win"):
        print("Windows 에서만 돼요.")
        return
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", PS], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    print(r.stdout.strip())
    if r.returncode != 0 or (r.stderr and "CLIXML" not in r.stderr):
        print("오류:", (r.stderr or "").strip()[:600])
        return
    print("30초 기다린 뒤 확인합니다...")
    time.sleep(30)
    r2 = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-ScheduledTask AITraderMaster | Get-ScheduledTaskInfo | Format-List LastRunTime,LastTaskResult"], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    print(r2.stdout.strip())
    log = D / "master_log.txt"
    print("master_log.txt:", log.read_text(encoding="utf-8", errors="ignore")[-400:] if log.exists() else "아직 없음 (자동 실행이 안 된 거예요)")


if __name__ == "__main__":
    main()
