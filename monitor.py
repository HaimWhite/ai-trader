"""장중 감시: 평일 장 시간(09:00~15:30)에 5분마다 보유 종목 시세를 확인합니다.
- 개장 알림 1회
- 손절 기준에 닿으면 즉시 매도하고 바로 보고 (그 외에는 조용히 감시)
- 이동평균 기준 매수·매도 판단은 하루 한 번(16:00 main.py)만 합니다."""
import json
import subprocess
import sys
import time
import traceback
from datetime import datetime, time as dtime, timedelta

import config
import forecast
import intraday
import market
import messages
import notify
import risk
import status
from broker import PaperBroker

OPEN, CLOSE = dtime(9, 0), dtime(15, 30)
LAST = dtime(15, 50)   # 장 마감 뒤에도 15:50 까지는 종가 반영을 위해 시세만 갱신 (매매·알림 없음)
INTERVAL = 300   # 5분


def git_push(msg):
    for cmd in (["git", "add", "data"], ["git", "commit", "-m", msg], ["git", "push"]):
        try:
            subprocess.run(cmd, cwd=config.BASE_DIR, capture_output=True, timeout=120)
        except Exception as e:
            print("깃 업로드 실패:", e)
            return


def run_git(args, data=None):
    r = subprocess.run(["git"] + args, cwd=config.BASE_DIR, input=data, capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).decode("utf-8", "ignore").strip()[:200])
    return r.stdout.decode("utf-8").strip()


def keep_awake(on=True):
    """감시하는 동안 윈도우가 절전 모드로 들어가지 않게 합니다 (화면은 꺼져도 돼요). 윈도우가 아니면 아무 일도 안 해요."""
    try:
        import ctypes
        flags = 0x80000000 | (0x00000001 if on else 0)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:
        pass


