"""구글 뉴스를 실제로 읽고 있는지 한 번에 점검합니다.   실행: python check_news.py
확인하는 것: ① 지금 구글 뉴스에 접속되는지(두 가지 읽기 방식 모두) ② 마지막으로 뉴스를 읽은 기록(리서치·뉴스 판단)
③ news 폴더(날짜별 보관함)에 오늘 글이 쌓이는지 ④ 종목별로 제목을 몇 개 읽었는지"""
import json
from datetime import datetime

import config


def load(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def main():
    print("== 구글 뉴스 점검 ==")
    # ① 지금 접속되는지
    try:
        import news
        h = news.fetch_headlines("삼성전자")
        print(f"[접속·뉴스 판단용] 삼성전자 최근 3일 제목 {len(h)}개" + (f" 예: {h[0][:50]}" if h else " (0개: 구글이 막았거나 검색 결과가 없어요)"))
    except Exception as e:
        print("[접속·뉴스 판단용] 실패:", str(e)[:80])
    try:
        import research
        h = research.fetch("삼성전자")
        print(f"[접속·리서치용] 삼성전자 최근 7일 제목 {len(h)}개" + (f" 예: {h[0][:50]}" if h else " (0개)"))
    except Exception as e:
        print("[접속·리서치용] 실패:", str(e)[:80])

    # ② 리서치(R) 기록
    st = load(config.DATA_DIR / "research_state.json", None)
    if not st or not st.get("days"):
        print("[리서치 기록] 아직 없어요 (R 계좌가 한 번도 돌지 않았어요)")
    else:
        days = sorted(st["days"])
        last = st["days"][days[-1]]
        nh = [len(e.get("heads", [])) for e in last.values()]
        zero = [e.get("name", c) for c, e in last.items() if not e.get("heads")]
        print(f"[리서치 기록] {len(days)}일 쌓임, 마지막 {days[-1]}: 종목 {len(last)}개, 제목 평균 {sum(nh) / max(1, len(nh)):.1f}개")
        if zero:
            print(f"   제목을 하나도 못 읽은 종목 {len(zero)}개: {', '.join(zero[:8])}" + (" ..." if len(zero) > 8 else ""))
    sh = load(config.DATA_DIR / "news_shadow.json", None)
    if sh:
        rows = sh if isinstance(sh, list) else sh.get("rows") or sh.get("log") or []
        print(f"[뉴스 판단 기록] {len(rows)}건" + (f", 마지막 {str(rows[-1].get('date', ''))[:16]}" if rows and isinstance(rows[-1], dict) else ""))

    # ③ news 폴더
    root = config.BASE_DIR / "news"
    if not root.exists():
        print("[news 폴더] 아직 없어요 (뉴스 판단이나 R 이 돌아야 생겨요)")
    else:
        dirs = sorted([d for d in root.iterdir() if d.is_dir()])
        print(f"[news 폴더] 날짜 폴더 {len(dirs)}개")
        for d in dirs[-4:]:
            files = [f for f in d.glob("*.txt")]
            newest = max((f.stat().st_mtime for f in d.iterdir()), default=0)
            print(f"   {d.name}: 종목 파일 {len(files)}개, 마지막 기록 {datetime.fromtimestamp(newest):%m-%d %H:%M}" if newest else f"   {d.name}: 비어 있어요")
    print("\n읽는 방법: 뉴스 판단은 평일 16:00 / 12:00 작업에서, 리서치(R)는 R 계좌가 돌 때 같이 읽어요. 장이 없는 날에는 새로 안 읽는 게 정상이에요.")


if __name__ == "__main__":
    main()
