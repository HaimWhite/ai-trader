import sys

for _stream in (sys.stdout, sys.stderr):   # 윈도우 콘솔(cp949)이 표시하지 못하는 문자(•, 이모지 등) 때문에 프로그램이 멈추지 않도록
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

from pathlib import Path

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
PRICE_CACHE = True   # 받은 일봉을 PC 에 저장해 두고 다음부터는 새로 생긴 날짜만 받아요 (빠르고, 인터넷이 끊겨도 저장해 둔 값으로 돌아가요). False 면 매번 전부 받아요
PRICE_CACHE_DIR = BASE_DIR.parent / "ai-trader-prices"   # ai-trader 폴더 '옆'에 저장해서 GitHub 에는 올라가지 않아요

# 매매할 종목 (코드: 이름)
SYMBOLS = {
    # 코스피 (15)
    "005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER", "005380": "현대차", "105560": "KB금융",
    "207940": "삼성바이오로직스", "000270": "기아", "068270": "셀트리온", "006400": "삼성SDI", "055550": "신한지주",
    "012330": "현대모비스", "033780": "KT&G", "032830": "삼성생명", "086280": "현대글로비스", "015760": "한국전력",
    # 코스닥 (6)
    "247540": "에코프로비엠", "196170": "알테오젠", "263750": "펄어비스", "086520": "에코프로", "028300": "HLB", "058470": "리노공업",
    # 나스닥 (9, 영문 티커로 입력하면 미국 종목으로 인식, 달러 시세를 원화로 환산)
    "NVDA": "엔비디아", "AAPL": "애플", "MSFT": "마이크로소프트", "AMZN": "아마존", "GOOGL": "알파벳",
    "META": "메타", "TSLA": "테슬라", "AVGO": "브로드컴", "NFLX": "넷플릭스",
}
KOSDAQ_CODES = {"247540", "196170", "263750", "086520", "028300", "058470"}   # 코스닥 종목 (배당 조회·손절선 구분용)
SECTORS = {   # 업종 (같은 업종에 몰리는 것을 막는 옵션용)
    "005930": "반도체", "000660": "반도체", "058470": "반도체", "NVDA": "반도체", "AVGO": "반도체",
    "035420": "인터넷", "263750": "인터넷", "AMZN": "인터넷", "GOOGL": "인터넷", "META": "인터넷",
    "005380": "자동차", "000270": "자동차", "012330": "자동차", "TSLA": "자동차",
    "105560": "금융", "055550": "금융", "032830": "금융",
    "207940": "바이오", "068270": "바이오", "196170": "바이오", "028300": "바이오",
    "006400": "배터리", "247540": "배터리", "086520": "배터리",
    "AAPL": "IT", "MSFT": "IT", "033780": "소비재", "NFLX": "소비재", "086280": "산업", "015760": "에너지",
}


def _load_symbols_csv():
    """symbols.csv 가 있으면 종목·시장·업종을 거기서 읽습니다 (코드를 열지 않고 종목을 바꿀 수 있게)."""
    import csv
    p = BASE_DIR / "symbols.csv"
    if not p.exists():
        return None
    try:
        try:
            text = p.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = p.read_text(encoding="cp949")
        syms, kq, sec = {}, set(), {}
        for r in csv.DictReader(text.splitlines()):
            code = r["code"].strip()
            code = code.zfill(6) if code.isdigit() else code.upper()
            if not code:
                continue
            syms[code] = r["name"].strip()
            if r.get("market", "").strip().upper() == "KQ":
                kq.add(code)
            if r.get("sector", "").strip():
                sec[code] = r["sector"].strip()
        return (syms, kq, sec) if syms else None
    except Exception as e:
        print("symbols.csv 를 읽지 못해 기본 종목을 씁니다:", e)
        return None


_csv = _load_symbols_csv()
if _csv:
    SYMBOLS, KOSDAQ_CODES, SECTORS = _csv

# 관찰 목록 (symbols_watch.csv): 매매는 하지 않고 신호만 대시보드에 보여주는 종목
WATCH = {}


