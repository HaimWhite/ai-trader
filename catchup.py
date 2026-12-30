"""놓친 점검 따라잡기: PC 를 주말이나 평일 중간에 켜도 대시보드 자료가 알아서 최신으로 갱신되게 해요.
- PC 로그인 3분 뒤와 1시간마다 이 프로그램이 조용히 돌아요 (python catchup.py).
- '가장 최근에 돌았어야 할 정기 점검 시각'(평일 16:00)보다 data/latest.json 이 오래됐으면, run_auto.bat 을 한 번 돌려서 갱신하고 깃허브에 올려요.
  예) 금요일 점검 뒤 PC 를 껐다가 일요일에 켜면 → 곧바로 한 번 갱신 / 월요일 점검을 놓치고 화요일 오전에 켜면 → 장이 닫힌 뒤(15:30 이후)에 갱신
- 장이 열려 있는 시간(평일 09:00~15:30)에는 건드리지 않아요 (장중에는 매매 없이 지나가는 점검이라 의미가 없어서, 장이 닫히면 해요).
- 공휴일은 평일로 보기 때문에 휴일 뒤 한 번 더 갱신될 수 있어요 (해롭지 않아요).
- 실패해도 50분 안에는 다시 시도하지 않아요. 기록: catchup_log.txt
직접 확인만: python catchup.py --check   (갱신이 필요한지 말만 해요) / 지금 바로: python catchup.py --now"""
import json
import subprocess
import sys
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

D = Path(__file__).resolve().parent
LATEST = D / "data" / "latest.json"
STATE = D / "data" / "catchup.json"
LOG = D / "catchup_log.txt"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def expected_run(now):
    """가장 최근에 돌았어야 할 평일 16:00 정기 점검 시각."""
    d = now.date()
    if not (now.weekday() < 5 and now.time() >= dtime(16, 0)):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return datetime.combine(d, dtime(16, 0))


def market_open(now):
    return now.weekday() < 5 and dtime(9, 0) <= now.time() < dtime(15, 30)


def recently(path, minutes):
    try:
        return datetime.now() - datetime.fromtimestamp(Path(path).stat().st_mtime) < timedelta(minutes=minutes)
    except Exception:
        return False


def main():
    now = datetime.now()
    force = "--now" in sys.argv
    exp = expected_run(now)
    try:
        last = datetime.fromtimestamp(LATEST.stat().st_mtime)
    except Exception:
        last = datetime.min
    stale = last < exp
    if "--check" in sys.argv:
        print(f"마지막 갱신 {last:%Y-%m-%d %H:%M} / 돌았어야 할 점검 {exp:%Y-%m-%d %H:%M} → " + ("갱신이 필요해요" if stale else "최신이에요") + (" (지금은 장이 열려 있어서 장 마감 뒤에 해요)" if stale and market_open(now) else ""))
        return
    if not (force or stale):
        return
    if not force and market_open(now):
        return
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        st = {}
    if not force and st.get("last_try") and now - datetime.fromisoformat(st["last_try"]) < timedelta(minutes=50):
        return
    if not force and recently(D / "data" / "main.lock", 120):
        return   # 점검(main.py)이 돌고 있어요 (끝나면 잠금 파일이 지워져요)
    if not force and (recently(D / "run_log.txt", 10) or recently(D / "update_log.txt", 10) or recently(LATEST, 10)):
        return   # 다른 점검이 방금 돌았거나 돌고 있어요
    st["last_try"] = now.isoformat(timespec="seconds")
    STATE.parent.mkdir(exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"))
    log(f"따라잡기 시작 (마지막 갱신 {last:%m-%d %H:%M}, 돌았어야 할 점검 {exp:%m-%d %H:%M})")
    try:
        r = subprocess.run(["cmd", "/c", str(D / "run_auto.bat")], cwd=str(D), capture_output=True, timeout=3600, creationflags=FLAGS)
        log(f"끝 (결과 {r.returncode})")
    except Exception as e:
        log(f"실패: {str(e)[:120]}")


if __name__ == "__main__":
    main()
