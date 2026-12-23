"""소액 계좌: 100만원으로 시작해서 평일마다 2만원씩 더 넣는 별도 가상 계좌 (대시보드 '주식' 탭 아래쪽에 나와요)
- 본 전략과 같은 규칙(신호·손절·추적손절·종목 수)을 쓰되, 실제 계좌처럼 '1주 단위'로만 사고 돈이 모자라면 못 사요.
  그래서 "자금이 작으면 전략이 얼마나 달라지나"를 실시간으로 볼 수 있어요.
- 본 전략 계좌(account.json)와는 완전히 따로예요. data/small_*.json 에 저장하고, main.py 가 돌 때 함께 갱신돼요.
- 뉴스 악재 보류는 이 계좌에는 적용하지 않아요 (그 밖의 규칙은 본 전략과 같아요).
- 설정(config.py 에 없으면 아래 기본값): SMALL_START_CASH=1_000_000, SMALL_DAILY_DEPOSIT=20_000, SMALL_MAX_POSITIONS=None(본 전략과 같은 종목 수)
- 처음부터 다시 하려면 data/small_account.json, small_trades.json, small_history.json 을 지우세요.
실행: main.py 가 자동으로 불러요. 따로 시험하려면 python small_account.py --status"""
import json
import sys
from datetime import datetime, timedelta

import config
import earnings
from broker import PaperBroker, _read_json, _write_json

START_CASH = getattr(config, "SMALL_START_CASH", 1_000_000)
DAILY = getattr(config, "SMALL_DAILY_DEPOSIT", 20_000)


class SmallBroker(PaperBroker):
    def __init__(self):
        config.DATA_DIR.mkdir(exist_ok=True)
        self.account_file = config.DATA_DIR / "small_account.json"
        self.trades_file = config.DATA_DIR / "small_trades.json"
        self.history_file = config.DATA_DIR / "small_history.json"
        today = datetime.now().strftime("%Y-%m-%d")
        self.account = _read_json(self.account_file, {"cash": START_CASH, "positions": {}, "deposited": START_CASH, "start_date": today, "last_deposit": today})
        self.trades = _read_json(self.trades_file, [])
        self.history = _read_json(self.history_file, [])

    def record_history(self, equity):
        today = datetime.now().strftime("%Y-%m-%d")
        dep = self.account.get("deposited", START_CASH)
        row = {"date": today, "equity": round(equity), "deposited": round(dep), "return_pct": round((equity / dep - 1) * 100, 2) if dep else 0.0}
        if self.history and self.history[-1]["date"] == today:
            self.history[-1] = row
        else:
            self.history.append(row)


def credit_deposits(acct, today):
    """마지막 입금일 다음 날부터 오늘까지의 평일마다 DAILY 원을 넣어요 (PC 가 꺼져 있던 날도 나중에 한꺼번에 채워져요)."""
    d = datetime.strptime(acct.get("last_deposit", today), "%Y-%m-%d") + timedelta(days=1)
    end = datetime.strptime(today, "%Y-%m-%d")
    n = 0
    while d <= end:
        if d.weekday() < 5:
            acct["cash"] += DAILY
            acct["deposited"] += DAILY
            n += 1
        d += timedelta(days=1)
    acct["last_deposit"] = today
    return n


def run(frames, prices, infos, breadth, weak_market, trading_allowed):
    if not trading_allowed:   # 장중 점검에서는 매매·입금 없이 지나가요 (본 전략과 같은 규칙)
        return None
    import main as m   # execute_pending·size_budget 같은 체결 규칙을 본 전략과 똑같이 쓰려고 가져와요
    broker = SmallBroker()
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
    finally:
        config.MAX_POSITIONS = keep_mp
    equity = broker.equity(prices)
    broker.record_history(equity)
    broker.save()
    write_view(broker, prices, equity, added)
    print(f"소액 계좌: 평가금액 {equity:,.0f}원 (누적 입금 {acct['deposited']:,.0f}원, 오늘 입금 {added * DAILY:,.0f}원, 체결 {len(fills)}건)")
    return equity


def write_view(broker, prices, equity, added=0):
    a = broker.account
    dep = a.get("deposited", START_CASH)
    pos = []
    for c, p in a["positions"].items():
        px = prices.get(c, p["avg_price"])
        pos.append({"name": p["name"], "qty": p["qty"], "avg": round(p["avg_price"]), "price": round(px), "value": round(px * p["qty"]),
                    "pnl_pct": round((px / p["avg_price"] - 1) * 100, 2)})
    view = {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "start_date": a.get("start_date"), "start_cash": START_CASH, "daily": DAILY,
            "max_positions": getattr(config, "SMALL_MAX_POSITIONS", None) or config.MAX_POSITIONS,
            "deposited": round(dep), "cash": round(a["cash"]), "equity": round(equity), "profit": round(equity - dep),
            "return_pct": round((equity / dep - 1) * 100, 2) if dep else 0.0, "positions": pos,
            "pending": [{"name": o["name"], "side": o["side"], "reason": o["reason"]} for o in (a.get("pending") or {}).values()],
            "skipped": a.get("skipped", []), "history": broker.history[-400:], "trades": broker.trades[-15:], "trade_count": len(broker.trades)}
    _write_json(config.DATA_DIR / "small_view.json", view)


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
