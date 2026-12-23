"""전략 점검실 (python strategy_lab.py)
'지금 전략이 정말 단순 보유보다 나은가?'를 세 가지 종목 목록에서 같은 방식으로 확인해요.
  ① 지금 목록(config.SYMBOLS)   ② 2016년 초 한국 대형주(편향 없는 목록)   ③ 2016년 초 미국 대형주(편향 없는 목록)
각 목록마다 이렇게 보여 줘요.
  [비교] 단순 보유 / 동일 비중 월 리밸런싱 / 현재 전략 / 시장 전체가 200일선 아래면 현금 / 종목별 200일선 필터 등
  [현재 전략 해부] 매매 횟수·승률·평균 손익·매도 사유·평균 보유일·손절 뒤 곧바로 다시 산 횟수·수수료와 세금이 깎아 먹은 수익
  [연도별] 단순 보유 vs 현재 전략 vs 시장 필터
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/strategy_lab.txt, strategy_lab.json 에 남아요.
- 상장폐지된 종목은 데이터를 받을 수 없어 빠져요 (남은 편향). 목록은 '당시에 컸던 회사'로 정했고, 그 뒤 성과를 보고 고르지 않았어요.
- 처음 돌릴 때는 시세를 받느라 몇 분 걸려요."""
import json
import sys
from datetime import datetime

import numpy as np
import pandas as pd

import backtest as bt
import config
import universe_test as ut

US_PIT = {
    "AAPL": "애플", "MSFT": "마이크로소프트", "AMZN": "아마존", "GOOGL": "알파벳", "META": "메타", "JNJ": "존슨앤존슨",
    "XOM": "엑슨모빌", "JPM": "JP모건", "WFC": "웰스파고", "GE": "제너럴일렉트릭", "T": "AT&T", "VZ": "버라이즌",
    "PG": "P&G", "KO": "코카콜라", "PFE": "화이자", "IBM": "IBM", "INTC": "인텔", "CSCO": "시스코", "WMT": "월마트",
    "CVX": "셰브론", "BAC": "뱅크오브아메리카", "MRK": "머크", "DIS": "디즈니", "MCD": "맥도날드", "HD": "홈디포",
    "UNH": "유나이티드헬스", "ORCL": "오라클", "BA": "보잉", "MMM": "3M", "PEP": "펩시코", "C": "씨티그룹",
    "GS": "골드만삭스", "AMGN": "암젠", "MO": "알트리아", "CMCSA": "컴캐스트", "GILD": "길리어드", "QCOM": "퀄컴", "TXN": "텍사스인스트루먼트",
}
MA_FILTER = 200


def load_list(codes):
    frames, skipped = {}, []
    for code, name in codes.items():
        try:
            df = bt.market.load_prices(code, config.BACKTEST_START)
            if df is None or len(df) < 500:
                raise ValueError("데이터 부족")
            frames[code] = df
        except Exception as e:
            skipped.append(name)
            print(f"  [{name}] 건너뜀 ({str(e)[:40]})")
    print(f"  받은 종목 {len(frames)}개" + (f", 못 받은 종목 {len(skipped)}개" if skipped else ""))
    return frames, skipped


def one_way_cost(code):
    return config.fee_rate(code) + config.SLIPPAGE_RATE + config.sell_tax_rate(code) / 2


class Zero:
    """수수료·세금·슬리피지를 잠깐 0으로 만들어서 '비용이 얼마나 깎았는지' 보는 용도"""
    KEYS = ("SLIPPAGE_RATE", "FEE_RATE", "SELL_TAX_RATE", "US_FEE_RATE", "US_FX_COST")

    def __enter__(self):
        self.old = {k: getattr(config, k) for k in self.KEYS}
        for k in self.KEYS:
            setattr(config, k, 0.0)

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(config, k, v)


