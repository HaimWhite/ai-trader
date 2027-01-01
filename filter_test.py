"""필터 점검 (python filter_test.py)
'급등주를 한 번도 못 사는 이유가 갭 필터, 또는 손절 뒤 재진입 잠금 때문인가?'를 세 목록에서 같은 방식으로 확인해요.
  ① 지금 목록   ② 2016년 초 한국 대형주(편향 없는 목록)   ③ 2016년 초 미국 대형주(편향 없는 목록)
현재 설정(추적손절 끔, 최대 보유 config.MAX_POSITIONS 종목)에서 갭 필터를 바꾸거나, 손절한 종목을 일정 일수 뒤 다시 살 수 있게 바꾼 결과를 나란히 보여 줘요.
(변동성 크기 조절·비중 제한·시장 분위기 필터·업종 한도는 지금 설정에서 이미 꺼져 있어요.)
  - 총수익·연환산·최대낙폭·주식비중·거래 수
  - (지금 목록만) 알테오젠·브로드컴·SK하이닉스·애플처럼 크게 오른 종목을 그해에 며칠이나 들고 있었는지
두 목록 모두에서 낙폭을 키우지 않고 수익이 오르는 설정이 있어야 믿을 수 있어요. 지금 목록에서만 좋아지면 '오른 종목 위주' 효과일 수 있어요.
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/filter_test.txt 에 남아요. 시간은 strategy_lab 과 비슷해요."""
import json
from datetime import datetime

import numpy as np

import backtest as bt
import config
import strategy_lab as lab
import universe_test as ut

VARIANTS = [   # 변동성 크기 조절·비중 제한·시장 분위기 필터·업종 한도는 지금 설정에서 이미 꺼져 있어서, 갭 필터와 '손절 뒤 재진입 잠금'만 바꿔 봐요
    ("현재 설정 (갭 건너뜀·손절 뒤 잠금)", {}),
    ("갭 필터 끄기", dict(gap_mode=None)),
    ("갭 잦은 종목은 절반만 투자", dict(gap_mode="half")),
    ("손절 20일 뒤 재진입 허용", dict(stop_cooldown=20)),
    ("손절 10일 뒤 재진입 허용", dict(stop_cooldown=10)),
    ("갭 끄기 + 손절 20일 뒤 재진입", dict(gap_mode=None, stop_cooldown=20)),
]
YEARS = []   # 예: [2019, 2023] 이면 그 해의 전략·보유 수익을 설정별로 따로 보여줘요
HALVES = False   # True 면 앞 절반·뒤 절반 수익을 따로 보여줘요 (한 시기에만 좋았던 건지 확인)
OUT_NAME = "filter_test.txt"
FOCUS = [("알테오젠", 2023), ("알테오젠", 2024), ("브로드컴", 2024), ("SK하이닉스", 2025), ("애플", 2019)]


def _held_share(idx, held, code, year, start):
    ii = [i for i in range(start, len(idx)) if idx[i].year == year]
    if not ii:
        return None
    return sum(1 for i in ii if code in held[i]) / len(ii) * 100


