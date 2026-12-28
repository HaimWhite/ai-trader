"""소액 계좌: 500만원으로 시작해서 주말·공휴일 포함 매일 3만원씩 더 넣는 별도 가상 계좌 (대시보드 '주식' 탭 아래쪽에 나와요)
- 본 전략과 같은 규칙(신호·손절·추적손절·종목 수)을 쓰되, 실제 계좌처럼 '1주 단위'로만 사고 돈이 모자라면 못 사요.
  그래서 "자금이 작으면 전략이 얼마나 달라지나"를 실시간으로 볼 수 있어요.
- 본 전략 계좌(account.json)와는 완전히 따로예요. data/small_*.json 에 저장하고, main.py 가 돌 때 함께 갱신돼요.
- 뉴스 악재 보류는 이 계좌에는 적용하지 않아요 (그 밖의 규칙은 본 전략과 같아요).
- 설정(config.py 에 없으면 아래 기본값): SMALL_START_CASH=5_000_000, SMALL_DAILY_DEPOSIT=30_000, SMALL_MAX_POSITIONS=None(본 전략과 같은 종목 수)
- 처음부터 다시 하려면 data/small_account.json, small_trades.json, small_history.json 을 지우세요.
실행: main.py 가 자동으로 불러요. 따로 시험하려면 python small_account.py --status"""
import json
import sys
from datetime import datetime, timedelta

import config
import earnings
from broker import PaperBroker, _read_json, _write_json

START_CASH = getattr(config, "SMALL_START_CASH", 5_000_000)
DAILY = getattr(config, "SMALL_DAILY_DEPOSIT", 30_000)


class SmallBroker(PaperBroker):
    def __init__(self, tag="small", start=None):
        config.DATA_DIR.mkdir(exist_ok=True)
        self.tag = tag
        self.start = START_CASH if start is None else start
        self.account_file = config.DATA_DIR / f"{tag}_account.json"
        self.trades_file = config.DATA_DIR / f"{tag}_trades.json"
        self.history_file = config.DATA_DIR / f"{tag}_history.json"
        today = datetime.now().strftime("%Y-%m-%d")
        self.account = _read_json(self.account_file, {"cash": self.start, "positions": {}, "deposited": self.start, "start_date": today, "last_deposit": today})
        self.trades = _read_json(self.trades_file, [])
        self.history = _read_json(self.history_file, [])

    def record_history(self, equity):
        today = datetime.now().strftime("%Y-%m-%d")
        dep = self.account.get("deposited", self.start)
        row = {"date": today, "equity": round(equity), "deposited": round(dep), "return_pct": round((equity / dep - 1) * 100, 2) if dep else 0.0}
        if self.history and self.history[-1]["date"] == today:
            self.history[-1] = row
        else:
            self.history.append(row)


def credit_deposits(acct, today):
    """마지막 입금일 다음 날부터 오늘까지 매일(주말·공휴일 포함) DAILY 원을 넣어요 (PC 가 꺼져 있던 날도 나중에 한꺼번에 채워져요)."""
    d = datetime.strptime(acct.get("last_deposit", today), "%Y-%m-%d") + timedelta(days=1)
    end = datetime.strptime(today, "%Y-%m-%d")
    n = 0
    while d <= end:
        acct["cash"] += DAILY
        acct["deposited"] += DAILY
        n += 1
        d += timedelta(days=1)
    acct["last_deposit"] = today
    return n


def sweep(broker, prices, infos, pending, blocked, reserve):
    """남는 돈 투자: 정수 주로 사고 남은 돈(잔돈)과 못 산 종목 자리의 돈을, 이미 들고 있고 팔 신호가 없는 종목에 1주씩 더 사서 굴려요.
    가장 비중이 작은 종목부터 1주씩 사요. 내일 체결될 매수 예약 몫(reserve)은 남겨 둬요. 들고 있는 종목이 없으면(시장이 약할 때) 현금으로 둬요."""
    acct = broker.account
    n = 0
    while n < 3000:
        cands = []
        for code, pos in acct["positions"].items():
            if code not in prices or pending.get(code, {}).get("side") == "SELL" or code in blocked:
                continue
            if infos.get(code, {}).get("signal") == "SELL":
                continue
            price = round(prices[code] * (1 + config.SLIPPAGE_RATE))
            if price * (1 + config.fee_rate(code)) + 1 <= acct["cash"] - reserve:
                cands.append((pos["qty"] * prices[code], code, pos["name"]))
        if not cands:
            break
        cands.sort()
        _, code, name = cands[0]
        if not broker.buy_qty(code, name, prices[code], 1, "남는 돈 투자"):
            break
        n += 1
    return n


