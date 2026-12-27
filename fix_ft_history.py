"""파인튜닝 버전 기록 복구 (한 번만 실행하면 돼요).
상황: data/codeknow.json 의 'ft' 기록이 비어서, 이미 있던 모델(f3)이 FT1 로 다시 등록되고 '새 학습 데이터' 숫자도 잘못 0 근처로 리셋됐어요.
하는 일:
  1) Ollama 에 있는 codeeater-ft:f2, f3 (있으면 f4... 도) 를 읽어서 버전 기록을 FT2, FT3 으로 다시 써요.
  2) 틀리게 붙은 이름표 codeeater-ft:f1 은 지워요 (같은 파일을 가리키는 이름표일 뿐이라 모델 용량은 안 줄어요. f3 과 같은 모델이라서 지워도 돼요).
  3) '마지막 파인튜닝 이후 새 데이터' 기준점(base)을 바로잡아요. 기본은 3472-1521=1951 (12/23 보고의 1521개 기준 추정치, 오차 약 100개).
실행:  python fix_ft_history.py            (확인만: 무엇을 바꿀지 보여 줘요)
       python fix_ft_history.py --apply    (실제로 고쳐요, 고치기 전 codeknow.json 을 백업해요)
       python fix_ft_history.py --apply --base 1900   (기준점을 직접 정할 때)
"""
import json
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime

import codeknow
import config


def tags():
    base = (getattr(config, "OLLAMA_URL", None) or "http://localhost:11434").rstrip("/")
    d = json.load(urllib.request.urlopen(base + "/api/tags", timeout=10))
    return {m["name"]: m for m in d.get("models", [])}


def main():
    apply = "--apply" in sys.argv
    base_new = 3472 - 1521
    if "--base" in sys.argv:
        base_new = int(sys.argv[sys.argv.index("--base") + 1])
    t = tags()
    k = codeknow.read()
    fts = []
    for n in range(2, 20):
        m = t.get(f"codeeater-ft:f{n}")
        if m:
            fts.append({"f": n, "tag": f"codeeater-ft:f{n}", "digest": m["digest"],
                        "date": (m.get("modified_at") or "")[:10] or datetime.now().strftime("%Y-%m-%d"), "data_n": None})
    cur = t.get("codeeater-ft:latest")
    if not fts or not cur:
        print("codeeater-ft:f2 이상의 이름표나 codeeater-ft:latest 가 없어서 아무것도 바꾸지 않았어요. (ollama list 를 보여 주세요)")
        return
    if fts[-1]["digest"] != cur["digest"]:
        print("주의: codeeater-ft:latest 가 마지막 이름표와 다른 모델이에요. 이 경우 직접 확인이 필요해서 멈출게요. (ollama list 를 보여 주세요)")
        return
    print("지금 기록:", [(x["f"], x["tag"]) for x in k["ft"]], "· 기준점(base)", (k["train"] or {}).get("base"), "· 새 데이터", codeknow.new_count(k))
    print("고친 기록:", [(x["f"], x["tag"], x["digest"][:12]) for x in fts], "· 기준점(base)", base_new, "· 새 데이터", max(0, codeknow.train_count() - base_new))
    print("지울 이름표: codeeater-ft:f1" if "codeeater-ft:f1" in t else "지울 이름표 없음")
    if not apply:
        print("\n확인만 했어요. 실제로 고치려면: python fix_ft_history.py --apply")
        return
    shutil.copy(codeknow.KNOW, str(codeknow.KNOW) + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M"))
    k["ft"] = fts
    k["train"]["base"] = base_new
    for key in ("msg_id", "asked_n", "asked_date"):
        k["train"][key] = None
    k["train"]["status"] = ""
    k["train"]["prepared_n"] = None
    k["train"]["acked"] = []
    codeknow.write(k)
    if "codeeater-ft:f1" in t:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["ollama", "rm", "codeeater-ft:f1"], capture_output=True, timeout=60, creationflags=flags)
    print(f"\n고쳤어요. 이제 대시보드와 보고에는 FT{fts[-1]['f']} 로 나오고, 새 학습 데이터는 {codeknow.new_count(codeknow.read())}개예요.")


if __name__ == "__main__":
    main()