def _load_watch():
    import csv
    p = BASE_DIR / "symbols_watch.csv"
    if not p.exists():
        return
    try:
        for r in csv.DictReader(p.read_text(encoding="utf-8-sig").splitlines()):
            code = r["code"].strip()
            code = code.zfill(6) if code.isdigit() else code.upper()
            if code and code not in SYMBOLS:
                WATCH[code] = {"name": r["name"].strip(), "sector": r.get("sector", "").strip()}
                if r.get("market", "").strip().upper() == "KQ":
                    KOSDAQ_CODES.add(code)   # 시세 조회·시장 분류용 (매매 종목에는 영향 없음)
    except Exception as e:
        print("symbols_watch.csv 를 읽지 못했어요:", e)


# 가상 시작 자금 (원)
INITIAL_CASH = 20_000_000

# 비용 설정
FEE_RATE = 0.00015      # 수수료 (매수/매도 각각) 0.015%
SELL_TAX_RATE = 0.002   # 매도 거래세 약 0.2% (세율은 바뀔 수 있으니 확인 후 조정)
SLIPPAGE_RATE = 0.001   # 체결가를 불리하게 가정 0.1%
US_FEE_RATE = 0.0025    # 미국 주식 수수료 0.25% (증권사마다 다름, 매수/매도 각각)
US_FX_COST = 0.001      # 환전 비용(환율 스프레드) 0.1% (매수/매도 각각, 증권사·우대 조건마다 다름)
# 미국 주식은 매도 거래세가 없지만, 연간 양도소득세(수익의 22%, 연 250만 원 공제)는 반영하지 않았습니다.

MAX_POSITIONS = 10      # 동시에 보유할 최대 종목 수. 종목당 투자 한도 = 총자산 ÷ 이 값


def is_us(code):
    return code.isalpha()


def group_of(code):
    """종목을 큰 분류로 묶습니다: 코스피 / 코스닥 / 나스닥(미국)"""
    if is_us(code):
        return "나스닥"
    return "코스닥" if code in KOSDAQ_CODES else "코스피"


def fee_rate(code):
    return (US_FEE_RATE + US_FX_COST) if is_us(code) else FEE_RATE


def sell_tax_rate(code):
    return 0.0 if is_us(code) else SELL_TAX_RATE

# 전략 설정
SHORT_MA = 20           # 단기 이동평균 (일)
LONG_MA = 120           # 장기 이동평균 (일)
# 장기선을 여러 개 함께 쓰는 옵션 (compare_ma.py 로 비교한 뒤 켜세요). 기본은 꺼짐(LONG_MA 하나만 사용)
LONG_MAS = None         # 예: (60, 90, 120) -> 단기선을 이 장기선들과 함께 비교 (가장 긴 값이 LONG_MA 와 같아야 함)
LONG_RULE = "all"       # "all": 모든 장기선 위일 때만 상승 / "majority": 절반 넘게 위 / "any": 하나라도 위
SHOW_MAS = (60, 90, 120)   # 대시보드·판단표에 참고용으로 보여줄 장기선 (매매에 쓰는지와는 별개)
STOP_LOSS_PCT = -0.10   # 매입가 대비 -10% 이하이면 손절 (2026-12-31 부터. 그 전에는 -7%. 시험 stop_test 에서 -8~-15% 구간이 -7% 보다 세 목록 모두 나았어요)
TRAIL_OFF = True        # True: 추적 손절을 모든 곳(본 전략, 코드이터 V, 소액 계좌, 자동 조정)에서 끔 (2026-12-29: 편향 없는 목록 시험에서 근거가 약해서). 다시 쓰려면 False 로 바꾸고 아래 값을 쓰세요
TRAIL_STOP_PCT = None if TRAIL_OFF else 0.20   # 추적 손절: 매수 후 최고가 대비 이 비율만큼 내려오면 매도 (끄려면 None)

# 백테스트 설정
BACKTEST_START = "2016-01-01"   # 백테스트 시작일 (예전 2021-01-01 에서 5년 늘렸어요)

