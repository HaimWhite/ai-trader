"""시세 조회. 미국 종목(티커)은 달러 시세를 원화로 환산해서 돌려줍니다.
FinanceDataReader 가 실패하면 잠깐 뒤 다시 시도하고, 그래도 안 되면 yfinance 로 대체합니다."""
import json
import time
from datetime import datetime, timedelta

import FinanceDataReader as fdr
import pandas as pd

import config

_fx_cache = {}


def _yf_symbol(code):
    if config.is_us(code):
        return code
    return code + (".KQ" if code in config.KOSDAQ_CODES else ".KS")


def _yf_history(symbol, start):
    import yfinance as yf
    df = yf.Ticker(symbol).history(start=start, auto_adjust=False)
    if df is None or len(df) == 0:
        raise ValueError("yfinance 가 빈 데이터를 돌려줌")
    df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.index = df.index.tz_localize(None).normalize() if df.index.tz is not None else df.index.normalize()
    return df


def _cache_path(fdr_symbol):
    return config.PRICE_CACHE_DIR / (str(fdr_symbol).replace("/", "_") + ".csv")


def _cache_read(fdr_symbol):
    p = _cache_path(fdr_symbol)
    if not p.exists():
        return None
    try:
        df = pd.read_csv(p, index_col=0, parse_dates=True)
        return df if len(df) and "Close" in df.columns else None
    except Exception:
        return None


def _cache_write(fdr_symbol, df):
    try:
        config.PRICE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _cache_path(fdr_symbol).with_suffix(".tmp")
        df.to_csv(tmp)
        tmp.replace(_cache_path(fdr_symbol))   # 쓰다가 꺼져도 예전 파일이 깨지지 않게 임시 파일에 쓰고 바꿔요
    except Exception as e:
        print(f"[시세] {fdr_symbol} 저장 실패(무시): {str(e)[:50]}")


def _fetch(fdr_symbol, yf_symbol, start):
    """저장해 둔 시세가 있으면 새로 생긴 날짜만 받아 이어 붙이고, 없으면 전부 받아서 저장해요 (config.PRICE_CACHE 가 False 면 매번 전부)."""
    if not getattr(config, "PRICE_CACHE", False):
        return _download(fdr_symbol, yf_symbol, start)
    s0 = pd.Timestamp(start)
    cached = _cache_read(fdr_symbol)
    if cached is not None and cached.index[0] <= s0 + timedelta(days=10):
        p = _cache_path(fdr_symbol)
        if time.time() - p.stat().st_mtime < 5 * 60:   # 방금(5분 안에) 받은 거면 다시 받지 않아요
            return cached[cached.index >= s0]
        since = (cached.index[-1] - timedelta(days=7)).strftime("%Y-%m-%d")
        try:
            new = _download(fdr_symbol, yf_symbol, since)
        except Exception as e:
            print(f"[시세] {fdr_symbol} 새로 받지 못해 저장해 둔 값을 써요 (마지막 날짜 {cached.index[-1]:%Y-%m-%d}): {str(e)[:50]}")
            return cached[cached.index >= s0]
        both = cached.index.intersection(new.index)
        if len(both) >= 3:
            a, b = cached.loc[both, "Close"].astype(float), new.loc[both, "Close"].astype(float)
            if float(((a - b).abs() / b.abs().clip(lower=1e-9)).max()) > 0.005:   # 분할·배당 조정으로 옛 값이 달라졌으면 전부 다시 받아요
                print(f"[시세] {fdr_symbol} 과거 값이 달라져서(분할·조정) 전부 새로 받아요")
                cached = None
        if cached is not None:
            df = pd.concat([cached[cached.index < new.index[0]], new])
            df = df[~df.index.duplicated(keep="last")].sort_index()
            _cache_write(fdr_symbol, df)
            return df[df.index >= s0]
    df = _download(fdr_symbol, yf_symbol, start)
    _cache_write(fdr_symbol, df)
    return df


def _download(fdr_symbol, yf_symbol, start):
    last = None
    for attempt in range(2):
        try:
            df = fdr.DataReader(fdr_symbol, start)
            if df is not None and len(df):
                return df
            last = ValueError("빈 데이터")
        except Exception as e:
            last = e
        time.sleep(1)
    print(f"[시세] {fdr_symbol} 기본 출처 실패({str(last)[:60]}) -> yfinance 로 대체 시도")
    try:
        return _yf_history(yf_symbol, start)
    except Exception as e2:
        raise RuntimeError(f"시세 조회 실패: {str(last)[:60]} / 대체 출처도 실패: {str(e2)[:60]}")


def load_fx(start):
    if start not in _fx_cache:
        _fx_cache[start] = _fetch("USD/KRW", "KRW=X", start)["Close"].dropna()
    return _fx_cache[start]


def load_prices(code, start):
    """일봉 데이터(Open, Close 등)를 원화 기준으로 돌려줍니다."""
    df = _fetch(code, _yf_symbol(code), start).dropna(subset=["Close"])
    if config.is_us(code):
        fx = load_fx(start).reindex(df.index, method="ffill").bfill()
        df = df.copy()
        for col in ("Open", "High", "Low", "Close"):
            if col in df.columns:
                df[col] = df[col] * fx
    return df