def curves_alt(data, codes, start):
    """단순 보유 이외의 비교 전략들 (모두 '일 단위 수익률'로 계산한 간단한 모형이에요)"""
    C = np.array([data[c]["close"] for c in codes], dtype=float).T   # 날짜 x 종목
    N, K = C.shape
    prev, cur = C[:-1], C[1:]
    ok = ~np.isnan(prev) & ~np.isnan(cur) & (prev > 0)
    R = np.zeros((N, K))
    R[1:] = np.where(ok, cur / np.where(ok, prev, 1) - 1, 0.0)
    listed = np.zeros((N, K), dtype=bool)
    listed[1:] = ok
    cnt = np.maximum(listed.sum(axis=1), 1)
    ow = np.array([one_way_cost(c) for c in codes])
    ow_mean = float(ow.mean())
    basket = (R * listed).sum(axis=1) / cnt   # 매일 동일 비중으로 맞춘 바구니 수익률
    out = {}
    # 월 리밸런싱 (매월 첫 거래일에 동일 비중으로 되돌림, 회전한 만큼 비용)
    idx_dates = data["_dates"]
    w = np.zeros(K)
    val = np.ones(N)
    last_m = None
    for t in range(1, N):
        m = (idx_dates[t].year, idx_dates[t].month)
        tgt = listed[t] / cnt[t]
        cost = 0.0
        if m != last_m:
            cost = float(np.abs(tgt - w).sum() * ow_mean)
            w = tgt.copy()
            last_m = m
        g = float((w * R[t]).sum())
        val[t] = val[t - 1] * (1 + g - cost)
        w = w * (1 + R[t]) / max(1 + g, 1e-9) if g > -1 else w
    out["동일 비중 월 리밸런싱"] = (val, 100.0)
    lvl = np.cumprod(1 + basket)
    for n in (100, 200):
        ma = pd.Series(lvl).rolling(n).mean().to_numpy()
        sig = np.zeros(N, dtype=bool)
        sig[1:] = lvl[:-1] > ma[:-1]
        ch = np.zeros(N)
        ch[1:] = (sig[1:] != sig[:-1])
        r = np.where(sig, basket, 0.0) - ch * ow_mean
        out[f"시장 전체가 {n}일선 아래면 현금"] = (np.cumprod(1 + r), float(sig[start:].mean() * 100))
    for n in (100, 200):
        S = np.zeros((N, K), dtype=bool)
        ma = np.array([pd.Series(C[:, k]).rolling(n).mean().to_numpy() for k in range(K)]).T
        S[1:] = (C[:-1] > ma[:-1]) & ~np.isnan(ma[:-1])
        S &= listed
        ch = np.zeros((N, K))
        ch[1:] = (S[1:] != S[:-1])
        r = ((S * R).sum(axis=1) - (ch * ow).sum(axis=1)) / cnt
        out[f"종목별 {n}일선 위에서만 보유"] = (np.cumprod(1 + r), float((S.sum(axis=1) / cnt)[start:].mean() * 100))
    return out


def trade_stats(trades, dates):
    if not trades:
        return ["매매가 없었어요."]
    p = np.array([t["pnl_pct"] for t in trades])
    hold = np.array([t["i"] - t.get("i0", t["i"]) for t in trades])
    wins = p > 0
    by = {}
    for t in trades:
        by.setdefault(t["why"], []).append(t["pnl_pct"])
    # 손실로 판 뒤 30일 안에 같은 종목을 다시 산 횟수
    by_code = {}
    for t in trades:
        by_code.setdefault(t["code"], []).append(t)
    whip = 0
    for ts in by_code.values():
        ts.sort(key=lambda t: t["i0"])
        for a, b in zip(ts, ts[1:]):
            if a["pnl_pct"] < 0 and 0 <= b["i0"] - a["i"] <= 30:
                whip += 1
    yrs = max((dates[-1] - dates[0]).days / 365.25, 0.1)
    L = [f"매매 {len(trades)}번 (연평균 {len(trades) / yrs:.0f}번) · 승률 {wins.mean() * 100:.0f}% · 평균 손익 {p.mean():+.1f}% (이긴 매매 평균 {p[wins].mean() if wins.any() else 0:+.1f}%, 진 매매 평균 {p[~wins].mean() if (~wins).any() else 0:+.1f}%) · 평균 보유 {hold.mean():.0f}거래일",
         f"손실로 팔고 30거래일 안에 같은 종목을 다시 산 횟수: {whip}번",
         "매도 사유: " + ", ".join(f"{w} {len(v)}번(평균 {np.mean(v):+.1f}%)" for w, v in sorted(by.items(), key=lambda kv: -len(kv[1])))]
    return L


