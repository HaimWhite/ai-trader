"""전략과 '단순 보유'의 수익률 격차가 어디서 생기는지 가려내는 분석 (python gap_analysis.py)
같은 데이터로 설정을 하나씩 바꿔 가며 백테스트를 돌려서, 각 설정이 격차를 얼마나 줄이는지 보여줘요.
- 실제 매매 설정은 바꾸지 않아요 (분석만).
- 시간이 걸려요 (백테스트 10여 번). 결과는 화면과 data/gap_analysis.txt 에 남아요."""
import sys
from datetime import datetime

import numpy as np

import backtest as bt
import config


def row(name, curve, expo, dates, start):
    c = np.array(curve[start:], dtype=float)
    m = bt.metrics(c, dates)
    mid = len(c) // 2
    h1, h2 = (c[mid] / c[0] - 1) * 100, (c[-1] / c[mid] - 1) * 100   # 앞 절반·뒤 절반 기간의 수익률 (한쪽 기간에서만 좋은 설정은 운일 수 있어요)
    return {"h1": h1, "h2": h2, "name": name, "final": m["final"], "total": m["total_return"], "cagr": m["cagr"], "mdd": m["mdd"], "expo": float(np.mean(expo[start:])) * 100 if expo else None}


def run(frames=None):
    frames = frames or bt.load_data()
    ma_list = sorted({config.SHORT_MA, config.LONG_MA, *(config.LONG_MAS or ()), 60, 90, 120})
    idx, data = bt.prepare(frames, ma_list)
    start = config.LONG_MA
    dates = idx[start:]
    base_opts = bt.live_options()
    n = len(idx)
    rows = []
    hold = bt.benchmark_curve(data, start)
    mh = bt.metrics(hold, dates)
    hv = np.array(hold, dtype=float)
    hm = len(hv) // 2
    rows.append({"h1": (hv[hm] / hv[0] - 1) * 100, "h2": (hv[-1] / hv[hm] - 1) * 100, "name": "단순 보유 (참고)", "final": mh["final"], "total": mh["total_return"], "cagr": mh["cagr"], "mdd": mh["mdd"], "expo": 100.0})
    n_all = len(data)

    def sim(name, stop=config.STOP_LOSS_PCT, maxpos=None, **over):
        opts = dict(base_opts)
        opts.update(over)
        keep = config.MAX_POSITIONS
        if maxpos:
            config.MAX_POSITIONS = maxpos
        try:
            ex = []
            curve, trades = bt.simulate(n, data, config.SHORT_MA, config.LONG_MA, stop, expo=ex, **opts)
        finally:
            config.MAX_POSITIONS = keep
        r = row(name, curve, ex, dates, start)
        r["trades"] = len(trades)
        rows.append(r)
        print(f"  {name}: {r['total']:+.0f}% · 낙폭 {r['mdd']:.0f}% (최종 {r['final'] / 1e4:,.0f}만원)")

    print("분석 중 (시간이 걸려요)...")
    sim("현재 설정 (실제 매매와 같음)")
    sim("추적손절 끄기", trail=None)
    sim("추적손절을 35%로 넓히기", trail=0.35)
    sim("손절 -7% 끄기 (추적손절은 유지)", stop=None)
    sim("손절·추적손절 모두 끄기", stop=None, trail=None)
    sim("보유 종목 수 7개로", maxpos=7)
    sim("보유 종목 수 10개로", maxpos=10)
    sim("변동성 비중 조정·갭 필터 끄기", vol_size=None, class_scale=None, gap_mode=None, breadth_min=None)
    sim("시장 분위기 필터(breadth) 끄기", breadth_min=None)
    sim("종목당 업종 제한 끄기", sector_limit=None)
    sim("추적손절 30%로", trail=0.30)
    sim("추적손절 40%로", trail=0.40)
    sim("종목 10개 + 추적손절 35% (손절 -7% 유지)", maxpos=10, trail=0.35)
    sim("종목 10개 + 추적손절 35% + 손절 -10%", stop=-0.10, maxpos=10, trail=0.35)
    sim("종목 7개 + 추적손절 35%", maxpos=7, trail=0.35)
    sim("종목 12개 (나머지 현재 설정)", maxpos=12)
    sim("[가설] 추적손절 뒤 재진입 잠금 풀기 (나머지 현재 설정)", trail_reentry=True)
    sim("[가설] 잠금 풀기 + 추적손절 35%", trail=0.35, trail_reentry=True)
    sim("[가설] 잠금 풀기 + 추적손절 35% + 손절 -10%", stop=-0.10, trail=0.35, trail_reentry=True)
    sim("[가설] 잠금 풀기 + 추적손절 25%", trail=0.25, trail_reentry=True)
    sim("규칙을 최대한 풀기 (종목 10개·손절/추적/필터 모두 끄기)", stop=None, maxpos=10, trail=None, vol_size=None, class_scale=None, gap_mode=None, breadth_min=None, sector_limit=None)

    lines = ["", f"== 전략 vs 단순 보유 격차 분석 ({datetime.now():%Y-%m-%d %H:%M}) ==", f"기간 {dates[0]:%Y-%m-%d} ~ {dates[-1]:%Y-%m-%d} · 시작 {config.INITIAL_CASH / 1e4:,.0f}만원 · 종목 {n_all}개",
             f"{'설정':<46}{'총수익':>9}{'연환산':>8}{'최대낙폭':>9}{'주식비중':>8}{'앞절반':>8}{'뒤절반':>8}{'최종(만원)':>11}"]
    for r in rows:
        ex = f"{r['expo']:.0f}%" if r.get("expo") is not None else "-"
        lines.append(f"{r['name']:<46}{r['total']:>+8.0f}%{r['cagr']:>+7.1f}%{r['mdd']:>8.0f}%{ex:>8}{r['h1']:>+7.0f}%{r['h2']:>+7.0f}%{r['final'] / 1e4:>11,.0f}")
    cur = next(r for r in rows if r["name"].startswith("현재"))
    free = next(r for r in rows if r["name"].startswith("규칙을 최대한"))
    gap_now = mh["total_return"] - cur["total"]
    gap_free = mh["total_return"] - free["total"]
    lines += ["", f"단순 보유와의 격차(총수익): 현재 설정 {gap_now:+.0f}%p, 규칙을 최대한 푼 설정 {gap_free:+.0f}%p  (+ 는 보유가 더 높다는 뜻)"]
    best = max(rows[1:], key=lambda r: r["total"])
    lines.append(f"가장 격차가 작은 설정: {best['name']} (총수익 {best['total']:+.0f}%, 최대낙폭 {best['mdd']:.0f}%)")
    lines.append("규칙을 최대한 풀어도 격차가 크게 남으면, 그건 종목 선택 방식이 아니라 종목 목록(지금 시점에서 오른 종목 위주) 편향과 비용 때문이라는 뜻이에요.")
    lines.append("주식비중이 낮을수록 현금으로 놀던 시간이 길다는 뜻이에요 (상승장에서 수익을 못 따라가는 주된 이유). 규칙을 풀면 총수익은 오르지만 최대낙폭도 같이 커지는지 꼭 같이 보세요.")
    txt = "\n".join(lines)
    print(txt)
    try:
        (config.DATA_DIR).mkdir(exist_ok=True)
        with open(config.DATA_DIR / "gap_analysis.txt", "w", encoding="utf-8") as f:
            f.write(txt + "\n")
        print("\n(결과를 data/gap_analysis.txt 에도 저장했어요)")
    except Exception:
        pass
    return rows


if __name__ == "__main__":
    run()
