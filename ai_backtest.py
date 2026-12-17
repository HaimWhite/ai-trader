"""AI 모델별 백테스트: 본 전략 백테스트와 같은 기간·같은 원금·같은 수수료/세금/슬리피지로,
Ollama 모델(Ollama, M, FT)이 '매주 금요일 종가까지의 데이터만 보고' 다음 거래일 시가에 낼 주문을 정하면 어떻게 됐을지 돌려 봐요.
- 결과는 data/ai_bt.json 에 쌓이고, 대시보드 'AI 연구' 탭의 모델별 보유 종목 아래에 나와요.
- 이어하기: 중간에 꺼져도 (PC 종료, 창 닫기, Ctrl+C) 다시 실행하면 멈춘 주부터 이어서 해요. 한 주 판단이 끝날 때마다 저장해요.
- 시간: 모델 하나에 판단이 약 550번(주 단위, 기간 약 10년 반) 필요해서 모델당 3~8시간쯤 걸려요. 모델이 여럿이라 며칠에 걸쳐 이어서 돌아요(남은 시간 모드가 알아서 이어 가요).
- 한계(대시보드에도 적어 둬요): ① 모델이 옛날 시장을 학습 중에 봤을 수 있어요(종목 이름만 보여 주고 날짜는 숨기지만 완전하지 않아요) ② FT 는 같은 기간의 기록으로 학습했을 수 있어요 ③ 실제 매매 질문에 들어가는 '과거 유사 통계'와 리서치 요약은 뺐어요(그 시점의 정보만 쓰려고) ④ 주 1회 판단이라 실제(매일 판단)와는 달라요.
- 대상: ① 일반 모델(Ollama, M, FT) ② V+모델 계좌(V+M, V+FT)를 코드이터 V 버전마다. 단기선·장기선이 같은 V 들은 V+ 조건이 같아서 한 번만 돌려요. R 계좌는 과거 뉴스가 없어서 제외.
- V 버전 자체의 백테스트(숫자 전략, 몇 분)는 매번 먼저 돌아서 data/v_bt.json 에 저장돼요. 새 V 가 생기면 자동으로 늘어요.
- 자동 실행: 평일 18:00 작업이 --leftover 로 돌려요. 평일 낮(08:30~17:30)에는 시작하지 않고, 다음 평일 08:30 에 멈춰요 (금요일 저녁에 시작하면 월요일 아침까지).
- 실행: python ai_backtest.py                 (전부 이어서)
        python ai_backtest.py --v-only        (V 버전 숫자 백테스트만)
        python ai_backtest.py --vplus         (V+M, V+FT 일감만 먼저: 새 V 부터)
        python ai_backtest.py --leftover      (남은 시간 모드)
        python ai_backtest.py --model codeeater-ft:latest   (한 모델만, 쉼표로 여러 개: --model a,b)
        python ai_backtest.py --free-only     (V+ 는 빼고 일반 모델만)
        python ai_backtest.py --hours 3       (3시간만 하고 멈춤, 다음에 이어서)
        python ai_backtest.py --status        (진행 상황)
        python ai_backtest.py --reset qwen3:8b   (그 모델 결과를 지우고 처음부터)"""
import json
import os
import sys
import tempfile
import time
from datetime import datetime

import pandas as pd

import config
import llm
import ai_trader as ai
from broker import PaperBroker

OUT = config.DATA_DIR / "ai_bt.json"
LOCK = os.path.join(tempfile.gettempdir(), "ai_trader_aibt.lock")
RETRY = 2
KEEP_NOTES = 30


class MemBroker(PaperBroker):
    """파일을 건드리지 않는 메모리 전용 가상 계좌 (수수료·세금·슬리피지는 PaperBroker 와 똑같이 적용)"""

    def __init__(self, account=None):
        self.account = account or {"cash": config.INITIAL_CASH, "positions": {}}
        self.trades, self.history = [], []

    def save(self):
        pass


class Stop(Exception):
    pass


# ---------- 데이터 ----------
def load_frames():
    import backtest
    return backtest.load_data()


def backtest_info():
    try:
        return json.load(open(config.DATA_DIR / "backtest.json", encoding="utf-8"))
    except Exception:
        return None


