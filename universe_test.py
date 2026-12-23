"""종목 목록 편향 점검 (python universe_test.py)
지금 목록(config.SYMBOLS)은 '이미 많이 오른 종목' 위주라서 모든 백테스트가 낙관적으로 나와요.
이 프로그램은 2016년 초에 시가총액이 컸던 코스피 대형주 약 30개로 고정한 '두 번째 목록'을 만들어서 같은 전략을 돌려요.
- 이 목록은 그 뒤에 얼마나 올랐는지 보고 고른 게 아니라, 당시에 컸던 회사들이에요 (한국전력·아모레퍼시픽·조선주처럼 오래 부진했던 종목도 그대로 들어 있어요).
- 지금까지 상장돼 있는 종목만 데이터를 받을 수 있어서, 상장폐지된 종목은 빠져요 (남은 편향: 살아남은 종목만 있다는 점).
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/universe_test.txt, data/universe_test.json 에 남아요.
- 데이터를 못 받은 종목은 건너뛰고 몇 개를 썼는지 알려 줘요."""
import json
from datetime import datetime

import numpy as np

import backtest as bt
import config

# 2016년 초 코스피 시가총액 상위권 (당시 기준으로 고정한 목록, 지금 종목 코드가 같은 것만)
PIT = {
    "005930": "삼성전자", "005380": "현대차", "000660": "SK하이닉스", "015760": "한국전력", "028260": "삼성물산",
    "005490": "POSCO홀딩스", "035420": "NAVER", "012330": "현대모비스", "032830": "삼성생명", "055550": "신한지주",
    "105560": "KB금융", "090430": "아모레퍼시픽", "051910": "LG화학", "017670": "SK텔레콤", "018260": "삼성에스디에스",
    "000270": "기아", "000810": "삼성화재", "033780": "KT&G", "086790": "하나금융지주", "011170": "롯데케미칼",
    "009150": "삼성전기", "068270": "셀트리온", "066570": "LG전자", "000720": "현대건설", "000880": "한화",
    "096770": "SK이노베이션", "010140": "삼성중공업", "009540": "한국조선해양", "030200": "KT", "036460": "한국가스공사",
    "010950": "S-Oil", "021240": "코웨이", "051900": "LG생활건강", "086280": "현대글로비스", "004020": "현대제철",
    "023530": "롯데쇼핑", "002790": "아모레G", "034020": "두산에너빌리티", "042660": "한화오션",
}


def sim_set(label, data, n, start, dates, **over):
    keep = dict(MP=config.MAX_POSITIONS)
    stop = over.pop("stop", config.STOP_LOSS_PCT)
    mp = over.pop("maxpos", None)
    opts = bt.live_options()
    opts.update(over)
    if mp:
        config.MAX_POSITIONS = mp
    try:
        ex = []
        curve, trades = bt.simulate(n, data, config.SHORT_MA, config.LONG_MA, stop, expo=ex, **opts)
    finally:
        config.MAX_POSITIONS = keep["MP"]
    c = np.array(curve[start:], dtype=float)
    m = bt.metrics(c, dates)
    m["name"], m["expo"] = label, float(np.mean(ex[start:])) * 100
    return m


