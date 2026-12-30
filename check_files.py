"""새 파일이 제대로 들어갔는지 확인해요: python check_files.py
각 파일이 있는지, 그리고 최신판에만 있는 표시(글귀)가 들어 있는지 봐요. 고치는 건 아무것도 안 해요."""
from datetime import datetime
from pathlib import Path

D = Path(__file__).resolve().parent
# (파일, [최신판에만 있는 글귀...], 설명)
CHECKS = [
    ("small_account.py", ["run_combo", "GRID_LOTS", "5_000_000", "30_000"], "소액 계좌 500만원+매일 3만원, 소액+그리드"),
    ("usd_grid.py", ["def _use(tag)", "combo"], "그리드 별도 계좌 지원"),
    ("main.py", ["run_combo", "small_account.run("], "소액+그리드 호출"),
    ("index.html", ["cbbox", "load(\"combo_view\")", "500만원으로 시작"], "대시보드 테스트 탭"),
    ("master.py", ["combo_text", "500만원 + 매일 3만원"], "관리자"),
    ("backup.py", ["combo_account.json"], "백업 목록"),
    ("notify.py", ["split_message"], "디스코드 긴 글 나눔"),
    ("codeeater.py", ["daily"], "코드이터 하루 탐색 수"),
    ("run_codeeater.bat", ["APPLY_RC"], "금요일 적용 결과 반환"),
    ("backtest.py", ["trail_reentry"], "백테스트 가설용"),
    ("gap_year.py", [], "연도별 격차"),
    ("universe_test.py", ["PIT"], "2016 대형주 시험"),
    ("strategy_lab.py", [], "전략 연구실"),
    ("ledger.py", [], "실돈 장부"),
    ("catchup.py", ["expected_run"], "놓친 점검 따라잡기"),
    ("register_catchup.py", [], "따라잡기 작업 등록"),
    ("fix_ft_history.py", [], "FT 기록 복구"),
    ("update_all.bat", ["gap_year.py"], "5단계 갱신"),
]


def main():
    bad = 0
    for name, marks, desc in CHECKS:
        p = D / name
        if not p.exists():
            print(f"[없음]   {name}  ({desc})")
            bad += 1
            continue
        s = p.read_text(encoding="utf-8", errors="ignore")
        miss = [m for m in marks if m not in s]
        t = datetime.fromtimestamp(p.stat().st_mtime).strftime("%m-%d %H:%M")
        if miss:
            print(f"[옛 버전] {name}  ({desc}) · 수정 {t} · 빠진 표시: {', '.join(miss)}")
            bad += 1
        else:
            print(f"[좋아요] {name}  · 수정 {t}")
    print()
    print("모두 최신이에요." if not bad else f"{bad}개를 확인해 주세요. '없음'은 파일을 넣고, '옛 버전'은 최신 파일로 덮어쓰세요.")


if __name__ == "__main__":
    main()