def week_ends(frames, start, long_ma):
    """매주 마지막 거래일(보통 금요일) 목록. 아직 끝나지 않은 이번 주는 빼요."""
    idx = pd.DatetimeIndex(sorted(set().union(*[set(df.index) for df in frames.values()])))
    if start is None:
        start = idx[min(long_ma, len(idx) - 1)]
    s = pd.Series(idx, index=idx)
    s = s[s.index >= start]
    wk = s.groupby([s.index.isocalendar().year, s.index.isocalendar().week]).max()
    days = sorted(wk.tolist())
    if days and days[-1] == idx[-1] and days[-1].weekday() != 4:
        days = days[:-1]   # 이번 주가 아직 안 끝났어요
    return pd.Timestamp(start), days


def price_at(frames, code, d):
    c = frames[code]["Close"]
    i = c.index.searchsorted(d, side="right") - 1
    return float(c.iloc[i]) if i >= 0 else None


def prices_at(frames, d):
    out = {}
    for code in frames:
        p = price_at(frames, code, d)
        if p is not None:
            out[code] = p
    return out


# ---------- 결과 파일 ----------
def load_out():
    try:
        return json.load(open(OUT, encoding="utf-8"))
    except Exception:
        return {"models": {}}


def save_out(out):
    config.DATA_DIR.mkdir(exist_ok=True)
    tmp = str(OUT) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)


def metrics(curve):
    """curve: [[날짜, 평가금액], ...]"""
    if len(curve) < 2:
        return {"total": None, "cagr": None, "mdd": None, "final": curve[-1][1] if curve else None}
    s = pd.Series([v for _, v in curve], index=pd.to_datetime([d for d, _ in curve]))
    years = (s.index[-1] - s.index[0]).days / 365.25
    total = s.iloc[-1] / s.iloc[0] - 1
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1 if years > 0 else 0
    mdd = (s / s.cummax() - 1).min()
    return {"total": round(total * 100, 2), "cagr": round(cagr * 100, 2), "mdd": round(float(mdd) * 100, 2), "final": round(float(s.iloc[-1]))}


def strategy_on(dates):
    """본 전략 백테스트 곡선을 같은 날짜에 맞춰 원금 기준으로 다시 맞춰요 (같은 기간 비교용)"""
    bt = backtest_info()
    if not bt or not bt.get("curve"):
        return None
    ser = pd.Series({pd.Timestamp(r["date"]): r["strategy"] for r in bt["curve"]}).sort_index()
    rows = []
    for d in dates:
        i = ser.index.searchsorted(pd.Timestamp(d), side="right") - 1
        if i < 0:
            return None
        rows.append(float(ser.iloc[i]))
    base = rows[0]
    return [[d, round(config.INITIAL_CASH * v / base)] for d, v in zip(dates, rows)]


