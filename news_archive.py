"""뉴스 보관함: 판단할 때마다 그 종목의 뉴스 제목과 판단 결과를 날짜 폴더에 글 파일로 남겨요.
- 위치: ai-trader\news\26.12.03\삼성전자_005930.txt  (폴더 이름은 년.월.일 순서, 종목마다 파일 하나, 그날 판단한 만큼 아래로 계속 이어 써요)
- 본 전략의 뉴스 판단, Ollama·코드이터(M, FT) 모델 판단, R(리서치) 요약이 모두 여기에 남아요.
- 깃허브에는 올리지 않아요 (news 폴더를 .gitignore 에 자동으로 넣어요). 저장에 실패해도 매매·판단에는 영향이 없어요.
- 같은 폴더의 _기록.jsonl 은 나중에 모델 학습·채점에 쓰려고 남기는 기계용 기록이에요 (한 줄 = 판단 한 번: 시각·종목·누가·결과·읽은 제목·점수).
- 보기: python news_archive.py            (오늘 폴더 목록)    python news_archive.py 26.12.03   (그날 폴더 목록)"""
import json
import re
import sys
from datetime import datetime

import config

ROOT = config.BASE_DIR / "news"
_ignored = [False]


def _ensure_ignore():
    """깃허브에 뉴스 폴더가 올라가지 않게 .gitignore 에 news/ 를 한 번 넣어 둬요."""
    if _ignored[0]:
        return
    _ignored[0] = True
    try:
        p = config.BASE_DIR / ".gitignore"
        text = p.read_text(encoding="utf-8") if p.exists() else ""
        if not any(ln.strip() in ("news/", "/news/", "news") for ln in text.splitlines()):
            with open(p, "a", encoding="utf-8") as f:
                f.write(("" if text.endswith("\n") or not text else "\n") + "news/\n")
    except Exception:
        pass


def _safe(s):
    return re.sub(r'[\\/:*?"<>|\s]+', "", str(s))[:30] or "x"


def folder(day=None):
    return ROOT / (day or datetime.now().strftime("%y.%m.%d"))


def save(code, name, heads, who, result_line, extra=None, data=None):
    """who: 누가 판단했는지(예 '본 전략(키워드)', 'Ollama qwen3:8b', 'R 리서치'), result_line: 판단 결과 한 줄, extra: 덧붙일 줄들"""
    try:
        _ensure_ignore()
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{_safe(name)}_{code}.txt"
        have = f.read_text(encoding="utf-8") if f.exists() else ""
        new = [h for h in (heads or []) if f"- {h}" not in have]
        lines = []
        if not have:
            lines.append(f"{name} ({code}) · {datetime.now():%Y-%m-%d} 뉴스와 판단 기록\n")
        lines.append(f"[{datetime.now():%H:%M:%S}] {who} → {result_line}")
        for e in (extra or []):
            lines.append(f"    {e}")
        if not heads:
            lines.append("    (관련 뉴스 제목이 없었어요)")
        elif new:
            lines.append("    읽은 뉴스 제목:" if not have else "    새로 읽은 뉴스 제목:")
            lines.extend(f"    - {h}" for h in new)
        else:
            lines.append("    (읽은 뉴스 제목은 위에 적은 것과 같아요)")
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n\n")
        # 나중에 학습·채점에 쓰기 쉽도록 같은 내용을 한 줄짜리 기계용 기록(_기록.jsonl)으로도 남겨요 (그날 모든 종목이 한 파일)
        rec = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "code": code, "name": name, "who": who, "result": result_line, "heads": list(heads or [])}
        if data:
            rec["data"] = data
        with open(d / "_기록.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    day = sys.argv[1] if len(sys.argv) > 1 else None
    d = folder(day)
    if not d.exists():
        print("그 날짜 폴더가 아직 없어요:", d)
        print("있는 날짜:", ", ".join(sorted(p.name for p in ROOT.glob("*"))) if ROOT.exists() else "(없음)")
        return
    files = sorted(d.glob("*.txt"))
    print(f"{d} : 종목 {len(files)}개")
    for p in files:
        print("  ", p.name)


if __name__ == "__main__":
    main()
