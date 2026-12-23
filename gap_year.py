"""연도별로 '단순 보유'와 전략의 격차가 왜 생겼는지 보여주는 분석 (python gap_year.py)
- 현재 실제 매매 설정(종목 수 포함) 그대로 백테스트를 한 번 돌리고, 연도마다 아래를 정리해요.
  ① 단순 보유 vs 전략 수익률 ② 전략이 주식을 들고 있던 평균 비중(낮으면 현금으로 쉰 것) ③ 평균 보유 종목 수
  ④ 그 해 가장 많이 오른 종목 5개와, 전략이 그 종목을 들고 있던 날의 비율 ⑤ 매도 사유별 횟수와 평균 손익
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/gap_year.txt 에 남아요."""
import sys
from datetime import datetime

import numpy as np

import backtest as bt
import config


def analyse(frames):
    ma_list = sorted({config.SHORT_MA, config.LONG_MA, *(config.LONG_MAS or ()), 60, 90, 120})
    idx, data = bt.prepare(frames, ma_list)
    start = config.LONG_MA
    n = len(idx)
    ex, held, name_of = [], [], dict(config.SYMBOLS)
    curve, trades = bt.simulate(n, data, config.SHORT_MA, config.LONG_MA, config.STOP_LOSS_PCT, expo=ex, held=held, **bt.live_options())
    curve = np.array(curve, dtype=float)
    hold = np.array(bt.benchmark_curve(data, start), dtype=float)
    years = sorted({d.year for d in idx[start:]})
    out = []
    for y in years:
        ii = [i for i in range(start, n) if idx[i].year == y]
        a, b = ii[0], ii[-1]
        prev = a - 1 if a - 1 >= start else a
        sret = (curve[b] / curve[prev] - 1) * 100
        hret = (hold[b - start] / hold[prev - start] - 1) * 100
        expo = float(np.mean([ex[i] for i in ii])) * 100
        nh = float(np.mean([len(held[i]) for i in ii]))
        rows = []
        for code, dd in data.items():
            p0, p1 = dd["close"][prev], dd["close"][b]
            if np.isnan(p0) or np.isnan(p1) or p0 <= 0:
                continue
            days = sum(1 for i in ii if code in held[i])
            rows.append((name_of.get(code, code), (p1 / p0 - 1) * 100, days / len(ii) * 100))
        rows.sort(key=lambda r: -r[1])
        why = {}
        for t in trades:
            if a <= t["i"] <= b:
                w = why.setdefault(t["why"], [])
                w.append(t["pnl_pct"])
        out.append({"year": y, "s": sret, "h": hret, "expo": expo, "nh": nh, "top": rows[:5], "why": why, "days": len(ii)})
    return out


def report(res):
    L = ["", f"== 연도별 단순 보유 vs 전략 ({datetime.now():%Y-%m-%d %H:%M}) · 동시 보유 {config.MAX_POSITIONS}종목 ==",
         "(첫 해는 이동평균 계산 때문에 중간부터, 마지막 해는 오늘까지예요)", "",
         f"{'연도':<6}{'단순보유':>9}{'전략':>9}{'격차':>9}{'주식비중':>9}{'평균보유수':>9}"]
    for r in res:
        L.append(f"{r['year']:<6}{r['h']:>+8.0f}%{r['s']:>+8.0f}%{r['h'] - r['s']:>+8.0f}%p{r['expo']:>8.0f}%{r['nh']:>9.1f}")
    L.append("")
    L.append("격차가 큰 해 자세히 (단순보유 - 전략 순)")
    for r in sorted(res, key=lambda r: r["s"] - r["h"])[:4]:
        L.append(f"\n[{r['year']}년] 단순보유 {r['h']:+.0f}% / 전략 {r['s']:+.0f}% · 주식비중 평균 {r['expo']:.0f}% · 평균 {r['nh']:.1f}종목")
        L.append("  그 해 가장 많이 오른 종목과, 전략이 그 종목을 들고 있던 날의 비율:")
        for nm, ret, dp in r["top"]:
            L.append(f"   - {nm:<10}{ret:>+7.0f}%   들고 있던 날 {dp:>3.0f}%")
        if r["why"]:
            L.append("  매도 사유별 (횟수 · 평균 손익):")
            for w, v in sorted(r["why"].items(), key=lambda kv: -len(kv[1])):
                L.append(f"   - {w:<8}{len(v):>3}번 · 평균 {np.mean(v):+.1f}%")
    L += ["", "보는 법:",
          "- 주식비중이 낮은 해: 신호가 늦거나 필터에 막혀 현금으로 쉰 것이 격차의 주원인이에요.",
          "- 주식비중은 높은데 격차가 큰 해: 오른 종목을 놓쳤거나(들고 있던 날이 적음), 추적손절·손절로 일찍 내린 경우예요.",
          "- '추적손절' 이 많고 평균 손익이 플러스면, 이익은 챙겼지만 더 오를 것을 놓친 것이에요. 폭을 넓히는 시험(gap_analysis) 결과와 같이 보세요."]
    return "\n".join(L)


def run(frames=None):
    frames = frames or bt.load_data()
    res = analyse(frames)
    txt = report(res)
    print(txt)
    try:   # 대시보드(AI 연구 탭)용
        import json
        config.DATA_DIR.mkdir(exist_ok=True)
        slim = [{"year": r["year"], "h": round(r["h"], 1), "s": round(r["s"], 1), "expo": round(r["expo"]), "nh": round(r["nh"], 1),
                 "top": [[n, round(x), round(d)] for n, x, d in r["top"]],
                 "why": {w: [len(v), round(float(np.mean(v)), 1)] for w, v in r["why"].items()}} for r in res]
        with open(config.DATA_DIR / "gap_year.json", "w", encoding="utf-8") as f:
            json.dump({"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "max_positions": config.MAX_POSITIONS, "years": slim}, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print("대시보드용 저장 실패(무시):", str(e)[:60])
    try:
        config.DATA_DIR.mkdir(exist_ok=True)
        with open(config.DATA_DIR / "gap_year.txt", "w", encoding="utf-8") as f:
            f.write(txt + "\n")
        print("\n(결과를 data/gap_year.txt 에도 저장했어요)")
    except Exception:
        pass


if __name__ == "__main__":
    run()
