"""AI 설정 조정(advisor)이 제대로 도는지 확인해요: python check_advisor.py
고치는 건 아무것도 안 하고, 디스코드로 보내지도 않아요. 확인하는 것:
 1) 조정 범위가 지금 설정과 맞는지  2) 어떤 방식(Claude/규칙)으로 제안하는지  3) 최근 점검 기록과 '작동 상태' 시각
 4) 작업 스케줄러에서 금요일 점검·10분마다 승인 확인이 마지막으로 언제 돌았는지  5) 지금 점검을 하면 어떤 제안이 나올지(시험 계산)"""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import config
import advisor

D = Path(__file__).resolve().parent


def jread(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def tail(p, n=12):
    try:
        return Path(p).read_text(encoding="utf-8", errors="ignore").splitlines()[-n:]
    except Exception:
        return None


def section(t):
    print(f"\n=== {t} ===")


def main():
    problems = []
    section("1) 조정 범위 (설정이 범위 밖이면 조정이 적용되지 않아요)")
    for k, (lo, hi, step) in config.TUNABLE.items():
        v = getattr(config, k)
        ok = lo <= v <= hi
        print(f"{'[좋아요]' if ok else '[문제]  '} {k} = {v}  (조정 범위 {lo} ~ {hi}, 한 번에 {step})")
        if not ok:
            problems.append(f"{k} 가 조정 범위 밖이라 조정이 적용되지 않아요")
    if getattr(config, "TRAIL_OFF", False):
        print("[참고]   추적 손절이 꺼져 있어서 조정 대상에서 빠졌어요")

    section("2) 제안 방식")
    key = bool(advisor._env("ANTHROPIC_API_KEY"))
    print(f"ADVISOR_ENGINE = {config.ADVISOR_ENGINE} · .env 의 ANTHROPIC_API_KEY {'있음' if key else '없음'} -> 실제 방식: {advisor.engine_name()}")
    if advisor.engine_name() == "rules":
        print("(규칙 방식은 '최고 자산 대비 -10% 이하'이거나 '-3% 이상이면서 기본값에서 벗어났을 때'만 제안해요. 그 밖에는 '유지'가 나오는 게 정상이에요)")
    print(f"ADVISOR_AUTO_APPLY = {config.ADVISOR_AUTO_APPLY}  (False 면 디스코드에 '승인'이라고 답해야 적용돼요)")
    print("적용된 조정값(data/tuning.json):", jread(config.DATA_DIR / "tuning.json", {}) or "없음")

    section("3) 최근 점검 기록")
    log = jread(config.DATA_DIR / "tuning_log.json", [])
    if not log:
        print("점검 기록이 하나도 없어요. 금요일 점검이 한 번도 돌지 않았다는 뜻일 수 있어요.")
        problems.append("점검 기록이 없어요")
    for e in log[-6:]:
        ch = ", ".join(f"{k} {c['from']}->{c['to']}" for k, c in e.get("changes", {}).items()) or "변경 없음"
        print(f"- {e['time']} · {e['engine']} · {e['status']} · {ch} · {e.get('reason', '')[:70]}")
    st = jread(config.DATA_DIR / "status.json", {}).get("advisor")
    if st:
        age = (datetime.now() - datetime.strptime(st["time"], "%Y-%m-%d %H:%M:%S")).days
        print(f"작동 상태(advisor): 마지막 {st['time']} ({age}일 전) · {'성공' if st['ok'] else '실패'} · {st['note']}")
        if age > 8:
            problems.append(f"설정 점검이 {age}일째 안 돌았어요")
    else:
        print("작동 상태(advisor) 기록이 없어요.")
        problems.append("작동 상태 기록이 없어요")
    t = tail(D / "advisor_log.txt")
    print("advisor_log.txt 끝부분:" if t else "advisor_log.txt 가 없어요 (금요일 점검이 한 번도 안 돌았을 수 있어요)")
    for ln in t or []:
        print("   ", ln[:150])

    section("4) 작업 스케줄러")
    if sys.platform.startswith("win"):
        for name in ("AITraderAdvisor", "AITraderApprove"):
            cmd = (f"$t=Get-ScheduledTask -TaskName {name} -ErrorAction SilentlyContinue; if(-not $t){{'없음'}} else {{$i=Get-ScheduledTaskInfo -TaskName {name}; "
                   f"'상태=' + $t.State + ' · 마지막 실행=' + $i.LastRunTime + ' · 결과=' + $i.LastTaskResult + ' · 다음 실행=' + $i.NextRunTime}}")
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=30)
                out = (r.stdout or r.stderr).strip()
            except Exception as e:
                out = f"확인 못 했어요 ({e})"
            print(f"{name}: {out}")
            if out.startswith("없음"):
                problems.append(f"{name} 작업이 등록돼 있지 않아요")
        print("(결과=0 이면 정상 종료예요. 마지막 실행이 1999-11-30 이면 한 번도 안 돈 거예요)")
    else:
        print("Windows 가 아니라서 건너뛰어요.")
    t = tail(D / "approve_log.txt", 6)
    if t:
        print("approve_log.txt 끝부분:")
        for ln in t:
            print("   ", ln[:150])

    section("5) 지금 점검하면 나올 제안 (시험 계산, 아무것도 저장·전송하지 않아요)")
    try:
        ctx = advisor.build_context()
        print(f"기록일수 {ctx['기록일수']}일 · 최고 자산 대비 낙폭 {ctx['최고자산대비_낙폭_pct']}% · 최근 청산 {ctx['최근_청산']['건수']}건")
        ch, why = advisor.propose_rules(ctx)
        sane = advisor.sanitize(ch)
        print("규칙 방식 원안:", ch or "변경 없음", "·", why or "-")
        print("범위·폭 확인 뒤:", sane or "변경 없음")
        if ch and not sane:
            problems.append("제안이 나와도 범위 확인에서 모두 사라져요")
    except Exception as e:
        print("계산 실패:", e)
        problems.append(f"시험 계산 실패: {str(e)[:60]}")

    print()
    if problems:
        print(f"확인할 것 {len(problems)}개:")
        for p in problems:
            print(" -", p)
    else:
        print("문제는 보이지 않아요. 제안이 '유지'로만 오는 건 정상일 수 있어요.")


if __name__ == "__main__":
    main()
