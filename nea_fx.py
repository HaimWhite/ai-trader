"""네아(AI 주식 프로그램)가 달러 그리드 자료를 읽는 연결 파일입니다.

읽기만 하고 거래나 설정은 바꾸지 않습니다. 그리드 기록은 주식 계좌와 별개이므로
주식 계좌의 자산이나 수익률에 더하지 마세요.

fx_data()        현재 상태와 최근 거래를 숫자로 돌려줍니다 (대시보드용)
fx_context(말)   달러 그리드 이야기일 때만 AI에게 줄 참고 글을 돌려줍니다 (대화용)
"""
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path

GRID_FOLDER = r"D:\fx-grid"   # 그리드 폴더가 다른 곳이면 여기만 바꾸세요
_here = Path(__file__).resolve().parent
FOLDER = _here if (_here / "fx_grid.py").exists() else Path(os.environ.get("FX_GRID_DIR", GRID_FOLDER))
TRIGGERS = ("그리드", "달러", "환율", "환전", "키움")


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def fx_data(trades=20):
    """{"상태": {...} 또는 None, "켜짐": True/False, "최근거래": [...]} 최근 거래가 앞에 옵니다."""
    d, rows = _read(FOLDER / "data" / "status.json"), []
    try:
        with (FOLDER / "data" / "trades.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))[-trades:][::-1]
    except OSError:
        pass
    for row in rows:
        for k in ("환율", "달러", "수수료", "수익", "보유칸", "현금"):
            row[k] = float(row[k]) if row[k] else None
    return {"상태": d, "켜짐": bool(d) and _minutes(d) < 5, "최근거래": rows}


def _minutes(d):
    beat = datetime.fromisoformat(d["마지막신호"])
    return int((datetime.now(beat.tzinfo) - beat).total_seconds() // 60)


def status_text():
    d = _read(FOLDER / "data" / "status.json")
    if not d:
        return "달러 그리드 현재 상태: 기록이 아직 없음"
    minutes = _minutes(d)
    alive = "켜져 있음" if minutes < 5 else f"꺼져 있는 것 같음 (마지막 신호 {minutes}분 전, 아래 숫자는 그때 기준)"

    def won(x, form=",.0f"):
        return "없음" if x is None else f"{x:{form}}원"
    return "\n".join([
        f"달러 그리드 현재 상태 (가상 계좌, 주식 계좌와 별개): {alive}",
        f"- 환율 {won(d['환율'], ',.2f')} ({d['환율시각'] or '-'} 기준), {d['환율상태']}",
        f"- 총 자산 {won(d['총자산'])}, 전체 손익 {won(d['전체손익'], '+,.0f')} ({d['수익률']:+.2f}%)",
        f"- 확정 수익 {won(d['확정수익'], '+,.0f')}, 평가 손익 {won(d['평가손익'], '+,.0f')}, 낸 수수료 {won(d['낸수수료'])}",
        f"- 보유 {d['보유달러']:,g}달러 ({d['보유칸']}/{d['최대칸']}회), 매수 {d['매수횟수']}번, 매도 {d['매도횟수']}번",
        f"- 다음 매수 {won(d['다음매수가'], ',.2f')}, 다음 매도 {won(d['다음매도가'], ',.2f')}, 운영 시간 {d['운영시간']}"])


def knowledge_text(question, limit=3):
    q = question.lower().replace(" ", "")
    items = (_read(FOLDER / "fx_knowledge.json") or {}).get("항목", [])
    scored = [(sum(w in q for w in i["키워드"]), i) for i in items]
    best = sorted((x for x in scored if x[0]), key=lambda x: -x[0])[:limit]
    return "\n".join(f"- {i['주제']} [{i['상태']}]: {i['내용']}" for _, i in best)


def fx_context(question):
    if not any(w in question for w in TRIGGERS):
        return ""
    facts = knowledge_text(question)
    return ("[달러 그리드 참고 자료] 아래 내용에 있는 숫자만 쓰고, 없는 것은 모른다고 말하세요.\n"
            + status_text() + ("\n관련 지식\n" + facts if facts else ""))


if __name__ == "__main__":
    print(fx_context(" ".join(sys.argv[1:]) or "달러 그리드 지금 어때?"))