# ---------- 생존자 편향 걷어내기용 기준선 ----------
def baselines(frames, dates, paths=500, hold=4, seed=7):
    """종목 목록이 '지금 시점에서 잘된 종목' 위주로 골라져서 과거 성적이 부풀려지는 걸 보정해 보려는 비교선이에요.
    - ew: 목록 전체를 매주 동일 비중으로 들고 있었을 때 (수수료 제외 = 기준선에게 유리하게)
    - rand: 같은 목록에서 AI 계좌와 같은 수(MAX_POSITIONS)의 종목을 무작위로 골라 4주씩 들고 있다가 다시 뽑기를 500번 한 결과의 10·25·50·75·90% 선 (수수료·세금·슬리피지 반영)
    AI 나 전략이 이 두 선보다 얼마나 앞서는지가 '목록 덕이 아닌 실력'이에요. dates 는 모델 곡선과 같은 날짜(시작일 + 매주 금요일)."""
    import numpy as np
    codes = list(frames)
    n = len(dates)
    if n < 3:
        return None
    P = np.full((n, len(codes)), np.nan)
    for j, c in enumerate(codes):
        for i, d in enumerate(dates):
            p = price_at(frames, c, pd.Timestamp(d))
            if p is not None:
                P[i, j] = p
    R = P[1:] / P[:-1] - 1                      # (n-1) x 종목: 주간 수익률 (한쪽이라도 가격이 없으면 NaN)
    ok = ~np.isnan(R)
    Rz = np.where(ok, R, 0.0)
    k = min(config.MAX_POSITIONS, len(codes))
    cost = np.array([config.fee_rate(c) * 2 + config.sell_tax_rate(c) + 2 * config.SLIPPAGE_RATE for c in codes])   # 한 번 사고팔 때의 비용
    base = float(config.INITIAL_CASH)
    ew, v = [base], base
    for t in range(n - 1):
        m = ok[t].sum()
        v *= 1 + (Rz[t].sum() / m if m else 0.0)
        ew.append(round(v))
    rng = np.random.default_rng(seed)
    curves = np.empty((paths, n))
    curves[:, 0] = 1.0
    total = np.ones(paths)
    slot = np.zeros((paths, k))
    pick = np.zeros((paths, k), dtype=int)
    for t in range(n - 1):
        if t % hold == 0:   # 새로 뽑기: 지금 가격이 있고 다음 주 가격도 있는 종목 중에서
            cand = np.flatnonzero(ok[t])
            if len(cand) == 0:
                cand = np.arange(len(codes))
            kk = min(k, len(cand))
            rnd = rng.random((paths, len(cand)))
            sel = cand[np.argpartition(rnd, kk - 1, axis=1)[:, :kk]]
            if kk < k:
                sel = np.concatenate([sel, np.repeat(sel[:, :1], k - kk, axis=1)], axis=1)
            pick = sel
            total = total * (1 - cost[pick].mean(axis=1))
            slot = np.repeat((total / k)[:, None], k, axis=1)
        slot = slot * (1 + Rz[t][pick])
        total = slot.sum(axis=1)
        curves[:, t + 1] = total
    q = np.percentile(curves, [10, 25, 50, 75, 90], axis=0) * base
    return {"dates": [pd.Timestamp(d).strftime("%Y-%m-%d") for d in dates], "ew": ew,
            "rand": {str(p): [round(float(x)) for x in row] for p, row in zip((10, 25, 50, 75, 90), q)},
            "paths": paths, "k": k, "hold": hold, "n_stocks": len(codes)}


