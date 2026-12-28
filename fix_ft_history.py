"""파인튜닝 버전 기록 복구 (한 번만 실행하면 돼요).
상황: data/codeknow.json 의 'ft' 기록이 비어서, 이미 있던 모델(f3)이 FT1 로 다시 등록되고 '새 학습 데이터' 숫자도 잘못 0 근처로 리셋됐어요.
하는 일:
  1) Ollama 의 codeeater-ft:f1, f2, f3, f4... 이름표를 읽어서, 같은 모델을 가리키는 이름표는 가장 높은 번호 하나만 남기고 버전 기록을 다시 써요.
     (예: f2·f4·latest 가 같은 모델이면 f4 가 진짜 버전이고 f2 는 잘못 덮어씌워진 이름표예요.)
  2) 중복으로 남은 이름표는 지워요 (이름표만 지워요. 같은 모델을 가리키는 다른 이름표가 남아 있어서 모델 파일은 그대로예요).
  3) '마지막 파인튜닝 이후 새 데이터' 기준점(base)을 바로잡아요. 기본은 파인튜닝용 데이터를 만든 시점(prepared_n, 없으면 3544) 이에요.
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
    k0 = codeknow.read()
    base_new = (k0.get("train") or {}).get("prepared_n") or 3544
    if "--base" in sys.argv:
        base_new = int(sys.argv[sys.argv.index("--base") + 1])
    t = tags()
    k = codeknow.read()
    allf = []
    for n in range(1, 30):
        m = t.get(f"codeeater-ft:f{n}")
        if m:
            allf.append({"f": n, "tag": f"codeeater-ft:f{n}", "digest": m["digest"],
                         "date": (m.get("modified_at") or "")[:10] or datetime.now().strftime("%Y-%m-%d"), "data_n": None})
    keep = {}
    for x in allf:   # 같은 모델은 가장 높은 번호만 남겨요
        keep[x["digest"]] = x
    fts = sorted(keep.values(), key=lambda x: x["f"])
    drop = [x["tag"] for x in allf if x not in fts]
    cur = t.get("codeeater-ft:latest")
    if not fts or not cur:
        print("codeeater-ft:f숫자 이름표나 codeeater-ft:latest 가 없어서 아무것도 바꾸지 않았어요. (ollama list 를 보여 주세요)")
        return
    if fts[-1]["digest"] != cur["digest"]:
        print("주의: codeeater-ft:latest 가 마지막 이름표와 다른 모델이에요. 이 경우 직접 확인이 필요해서 멈출게요. (ollama list 를 보여 주세요)")
        return
    print("지금 기록:", [(x["f"], x["tag"]) for x in k["ft"]], "· 기준점(base)", (k["train"] or {}).get("base"), "· 새 데이터", codeknow.new_count(k))
    print("고친 기록:", [(x["f"], x["tag"], x["digest"][:12]) for x in fts], "· 기준점(base)", base_new, "· 새 데이터", max(0, codeknow.train_count() - base_new))
    print("지울 이름표:", ", ".join(drop) if drop else "없음")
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
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for tag in drop:
        subprocess.run(["ollama", "rm", tag], capture_output=True, timeout=60, creationflags=flags)
    print(f"\n고쳤어요. 이제 대시보드와 보고에는 FT{fts[-1]['f']} 로 나오고, 새 학습 데이터는 {codeknow.new_count(codeknow.read())}개예요.")


if __name__ == "__main__":
    main()
