"""AI 모델별 백테스트 결과를 모두 지우고 처음부터 다시 하게 해요 (설정이 바뀌어 옛 결과가 안 맞을 때).
- 지우기 전에 data/ai_bt_before_reset.json 으로 한 번 백업해 둬요 (이미 있으면 덮어쓰지 않아요).
- 실행: python ai_bt_reset.py   그다음 python ai_backtest.py --leftover (또는 작업 스케줄러가 18:00 에 이어서 해요)"""
import shutil

import ai_backtest as a
import config

p = config.DATA_DIR / "ai_bt.json"
bak = config.DATA_DIR / "ai_bt_before_reset.json"
if p.exists() and not bak.exists():
    shutil.copy(p, bak)
    print("백업:", bak.name)
out = a.load_out()
names = list(out.get("models", {}))
out["models"] = {}
a.save_out(out)
print(f"AI 백테스트 결과 {len(names)}개를 지웠어요 (최대 보유 종목 {config.MAX_POSITIONS}개 기준으로 처음부터 다시 해요).")
for n in names:
    print(" -", n)