def run_list(title, codes, frames, skipped, focus=False):
    keep = (dict(config.SYMBOLS), dict(config.SECTORS))
    config.SYMBOLS = {c: codes[c] for c in frames}
    L = [f"\n############ {title} ############", f"종목 {len(frames)}개" + (f" (못 받은 종목: {', '.join(skipped)})" if skipped else "")]
    try:
        ma_list = sorted({config.SHORT_MA, config.LONG_MA, *(config.LONG_MAS or ()), 60, 90, 120})
        idx, data = bt.prepare(frames, ma_list)
        start = config.LONG_MA
        n = len(idx)
        dates = idx[start:]
        hold = np.array(bt.benchmark_curve(data, start), dtype=float)
        mh = bt.metrics(hold, dates)
        L.append(f"\n기간 {dates[0]:%Y-%m-%d} ~ {dates[-1]:%Y-%m-%d} · 동시 보유 {config.MAX_POSITIONS}종목 · " + ("추적 손절 없음" if not config.TRAIL_STOP_PCT else f"추적 손절 {config.TRAIL_STOP_PCT * 100:.0f}%"))
        L.append(f"{'설정':<28}{'총수익':>9}{'연환산':>8}{'최대낙폭':>9}{'주식비중':>8}{'거래':>6}")
        L.append(f"{'단순 보유 (참고)':<28}{mh['total_return']:>+8.0f}%{mh['cagr']:>+7.1f}%{mh['mdd']:>8.0f}%{100:>7.0f}%{'':>6}")
        name_to_code = {nm: c for c, nm in config.SYMBOLS.items()}
        focus_rows = []
        halves = []
        yrows = []
        hh = None
        for label, over in VARIANTS:
            opts = bt.live_options()
            ov = dict(over)
            st = ov.pop("stop", config.STOP_LOSS_PCT)
            mp = ov.pop("maxpos", None)
            opts.update(ov)
            ex, held = [], []
            keep_mp = config.MAX_POSITIONS
            if mp:
                config.MAX_POSITIONS = int(mp)   # 동시 보유 종목 수를 잠깐 바꿔서 돌려요
            try:
                curve, trades = bt.simulate(n, data, config.SHORT_MA, config.LONG_MA, st, expo=ex, held=held, **opts)
            finally:
                config.MAX_POSITIONS = keep_mp
            c = np.array(curve[start:], dtype=float)
            m = bt.metrics(c, dates)
            if YEARS:
                row = []
                for y in YEARS:
                    ii = [k for k, d in enumerate(dates) if d.year == y]
                    if ii:
                        b0 = ii[0] - 1 if ii[0] > 0 else ii[0]
                        row.append(((c[ii[-1]] / c[b0] - 1) * 100, (hold[ii[-1]] / hold[b0] - 1) * 100))
                    else:
                        row.append(None)
                yrows.append((label, row))
            if HALVES:
                h = len(c) // 2
                a1, a2 = c[h - 1] / c[0] - 1, c[-1] / c[h] - 1
                hh = ((hold[h - 1] / hold[0] - 1) * 100, (hold[-1] / hold[h] - 1) * 100)
                halves.append((label, a1 * 100, a2 * 100))
            L.append(f"{label:<28}{m['total_return']:>+8.0f}%{m['cagr']:>+7.1f}%{m['mdd']:>8.0f}%{float(np.mean(ex[start:])) * 100:>7.0f}%{len(trades):>6}")
            if focus:
                focus_rows.append((label, [_held_share(idx, held, name_to_code.get(nm), y, start) if name_to_code.get(nm) else None for nm, y in FOCUS]))
        if focus:
            L.append("\n[크게 오른 종목을 그해에 들고 있던 날의 비율]")
            L.append(f"{'설정':<28}" + "".join(f"{nm}{y % 100:02d}년".rjust(12) for nm, y in FOCUS))
            for label, vals in focus_rows:
                L.append(f"{label:<28}" + "".join((f"{v:.0f}%" if v is not None else "-").rjust(12) for v in vals))
        if YEARS and yrows:
            L.append("\n[해별 수익: 전략 / 단순 보유 (괄호는 격차)]")
            L.append(f"{'설정':<28}" + "".join(f"{y}년".rjust(24) for y in YEARS))
            for label, row in yrows:
                L.append(f"{label:<28}" + "".join((f"{r[0]:+.0f}% / {r[1]:+.0f}% ({r[1] - r[0]:+.0f}%p)" if r else "-").rjust(24) for r in row))
        if HALVES and halves:
            L.append(f"\n[앞 절반 / 뒤 절반 수익 (기간 {dates[0]:%Y-%m} ~ {dates[len(dates) // 2 - 1]:%Y-%m} / ~ {dates[-1]:%Y-%m})]")
            L.append(f"{'설정':<28}{'앞 절반':>10}{'뒤 절반':>10}")
            L.append(f"{'단순 보유 (참고)':<28}{hh[0]:>+9.0f}%{hh[1]:>+9.0f}%")
            for label, a1, a2 in halves:
                L.append(f"{label:<28}{a1:>+9.0f}%{a2:>+9.0f}%")
    finally:
        config.SYMBOLS, config.SECTORS = keep
    return "\n".join(L)


def run(lists=None):
    out = [f"== 필터 점검 ({datetime.now():%Y-%m-%d %H:%M}) · 동시 보유 {config.MAX_POSITIONS}종목 · 현재 설정 기준 =="]
    if lists is None:
        print("지금 목록 시세 받는 중...")
        cf, cs = lab.load_list(dict(config.SYMBOLS))
        print("2016년 한국 대형주 시세 받는 중...")
        kf, ks = lab.load_list(ut.PIT)
        print("2016년 미국 대형주 시세 받는 중...")
        uf, us = lab.load_list(lab.US_PIT)
        lists = [("① 지금 목록 (이미 오른 종목 위주라 낙관적)", dict(config.SYMBOLS), cf, cs, True),
                 ("② 2016년 초 한국 대형주 (편향 없는 목록)", ut.PIT, kf, ks, False),
                 ("③ 2016년 초 미국 대형주 (편향 없는 목록)", lab.US_PIT, uf, us, False)]
    for title, codes, frames, skip, focus in lists:
        if len(frames) < 10:
            out.append(f"\n{title}: 받은 종목이 10개 미만이라 건너뛰었어요.")
            continue
        txt = run_list(title, codes, frames, skip, focus)
        print(txt)
        out.append(txt)
    out += ["", "읽는 법:",
            "- 갭 필터를 풀고 ①에서만 좋아지고 ②③에서 같이 좋아지지 않으면, 오른 종목 위주 목록 때문에 생긴 착시일 수 있어요.",
            "- 수익이 올라도 최대낙폭이 같이 커지면, 위험을 더 지고 얻은 수익이에요. 낙폭도 꼭 같이 보세요.",
            "- 급등주를 들고 있던 날의 비율이 갭 필터를 풀자 크게 늘어나면, 그 필터가 그 종목을 막고 있었다는 뜻이에요.",
            "- 상장폐지 종목이 빠져서 모든 숫자가 실제보다 낙관적이에요. 참고용이고 투자 권유나 수익 보장이 아니에요."]
    text = "\n".join(out)
    try:
        config.DATA_DIR.mkdir(exist_ok=True)
        (config.DATA_DIR / OUT_NAME).write_text(text + "\n", encoding="utf-8")
        print(f"\n(결과를 data/{OUT_NAME} 에도 저장했어요)")
    except Exception as e:
        print("저장 실패:", str(e)[:60])


if __name__ == "__main__":
    run()