def yearly(curves, idx, start):
    ys = sorted({d.year for d in idx[start:]})
    rows = []
    for y in ys:
        ii = [i for i in range(start, len(idx)) if idx[i].year == y]
        a, b = ii[0] - 1 if ii[0] - 1 >= start else ii[0], ii[-1]
        rows.append((y, {k: (v[b] / v[a] - 1) * 100 for k, v in curves.items()}))
    return rows


def run_list(title, codes, frames, skipped):
    keep = (dict(config.SYMBOLS), dict(config.SECTORS))
    config.SYMBOLS = {c: codes[c] for c in frames}
    L = [f"\n############ {title} ############", f"종목 {len(frames)}개" + (f" (못 받은 종목: {', '.join(skipped)})" if skipped else "")]
    res = {"title": title, "n": len(frames), "rows": []}
    try:
        ma_list = sorted({config.SHORT_MA, config.LONG_MA, *(config.LONG_MAS or ()), 60, 90, 120, MA_FILTER})
        idx, data = bt.prepare(frames, ma_list)
        data["_dates"] = idx
        start = max(config.LONG_MA, MA_FILTER)
        n = len(idx)
        dates = idx[start:]
        keys = list(frames)
        hold = np.array(bt.benchmark_curve({c: data[c] for c in keys}, start), dtype=float)
        hold_full = np.ones(n)
        hold_full[start:] = hold / hold[0]
        ex = []
        curve, trades = bt.simulate(n, {c: data[c] for c in keys}, config.SHORT_MA, config.LONG_MA, config.STOP_LOSS_PCT, expo=ex, **bt.live_options())
        cur = np.array(curve, dtype=float)
        cur_n = cur / cur[start]
        with Zero():
            c0, _ = bt.simulate(n, {c: data[c] for c in keys}, config.SHORT_MA, config.LONG_MA, config.STOP_LOSS_PCT, **bt.live_options())
        c0 = np.array(c0, dtype=float)
        alt = curves_alt({**{c: data[c] for c in keys}, "_dates": idx}, keys, start)
        rows = [("단순 보유 (처음에 사서 계속)", hold_full, 100.0), ("현재 전략", cur_n, float(np.mean(ex[start:])) * 100)]
        for k, (v, e) in alt.items():
            rows.append((k, v, e))
        curves = {}
        L.append(f"\n[비교] {dates[0]:%Y-%m-%d} ~ {dates[-1]:%Y-%m-%d} (모두 같은 날짜부터, 비용 포함)")
        L.append(f"{'방법':<34}{'총수익':>9}{'연환산':>8}{'최대낙폭':>9}{'주식비중':>8}")
        for name, v, e in rows:
            seg = np.array(v[start:], dtype=float)
            m = bt.metrics(seg / seg[0] * config.INITIAL_CASH, dates)
            L.append(f"{name:<34}{m['total_return']:>+8.0f}%{m['cagr']:>+7.1f}%{m['mdd']:>8.0f}%{e:>7.0f}%")
            res["rows"].append({"name": name, "total": m["total_return"], "cagr": m["cagr"], "mdd": m["mdd"], "expo": round(e)})
            curves[name] = np.array(v, dtype=float)
        L.append("\n[현재 전략 해부]")
        L += ["  " + s for s in trade_stats(trades, dates)]
        seg0, seg1 = c0[start:], cur[start:]
        t0, t1 = seg0[-1] / seg0[0] - 1, seg1[-1] / seg1[0] - 1
        L.append(f"  수수료·세금·슬리피지가 없었다면 {t0 * 100:+.0f}% → 실제 {t1 * 100:+.0f}% (비용이 {(t0 - t1) * 100:.0f}%p를 깎았어요)")
        yr = yearly({"단순 보유": hold_full, "현재 전략": cur_n, "시장 200일선": curves.get("시장 전체가 200일선 아래면 현금", cur_n)}, idx, start)
        L.append("\n[연도별 수익률]")
        L.append(f"{'연도':<6}{'단순 보유':>10}{'현재 전략':>10}{'시장 200일선':>13}")
        for y, d in yr:
            L.append(f"{y:<6}{d['단순 보유']:>+9.0f}%{d['현재 전략']:>+9.0f}%{d['시장 200일선']:>+12.0f}%")
        res["yearly"] = [{"year": y, **{k: round(v, 1) for k, v in d.items()}} for y, d in yr]
    finally:
        config.SYMBOLS, config.SECTORS = keep
    return "\n".join(L), res


