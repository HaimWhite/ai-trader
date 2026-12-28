"""달러 그리드 가상 계좌 (테스트 칸) - 주식 계좌들과 완전히 따로 움직이는 별도 계좌예요.
규칙: 달러원 환율이 '간격'(기본 5원)만큼 내려갈 때마다 달러를 사고, 사 둔 물량은 그 칸에서 간격만큼 오르면 팔아요.
- 칸(줄)은 기준가를 중심으로 위아래 간격마다 하나씩 있어요. 한 칸에는 한 번에 한 묶음(수량)만 들고 있어요.
- 일봉의 고가·저가로 체결을 모의해요. 같은 날 같은 칸에서 사고 파는 건 인정하지 않아서(보수적) 실제보다 조금 덜 벌어요.
- 환율은 전날까지의 확정 일봉으로만 처리해요 (오늘 봉은 평가금액 계산에만 써요). 매매 비용은 달러당 원 단위로 넣어요.
- 설정은 data/fx_grid_config.json (처음 실행할 때 자동 생성). 직접 고치거나 관리자 대화창에서 '관리자 그리드 설정 기준=1400 간격=5 수량=100' 처럼 바꿀 수 있어요.
  기준(기준가, 원), 간격(원), 수량(한 번에 사는 달러), 아래/위(기준 아래·위 칸 수), 예산(원), 매수비용/매도비용(달러당 원)
- 주식 계좌와 데이터가 섞이지 않아요: data/fx_grid_*.json 에만 저장해요.

  python usd_grid.py                일일 갱신 (main.py 가 자동으로 불러요)
  python usd_grid.py --status       현황
  python usd_grid.py --backtest     2016년부터 매년 따로 돌려 본 과거 시험 (비용 0 / 0.5 / 1원 비교)
  python usd_grid.py --reset        계좌 기록을 지우고 새로 시작 (설정 파일은 유지)
가상 계좌이고 투자 권유나 수익 보장이 아니에요."""
import json
import sys
from datetime import datetime, timedelta

import config

CFG_FILE = config.DATA_DIR / "fx_grid_config.json"
STATE_FILE = config.DATA_DIR / "fx_grid_state.json"
VIEW_FILE = config.DATA_DIR / "fx_grid_view.json"

DEFAULT_CFG = {"base": None, "step": 5, "qty": 100, "levels_down": 20, "levels_up": 20, "budget": 5_000_000,
               "buy_cost": 0.5, "sell_cost": 0.5}
LIMITS = {"step": (1, 50), "qty": (1, 100000), "levels_down": (1, 100), "levels_up": (0, 100), "budget": (100_000, 10**10),
          "buy_cost": (0, 20), "sell_cost": (0, 20), "base": (500, 5000)}
KO = {"기준": "base", "기준가": "base", "간격": "step", "수량": "qty", "아래": "levels_down", "위": "levels_up", "예산": "budget",
      "매수비용": "buy_cost", "매도비용": "sell_cost"}


