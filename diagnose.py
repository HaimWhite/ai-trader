"""진단 모음: 지금 상태를 한 파일(diagnose_report.txt)로 모아요. 그 파일을 Claude 에게 첨부하면 돼요. 고치는 건 아무것도 안 해요.
실행: python diagnose.py
담기는 것: 깃 상태·기록, 자동 작업 상태, 실행 중인 파이썬, 로그 끝부분(오류 줄 위주), 주요 자료 파일의 갱신 시각, 파일 버전 확인.
.env 와 비밀번호·토큰은 담지 않고, 로그 속의 긴 키 같은 글자는 가려요."""
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

D = Path(__file__).resolve().parent
OUT = D / "diagnose_report.txt"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SECRET = re.compile(r"([A-Za-z0-9_\-\.]{32,})")


def mask(t):
    t = SECRET.sub("[가림]", t)
    return re.sub(r"(?i)(token|secret|password|key|webhook)[^\s\"']*[=:]\s*\S+", r"\1=[가림]", t)


def sh(cmd, shell=False, timeout=60):
    try:
        r = subprocess.run(cmd, cwd=str(D), capture_output=True, timeout=timeout, shell=shell, creationflags=FLAGS)
        return (r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")).strip()
    except Exception as e:
        return f"(실행 실패: {e})"


def ps(cmd):
    return sh(["powershell", "-NoProfile", "-Command", cmd], timeout=90)


def tail(name, n=40, only_err=False):
    p = D / name
    if not p.exists():
        return "(파일 없음)"
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception as e:
        return f"(읽기 실패 {e})"
    if only_err:
        err = [i for i, l in enumerate(lines) if re.search(r"Traceback|Error|오류|실패|rejected|fatal|CONFLICT", l)]
        keep = sorted({j for i in err[-6:] for j in range(max(0, i - 1), min(len(lines), i + 3))})
        body = [lines[j] for j in keep]
        return f"(전체 {len(lines)}줄, 오류 근처만)\n" + "\n".join(body[-n * 2:]) + "\n--- 마지막 10줄 ---\n" + "\n".join(lines[-10:])
    return f"(전체 {len(lines)}줄, 마지막 {n}줄)\n" + "\n".join(lines[-n:])


def main():
    parts = [f"진단 시각 {datetime.now():%Y-%m-%d %H:%M:%S} · 폴더 {D}"]

    def sec(title, body):
        parts.append(f"\n===== {title} =====\n{mask(body)}")

    sec("깃 상태", sh(["git", "status", "-sb"]) + "\n" + ("rebase-merge 폴더 있음(합치다 멈춘 상태)" if (D / ".git" / "rebase-merge").exists() else "rebase 찌꺼기 없음")
        + "\nindex.lock " + ("있음" if (D / ".git" / "index.lock").exists() else "없음"))
    sec("깃 최근 기록", sh(["git", "--no-pager", "log", "-8", "--format=%h %ad %s", "--date=format:%m-%d %H:%M"]))
    sec("깃 원격과 차이", sh(["git", "fetch", "origin", "main"]) + "\n" + sh(["git", "--no-pager", "log", "--oneline", "HEAD..origin/main"]) + "\n--- 내 쪽에만 있는 개수 ---\n" + sh(["git", "rev-list", "--count", "origin/main..HEAD"]))
    sec("자동 작업 상태", ps("Get-ScheduledTask AITrader* | ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; '{0} | {1} | 마지막 {2} | 결과 {3} | 다음 {4}' -f $_.TaskName, $_.State, $i.LastRunTime, $i.LastTaskResult, $i.NextRunTime }"))
    sec("실행 중인 파이썬", ps("Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Select-Object ProcessId,Name,CreationDate,CommandLine | Format-List"))
    sec("PC 켜진 시각·절전 기록", ps("(Get-CimInstance Win32_OperatingSystem).LastBootUpTime; Get-WinEvent -FilterHashtable @{LogName='System'; Id=1,42; StartTime=(Get-Date).AddDays(-1)} -ErrorAction SilentlyContinue | Select-Object -First 8 TimeCreated,Id,ProviderName | Format-Table -AutoSize | Out-String"))
    for name, onlyerr in (("monitor_log.txt", False), ("run_log.txt", True), ("update_log.txt", True), ("master_log.txt", True), ("catchup_log.txt", False), ("codeeater_log.txt", True)):
        sec(f"로그 {name}", tail(name, 40, onlyerr))
    stat = []
    for rel in ("data/latest.json", "data/status.json", "data/account.json", "data/small_view.json", "data/combo_view.json", "data/fx_grid_view.json",
                "data/ce_knowledge.json", "data/ce_train.jsonl", "data/master.json", "data/codeeater.json", "data/live.json"):
        p = D / rel
        stat.append(f"{rel}: " + (datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M") + f" ({p.stat().st_size:,}바이트)" if p.exists() else "없음"))
    sec("자료 파일 갱신 시각", "\n".join(stat))
    sec("status.json (작업별 마지막 결과)", (D / "data" / "status.json").read_text(encoding="utf-8", errors="ignore")[:2500] if (D / "data" / "status.json").exists() else "(없음)")
    sec("파일 버전 확인", sh([sys.executable, "check_files.py"]) if (D / "check_files.py").exists() else "check_files.py 없음")
    sec("Ollama", sh(["ollama", "ps"]) + "\n" + sh(["ollama", "list"]))
    sec("파이썬 문법 검사", "\n".join(f"{p.name}: {sh([sys.executable, '-m', 'py_compile', str(p)]) or '정상'}" for p in sorted(D.glob("*.py")) if sh([sys.executable, '-m', 'py_compile', str(p)])) or "모든 .py 정상")
    OUT.write_text("\n".join(parts), encoding="utf-8")
    print(f"모았어요: {OUT}\n이 파일을 Claude 에게 첨부해 주세요. (.env 는 담기지 않아요)")


if __name__ == "__main__":
    main()
