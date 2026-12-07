"""깃허브 코드 찾기 점검: 왜 읽을 저장소가 0개인지 단계별로 보여줘요. 실행: python check_github.py"""
import inspect
import random

import github_scout as g
import config

print("1) 파일 버전:", "새 버전(라이선스를 검색에 직접 걸어요)" if "license" in inspect.signature(g.search).parameters else "예전 버전 (github_scout.py 를 덮어쓰지 않았어요)")
print("2) 토큰:", "있음" if g.has_token() else "없음 (.env 의 GITHUB_TOKEN 이 필요해요)")
try:
    print("3) 호출 한도:", g.rate_status())
except Exception as e:
    print("3) 호출 한도 확인 실패:", str(e)[:100])
cd = getattr(g, "COOLDOWN_UNTIL", 0)
import time
print("4) 한도 초과로 쉬는 중?:", "네, 약 %d초 더" % (cd - time.time()) if cd > time.time() else "아니요")
for q in ["trading strategy backtest", "swing trading strategy python", "risk management stop loss trailing stop backtest"]:
    for lic in (None, "mit"):
        try:
            if "license" in inspect.signature(g.search).parameters:
                r = g.search(q, 1, 10, license=lic)
            else:
                if lic:
                    continue
                r = g.search(q, 1, 10)
            lic_txt = ", ".join(sorted({x["license"] or "없음" for x in r}))
            print(f"5) 검색 [{q}]{' +license:mit' if lic else ''}: {len(r)}개, 라이선스 {lic_txt or '-'}, 별 {[x['stars'] for x in r][:5]}")
        except Exception as e:
            print(f"5) 검색 [{q}] 실패:", str(e)[:120])
print("6) 실제 고르기 시험:")
try:
    print("  ", [x["full"] for x in g.pick_code_repos("trading strategy backtest", set(), random.Random())] or "0개")
except Exception as e:
    print("   실패:", str(e)[:120])