def run(frames=None):
    if frames is None:
        frames, skipped = {}, []
        for code, name in PIT.items():
            try:
                df = bt.market.load_prices(code, config.BACKTEST_START)
                if df is None or len(df) < 500:
                    raise ValueError("데이터 부족")
                frames[code] = df
                print(f"[{name}] {len(df)}일치 데이터")
            except Exception as e:
                skipped.append(name)
                print(f"[{name}] 건너뜀 ({str(e)[:40]})")
    else:
        skipped = []
    if len(frames) < 10:
        print("받은 종목이 10개 미만이라 분석을 멈춰요. 인터넷 연결이나 FinanceDataReader 설치를 확인해 주세요.")
        return
    keep_sym, keep_sec = dict(config.SYMBOLS), dict(config.SECTORS)
    config.SYMBOLS = {c: PIT[c] for c in frames}
    try:
        ma_list = sorted({config.SHORT_MA, config.LONG_MA, *(config.LONG_MAS or ()), 60, 90, 120})
        idx, data = bt.prepare(frames, ma_list)
        start, n = config.LONG_MA, len(idx)
        dates = idx[start:]
        hold = bt.benchmark_curve(data, start)
        mh = bt.metrics(hold, dates)
        mh["name"], mh["expo"] = "단순 보유 (이 목록 전체 동일 비중)", 100.0
        rows = [mh]
        rows.append(sim_set("현재 설정 그대로", data, n, start, dates))
        rows.append(sim_set("추적손절 35% + 손절 -10%", data, n, start, dates, stop=-0.10, trail=0.35))
        rows.append(sim_set("추적손절 끄기 (손절 -7%는 유지)", data, n, start, dates, trail=None))
        rows.append(sim_set("변동성 비중·갭 필터 끄기", data, n, start, dates, vol_size=None, class_scale=None, gap_mode=None, breadth_min=None))
        rows.append(sim_set("추적손절 끄기 + 변동성·갭 필터 끄기", data, n, start, dates, trail=None, vol_size=None, class_scale=None, gap_mode=None, breadth_min=None))
        rows.append(sim_set("[가설] 재진입 잠금 풀기", data, n, start, dates, trail_reentry=True))
        rows.append(sim_set("[가설] 잠금 풀기 + 추적손절 35% + 손절 -10%", data, n, start, dates, stop=-0.10, trail=0.35, trail_reentry=True))
        rows.append(sim_set("규칙 모두 끄기 (손절·추적·필터 없음)", data, n, start, dates, stop=None, trail=None, vol_size=None, class_scale=None, gap_mode=None, breadth_min=None))
    finally:
        config.SYMBOLS, config.SECTORS = keep_sym, keep_sec
    L = ["", f"== 종목 목록 편향 점검 · 2016년 초 대형주 목록 ({datetime.now():%Y-%m-%d %H:%M}) ==",
         f"사용 종목 {len(frames)}개" + (f" (데이터를 못 받아 뺀 종목: {', '.join(skipped)})" if skipped else "") + f" · 기간 {dates[0]:%Y-%m-%d} ~ {dates[-1]:%Y-%m-%d} · 동시 보유 {config.MAX_POSITIONS}종목",
         "", f"{'설정':<46}{'총수익':>9}{'연환산':>8}{'최대낙폭':>9}{'주식비중':>8}"]
    for r in rows:
        L.append(f"{r['name']:<46}{r['total_return']:>+8.0f}%{r['cagr']:>+7.1f}%{r['mdd']:>8.0f}%{r['expo']:>7.0f}%")
    cur = rows[1]
    L += ["", "읽는 법:",
          f"- 이 목록에서 단순 보유는 {mh['total_return']:+.0f}% (낙폭 {mh['mdd']:.0f}%), 현재 전략은 {cur['total_return']:+.0f}% (낙폭 {cur['mdd']:.0f}%)예요.",
          "- 여기서도 전략이 단순 보유와 비슷하거나 낙폭이 작으면, 전략의 장점(큰 손실 피하기)이 종목 목록 덕분만은 아니라는 뜻이에요.",
          "- 여기서 전략이 단순 보유보다 크게 뒤지면, 지금 목록에서 보이던 성적 일부는 '오른 종목만 골라 둔' 효과일 수 있어요.",
          "- 반대로 전략이 더 낫다면, 급등주가 없는 평범한 종목들에서 손절·추세 규칙이 일을 한다는 좋은 신호예요.",
          "- 상장폐지된 종목은 데이터를 받을 수 없어 빠져요. 실제로는 이 목록보다 결과가 나쁠 수 있어요."]
    txt = "\n".join(L)
    print(txt)
    try:
        config.DATA_DIR.mkdir(exist_ok=True)
        with open(config.DATA_DIR / "universe_test.txt", "w", encoding="utf-8") as f:
            f.write(txt + "\n")
        with open(config.DATA_DIR / "universe_test.json", "w", encoding="utf-8") as f:
            json.dump({"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "n": len(frames), "rows": [
                {"name": r["name"], "total": r["total_return"], "cagr": r["cagr"], "mdd": r["mdd"], "expo": round(r["expo"])} for r in rows]},
                f, ensure_ascii=False, separators=(",", ":"))
        print("\n(결과를 data/universe_test.txt 에도 저장했어요)")
    except Exception:
        pass


if __name__ == "__main__":
    run()
