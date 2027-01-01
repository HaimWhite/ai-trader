"""새 파일이 제대로 들어갔는지 확인해요: python check_files.py
각 파일이 있는지, 그리고 최신판에만 있는 표시(글귀)가 들어 있는지 봐요. 고치는 건 아무것도 안 해요.
python check_files.py --notify : 오래된 파일이 있으면 디스코드로 알려줘요 (하루에 한 번, 문제가 없으면 조용해요).
main.py 가 점검을 마칠 때마다 이 알림을 자동으로 불러요."""
import json
import sys
from datetime import datetime
from pathlib import Path

D = Path(__file__).resolve().parent
# (파일, [최신판에만 있는 글귀...], 설명)
CHECKS = [
    ("small_account.py", ["run_combo", "GRID_LOTS", "5_000_000", "30_000"], "소액 계좌 500만원+매일 3만원, 소액+그리드"),
    ("usd_grid.py", ["def _use(tag)", "combo"], "그리드 별도 계좌 지원"),
    ("main.py", ["run_combo", "small_account.run(", "_acquire_run_lock", "notify_if_old", "ai_forecast"], "소액+그리드 호출, 중복 실행 막기, 오래된 파일 알림"),
    ("config.py", ["TRAIL_OFF", "AI_VR_MODELS", "(3, 15, 1)", "AI_FC_MODELS", "PRICE_CACHE_DIR", "STOP_LOSS_PCT = -0.10", "GAP_MODE = None"], "추적손절 끄기, V+R 계좌, 설정 조정 범위"),
    ("check_advisor.py", [], "AI 설정 조정 점검"),
    ("market.py", ["_cache_read", "_download"], "시세 저장해 두기"),
    ("price_cache.py", [], "저장한 시세 관리"),
    ("ai_forecast.py", ["def history", "sdir_ok"], "AI 가격 예측 비교"),
    ("stop_test.py", ["stop_cooldown"], "손절선 시험"),
    ("cooldown_test.py", ["HALVES"], "재진입 일수 시험"),
    ("ai_trader.py", ["vr_models_to_run"], "V+R 계좌"),
    ("majority.py", ["V+R+"], "다수결에 V+R"),
    ("ai_bt_reset.py", [], "AI 백테스트 초기화"),
    ("filter_test.py", ["stop_cooldown"], "갭 필터·손절 재진입 시험"),
    ("after_close.bat", ["after_close_git"], "마감 후 한 번에 점검"),
    ("index.html", ["cbbox", "load(\"combo_view\")", "500만원으로 시작", "renderAiForecast"], "대시보드 테스트 탭"),
    ("master.py", ["combo_text", "500만원 + 매일 3만원", "RUN_CMDS", "ai_bt_start", "ai_forecast.py"], "관리자 (명령 실행 포함)"),
    ("backup.py", ["combo_account.json"], "백업 목록"),
    ("notify.py", ["split_message"], "디스코드 긴 글 나눔"),
    ("codeeater.py", ["daily"], "코드이터 하루 탐색 수"),
    ("run_codeeater.bat", ["APPLY_RC"], "금요일 적용 결과 반환"),
    ("backtest.py", ["trail_reentry", "stop_cooldown", "추적 손절 없음"], "백테스트 (손절 재진입 옵션)"),
    ("gap_year.py", [], "연도별 격차"),
    ("universe_test.py", ["PIT"], "2016 대형주 시험"),
    ("strategy_lab.py", [], "전략 연구실"),
    ("ledger.py", [], "실돈 장부"),
    ("catchup.py", ["expected_run", "main.lock"], "놓친 점검 따라잡기"),
    ("register_catchup.py", [], "따라잡기 작업 등록"),
    ("fix_ft_history.py", [], "FT 기록 복구"),
    ("update_all.bat", ["gap_year.py"], "5단계 갱신"),
]


def scan():
    """(문제 목록, 전체 줄 목록). 문제 하나는 (이름, 종류, 설명, 빠진 표시, 수정 시각)."""
    probs, lines = [], []
    for name, marks, desc in CHECKS:
        p = D / name
        if not p.exists():
            lines.append(f"[없음]   {name}  ({desc})")
            probs.append((name, "없음", desc, [], ""))
            continue
        s = p.read_text(encoding="utf-8", errors="ignore")
        miss = [m for m in marks if m not in s]
        t = datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M")
        if miss:
            lines.append(f"[옛 버전] {name}  ({desc}) · 수정 {t} · 빠진 표시: {', '.join(miss)}")
            probs.append((name, "옛 버전", desc, miss, t))
        else:
            lines.append(f"[좋아요] {name}  · 수정 {t}")
    return probs, lines


def notify_if_old():
    """오래된(또는 없는) 파일이 있으면 디스코드로 알려요. 하루에 한 번만 보내고, 문제가 없으면 아무것도 안 보내요."""
    import config
    import notify
    probs, _ = scan()
    st = config.DATA_DIR / "check_files_state.json"
    today = datetime.now().strftime("%Y-%m-%d")
    if not probs:
        if st.exists():
            st.unlink()   # 다 해결됐으면 기록을 지워서, 다음에 또 생기면 바로 알려요
        return False
    try:
        last = json.loads(st.read_text(encoding="utf-8")).get("date")
    except Exception:
        last = None
    if last == today:
        return False
    rows = []
    for name, kind, desc, miss, t in probs:
        rows.append(f"- {name}: {kind}" + (f" (수정 {t})" if t else "") + f" · {desc}")
    msg = ("하임님, 최신 파일로 바꾸지 않은 게 있는 것 같아요.\n" + "\n".join(rows) +
           "\n\n받은 최신 파일을 폴더에 덮어쓰고, 확인은 python check_files.py 로 해 주세요. 알림은 하루에 한 번만 보내요.")
    ok = notify.send(msg, mention=False)
    if ok:
        st.parent.mkdir(exist_ok=True)
        st.write_text(json.dumps({"date": today, "files": [p[0] for p in probs]}, ensure_ascii=False), encoding="utf-8")
    return ok


def main():
    probs, lines = scan()
    for ln in lines:
        print(ln)
    print()
    print("모두 최신이에요." if not probs else f"{len(probs)}개를 확인해 주세요. '없음'은 파일을 넣고, '옛 버전'은 최신 파일로 덮어쓰세요.")
    if "--notify" in sys.argv:
        print("디스코드로 알렸어요." if notify_if_old() else "알림은 보내지 않았어요. (문제가 없거나 오늘 이미 보냈어요)")


if __name__ == "__main__":
    main()