# 대시보드 주가 그래프에 쓸 시세 기록 시작일
PRICE_HISTORY_START = "2020-01-01"

# AI 가 참고하는 과거 데이터 시작일 (타임머신·AI 가상 트레이더의 '비슷했던 과거' 통계용, 매매는 지금부터)
AI_HISTORY_START = "2016-01-01"

# 뉴스 설정
USE_NEWS = True                          # 뉴스 분석 사용 (끄려면 False)
NEWS_MODEL = "claude-haiku-4-5-20251001" # 뉴스 분석에 쓰는 Claude 모델 (저렴한 모델)
NEWS_MAX_ITEMS = 8                       # 종목당 읽을 뉴스 제목 수
NEWS_BLOCK_BUY_SCORE = -1                # 뉴스 점수가 이 값 이하이면 신규 매수 보류 (-2 큰 악재 ~ +2 큰 호재)
NEWS_WARN_HELD_SCORE = -2                # 보유 종목이 이 점수 이하이면 경고 알림 (자동 매도는 하지 않음)

# 변동성이 큰 종목(코스닥·나스닥): 손절선을 넓게 쓰는 전략 비교용
WIDE_STOP_CODES = KOSDAQ_CODES | {c for c in SYMBOLS if is_us(c)}
WIDE_STOP_PCT = -0.12
_load_watch()   # (WIDE_STOP_CODES 를 만든 뒤에 불러와야 관찰 종목이 매매 설정에 섞이지 않아요)

# 뉴스 분석 방식: "keyword"(무료, 단어 검색) / "claude"(API 사용, 유료) / "auto"(키가 있으면 Claude, 없으면 keyword)
NEWS_MODE = "keyword"   # "ollama" 로 바꾸면 내 PC 의 Ollama 가 뉴스를 읽고 판단 (실패하면 키워드 방식으로 대체). 그림자 기록으로 먼저 비교해 본 뒤 바꾸세요

