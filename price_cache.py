"""저장해 둔 시세 관리: python price_cache.py
  (옵션 없음) / --status   저장된 종목 수·용량·가장 오래된 마지막 날짜를 보여줘요
  --refresh                지금 쓰는 종목(보유·관찰 목록·달러 환율)을 전부 받아서 저장해 둬요 (처음 한 번 해 두면 백테스트가 훨씬 빨라져요)
  --clear                  저장해 둔 시세를 모두 지워요 (다음에 전부 새로 받아요)
저장 위치는 ai-trader 폴더 옆 ai-trader-prices 예요 (GitHub 에 올라가지 않아요)."""
import sys
from datetime import datetime

import pandas as pd

import config
import market


def status():
    d = config.PRICE_CACHE_DIR
    files = sorted(d.glob("*.csv")) if d.exists() else []
    if not files:
        print(f"저장된 시세가 아직 없어요. ({d})  python price_cache.py --refresh 로 한 번 받아 두세요.")
        return
    size = sum(f.stat().st_size for f in files) / 1e6
    last = {}
    for f in files:
        try:
            idx = pd.read_csv(f, index_col=0, parse_dates=True, usecols=[0, 1]).index
            last[f.stem] = (idx[0], idx[-1], len(idx))
        except Exception:
            last[f.stem] = None
    ok = {k: v for k, v in last.items() if v}
    print(f"저장 위치 {d}\n종목 {len(files)}개 · 용량 {size:.1f}MB · 설정: PRICE_CACHE = {config.PRICE_CACHE}")
    if ok:
        oldest = sorted(ok.items(), key=lambda kv: kv[1][1])[:5]
        print("마지막 날짜가 가장 오래된 종목:", ", ".join(f"{k}({v[1]:%Y-%m-%d})" for k, v in oldest))
        newest = max(v[1] for v in ok.values())
        stale = [k for k, v in ok.items() if (newest - v[1]).days > 7]
        print(f"가장 최근 날짜 {newest:%Y-%m-%d}" + (f" · 일주일 넘게 갱신 안 된 종목 {len(stale)}개: {', '.join(stale[:8])}" if stale else " · 모두 최근까지 갱신돼 있어요"))
    bad = [k for k, v in last.items() if not v]
    if bad:
        print("읽지 못한 파일:", ", ".join(bad), "(지우면 다음에 새로 받아요)")


def refresh():
    codes = list(config.SYMBOLS)
    codes += [c for c in getattr(config, "WATCH", {}) if c not in codes]
    ok = 0
    for i, c in enumerate(codes, 1):
        try:
            market.load_prices(c, config.BACKTEST_START)
            ok += 1
        except Exception as e:
            print(f"  [{c}] 실패: {str(e)[:50]}")
        if i % 10 == 0:
            print(f"  ... {i}/{len(codes)}")
    print(f"{ok}/{len(codes)}종목을 저장해 뒀어요.")
    status()


def clear():
    d = config.PRICE_CACHE_DIR
    n = 0
    for f in (d.glob("*.csv") if d.exists() else []):
        f.unlink()
        n += 1
    print(f"{n}개 파일을 지웠어요.")


if __name__ == "__main__":
    {"--refresh": refresh, "--clear": clear}.get(sys.argv[1] if len(sys.argv) > 1 else "", status)()
