"""AI 모델별 백테스트: 본 전략 백테스트와 같은 기간·같은 원금·같은 수수료/세금/슬리피지로,
Ollama 모델(Ollama, M, FT)이 '매주 금요일 종가까지의 데이터만 보고' 다음 거래일 시가에 낼 주문을 정하면 어떻게 됐을지 돌려 봐요.
- 결과는 data/ai_bt.json 에 쌓이고, 대시보드 'AI 연구' 탭의 모델별 보유 종목 아래에 나와요.
- 이어하기: 중간에 꺼져도 (PC 종료, 창 닫기, Ctrl+C) 다시 실행하면 멈춘 주부터 이어서 해요. 한 주 판단이 끝날 때마다 저장해요.
- 시간: 모델 하나에 판단이 약 280번(주 단위, 기간 5년 반) 필요해서 모델당 1~3시간쯤 걸려요. 세 모델 합쳐 반나절 정도 잡으세요. 밤에 켜 두는 걸 추천해요.
- 한계(대시보드에도 적어 둬요): ① 모델이 옛날 시장을 학습 중에 봤을 수 있어요(종목 이름만 보여 주고 날짜는 숨기지만 완전하지 않아요) ② FT 는 같은 기간의 기록으로 학습했을 수 있어요 ③ 실제 매매 질문에 들어가는 '과거 유사 통계'와 리서치 요약은 뺐어요(그 시점의 정보만 쓰려고) ④ 주 1회 판단이라 실제(매일 판단)와는 달라요.
- 실행: python ai_backtest.py                 (전부 이어서)
        python ai_backtest.py --model codeeater-ft:latest   (한 모델만)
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


def run_model(model, frames, start, days, out, deadline, digest=None):
    st = out["models"].setdefault(model, {"account": {"cash": config.INITIAL_CASH, "positions": {}}, "curve": [], "done": 0, "last": None,
                                          "n_trades": 0, "wins": 0, "realized": 0, "n_fail": 0, "notes": [], "recent": [], "digest": digest, "mixed": False})
    if digest and st.get("digest") and st["digest"] != digest:
        st["mixed"] = True   # 하는 도중 모델이 바뀌었어요 (M·FT 는 새로 학습되면 바뀌어요)
        st["digest"] = digest
    elif digest and not st.get("digest"):
        st["digest"] = digest
    st["model"] = model
    broker = MemBroker(st["account"])
    todo = [d for d in days if st["last"] is None or d.strftime("%Y-%m-%d") > st["last"]]
    if not todo:
        print(f"[{model}] 이미 끝났어요 ({st['done']}주).")
        return True
    if not st["curve"]:
        st["curve"] = [[start.strftime("%Y-%m-%d"), config.INITIAL_CASH]]
    prev = pd.Timestamp(st["last"]) if st["last"] else None
    t_model = time.time()
    n0 = st["done"]
    print(f"[{model}] {len(todo)}주 남았어요 (전체 {len(days)}주). 시작할게요.")
    for d in todo:
        if deadline and time.time() > deadline:
            print(f"[{model}] 정해 둔 시간이 다 돼서 여기서 멈춰요. 다시 실행하면 {d.strftime('%Y-%m-%d')} 주부터 이어서 해요.")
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
        text = None
        try:
            text = decide(model, ai.SYSTEM, ai.build_prompt(feat, broker, eq, {}, None))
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
    print(f"[{model}] 끝! 최종 {st['curve'][-1][1]:,}원")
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
        print(f"  {m}: {st['done']}주 진행 | 총 {mm.get('total')}% (같은 기간 본 전략 {sm.get('total')}%) | 최대낙폭 {mm.get('mdd')}% | 거래 {st['n_trades']}번 | 응답 없음 {st['n_fail']}주" + (" | 중간에 모델이 바뀜" if st.get("mixed") else ""))


def digests():
    try:
        import urllib.request
        base = (getattr(config, "OLLAMA_URL", None) or "http://localhost:11434").rstrip("/")
        d = json.load(urllib.request.urlopen(base + "/api/tags", timeout=5))
        return {m["name"]: m.get("digest") for m in d.get("models", [])}
    except Exception:
        return None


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
    if not lock_ok():
        print("다른 AI 백테스트가 돌고 있어요 (5분 안에 저장 기록이 있어요). 그 창이 끝난 뒤에 다시 실행하세요.")
        return
    touch_lock()
    only = a[a.index("--model") + 1] if "--model" in a and len(a) > a.index("--model") + 1 else None
    hours = float(a[a.index("--hours") + 1]) if "--hours" in a and len(a) > a.index("--hours") + 1 else 0
    deadline = time.time() + hours * 3600 if hours else 0
    frames = frames or load_frames()
    bt = backtest_info()
    start = pd.Timestamp(bt["period"][0]) if bt and bt.get("period") else None
    start, days = week_ends(frames, start, config.LONG_MA)
    models = [m for m in getattr(config, "AI_BT_MODELS", ["qwen3:8b", "codeeater-trader:latest", "codeeater-ft:latest"]) if not only or m == only]
    inst = digests()
    out = load_out()
    print(f"AI 백테스트: {start:%Y-%m-%d} ~ {days[-1]:%Y-%m-%d}, 매주 금요일 {len(days)}번 판단, 모델 {len(models)}개 (본 전략 백테스트와 같은 기간)")
    for m in models:
        if inst is not None and m not in inst:
            print(f"[{m}] 설치돼 있지 않아서 건너뛰어요. (ollama list 로 확인)")
            continue
        try:
            done = run_model(m, frames, start, days, out, deadline, (inst or {}).get(m))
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