# Ollama(내 PC 로컬 AI) 그림자 모드: 뉴스 판단을 매매에는 쓰지 않고 키워드 판단과 나란히 기록만 합니다 (check_news_shadow.py 로 비교)
OLLAMA_SHADOW = True
OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "qwen3:8b"
OLLAMA_TIMEOUT = 90        # 종목당 최대 대기 시간(초)
OLLAMA_POLISH = True       # 일일·중간·주간·월간 보고서의 말투를 Ollama 로 다듬기 (숫자가 바뀌면 원문 사용). 개장 보고는 시간이 중요해서 제외
OLLAMA_POLISH_TIMEOUT = 60 # 보고서 한 통을 다듬는 최대 대기 시간(초)
OLLAMA_AI_TRADER = True    # AI 가상 트레이더(별도 가상 계좌)를 매일 돌리기. 본 전략과는 무관하게 성적만 비교
OLLAMA_TRADER_TIMEOUT = 180
OLLAMA_TRADER_MODELS = ["qwen3:8b", "codeeater:latest", "codeeater-trader:latest", "codeeater-ft:latest"]  # 세 번째는 코드이터가 만든 두뇌(M) 모델이에요. 아직 없으면 건너뛰어요.   # 모델마다 별도 가상 계좌로 매매해서 대시보드에서 비교해요 (모델 이름은 ollama list 와 똑같이)
AI_V_MODELS = ["codeeater-trader:latest", "codeeater-ft:latest"]   # 'V+모델' 계좌: 코드이터 V 의 단기선·장기선 조건을 통과한 종목만 사야 하고, 그 안에서 이 모델이 고르고 팔아요 (V+M, V+FT)
AI_R_MODELS = ["qwen3:8b", "codeeater-trader:latest", "codeeater-ft:latest"]   # 'R' 계좌(리서치 요약을 참고해서 매매): Ollama+R, M+R, FT+R. 설치된 모델만 돌아요. 비교용이라 본 전략·기존 계좌와는 무관해요
AI_FC_MODELS = ["qwen3:8b", "codeeater-trader:latest", "codeeater-ft:latest"]   # AI 가격 예측 비교(ai_forecast.py)에 쓸 모델. 비워 두면([]) 안 해요. 통계 방식과 적중률을 견주는 기록용이고 매매에는 안 쓰여요
AI_VR_MODELS = ["qwen3:8b", "codeeater-trader:latest", "codeeater-ft:latest"]   # 'V+R' 계좌: V 의 상승 추세 종목만 사야 하고(V+), 질문에 리서치 요약(R)도 붙여서 이 모델이 고르고 팔아요 (V+R(일반 Ollama), V+M+R, V+FT+R). 비워 두면([]) 안 만들어요
AI_BT_VPLUS = True   # False 로 바꾸면 자동 백테스트에서 V+ 계열(V+M, V+FT)을 빼요
AI_BT_MODELS = ["qwen3:8b", "codeeater:latest", "codeeater-trader:latest", "codeeater-ft:latest"]   # AI 모델별 백테스트(ai_backtest.py) 대상: Ollama, 코드이터, M, FT. 매주 금요일 판단
DART_DAYS = 7   # R 리서치가 읽는 공시 기간(일)
RESEARCH_MAX_ITEMS = 12      # 종목당 읽을 뉴스 제목 수
RESEARCH_TIMEOUT = 120       # 종목 하나를 요약하는 최대 대기 시간(초)
RESEARCH_BUDGET_SEC = 900    # 하루 리서치 요약에 쓰는 최대 시간(초), 넘으면 나머지 종목은 요약 없이 진행
OLLAMA_TRADER_MODEL = "qwen3:8b"   # AI 가상 트레이더용 모델. qwen3-vl:4b 는 '생각'만 길게 하다 답이 비어서 생각을 끌 수 있는 qwen3:8b 로 바꿨어요. 비우면 OLLAMA_MODEL 사용
OLLAMA_TIMEMACHINE_EXPLAIN = True   # 타임머신 예상 수익률을 Ollama 가 쉬운 말로 한 줄 풀어쓰기
OLLAMA_REVIEW = True       # 거래 복기 해설을 Ollama 가 써서 대시보드에 표시
OLLAMA_BUDGET_SEC = 480    # 하루 전체에서 Ollama 에 쓰는 최대 시간(초), 넘으면 나머지 종목은 건너뜀

# 하락장 대응 옵션 (compare_down.py 로 비교한 뒤 켜세요. 기본은 꺼짐)
VOL_SIZE_RISK = None   # 예: 0.01 -> 종목당 예상 손실이 총자산의 1% 안팎이 되도록, 변동성이 큰 종목은 적게 매수
VOL_FLOOR = 0.05      # 변동성 크기 조절의 "최소 예상 손실 폭". 낮출수록(예: 0.025) 종목별 변동성 차이가 더 크게 반영됨
HIGHVOL_SCALE = None   # 예: 0.5 -> 코스닥·나스닥 종목은 투자 금액을 절반으로 (compare_gap.py 로 비교한 뒤 켜세요)
GAP_MODE = None        # (2026-12-31 부터 끔. 그 전에는 "skip") "skip": 갭이 잦은 종목은 신규 매수 안 함 / "half": 투자 금액을 절반으로 / None: 끔
GAP_THR = 0.07         # 전날 종가 대비 시가가 이 비율 이상 벌어진 날을 갭으로 셈
GAP_DAYS = 3           # 최근 120일 안에 갭이 이 횟수 이상이면 갭이 잦은 종목으로 봄
MAX_PER_SECTOR = None  # 예: 2 -> 같은 업종은 동시에 최대 2종목까지만 보유 (compare_sector.py 로 비교한 뒤 켜세요)
EARNINGS_AVOID_DAYS = None   # 예: 3 -> 실적 발표 3일 전부터는 새로 사지 않음 (미국 종목 위주, 날짜를 못 구하면 영향 없음. 백테스트로 검증 불가)
BREADTH_MIN = None     # 예: 0.3 -> 상승 추세 종목이 전체의 30% 미만이면 신규 매수 보류 (약세장 대응)