def run(frames, prices, infos, breadth, weak_market, trading_allowed, tag="small", start=None):
    if not trading_allowed:   # 장중 점검에서는 매매·입금 없이 지나가요 (본 전략과 같은 규칙)
        return None
    import main as m   # execute_pending·size_budget 같은 체결 규칙을 본 전략과 똑같이 쓰려고 가져와요
    broker = SmallBroker(tag, start)
    acct = broker.account
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    added = credit_deposits(acct, today)
    keep_mp = config.MAX_POSITIONS
    smp = getattr(config, "SMALL_MAX_POSITIONS", None)
    if smp:
        config.MAX_POSITIONS = smp
    try:
        blocked = acct.setdefault("blocked", [])
        fills = {}
        old_pending = dict(acct.get("pending") or {})
        if old_pending:
            m.execute_pending(broker, frames, prices, old_pending, fills)
        # 어제 낸 매수 예약이 체결 못 된 이유 (1주 값이 예산보다 비싸거나 자리가 없음)
        skipped = []
        eq_open = broker.equity(prices)
        budget = eq_open / min(len(config.SYMBOLS), config.MAX_POSITIONS)
        for code, o in old_pending.items():
            if o["side"] == "BUY" and code not in fills and code not in acct["positions"] and code in prices:
                need = prices[code] * (1 + config.fee_rate(code))
                why = f"1주 값 {need:,.0f}원이 종목당 예산 {budget:,.0f}원보다 커서 못 샀어요" if need > budget else "보유 자리가 없었어요"
                skipped.append({"name": config.SYMBOLS.get(code, code), "why": why, "date": today})
        acct["skipped"] = (skipped + acct.get("skipped", []))[:10]

        new_pending = {}
        order = sorted(frames, key=lambda c: infos[c].get("rank", 0), reverse=True)
        for code in order:
            df, info, price = frames[code], infos[code], prices[code]
            held = acct["positions"].get(code)
            if info["signal"] == "SELL" and code in blocked:
                blocked.remove(code)
            if held:
                held["peak"] = max(held.get("peak", held["avg_price"]), price)
            trail_hit = bool(held and config.TRAIL_STOP_PCT and price <= held["peak"] * (1 - config.TRAIL_STOP_PCT))
            pend = None
            if held and price / held["avg_price"] - 1 <= config.STOP_LOSS_PCT:
                pend = ("SELL", "손절")
                if code not in blocked:
                    blocked.append(code)
            elif trail_hit:
                pend = ("SELL", "추적손절")
                if code not in blocked:
                    blocked.append(code)
            elif info["signal"] == "BUY" and not held:
                try:
                    dl = earnings.days_until(code) if config.EARNINGS_AVOID_DAYS else None
                except Exception:
                    dl = None
                if code in blocked or weak_market:
                    pass
                elif config.GAP_MODE == "skip" and m.gap_count(df) >= config.GAP_DAYS:
                    pass
                elif dl is not None and 0 <= dl <= config.EARNINGS_AVOID_DAYS:
                    pass
                else:
                    pend = ("BUY", info["reason"])
            elif info["signal"] == "SELL" and held:
                pend = ("SELL", info["reason"])
            if pend:
                new_pending[code] = {"side": pend[0], "reason": pend[1], "name": config.SYMBOLS[code], "rank": info.get("rank", 0),
                                     "date": df.index[-1].strftime("%Y-%m-%d"), "created": now.strftime("%Y-%m-%d %H:%M:%S")}
        acct["pending"] = new_pending
        reserve = sum(budget for o in new_pending.values() if o["side"] == "BUY")
        swept = sweep(broker, prices, infos, new_pending, blocked, reserve)
        if swept:
            print(f"남는 돈 투자: {swept}주 추가 매수 (현금 {acct['cash']:,.0f}원 남음)")
    finally:
        config.MAX_POSITIONS = keep_mp
    equity = broker.equity(prices)
    broker.record_history(equity)
    broker.save()
    write_view(broker, prices, equity, added)
    print(f"{'소액 계좌' if tag == 'small' else '소액+그리드의 주식 부분'}: 평가금액 {equity:,.0f}원 (누적 입금 {acct['deposited']:,.0f}원, 오늘 입금 {added * DAILY:,.0f}원, 체결 {len(fills)}건)")
    return equity