def publish_live(broker, quotes, t, fc=None, extra=None):
    """현재 평가금액을 live 브랜치에 올립니다 (대시보드 웹페이지는 이 파일을 읽어 장중에 갱신).
    live 브랜치는 매번 커밋 1개로 덮어써서 기록이 쌓이지 않고, 웹페이지 빌드도 일으키지 않습니다."""
    latest = {}
    lf = config.DATA_DIR / "latest.json"
    if lf.exists():
        latest = json.load(open(lf, encoding="utf-8")).get("symbols", {})
    us_last = {}
    uf = config.DATA_DIR / "us_quotes.json"
    if uf.exists():   # 어젯밤 미국 장중 감시가 남긴 마지막 시세 (있으면 16:00 종가 기록보다 최신)
        try:
            uj = json.load(open(uf, encoding="utf-8"))
            age = (t - datetime.strptime(uj.get("updated", "2000-01-01 00:00:00"), "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600
            # 20시간보다 오래된 시세는 쓰지 않아요 (며칠 전 값이 남아 있으면 일봉 종가보다 오히려 낡아서 손익이 틀어져요)
            us_last = uj.get("quotes", {}) if 0 <= age <= 20 else {}
        except Exception:
            us_last = {}
    prices, holdings = {}, []
    for code, p in broker.account["positions"].items():
        price = quotes.get(code) or (us_last.get(code) if config.is_us(code) else None) or latest.get(code, {}).get("price") or p["avg_price"]
        prices[code] = price
        holdings.append({"code": code, "name": p["name"], "qty": p["qty"], "avg_price": p["avg_price"], "peak": p.get("peak", p["avg_price"]), "price": price})
    payload = {
        "updated_at": t.strftime("%Y-%m-%d %H:%M:%S"),
        "equity": round(broker.equity(prices)),
        "cash": round(broker.account["cash"]),
        "holdings": holdings,
    }
    if fc:
        payload["fc"] = fc
    if extra:
        payload.update(extra)
    try:   # 1주 그래프용 5분 단위 자산 기록 (16:00 점검 때 GitHub 로 올라가요)
        intraday.append_equity(t, payload["equity"])
    except Exception as e:
        print("자산 기록 저장 실패:", e)
    try:
        blob = run_git(["hash-object", "-w", "--stdin"], json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        tree = run_git(["mktree"], f"100644 blob {blob}\tlive.json\n".encode("utf-8"))
        commit = run_git(["commit-tree", tree, "-m", "live update"])
        run_git(["push", "--force", "origin", f"{commit}:refs/heads/live"])
    except Exception as e:
        print("실시간 데이터 업로드 실패:", e)


def tick(state, t):
    """한 번 확인. 'exit' 를 돌려주면 오늘 감시를 끝냅니다."""
    broker = PaperBroker()
    start = (t - timedelta(days=10)).strftime("%Y-%m-%d")
    held = {c: p for c, p in broker.account["positions"].items() if not config.is_us(c)}
    ref_code = next(c for c in config.SYMBOLS if not config.is_us(c))

    # 오늘 시세가 들어온 종목만 확인
    quotes, prevs = {}, {}
    for code in set(held) | ({ref_code} if not state["opened"] else set()):
        df = market.load_prices(code, start)
        if df.index[-1].date() == t.date():
            quotes[code] = float(df["Close"].iloc[-1])
            if len(df) > 1:
                prevs[code] = float(df["Close"].iloc[-2])

    if not state["opened"]:
        if ref_code not in quotes:
            if t.time() >= dtime(9, 30):
                if not state.get("quiet"):
                    notify.send(messages.no_data_message())
                return "exit"
            return None
        prices, holdings = {}, []
        for code, p in broker.account["positions"].items():
            df = market.load_prices(code, start)
            price = float(df["Close"].iloc[-1])
            prev = float(df["Close"].iloc[-2]) if len(df) > 1 else price
            prices[code] = price
            holdings.append({"name": p["name"], "qty": p["qty"], "price": price, "prev": prev})
        equity = broker.equity(prices)
        ret = round((equity / config.INITIAL_CASH - 1) * 100, 2)
        notify.send(messages.open_message(t.strftime("%H:%M"), equity, ret, broker.account["cash"], holdings,
                                          prev=broker.prev_equity(t.strftime("%Y-%m-%d"))), mention=True)
        state["opened"] = True

    closed = t.time() > CLOSE
    blocked = broker.account.setdefault("blocked", [])
    sold, peak_changed = [], False
    for code, p in held.items():
        if closed or code not in quotes:
            continue
        price = quotes[code]
        p.setdefault("peak", p["avg_price"])
        if price > p["peak"]:
            p["peak"], peak_changed = price, True
        reason = None
        if price / p["avg_price"] - 1 <= config.STOP_LOSS_PCT:
            reason = "손절"
        elif config.TRAIL_STOP_PCT and price <= p["peak"] * (1 - config.TRAIL_STOP_PCT):
            reason = "추적손절"
        if reason:
            tr = broker.sell(code, price, reason)
            if tr:
                sold.append(tr)
                if code not in blocked:
                    blocked.append(code)
    if sold:
        broker.save()
        notify.send(messages.trade_alert(sold), mention=True)
        git_push("intraday stop loss")
    elif peak_changed:
        broker.save()   # 최고가 기록 보존
    try:   # 손절선 근접·급락 사전 경고 (종목·종류별 하루 한 번, 장 마감 뒤엔 생략)
        if closed:
            raise StopIteration
        seen = state.setdefault("risk", set())
        warns = []
        for code, p in broker.account["positions"].items():
            if code in quotes and code in held:
                warns += risk.check(code, p["name"], quotes[code], p["avg_price"], p.get("peak"), prevs.get(code), seen)
        if warns:
            notify.send(messages.risk_message(warns), mention=True)
    except StopIteration:
        pass
    except Exception as e:
        print("위험 알림 실패:", e)
    fc = None
    try:   # 보유 종목의 5분·1시간 뒤 가격 예측과 채점
        if closed:
            raise StopIteration
        fc = forecast.tick({c: p for c, p in broker.account["positions"].items() if c in quotes}, quotes, t)
    except StopIteration:
        pass
    except Exception as e:
        print("예측 갱신 실패:", e)
    publish_live(broker, quotes, t, fc, extra={"closed": True} if closed else None)
    status.beat("monitor", True, f"감시 {len(held)}종목")
    print(f"[{t:%H:%M}] 확인 완료 (감시 {len(held)}종목, 손절 {len(sold)}건)")
    return None


def main():
    if "--once" in sys.argv:   # 점검용: 개장 알림 없이 한 번만 확인하고 live 데이터를 올려봅니다
        tick({"opened": True, "err": False, "quiet": True}, datetime.now())
        return
    state = {"opened": False, "err": False}
    keep_awake(True)
    now = datetime.now()
    if now.weekday() < 5 and dtime(9, 30) < now.time() <= CLOSE:   # 장 도중에 컴퓨터를 켠 경우: 늦은 개장 보고는 생략하고 바로 감시
        state["opened"] = True
        try:
            notify.send(f"하임님, 장중 감시를 {now:%H:%M}에 시작했어요. 지금부터 5분마다 확인할게요.")
        except Exception:
            pass
    while datetime.now().time() < OPEN:
        time.sleep(20)
    while datetime.now().time() <= LAST:
        began = time.time()
        try:
            if tick(state, datetime.now()) == "exit":
                break
        except Exception:
            tb = traceback.format_exc()
            print(tb)
            if not state["err"]:    # 오류 알림은 하루 한 번만
                state["err"] = True
                notify.send(messages.error_message(tb), mention=True)
        if not state["opened"]:   # 개장 보고를 9시 정각에 가깝게: 오늘 시세가 반영될 때까지 20초(9시 10분 뒤엔 1분)마다 확인
            time.sleep(20 if datetime.now().time() < dtime(9, 10) else 60)
        else:
            time.sleep(max(5, INTERVAL - (time.time() - began)))
    keep_awake(False)
    print("장중 감시를 마칩니다.")


if __name__ == "__main__":
    main()
