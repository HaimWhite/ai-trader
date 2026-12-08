"""파인튜닝 결과 자동 등록.
카글에서 받은 파일(.gguf, Modelfile)을 ai-trader 폴더 안의 ft 폴더(하위 폴더 포함)에 넣어 두면,
10분마다(advisor.py --poll) 확인해서 새 파일이 있으면 `ollama create codeeater-ft` 를 대신 실행하고 FT 버전(FT1, FT2…)으로 올려요.
- 파일이 아직 복사 중이면(크기가 바뀌거나 3분이 안 지났으면) 다음 확인 때로 미뤄요.
- Modelfile 이 없으면 기본 Modelfile 을 만들어요. 있으면 첫 줄(FROM)의 파일 이름을 실제 gguf 이름으로 맞춰 줘요.
- 같은 파일은 한 번만 등록해요 (data/ft_watch.json 에 기록).
- 직접 실행: python ft_watch.py          (지금 확인)
             python ft_watch.py --force  (이미 등록한 파일도 다시 등록)
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import config

FT_DIR = Path(__file__).parent / "ft"
STATE = config.DATA_DIR / "ft_watch.json"
NAME = "codeeater-ft"
SETTLE_SEC = 180
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MODELFILE = r'''FROM Qwen3-8B.Q4_K_M.gguf
TEMPLATE """{{- if .Messages }}
{{- if or .System .Tools }}<|im_start|>system
{{- if .System }}
{{ .System }}
{{- end }}
{{- if .Tools }}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {{ .Function }}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}<|im_end|>
{{ end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 -}}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ if .Content }}{{ .Content }}
{{- else if .ToolCalls }}<tool_call>
{{ range .ToolCalls }}{"name": "{{ .Function.Name }}", "arguments": {{ .Function.Arguments }}}
{{ end }}</tool_call>
{{- end }}{{ if not $last }}<|im_end|>
{{ end }}
{{- else if eq .Role "tool" }}<|im_start|>user
<tool_response>
{{ .Content }}
</tool_response><|im_end|>
{{ end }}
{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{{ end }}
{{- end }}
{{- else }}
{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ if .Prompt }}<|im_start|>user
{{ .Prompt }}<|im_end|>
{{ end }}<|im_start|>assistant
{{ end }}{{ .Response }}{{ if .Response }}<|im_end|>{{ end }}"""
PARAMETER stop "<|im_end|>"
PARAMETER stop "<|im_start|>"
PARAMETER temperature 0.6
PARAMETER min_p 0.0
PARAMETER top_k 20
PARAMETER top_p 0.95
PARAMETER repeat_penalty 1
'''


def _load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"done": []}


def _save(d):
    config.DATA_DIR.mkdir(exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def _find():
    """가장 최근에 받은 gguf 와 그 폴더를 찾아요. 없으면 None."""
    if not FT_DIR.exists():
        return None
    ggufs = [p for p in FT_DIR.rglob("*.gguf") if p.is_file()]
    if not ggufs:
        return None
    return max(ggufs, key=lambda p: p.stat().st_mtime)


def _fix_modelfile(folder, gguf):
    mf = folder / "Modelfile"
    if not mf.exists():   # 확장자가 붙어 받아진 경우도 찾아요 (Modelfile.txt, Modelfile (1) 등)
        alt = [p for p in folder.iterdir() if p.is_file() and p.name.lower().startswith("modelfile")]
        if alt:
            alt[0].rename(mf)
    if not mf.exists():
        mf.write_text(MODELFILE.replace("Qwen3-8B.Q4_K_M.gguf", gguf.name, 1), encoding="utf-8")
        return "기본 Modelfile 을 만들었어요"
    lines = mf.read_text(encoding="utf-8-sig").splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().upper().startswith("FROM "):
            if ln.strip()[5:].strip() != gguf.name:
                lines[i] = "FROM " + gguf.name
                mf.write_text("\n".join(lines) + "\n", encoding="utf-8")
                return "Modelfile 첫 줄을 실제 gguf 이름으로 고쳤어요"
            return ""
    mf.write_text("FROM " + gguf.name + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return "Modelfile 에 FROM 줄을 넣었어요"


def check(force=False):
    """새 파인튜닝 파일이 있으면 등록해요. 알려 줄 글 목록을 돌려줘요."""
    g = _find()
    if g is None:
        return []
    st = g.stat()
    sig = f"{g.name}|{st.st_size}|{int(st.st_mtime)}"
    d = _load()
    if sig in d["done"] and not force:
        return []
    if time.time() - st.st_mtime < SETTLE_SEC and not force:
        return []   # 아직 복사 중일 수 있어요
    if not force and d.get("pending") != sig:
        d["pending"] = sig   # 처음 본 파일은 한 번 더 지켜봐요 (다음 확인 때도 크기가 같으면 복사가 끝난 거예요)
        _save(d)
        return []
    note = _fix_modelfile(g.parent, g)
    try:
        r = subprocess.run(["ollama", "create", NAME, "-f", "Modelfile"], cwd=str(g.parent), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=1800, creationflags=FLAGS)
        ok = r.returncode == 0
        tail = (r.stdout + r.stderr).strip()[-200:]
    except Exception as e:
        ok, tail = False, str(e)[:200]
    msgs = []
    if ok:
        d["done"].append(sig)
        d.pop("pending", None)
        _save(d)
        msgs.append(f"파인튜닝 파일을 Ollama 에 등록했어요 ({g.name}). " + (note + ". " if note else "") + "곧 FT 버전으로 올라가요.")
        try:
            import codeknow
            msgs += codeknow.sync_ft()
        except Exception as e:
            msgs.append("FT 버전 올리기 오류: " + str(e)[:60])
    else:
        _save(d)
        msgs.append("파인튜닝 파일 등록에 실패했어요. 10분 뒤 다시 해 볼게요. 계속 안 되면 ft 폴더에서 ollama create codeeater-ft -f Modelfile 을 직접 해 보세요. (" + tail.replace("\n", " ") + ")")
        if d.get("fail_sig") == sig:
            msgs = []   # 같은 파일로 계속 실패하면 알림은 한 번만
        d["fail_sig"] = sig
        _save(d)
    return msgs


def poll():
    msgs = check()
    if msgs:
        try:
            import notify
            notify.send("하임님, " + " ".join(msgs), mention=True)
        except Exception:
            pass
    return msgs


if __name__ == "__main__":
    out = check(force="--force" in sys.argv)
    print(*(out or [f"새로 등록할 파인튜닝 파일이 없어요. ({FT_DIR} 폴더에 .gguf 파일을 넣어 주세요)"]), sep="\n")