def write_view(broker, prices, equity, added=0):
    a = broker.account
    dep = a.get("deposited", broker.start)
    pos = []
    for c, p in a["positions"].items():
        px = prices.get(c, p["avg_price"])
        pos.append({"name": p["name"], "qty": p["qty"], "avg": round(p["avg_price"]), "price": round(px), "value": round(px * p["qty"]),
                    "pnl_pct": round((px / p["avg_price"] - 1) * 100, 2)})
    view = {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "start_date": a.get("start_date"), "start_cash": broker.start, "daily": DAILY,
            "max_positions": getattr(config, "SMALL_MAX_POSITIONS", None) or config.MAX_POSITIONS,
            "deposited": round(dep), "cash": round(a["cash"]), "equity": round(equity), "profit": round(equity - dep),
            "return_pct": round((equity / dep - 1) * 100, 2) if dep else 0.0, "positions": pos,
            "pending": [{"name": o["name"], "side": o["side"], "reason": o["reason"]} for o in (a.get("pending") or {}).values()],
            "skipped": a.get("skipped", []), "history": broker.history[-400:], "trades": broker.trades[-15:], "trade_count": len(broker.trades)}
    _write_json(config.DATA_DIR / ("small_view.json" if broker.tag == "small" else f"{broker.tag}_stock_view.json"), view)


GRID_LOTS = getattr(config, "COMBO_GRID_LOTS", 20)   # 소액+그리드 계좌의 그리드가 동시에 살 수 있는 칸 수 (그리드 예산을 이 칸 수로 나눠 한 칸 금액을 정해요, 예비자금 없음)
GRID_SHARE = getattr(config, "COMBO_GRID_SHARE", 0.2)   # 소액+그리드 계좌에서 처음 자금 중 그리드에 떼어 두는 비율


def run_combo(frames, prices, infos, breadth, weak_market, trading_allowed):
    """소액+그리드 계좌: 시작금 START_CASH 중 GRID_SHARE 는 달러 그리드, 나머지는 주식(소액 계좌 방식)에 쓰고, 매일 입금은 주식 쪽에 넣어요.
    주식 쪽 기록은 data/combo_*.json, 그리드 쪽은 data/combo_fx_grid_*.json, 합친 화면은 data/combo_view.json 이에요."""
    import usd_grid
    g0 = int(START_CASH * GRID_SHARE)
    eq = run(frames, prices, infos, breadth, weak_market, trading_allowed, tag="combo", start=START_CASH - g0)
    usd_grid.run("combo", {"budget": g0, "lots": GRID_LOTS})
    sv = _read_json(config.DATA_DIR / "combo_stock_view.json", None)
    gv = _read_json(config.DATA_DIR / "combo_fx_grid_view.json", None)
    if not sv:
        return None
    gb = gv["budget"] if gv else g0
    ge = gv["equity"] if gv else g0
    gh = {r["date"]: r["equity"] for r in (gv or {}).get("history", [])}
    hist, lastg = [], g0
    for r in sv["history"]:
        lastg = gh.get(r["date"], lastg)
        dep = r["deposited"] + gb
        e = r["equity"] + lastg
        hist.append({"date": r["date"], "equity": e, "deposited": dep, "return_pct": round((e / dep - 1) * 100, 2) if dep else 0.0})
    dep = sv["deposited"] + gb
    eqt = sv["equity"] + ge
    view = {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "start_date": sv["start_date"], "start_cash": START_CASH, "daily": DAILY,
            "grid_share": GRID_SHARE, "deposited": dep, "equity": eqt, "profit": eqt - dep, "return_pct": round((eqt / dep - 1) * 100, 2) if dep else 0.0,
            "stock": {k: sv.get(k) for k in ("deposited", "equity", "profit", "return_pct", "cash", "positions", "skipped", "trades", "max_positions")},
            "grid": ({k: gv.get(k) for k in ("budget", "equity", "profit", "realized", "unrealized", "round_trips", "usd", "rate", "state", "lots", "cfg", "range", "trades")} if gv else None),
            "history": hist[-400:]}
    _write_json(config.DATA_DIR / "combo_view.json", view)
    return eqt


def status():
    v = _read_json(config.DATA_DIR / "small_view.json", None)
    if not v:
        print("아직 기록이 없어요. main.py 가 장 마감 후 한 번 돌면 생겨요.")
        return
    print(f"소액 계좌 ({v['start_date']} 시작) · 누적 입금 {v['deposited']:,}원 · 평가금액 {v['equity']:,}원 · 수익 {v['profit']:+,}원 ({v['return_pct']:+.2f}%) · 현금 {v['cash']:,}원")
    for p in v["positions"]:
        print(f"  {p['name']} {p['qty']}주 · 평균 {p['avg']:,} → {p['price']:,} ({p['pnl_pct']:+.1f}%)")
    for s in v["skipped"][:5]:
        print(f"  못 산 종목: {s['name']} - {s['why']}")


if __name__ == "__main__":
    if "--status" in sys.argv:
        status()
    else:
        print("이 프로그램은 main.py 가 자동으로 불러요. 현황만 보려면: python small_account.py --status")