def _read(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(p, obj):
    config.DATA_DIR.mkdir(exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def load_cfg():
    c = dict(DEFAULT_CFG)
    c.update({k: v for k, v in _read(CFG_FILE, {}).items() if k in DEFAULT_CFG})
    return c


def set_cfg(pairs):
    """{'간격': '5', ...} 를 검증해서 저장하고 (성공 여부, 설명)을 돌려줘요."""
    cfg = load_cfg()
    changed = []
    for k, v in pairs.items():
        key = KO.get(k, k)
        if key not in DEFAULT_CFG:
            return False, f"'{k}' 는 몰라요. 쓸 수 있는 것: 기준, 간격, 수량, 아래, 위, 예산, 매수비용, 매도비용"
        try:
            x = float(str(v).replace(",", ""))
        except ValueError:
            return False, f"{k} 값 '{v}' 가 숫자가 아니에요"
        lo, hi = LIMITS[key]
        if not lo <= x <= hi:
            return False, f"{k} 값은 {lo:g} ~ {hi:g} 사이로 정해 주세요"
        cfg[key] = int(x) if key in ("base", "step", "qty", "levels_down", "levels_up", "budget") and x == int(x) else x
        changed.append(f"{k}={cfg[key]:g}")
    _write(CFG_FILE, cfg)
    return True, "설정을 바꿨어요: " + ", ".join(changed) + ". 이미 사 둔 물량은 원래 정한 팔 가격 그대로 두고, 새로 사는 칸부터 새 설정을 써요."


def lines_of(cfg):
    b, s = cfg["base"], cfg["step"]
    return [b + k * s for k in range(-int(cfg["levels_down"]), int(cfg["levels_up"]) + 1)]


def new_state(prev_close, today):
    return {"cash": None, "usd": 0.0, "lots": {}, "realized": 0.0, "round_trips": 0, "trades": [], "history": [],
            "last_date": today, "prev_close": prev_close, "peak_usd": 0.0, "skipped_cash": 0, "start_date": today, "budget0": None}


def step_day(st, cfg, date, o, h, l, c):
    """하루치 봉(시가·고가·저가·종가)으로 체결을 모의해요. st 를 직접 고쳐요."""
    prev = st["prev_close"]
    sold_today = set()
    q = cfg["qty"]
    for key in sorted(st["lots"], key=float):   # 1) 어제까지 들고 있던 물량 중 팔 가격에 닿은 것 매도
        lot = st["lots"][key]
        if h >= lot["sell"]:
            px = lot["sell"] - cfg["sell_cost"]
            st["cash"] += lot["qty"] * px
            st["usd"] -= lot["qty"]
            gain = lot["qty"] * (px - lot["buy"])
            st["realized"] += gain
            st["round_trips"] += 1
            st["trades"].append({"date": date, "side": "SELL", "line": float(key), "price": round(px, 2), "qty": lot["qty"], "gain": round(gain)})
            sold_today.add(key)
    for key in sold_today:
        del st["lots"][key]
    for L in sorted(lines_of(cfg), reverse=True):   # 2) 위에서 아래로, 이전 종가에서 내려오며 닿은 칸 매수
        k = f"{L:g}"
        if k in st["lots"] or k in sold_today:
            continue
        if l <= L < prev:
            px = L + cfg["buy_cost"]
            if st["cash"] >= q * px:
                st["cash"] -= q * px
                st["usd"] += q
                st["lots"][k] = {"qty": q, "buy": px, "sell": L + cfg["step"], "date": date}
                st["trades"].append({"date": date, "side": "BUY", "line": float(L), "price": round(px, 2), "qty": q, "gain": 0})
            else:
                st["skipped_cash"] += 1
    st["peak_usd"] = max(st["peak_usd"], st["usd"])
    st["prev_close"] = c
    st["last_date"] = date
    eq = st["cash"] + st["usd"] * c
    row = {"date": date, "rate": round(c, 2), "equity": round(eq), "usd": round(st["usd"], 2), "realized": round(st["realized"])}
    if st["history"] and st["history"][-1]["date"] == date:
        st["history"][-1] = row
    else:
        st["history"].append(row)


def fetch_bars(start):
    import market
    df = market._fetch("USD/KRW", "KRW=X", start).dropna(subset=["Close"])
    out = []
    for d, r in df.iterrows():
        c = float(r["Close"])
        o = float(r["Open"]) if "Open" in df.columns and r["Open"] == r["Open"] and r["Open"] > 0 else c
        h = float(r["High"]) if "High" in df.columns and r["High"] == r["High"] and r["High"] > 0 else max(o, c)
        lo = float(r["Low"]) if "Low" in df.columns and r["Low"] == r["Low"] and r["Low"] > 0 else min(o, c)
        h, lo = max(h, o, c), min(lo, o, c)
        out.append((d.strftime("%Y-%m-%d"), o, h, lo, c))
    return out


def _use(tag):
    """tag 가 있으면(예: 'combo') 그 이름 앞붙임 파일을 써서 별도 계좌로 돌려요. 설정·기록·화면 파일이 모두 따로예요."""
    global CFG_FILE, STATE_FILE, VIEW_FILE
    pre = f"{tag}_" if tag else ""
    CFG_FILE = config.DATA_DIR / f"{pre}fx_grid_config.json"
    STATE_FILE = config.DATA_DIR / f"{pre}fx_grid_state.json"
    VIEW_FILE = config.DATA_DIR / f"{pre}fx_grid_view.json"


def run(tag="", over=None):
    try:
        return _run(tag, over)
    finally:
        _use("")


def _run(tag, over):
    _use(tag)
    today = datetime.now().strftime("%Y-%m-%d")
    bars = fetch_bars((datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d"))
    if len(bars) < 3:
        print("환율 자료가 부족해요")
        return None
    if over and not CFG_FILE.exists():   # 별도 계좌의 첫 시작 설정
        c = dict(DEFAULT_CFG)
        o = dict(over)
        lots = o.pop("lots", None)       # 동시에 살 수 있는 칸 수: 그 칸 수만큼 한꺼번에 사도 예산 안에 들어오고, 예산이 거의 다 쓰이게(예비자금 없이) 수량을 정해요
        c.update(o)
        if lots:
            rate = bars[-1][4]
            n = max(2, int(lots))
            c["levels_down"] = n // 2
            c["levels_up"] = n - 1 - c["levels_down"]
            c["base"] = int(round(rate / c["step"]) * c["step"])
            total = sum(c["base"] + k * c["step"] + c["buy_cost"] for k in range(-c["levels_down"], c["levels_up"] + 1))
            c["qty"] = max(1, int(c["budget"] // total))
        _write(CFG_FILE, c)
    cfg = load_cfg()
    st = _read(STATE_FILE, None)
    live_close = bars[-1][4]
    if cfg["base"] is None:
        cfg["base"] = int(round(live_close / cfg["step"]) * cfg["step"])
        _write(CFG_FILE, cfg)
    if not st or st.get("cash") is None:
        done = [b for b in bars if b[0] < today]
        st = new_state(done[-1][4] if done else live_close, done[-1][0] if done else today)
        st["cash"] = float(cfg["budget"])
        st["budget0"] = float(cfg["budget"])
        print(f"달러 그리드 계좌를 새로 시작해요 (기준가 {cfg['base']}원, 간격 {cfg['step']}원, 수량 {cfg['qty']}달러)")
    n = 0
    for date, o, h, l, c in bars:
        if st["last_date"] < date < today:   # 확정된 봉만 처리
            step_day(st, cfg, date, o, h, l, c)
            n += 1
    _write(STATE_FILE, st)
    write_view(st, cfg, live_close)
    print(f"달러 그리드: 새로 처리한 날 {n}일, 현재 환율 {live_close:,.1f}원, 보유 {st['usd']:,.0f}달러, 실현 이익 {st['realized']:,.0f}원")
    return st


def write_view(st, cfg, rate):
    lots = []
    for k in sorted(st["lots"], key=float, reverse=True):
        lot = st["lots"][k]
        lots.append({"line": float(k), "qty": lot["qty"], "buy": round(lot["buy"], 2), "sell": lot["sell"], "now_gain": round(lot["qty"] * ((rate - cfg["sell_cost"]) - lot["buy"])), "date": lot["date"]})
    unreal = sum(x["now_gain"] for x in lots)
    eq = st["cash"] + st["usd"] * rate
    lo, hi = cfg["base"] - cfg["levels_down"] * cfg["step"], cfg["base"] + cfg["levels_up"] * cfg["step"]
    state = "범위 안" if lo <= rate <= hi else ("범위 아래로 벗어남 (살 칸을 다 썼어요, 계속 내리면 평가손실만 커져요)" if rate < lo else "범위 위로 벗어남 (살 물량이 없어 기다리는 중이에요)")
    ladder = []
    for L in lines_of(cfg):
        k = f"{L:g}"
        ladder.append({"line": L, "held": k in st["lots"], "below": L < rate})
    _write(VIEW_FILE, {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "cfg": cfg, "rate": round(rate, 2), "state": state, "range": [lo, hi],
                       "start_date": st["start_date"], "budget": round(st["budget0"] or cfg["budget"]), "cash": round(st["cash"]), "usd": round(st["usd"], 2),
                       "equity": round(eq), "profit": round(eq - (st["budget0"] or cfg["budget"])), "realized": round(st["realized"]), "unrealized": unreal,
                       "round_trips": st["round_trips"], "peak_usd": round(st["peak_usd"], 2), "skipped_cash": st["skipped_cash"], "lots": lots, "ladder": ladder,
                       "trades": st["trades"][-20:], "history": st["history"][-400:]})


def status():
    v = _read(VIEW_FILE, None)
    if not v:
        print("아직 기록이 없어요. python usd_grid.py 를 한 번 실행해 주세요.")
        return
    print(f"달러 그리드 ({v['start_date']} 시작) · 환율 {v['rate']:,}원 · {v['state']}")
    print(f"예산 {v['budget']:,}원 → 평가금액 {v['equity']:,}원 (손익 {v['profit']:+,}원: 실현 {v['realized']:+,} / 평가 {v['unrealized']:+,}) · 왕복 {v['round_trips']}번 · 보유 {v['usd']:,}달러 (최대 {v['peak_usd']:,})")
    for x in v["lots"]:
        print(f"  {x['line']:g}원 칸 {x['qty']}달러 매수 {x['buy']} → 팔 가격 {x['sell']:g} (지금 {x['now_gain']:+,}원)")


def backtest():
    bars = fetch_bars("2016-01-01")
    years = sorted({b[0][:4] for b in bars})
    base_cfg = load_cfg()
    L = [f"== 달러 그리드 과거 시험 (매년 1월 첫 환율을 기준으로 새로 시작, 간격 {base_cfg['step']}원, 수량 {base_cfg['qty']}달러, 위아래 {base_cfg['levels_down']}칸) ==",
         "비용은 달러당 원(매수·매도 각각)이에요. 한 왕복 이익 = 간격 - 매수비용 - 매도비용.", ""]
    tot = {}
    for cost in (0.0, 0.5, 1.0):
        L.append(f"[비용 {cost:g}원]  {'연도':<6}{'왕복':>6}{'실현이익':>12}{'연말 평가손익':>14}{'합계':>12}{'최대 보유':>11}{'범위 이탈':>9}")
        rr, rz, un = 0, 0.0, 0.0
        for y in years:
            yb = [b for b in bars if b[0].startswith(y)]
            if len(yb) < 20:
                continue
            cfg = dict(base_cfg, base=int(round(yb[0][1] / base_cfg["step"]) * base_cfg["step"]), buy_cost=cost, sell_cost=cost, budget=10**10)
            st = new_state(yb[0][1], yb[0][0])
            st["cash"], st["budget0"] = float(cfg["budget"]), float(cfg["budget"])
            lo, hi = cfg["base"] - cfg["levels_down"] * cfg["step"], cfg["base"] + cfg["levels_up"] * cfg["step"]
            out = 0
            for d, o, h, l, c in yb:
                step_day(st, cfg, d, o, h, l, c)
                out += not (lo <= c <= hi)
            last = yb[-1][4]
            unreal = sum(x["qty"] * ((last - cfg["sell_cost"]) - x["buy"]) for x in st["lots"].values())
            rr += st["round_trips"]
            rz += st["realized"]
            un += unreal
            L.append(f"{'':<14}{y:<6}{st['round_trips']:>6}{st['realized']:>12,.0f}{unreal:>14,.0f}{st['realized'] + unreal:>12,.0f}{st['peak_usd']:>10,.0f}$ {out / len(yb) * 100:>8.0f}%")
        L.append(f"{'':<14}{'합계':<6}{rr:>6}{rz:>12,.0f}{un:>14,.0f}{rz + un:>12,.0f}\n")
        tot[cost] = (rr, rz, un)
    L += ["읽는 법:",
          "- '연말 평가손익'이 크게 마이너스인 해는 환율이 한쪽으로 쭉 가서 사 둔 물량이 물린 해예요. 실현이익이 쌓여도 이게 더 크면 손해예요.",
          "- '범위 이탈' 비율이 높은 해는 환율이 설정한 위아래 칸을 벗어나 그리드가 사실상 멈춘 해예요.",
          "- 비용 0원과 1원의 차이가 이 전략의 핵심이에요. 실제로 거래할 방식의 달러당 비용을 꼭 확인해서 넣어 보세요.",
          "- 일봉 고가·저가로 모의했고 같은 날 같은 칸의 왕복은 인정하지 않아서 실제와 차이가 있어요. 세금은 반영하지 않았어요."]
    txt = "\n".join(L)
    print(txt)
    try:
        (config.DATA_DIR / "fx_grid_backtest.txt").write_text(txt + "\n", encoding="utf-8")
        print("\n(결과를 data/fx_grid_backtest.txt 에도 저장했어요)")
    except Exception:
        pass


if __name__ == "__main__":
    if "--status" in sys.argv:
        status()
    elif "--backtest" in sys.argv:
        backtest()
    elif "--reset" in sys.argv:
        STATE_FILE.unlink(missing_ok=True)
        VIEW_FILE.unlink(missing_ok=True)
        print("계좌 기록을 지웠어요. 다음 실행 때 현재 설정으로 새로 시작해요.")
    else:
        run()
        status()