def publish(out, start, days):
    out["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    out["period"] = [start.strftime("%Y-%m-%d"), (days[-1] if days else start).strftime("%Y-%m-%d")]
    out["total_weeks"] = len(days)
    for m, st in out["models"].items():
        st["m"] = metrics(st["curve"])
        st["done"] = st.get("done", 0)
        st["strategy"] = strategy_on([d for d, _ in st["curve"]])
        st["sm"] = metrics(st["strategy"]) if st["strategy"] else None
    save_out(out)


# ---------- 판단 ----------
def decide(model, system, prompt):
    """모델에게 묻고 답 글자를 돌려줘요. 응답이 없으면 두 번 더 물어보고, 그래도 안 되면 None(그 주는 주문 없음으로 기록). 연결이 끊기면 Stop."""
    for _ in range(RETRY + 1):
        if llm._state["off"]:
            raise Stop("Ollama 에 연결하지 못했어요. Ollama 를 켜고 다시 실행하면 이어서 해요.")
        text = llm.chat(system, prompt, json_mode=True, timeout=config.OLLAMA_TRADER_TIMEOUT, model=model)
        if text:
            return text
        err = llm._state.get("err", "")
        if "연속" in err:   # 시간 초과가 이어지면 잠깐 쉬었다가 다시 (모델을 불러오는 중일 수 있어요)
            llm._fails.clear()
            time.sleep(20)
    if llm._state["off"]:
        raise Stop("Ollama 에 연결하지 못했어요. Ollama 를 켜고 다시 실행하면 이어서 해요.")
    return None


def lock_ok():
    try:
        if time.time() - os.stat(LOCK).st_mtime < 300:
            return False
    except Exception:
        pass
    return True


def touch_lock():
    try:
        open(LOCK, "w").write(str(os.getpid()))
    except Exception:
        pass


def run_model(job, frames, start, days, out, deadline, digest=None):
    model, key, genome = job["model"], job["key"], job.get("genome")
    label = job["label"]
    st = out["models"].setdefault(key, {"account": {"cash": config.INITIAL_CASH, "positions": {}}, "curve": [], "done": 0, "last": None,
                                          "n_trades": 0, "wins": 0, "realized": 0, "n_fail": 0, "notes": [], "recent": [], "digest": digest, "mixed": False})
    if digest and st.get("digest") and st["digest"] != digest:
        st["mixed"] = True   # 하는 도중 모델이 바뀌었어요 (M·FT 는 새로 학습되면 바뀌어요)
        st["digest"] = digest
    elif digest and not st.get("digest"):
        st["digest"] = digest
    st["model"], st["genome"], st["kind"], st["vs"] = model, genome, "v" if genome else "free", job.get("vs")
    broker = MemBroker(st["account"])
    todo = [d for d in days if st["last"] is None or d.strftime("%Y-%m-%d") > st["last"]]
    if not todo:
        print(f"[{label}] 이미 끝났어요 ({st['done']}주).")
        return True
    if not st["curve"]:
        st["curve"] = [[start.strftime("%Y-%m-%d"), config.INITIAL_CASH]]
    prev = pd.Timestamp(st["last"]) if st["last"] else None
    t_model = time.time()
    n0 = st["done"]
    print(f"[{label}] {len(todo)}주 남았어요 (전체 {len(days)}주). 시작할게요.")
    for d in todo:
        if deadline and time.time() > deadline:
            print(f"[{label}] 정해 둔 시간이 다 돼서 여기서 멈춰요. 다시 실행하면 {d.strftime('%Y-%m-%d')} 주부터 이어서 해요.")
            publish(out, start, days)
            return False
        ds = d.strftime("%Y-%m-%d")
        # 1) 지난주에 낸 주문을 이번 주 첫 거래일 시가에 체결
        if prev is not None:
            ai.execute_pending(broker, frames, prices_at(frames, prev))
        for t in broker.trades:
            t["time"] = ds
        sells = [t for t in broker.trades if t["side"] == "SELL"]
        st["n_trades"] += len(broker.trades)
        st["wins"] += sum(1 for t in sells if t["pnl"] > 0)
        st["realized"] += sum(t["pnl"] for t in sells)
        st["recent"] = (st["recent"] + [{"date": t["time"], "side": t["side"], "name": t["name"], "pnl": round(t["pnl"])} for t in broker.trades])[-15:]
        broker.trades.clear()
        # 2) 금요일 종가 평가
        px = prices_at(frames, d)
        eq = broker.equity(px)
        if st["curve"] and st["curve"][-1][0] == ds:
            st["curve"][-1] = [ds, round(eq)]   # 시작일이 첫 금요일과 같으면 한 점만
        else:
            st["curve"].append([ds, round(eq)])
        # 3) 금요일 종가까지의 데이터로 다음 주문 결정 (미래 데이터는 잘라서 안 보여 줘요)
        cut = {c: df.loc[:d] for c, df in frames.items()}
        feat = ai.features(cut)
        text, system = None, ai.SYSTEM
        if genome:   # V+모델: 그 시점에 V 의 상승 추세 조건(단기선>장기선)을 통과한 종목만 살 수 있어요 (이미 가진 종목은 팔 수 있게 둬요)
            vset, held = ai.v_bullish(cut, genome), set(broker.account["positions"])
            feat = {c: f for c, f in feat.items() if c in vset or c in held}
            system = ai.SYSTEM + ai.v_rule(job.get("vnum", 1), genome)
        try:
            text = decide(model, system, ai.build_prompt(feat, broker, eq, {}, None))
        except Stop:
            publish(out, start, days)
            raise
        if text is None:
            st["n_fail"] += 1
            note, orders = "응답 없음", []
        else:
            orders, note = ai.parse_orders(text, feat, broker)
        broker.account["pending"] = {o["code"]: {"side": o["side"], "reason": o["reason"], "date": ds} for o in orders}
        st["notes"] = (st["notes"] + [{"date": ds, "note": note, "orders": [f"{o['side']} {config.SYMBOLS[o['code']]}" for o in orders]}])[-KEEP_NOTES:]
        st["account"] = broker.account
        st["last"] = ds
        st["done"] += 1
        pos = broker.account["positions"]
        st["positions"] = [{"name": p["name"], "pct": round((px.get(c, p["avg_price"]) / p["avg_price"] - 1) * 100, 1)} for c, p in pos.items()]
        prev = d
        publish(out, start, days)
        touch_lock()
        k = st["done"] - n0
        el = time.time() - t_model
        left = (len(days) - st["done"]) * el / max(1, k)
        print(f"  {ds} 평가 {eq:,.0f}원 | 보유 {len(pos)}종목 | 새 주문 {len(orders)}건 | 진행 {st['done']}/{len(days)} | 남은 시간 약 {left / 60:.0f}분")
    print(f"[{label}] 끝! 최종 {st['curve'][-1][1]:,}원")
    return True


def status():
    out = load_out()
    if not out.get("models"):
        print("아직 AI 백테스트 기록이 없어요. python ai_backtest.py 로 시작하세요.")
        return
    print(f"기간 {out.get('period')}, 전체 {out.get('total_weeks')}주, 마지막 저장 {out.get('updated')}")
    for m, st in out["models"].items():
        mm = st.get("m") or {}
        sm = st.get("sm") or {}
        nm = m if not st.get("genome") else f"V+ {st['genome']['short']}/{st['genome']['long']}일선 {st.get('model')} (V{','.join(str(x) for x in st.get('vs') or [])})"
        print(f"  {nm}: {st['done']}주 진행 | 총 {mm.get('total')}% (같은 기간 본 전략 {sm.get('total')}%) | 최대낙폭 {mm.get('mdd')}% | 거래 {st['n_trades']}번 | 응답 없음 {st['n_fail']}주" + (" | 중간에 모델이 바뀜" if st.get("mixed") else ""))


def digests():
    try:
        import urllib.request
        base = (getattr(config, "OLLAMA_URL", None) or "http://localhost:11434").rstrip("/")
        d = json.load(urllib.request.urlopen(base + "/api/tags", timeout=5))
        return {m["name"]: m.get("digest") for m in d.get("models", [])}
    except Exception:
        return None


# ---------- V 버전 숫자 백테스트 (AI 판단 없음, 몇 분이면 끝) ----------
VOUT = config.DATA_DIR / "v_bt.json"


def v_numbers(ctx=None):
    """코드이터 V1, V2, V3 … 각 버전의 설정으로 본 전략 백테스트와 같은 기간을 돌려요. 새 버전이 생기면 자동으로 늘어나요."""
    import codeeater
    st = codeeater.read_state()
    vers = st.get("versions") or []
    if not vers:
        return None
    ctx = ctx or codeeater.build_context()
    idx = ctx["idx"]
    bt = backtest_info()
    start = pd.Timestamp(bt["period"][0]) if bt and bt.get("period") else idx[min(codeeater.START_I, len(idx) - 1)]
    i0 = int(idx.searchsorted(start))
    end = str(idx[-1].date())
    try:
        old = json.load(open(VOUT, encoding="utf-8"))
    except Exception:
        old = {}
    have = {v["v"]: v for v in old.get("versions", []) if v.get("end") == end and v.get("start") == str(idx[i0].date())}
    rows = []
    for v in vers:
        g = v["genome"]
        if v["v"] in have and have[v["v"]].get("key") == codeeater.key_of(g):
            rows.append(have[v["v"]])
            continue
        cv = codeeater.evaluate(g, ctx, since_i=i0)
        seg = [(str(idx[i].date()), round(float(cv[i]))) for i in range(i0, len(idx))]
        m = metrics(seg)   # 일 단위 곡선으로 계산 (낙폭이 더 정확해요)
        curve = [x for k, x in enumerate(seg) if k % 5 == 0 or k == len(seg) - 1]
        rows.append({"v": v["v"], "born": v.get("born"), "describe": codeeater.describe(g), "genome": g, "key": codeeater.key_of(g),
                     "short": g["short"], "long": g["long"], "start": seg[0][0], "end": end, "m": m, "curve": curve})
        print(f"V{v['v']} 백테스트: 총 {m['total']}% | 연 {m['cagr']}% | 낙폭 {m['mdd']}%")
    sc = strategy_on([d for d, _ in rows[0]["curve"]]) if rows else None
    res = {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "period": [rows[0]["start"], end], "versions": rows,
           "strategy": sc, "sm": metrics(sc) if sc else None}
    config.DATA_DIR.mkdir(exist_ok=True)
    with open(VOUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    return res


# ---------- 일감 목록 ----------
def make_jobs(models, only=None):
    """① 새 V 에 대한 V+모델 → ② 일반 모델(Ollama, M, FT) → ③ 옛 V 의 V+모델 순서. V 버전들 중 단기선·장기선이 같은 것은 V+ 조건이 똑같아서 한 번만 돌리고 결과를 같이 써요."""
    free = [{"key": m, "model": m, "label": m} for m in models]
    vjobs = []
    try:
        vers = json.load(open(config.DATA_DIR / "codeeater.json", encoding="utf-8"))["versions"]
    except Exception:
        vers = []
    pairs = {}
    for v in vers:
        pairs.setdefault((v["genome"]["short"], v["genome"]["long"]), []).append(v["v"])
    order = sorted(pairs, key=lambda p: -max(pairs[p]))   # 새 V 가 먼저
    for p in order:
        for m in getattr(config, "AI_V_MODELS", []):
            vjobs.append({"key": f"v:{p[0]}-{p[1]}|{m}", "model": m, "genome": {"short": p[0], "long": p[1]}, "vs": sorted(pairs[p]), "vnum": max(pairs[p]),
                          "label": f"V+ {p[0]}/{p[1]}일선 · {m} (V{','.join(str(x) for x in sorted(pairs[p]))})"})
    jobs = vjobs[:len(getattr(config, "AI_V_MODELS", []))] + free + vjobs[len(getattr(config, "AI_V_MODELS", [])):]
    if "--vplus" in sys.argv:   # V+ 일감만 (새 V 먼저)
        jobs = vjobs
    elif "--free-only" in sys.argv or not getattr(config, "AI_BT_VPLUS", True):   # V+ 는 빼고 일반 모델만
        jobs = free
    names = [x.strip() for x in only.split(",")] if only else []
    return [j for j in jobs if not names or j["model"] in names]


def leftover_deadline(now=None):
    """'남은 시간' 모드: 평일 낮(08:30~17:30)에는 매매·리포트가 Ollama 를 쓰니 시작하지 않고, 저녁·밤·주말에만 돌다가 다음 평일 08:30 에 멈춰요. 시작할 수 없으면 None."""
    now = now or datetime.now()
    wd, hm = now.weekday(), now.hour * 60 + now.minute
    if wd < 5 and 8 * 60 + 30 <= hm < 17 * 60 + 30:
        return None
    day = now.replace(hour=8, minute=30, second=0, microsecond=0)
    if now >= day:
        day = day + pd.Timedelta(days=1).to_pytimedelta()
    while day.weekday() >= 5:
        day = day + pd.Timedelta(days=1).to_pytimedelta()
    return day.timestamp()


def main(frames=None):
    a = sys.argv[1:]
    if "--status" in a:
        return status()
    if "--reset" in a:
        i = a.index("--reset")
        out = load_out()
        m = a[i + 1] if len(a) > i + 1 else ""
        if out["models"].pop(m, None) is not None:
            save_out(out)
            print(f"{m} 결과를 지웠어요. 다음 실행 때 처음부터 해요.")
        else:
            print("그 이름의 기록이 없어요:", list(out["models"]))
        return
    bl_only = "--baseline-only" in a   # 비교선(생존자 편향 점검용)만 새로 계산해요: AI 호출 없이 몇 초
    if "--no-v" not in a and not bl_only:   # V 버전 숫자 백테스트는 항상 먼저 (몇 분)
        try:
            v_numbers()
        except Exception as e:
            print("V 버전 백테스트 실패(무시):", str(e)[:80])
    if "--v-only" in a:
        return
    if not bl_only and not lock_ok():
        print("다른 AI 백테스트가 돌고 있어요 (5분 안에 저장 기록이 있어요). 그 창이 끝난 뒤에 다시 실행하세요.")
        return
    if not bl_only:
        touch_lock()
    only = a[a.index("--model") + 1] if "--model" in a and len(a) > a.index("--model") + 1 else None
    hours = float(a[a.index("--hours") + 1]) if "--hours" in a and len(a) > a.index("--hours") + 1 else 0
    deadline = time.time() + hours * 3600 if hours else 0
    if "--leftover" in a:
        dl = leftover_deadline()
        if dl is None:
            print("지금은 평일 낮이라 매매·리포트 시간과 겹쳐서 시작하지 않아요. (저녁 17:30 이후에 시작해요)")
            return
        deadline = min(deadline, dl) if deadline else dl
        print(f"남은 시간 모드: {datetime.fromtimestamp(deadline):%m-%d %H:%M} 까지만 돌고 멈춰요 (다음에 이어서).")
    frames = frames or load_frames()
    bt = backtest_info()
    start = pd.Timestamp(bt["period"][0]) if bt and bt.get("period") else None
    start, days = week_ends(frames, start, config.LONG_MA)
    models = list(getattr(config, "AI_BT_MODELS", ["qwen3:8b", "codeeater-trader:latest", "codeeater-ft:latest"]))
    jobs = make_jobs(models, only)
    inst = digests()
    out = load_out()
    if out.get("period") and out["period"][0] != start.strftime("%Y-%m-%d") and out.get("models"):
        # 백테스트 시작일이 바뀌면 예전 기록(다른 기간)에 이어 붙일 수 없어서, 예전 파일은 따로 보관하고 처음부터 다시 해요
        try:
            import shutil
            shutil.copy(config.DATA_DIR / "ai_bt.json", config.DATA_DIR / f"ai_bt_{out['period'][0]}.json")
        except Exception:
            pass
        print(f"백테스트 시작일이 {out['period'][0]} -> {start:%Y-%m-%d} 로 바뀌었어요. 예전 기록은 ai_bt_{out['period'][0]}.json 으로 보관하고 처음부터 다시 해요.")
        out["models"] = {}
    try:   # 종목 목록 편향 보정용 비교선 (AI 호출 없이 몇 초)
        dts = [start] + [d for d in days if d != start]
        out["baseline"] = baselines(frames, dts)
    except Exception as e:
        print("비교선 계산 실패(무시):", str(e)[:80])
    if bl_only:
        b = out.get("baseline")
        if not b:
            print("비교선을 만들지 못했어요. 위 오류를 알려 주세요.")
            return
        publish(out, start, days)
        print(f"비교선 저장 완료: 종목 {b['n_stocks']}개, {b['dates'][0]} ~ {b['dates'][-1]} ({len(b['dates'])}주)")
        base = float(config.INITIAL_CASH)
        print(f"  목록 전체 동일비중 보유: {b['ew'][-1] / base * 100 - 100:+.0f}%")
        print(f"  무작위 {b['k']}종목 중앙값: {b['rand']['50'][-1] / base * 100 - 100:+.0f}%  (하위10% {b['rand']['10'][-1] / base * 100 - 100:+.0f}% ~ 상위10% {b['rand']['90'][-1] / base * 100 - 100:+.0f}%)")
        print("이제 .\\update_all.bat 으로 대시보드에 올리면 AI 백테스트 그래프에 비교선이 나와요.")
        return
    for j in jobs:   # 이미 있는 기록에는 V 번호 표시만 새로 맞춰 둬요
        if j["key"] in out["models"] and j.get("vs"):
            out["models"][j["key"]]["vs"] = j["vs"]
    print(f"AI 백테스트: {start:%Y-%m-%d} ~ {days[-1]:%Y-%m-%d}, 매주 금요일 {len(days)}번 판단, 일감 {len(jobs)}개 (본 전략 백테스트와 같은 기간)")
    for j in jobs:
        if inst is not None and j["model"] not in inst:
            print(f"[{j['label']}] 모델이 설치돼 있지 않아서 건너뛰어요. (ollama list 로 확인)")
            continue
        try:
            done = run_model(j, frames, start, days, out, deadline, (inst or {}).get(j["model"]))
        except Stop as e:
            print(str(e))
            return
        except KeyboardInterrupt:
            print("\n중간에 멈췄어요. 저장된 곳까지는 남아 있고, 다시 실행하면 이어서 해요.")
            return
        if not done:
            return
    publish(out, start, days)
    print("모두 끝났어요. 대시보드에 반영하려면 .\\update_all.bat 을 실행하세요.")


if __name__ == "__main__":
    try:
        main()
    finally:
        try:
            os.remove(LOCK)   # 끝나면 잠금 표시를 지워서 바로 다시 실행할 수 있게
        except Exception:
            pass