def run(lists=None):
    out_txt, out_json = [f"== 전략 점검실 ({datetime.now():%Y-%m-%d %H:%M}) · 동시 보유 {config.MAX_POSITIONS}종목 · 현재 설정 기준 =="], []
    if lists is None:
        print("지금 목록 시세 받는 중...")
        cur_frames, cur_skip = load_list(dict(config.SYMBOLS))
        print("2016년 한국 대형주 시세 받는 중...")
        kr_frames, kr_skip = load_list(ut.PIT)
        print("2016년 미국 대형주 시세 받는 중...")
        us_frames, us_skip = load_list(US_PIT)
        lists = [("① 지금 목록 (이미 오른 종목 위주라 낙관적)", dict(config.SYMBOLS), cur_frames, cur_skip),
                 ("② 2016년 초 한국 대형주 (편향 없는 목록)", ut.PIT, kr_frames, kr_skip),
                 ("③ 2016년 초 미국 대형주 (편향 없는 목록)", US_PIT, us_frames, us_skip)]
    for title, codes, frames, skip in lists:
        if len(frames) < 10:
            out_txt.append(f"\n{title}: 받은 종목이 10개 미만이라 건너뛰었어요.")
            continue
        txt, res = run_list(title, codes, frames, skip)
        print(txt)
        out_txt.append(txt)
        out_json.append(res)
    out_txt += ["", "읽는 법:",
                "- ②, ③ 목록에서도 '현재 전략'이 '단순 보유'보다 총수익이 낮고 낙폭이 비슷하거나 크면, 지금 전략의 신호는 시장보다 나은 근거가 없어요.",
                "- '시장 전체가 200일선 아래면 현금' 같은 단순한 방법이 낙폭을 줄이면서 수익을 지키면, 복잡한 종목 고르기보다 이쪽이 더 믿을 만해요.",
                "- '비용이 깎은 수익'이 크면, 잦은 매매 자체가 문제예요. 매매 횟수를 줄이는 방향(신호를 느리게, 종목 수를 줄이기 등)을 봐야 해요.",
                "- 상장폐지 종목이 빠져서 모든 숫자가 실제보다 낙관적이에요. 이 분석은 참고용이고 투자 권유나 수익 보장이 아니에요."]
    txt = "\n".join(out_txt)
    try:
        config.DATA_DIR.mkdir(exist_ok=True)
        (config.DATA_DIR / "strategy_lab.txt").write_text(txt + "\n", encoding="utf-8")
        (config.DATA_DIR / "strategy_lab.json").write_text(json.dumps({"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "lists": out_json}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("\n(결과를 data/strategy_lab.txt 에도 저장했어요)")
    except Exception as e:
        print("저장 실패:", str(e)[:60])


if __name__ == "__main__":
    run()