# --- 설정 자동 조정 (advisor.py) ---
TUNABLE = {   # 항목: (최소, 최대, 한 번에 바꿀 수 있는 최대 폭). 이 범위 밖의 값은 적용되지 않습니다.
    "STOP_LOSS_PCT": (-0.15, -0.04, 0.01),   # 시험(stop_test)에서 -10% 근처를 보고 있어서 -15% 까지 넓혔어요
    "TRAIL_STOP_PCT": (0.12, 0.30, 0.03),
    "MAX_POSITIONS": (3, 15, 1),   # 동시 보유를 10종목으로 쓰는데 예전 범위(3~7) 밖이라 조정이 아예 적용되지 않던 문제를 고쳤어요
    "GAP_DAYS": (2, 5, 1),
}
if TRAIL_OFF:   # 추적 손절을 끈 동안에는 자동 조정이 건드리지 않아요
    TUNABLE.pop("TRAIL_STOP_PCT")
ADVISOR_ENGINE = "auto"            # "claude"(API 사용, 유료) / "rules"(무료, 정해진 규칙) / "auto"(키가 있으면 claude, 없으면 rules)
ADVISOR_MODEL = "claude-sonnet-5-5"
ADVISOR_AUTO_APPLY = False         # True 로 바꾸면 제안을 승인 없이 바로 적용합니다 (권장하지 않음)
TUNABLE_DEFAULTS = {k: globals()[k] for k in TUNABLE}   # 조정하기 전의 기본값


def _apply_tuning():
    """data/tuning.json 에 승인된 조정값이 있으면 범위 안에서만 적용"""
    import json
    p = DATA_DIR / "tuning.json"
    if not p.exists():
        return
    try:
        data = json.load(open(p, encoding="utf-8"))
    except Exception:
        return
    for k, v in data.items():
        if k in TUNABLE and isinstance(v, (int, float)) and TUNABLE[k][0] <= v <= TUNABLE[k][1]:
            globals()[k] = int(v) if k in ("MAX_POSITIONS", "GAP_DAYS") else float(v)


_apply_tuning()


def _apply_live_override():
    """승인해서 적용한 코드이터 V (data/live_override.json) 가 있으면 허용 범위 안에서만 본 전략 설정을 덮어써요"""
    import json
    p = DATA_DIR / "live_override.json"
    if not p.exists():
        return
    try:
        d = json.load(open(p, encoding="utf-8"))
        s, l, sl = int(d["SHORT_MA"]), int(d["LONG_MA"]), float(d["STOP_LOSS_PCT"])
        tr = None if (globals().get("TRAIL_OFF") or d.get("TRAIL_STOP_PCT") is None) else float(d["TRAIL_STOP_PCT"])
    except Exception:
        return
    if 3 <= s < l <= 250 and -0.15 <= sl <= -0.02 and (tr is None or 0.05 <= tr <= 0.40) and not globals().get("LONG_MAS"):
        globals().update(SHORT_MA=s, LONG_MA=l, STOP_LOSS_PCT=sl, TRAIL_STOP_PCT=tr)


_apply_live_override()

# 디스코드 보고에 붙일 대시보드 주소 (GitHub Pages). 필요 없으면 빈 글자("")로 두세요.
DASHBOARD_URL = "https://haimwhite.github.io/ai-trader/"


# ---- 코드이터 (PC 가 켜진 동안 계속 깃허브를 돌아다니며 탐색, 금요일 16:15 에 최고 후보를 골라 적용, python codeeater.py) ----
CODEEATER_MODEL = "qwen3:8b"    # 깃허브 글(README)에서 전략 규칙을 뽑아내는 Ollama 모델 (생각을 끌 수 있는 모델을 권장)
MASTER_DISCORD_CHAT = False   # True 로 바꾸면 디스코드 DM 에서 '관리자 ...' 로 시작하는 글에도 답해요 (기본은 대시보드 대화창만)
