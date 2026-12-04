"""공식 공시 모으기: 한국 종목은 DART(전자공시) 공시 제목, 미국 종목은 SEC(EDGAR) 공시를 읽어서 '사실 목록'으로 돌려줘요.
- R(리서치) 요약이 뉴스 제목과 함께 이 사실들을 같이 보고 판단해요. (뉴스보다 믿을 만한 자료라서 노이즈를 줄이려고요)
- 한국 공시: .env 에 DART_API_KEY=인증키 가 있어야 켜져요 (opendart.fss.or.kr 에서 무료로 받아요). 없으면 한국 쪽은 조용히 건너뛰어요.
- 미국 공시: 키가 필요 없어요. SEC 는 '연락 이메일이 든 이름표'가 없으면 403 으로 막아요. .env 에 SEC_CONTACT=내이메일 을 넣어 주세요 (없으면 깃허브 noreply 주소로 시도해요).
- 하루에 한 번만 조회하고(종목별 캐시), 네트워크가 안 되면 빈 목록을 돌려줘서 R 이 그냥 뉴스만으로 돌아가요.
- 확인: python dart_data.py --test 005930      (삼성전자 최근 공시)    python dart_data.py --test NVDA"""
import io
import json
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta

import config
from notify import _env

CORP = config.DATA_DIR / "dart_corp.json"      # 종목코드 → DART 고유번호 (처음 한 번만 받아 둬요)
CIK = config.DATA_DIR / "sec_cik.json"         # 티커 → SEC CIK
MAX_FACTS = 10
SEC_ITEMS = {"1.01": "중요 계약 체결", "1.02": "중요 계약 해지", "1.03": "파산 관련", "1.05": "보안 사고", "2.01": "자산 인수·처분 완료",
             "2.02": "실적 발표", "2.03": "채무 발생", "2.05": "구조조정 비용", "2.06": "자산 손상", "3.01": "상장 유지 관련 통지",
             "3.02": "비등록 주식 발행", "4.02": "재무제표 정정 필요", "5.01": "지배권 변경", "5.02": "임원 변동", "5.07": "주주총회 결과",
             "7.01": "공정공시(Reg FD)", "8.01": "기타 공시"}
SEC_FORMS = {"8-K": "8-K(수시공시)", "10-Q": "10-Q(분기보고서)", "10-K": "10-K(연간보고서)", "6-K": "6-K(수시공시)"}
_cache = {}


def _is_kr(code):
    return code.isdigit() and len(code) == 6


def _get(url, headers=None, timeout=15):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def _save(path, obj):
    config.DATA_DIR.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


# ---------- 한국 (DART) ----------
def kr_corp_codes(key):
    m = _load(CORP)
    need = [c for c in config.SYMBOLS if _is_kr(c)]
    if all(c in m for c in need):
        return m
    raw = _get("https://opendart.fss.or.kr/api/corpCode.xml?" + urllib.parse.urlencode({"crtfc_key": key}), timeout=60)
    z = zipfile.ZipFile(io.BytesIO(raw))
    root = ET.fromstring(z.read(z.namelist()[0]))
    for it in root.iter("list"):
        sc = (it.findtext("stock_code") or "").strip()
        if sc in need:
            m[sc] = (it.findtext("corp_code") or "").strip()
    _save(CORP, m)
    return m


def kr_facts(code, days):
    key = _env("DART_API_KEY")
    if not key:
        return []
    corp = kr_corp_codes(key).get(code)
    if not corp:
        return []
    end = datetime.now()
    q = urllib.parse.urlencode({"crtfc_key": key, "corp_code": corp, "bgn_de": (end - timedelta(days=days)).strftime("%Y%m%d"),
                                "end_de": end.strftime("%Y%m%d"), "page_count": 30})
    d = json.loads(_get("https://opendart.fss.or.kr/api/list.json?" + q).decode("utf-8"))
    out, seen = [], set()
    for r in d.get("list", []) if d.get("status") == "000" else []:
        title = (r.get("report_nm") or "").strip()
        day = (r.get("rcept_dt") or "")
        if not title or title in seen:
            continue
        seen.add(title)
        out.append(f"[공시 {day[4:6]}/{day[6:8]}] {title}")
    return out[:MAX_FACTS]


# ---------- 미국 (SEC) ----------
def _sec_headers():
    c = _env("SEC_CONTACT") or "haimwhite@users.noreply.github.com"   # SEC 는 '이름 + 연락 이메일' 형식의 이름표가 없으면 403 으로 막아요
    return {"User-Agent": f"AI-Trader {c}", "Accept-Encoding": "identity"}


def us_cik(ticker):
    m = _load(CIK)
    if ticker not in m:
        d = json.loads(_get("https://www.sec.gov/files/company_tickers.json", _sec_headers(), 30).decode("utf-8"))
        for v in d.values():
            if v.get("ticker") in config.SYMBOLS:
                m[v["ticker"]] = int(v["cik_str"])
        _save(CIK, m)
    return m.get(ticker)


def us_facts(ticker, days):
    cik = us_cik(ticker)
    if not cik:
        return []
    d = json.loads(_get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", _sec_headers(), 20).decode("utf-8"))
    rec = d.get("filings", {}).get("recent", {})
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    out = []
    for form, day, items in zip(rec.get("form", []), rec.get("filingDate", []), rec.get("items", [""] * len(rec.get("form", [])))):
        if day < since or form not in SEC_FORMS:
            continue
        what = [SEC_ITEMS[i.strip()] for i in str(items).split(",") if i.strip() in SEC_ITEMS]
        out.append(f"[공시 {day[5:7]}/{day[8:10]}] {SEC_FORMS[form]}" + (" - " + ", ".join(what[:3]) if what else ""))
    return out[:MAX_FACTS]


def facts(code, days=None):
    """종목의 최근 공시 사실 목록 (없거나 실패하면 빈 목록)"""
    days = days or getattr(config, "DART_DAYS", 7)
    day = datetime.now().strftime("%Y-%m-%d")
    key = (day, code)
    if key in _cache:
        return _cache[key]
    try:
        out = kr_facts(code, days) if _is_kr(code) else us_facts(code, days)
        time.sleep(0.15)   # 상대 서버에 예의
    except Exception as e:
        print(f"공시 조회 실패(무시, {code}): {str(e)[:60]}" + (" → .env 에 SEC_CONTACT=내이메일 을 넣어 보세요" if "403" in str(e) and not _is_kr(code) else ""))
        out = []
    _cache[key] = out
    return out


def main():
    a = sys.argv[1:]
    if "--test" in a:
        code = a[a.index("--test") + 1] if len(a) > a.index("--test") + 1 else "005930"
        if _is_kr(code) and not _env("DART_API_KEY"):
            print(".env 에 DART_API_KEY 가 없어요. opendart.fss.or.kr 에서 받아서 DART_API_KEY=키 한 줄을 넣어 주세요.")
            return
        r = facts(code)
        print(f"{config.SYMBOLS.get(code, code)}: 최근 공시 {len(r)}건")
        for x in r:
            print("  ", x)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
