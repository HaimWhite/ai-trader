"""달러 그리드 가상 계좌 (진짜 돈은 쓰지 않습니다)

기준 가격에서 정한 간격만큼 떨어지면 한 번 사고, 오르면 한 번 팝니다.
설정은 settings.ini 를 메모장으로 열어 고친 뒤 다시 켜면 적용됩니다.
AI 트레이더와는 별개로 돌아가며, 기록은 이 파일 옆 data 폴더에만 저장됩니다.
깃허브에는 현황 화면(index.html)만 올라갑니다.

실행: python fx_grid.py          (1분마다 계속 확인)
      python fx_grid.py --once   (한 번만 확인)
"""
import configparser
import csv
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

from account_api import AccountAPI

KST = timezone(timedelta(hours=9))
HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
PAGE = HERE / "index.html"
INTERVAL = 60      # 몇 초마다 환율을 확인할지
PUBLISH_MIN = 30   # 몇 분마다 깃허브 화면을 새로 올릴지 (거래가 생기면 더 빨리)

SETTINGS = """[설정]
# 고친 뒤 저장하고 start.bat 을 다시 켜면 적용됩니다.

# 기준 가격(원). 이 가격에서 간격만큼 떨어지면 사기 시작합니다.
# 비워 두면 처음 받은 환율로 시작하고, 가진 달러가 없을 때 오르는 환율을 따라 올라갑니다.
기준가격 =

# 살 때마다 몇 달러씩 살지
한번에살달러 = 70

# 최대 몇 번까지 나눠 살지
최대횟수 = 10

# 몇 원 간격으로 사고팔지
간격 = 5

# 가상 자금(원)
자금 = 1000000

# 환율 우대율(%)과 우대 전 편도 수수료율(%)
우대율 = 90
수수료율 = 1

# 운영 시간(한국 시간, 24시간제). 이 시간에만 환율을 확인하고 사고팝니다.
시작시각 = 09:00
종료시각 = 17:00

# 주말과 1월 1일은 자동으로 쉽니다. 더 쉬고 싶은 날만 쉼표로 적으세요. 예: 2027-02-08, 2027-02-09
쉬는날 =

# 가상 또는 실전. 실전은 계좌 API를 연결하기 전에는 켜지지 않습니다.
모드 = 가상
"""


def load_settings():
    f = HERE / "settings.ini"
    if not f.exists():
        f.write_text(SETTINGS, encoding="utf-8")
    cp = configparser.ConfigParser()
    cp.read_string(SETTINGS)
    cp.read(f, encoding="utf-8-sig")
    raw = cp["설정"]
    # 예전 설정 파일에 운영 시간이나 쉬는날 줄이 없으면 맨 아래에 덧붙입니다.
    own = configparser.ConfigParser()
    own.read(f, encoding="utf-8-sig")
    missing = [k for k in ("시작시각", "종료시각", "쉬는날") if not own.has_option("설정", k)]
    if missing and own.has_section("설정"):
        old = f.read_text(encoding="utf-8-sig").rstrip()
        write_safely(f, old + "\n\n# 시각은 24시간제, 쉬는날은 2027-02-08, 2027-02-09 처럼 (주말과 1월 1일은 자동)\n"
                     + "".join(f"{k} = {raw[k]}\n" for k in missing))

    def clock(key):
        """09:00, 9, 17시 처럼 적은 시각을 자정부터의 분으로 바꿉니다."""
        parts = raw[key].replace("시", ":").replace("분", "").replace(" ", "").rstrip(":").split(":")
        try:
            h, m = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
            if len(parts) <= 2 and 0 <= m < 60 and 0 <= h * 60 + m <= 1440:
                return h * 60 + m
        except ValueError:
            pass
        raise SystemExit(f"settings.ini 의 '{key}'는 09:00 처럼 적어 주세요. (지금: {raw[key]!r})")

    def num(key, low, high):
        text = raw[key].strip().rstrip("원%달러회번").replace(",", "").strip()
        try:
            value = float(text)
        except ValueError:
            raise SystemExit(f"settings.ini 의 '{key}'에 숫자를 적어 주세요. (지금: {raw[key]!r})")
        if not low <= value <= high:
            raise SystemExit(f"settings.ini 의 '{key}'는 {low:,g}에서 {high:,g} 사이여야 해요. (지금: {value:,g})")
        return value

    mode = raw["모드"].strip()
    if mode not in ("가상", "실전"):
        raise SystemExit("settings.ini 의 '모드'는 가상 또는 실전으로 적어 주세요.")
    days = set()
    for text in raw["쉬는날"].split(","):
        if text.strip():
            try:
                days.add(datetime.strptime(text.strip(), "%Y-%m-%d").date())
            except ValueError:
                raise SystemExit(f"settings.ini 의 '쉬는날'은 2027-02-08 처럼 적어 주세요. (지금: {text.strip()!r})")

    if clock("시작시각") == clock("종료시각"):
        raise SystemExit("settings.ini 의 시작시각과 종료시각이 같아요. 서로 다르게 적어 주세요.")
    return {"open": clock("시작시각"), "close": clock("종료시각"), "days_off": days,
            "base": num("기준가격", 500, 3000) if raw["기준가격"].strip() else None,
            "usd": num("한번에살달러", 1, 1_000_000), "max": int(num("최대횟수", 1, 1000)),
            "step": num("간격", 0.5, 500), "capital": num("자금", 1000, 1e11),
            "fee": num("수수료율", 0, 10) / 100 * (1 - num("우대율", 0, 100) / 100),
            "mode": mode}



def hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def closed_day(cfg, day):
    """쉬는 날이면 이유를, 아니면 빈 글을 돌려줍니다.

    원/달러 시장은 2026년 7월 6일부터 주말과 1월 1일만 쉬고 평일 공휴일에는 열립니다.
    """
    if day.weekday() >= 5:
        return "주말"
    if (day.month, day.day) == (1, 1):
        return "1월 1일"
    return "직접 정한 쉬는 날" if day in cfg["days_off"] else ""


def next_open(cfg, now):
    """다음에 운영을 시작하는 날짜와 시각"""
    day = now.date()
    if closed_day(cfg, day) or now.hour * 60 + now.minute >= cfg["open"]:
        day += timedelta(days=1)
    while closed_day(cfg, day):
        day += timedelta(days=1)
    return f"{day.month}월 {day.day}일({'월화수목금토일'[day.weekday()]}) {hhmm(cfg['open'])}"


def is_open(cfg, now):
    if closed_day(cfg, now.date()):
        return False
    m, a, b = now.hour * 60 + now.minute, cfg["open"], cfg["close"]
    return a <= m < b if a < b else m >= a or m < b


def why_closed(cfg, now):
    return closed_day(cfg, now.date()) or "운영 시간 밖"


class Grid:
    """그리드 계좌. 다른 프로그램에서도 from fx_grid import Grid, load_settings 로 쓸 수 있습니다."""

    def __init__(self, cfg, state=None):
        self.c, self.notes = cfg, []
        self.s = s = state or {
            "base": None, "cash": cfg["capital"], "lots": [], "realized": 0.0,
            "fees": 0.0, "buys": 0, "sells": 0, "price": None, "time": None,
            "started": None, "capital": cfg["capital"], "set_base": cfg["base"],
        }
        # 이전 버전 기록 이어받기
        s.setdefault("capital", 1_000_000.0)
        s.setdefault("set_base", None)
        for i, lot in enumerate(s["lots"]):
            lot.setdefault("target", s["base"] + 5 * (len(s["lots"]) - i))
        change = cfg["capital"] - s["capital"]
        if change:
            if s["cash"] + change >= 0:
                s["cash"] += change
                s["capital"] = cfg["capital"]
                self.notes.append(f"가상 자금을 {cfg['capital']:,.0f}원으로 바꿨어요")
            else:
                self.notes.append("달러를 들고 있어 현금이 모자라서 자금은 아직 줄이지 못했어요")
        if cfg["base"] != s["set_base"] and s["lots"]:
            self.notes.append("새 기준 가격은 지금 가진 달러를 다 판 뒤에 적용할게요")

    @property
    def fee_rate(self):
        return self.c["fee"]

    def can_buy(self, price):
        return (len(self.s["lots"]) < self.c["max"]
                and self.s["cash"] >= self.c["usd"] * price * (1 + self.fee_rate))

    def _apply_base(self, price):
        """기준 가격 설정은 가진 달러가 없을 때만 바꿔서, 산 달러의 매도 가격이 흔들리지 않게 합니다."""
        s, want = self.s, self.c["base"]
        if s["base"] is None or (not s["lots"] and want != s["set_base"]):
            s["base"] = price if want is None else want
            s["set_base"] = want

    def update(self, price, when):
        """새 환율을 넣으면 거래하고, 이번에 생긴 거래 목록을 돌려줍니다."""
        s, step, trades = self.s, self.c["step"], []
        s["price"], s["time"] = price, when
        s["started"] = s["started"] or when
        self._apply_base(price)
        # 간격만큼 내릴 때마다 매수. 더 못 사면 기준 가격도 멈춥니다.
        while price <= s["base"] - step + 1e-9 and self.can_buy(price):
            usd = self.c["usd"]
            fee = usd * price * self.fee_rate
            cost = usd * price + fee
            s["cash"] -= cost
            s["fees"] += fee
            s["buys"] += 1
            s["lots"].append({"usd": usd, "price": price, "cost": cost, "time": when,
                              "target": s["base"]})
            s["base"] -= step
            trades.append(self._row(when, "매수", price, usd, fee, None))
        # 매도 가격에 닿으면 가장 최근에 산 것부터 매도
        while s["lots"] and price >= s["lots"][-1]["target"] - 1e-9:
            lot = s["lots"].pop()
            s["base"] = lot["target"]
            fee = lot["usd"] * price * self.fee_rate
            got = lot["usd"] * price - fee
            profit = got - lot["cost"]
            s["cash"] += got
            s["fees"] += fee
            s["sells"] += 1
            s["realized"] += profit
            trades.append(self._row(when, "매도", price, lot["usd"], fee, profit))
        self._apply_base(price)
        # 기준 가격을 정하지 않았고 가진 달러가 없으면, 오르는 환율을 따라 올라갑니다.
        while not s["lots"] and s["set_base"] is None and price >= s["base"] + step - 1e-9:
            s["base"] += step
        return trades

    def _row(self, when, side, price, usd, fee, profit):
        return {"시각": when, "구분": side, "환율": round(price, 2), "달러": usd,
                "수수료": round(fee), "수익": "" if profit is None else round(profit),
                "보유칸": len(self.s["lots"]), "현금": round(self.s["cash"])}

    def summary(self):
        s = self.s
        usd = sum(l["usd"] for l in s["lots"])
        value = usd * (s["price"] or 0) * (1 - self.fee_rate)
        total = s["cash"] + value
        return {"usd": usd, "value": value, "total": total,
                "pnl": total - s["capital"], "pct": (total / s["capital"] - 1) * 100,
                "unrealized": value - sum(l["cost"] for l in s["lots"])}


def fetch_rate():
    """원/달러 최근 환율과 그 시각 (야후 파이낸스)"""
    import yfinance as yf
    close = yf.Ticker("KRW=X").history(period="1d", interval="1m")["Close"].dropna()
    if close.empty:
        raise RuntimeError("환율을 받지 못했습니다")
    return float(close.iloc[-1]), close.index[-1].to_pydatetime()


def write_safely(path, text):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load(cfg):
    f = DATA / "state.json"
    return Grid(cfg, json.loads(f.read_text(encoding="utf-8")) if f.exists() else None)


def save(grid, trades):
    DATA.mkdir(exist_ok=True)
    write_safely(DATA / "state.json", json.dumps(grid.s, ensure_ascii=False, indent=2))
    if trades:
        f = DATA / "trades.csv"
        new = not f.exists()
        with f.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as fp:
            w = csv.DictWriter(fp, fieldnames=list(trades[0]))
            if new:
                w.writeheader()
            w.writerows(trades)


def won(x, sign=False):
    return f"{x:+,.0f}원" if sign else f"{x:,.0f}원"


def make_cards(s, m, c, grid):
    buy = f"{s['base'] - c['step']:,.2f}원" if grid.can_buy(s["base"] - c["step"]) else "한도까지 샀어요"
    sell = f"{s['lots'][-1]['target']:,.2f}원" if s["lots"] else "보유 없음"
    return [("현재 환율", f"{s['price']:,.2f}원"), ("총 자산", won(m["total"])),
             ("전체 손익", f"{won(m['pnl'], True)} ({m['pct']:+.2f}%)"),
             ("확정 수익", won(s["realized"], True)), ("평가 손익", won(m["unrealized"], True)),
             ("낸 수수료", won(s["fees"])), ("다음 매수", buy), ("다음 매도", sell),
             ("보유", f"{m['usd']:,.2f}달러 ({len(s['lots'])}/{c['max']}회)"), ("현금", won(s["cash"])),
             ("시작 기준 가격", f"{s['set_base']:,.2f}원" if s["set_base"] else "자동"),
             ("한 번에 사는 양", f"{c['usd']:,g}달러")]


def autostart_on():
    """윈도우 시작프로그램에 등록되어 있는지 확인합니다."""
    link = "Microsoft/Windows/Start Menu/Programs/Startup/fx-grid.lnk"
    return (Path(os.environ.get("APPDATA", "")) / link).exists()


# 화면을 여는 쪽에서 마지막 신호 시각과 현재 시각을 비교해 켜짐/꺼짐을 판단합니다.
STATUS_JS = """<script>
(function(){var e=document.getElementById('st'),local=location.protocol==='file:';
function f(){var m=Math.max(0,Math.floor((Date.now()-Number(e.dataset.beat))/60000)),on=m<(local?5:60);
e.className='st '+(on?'on':'off');
var ago=m<1?'방금 전':m<60?m+'분 전':m<1440?Math.floor(m/60)+'시간 전':Math.floor(m/1440)+'일 전';
e.querySelector('b').textContent=on?'켜져 있어요':'꺼져 있는 것 같아요';
e.querySelector('i').textContent='마지막 신호 '+ago;}
f();setInterval(f,30000);})();
</script>"""


def write_page(grid, run):
    s, m = grid.s, grid.summary()
    rows = []
    f = DATA / "trades.csv"
    if f.exists():
        with f.open(encoding="utf-8-sig", newline="") as fp:
            rows = list(csv.DictReader(fp))[-30:][::-1]
    body = "".join(
        f"<tr><td>{r['시각']}</td><td>{r['구분']}</td><td>{float(r['환율']):,.2f}</td>"
        f"<td>{float(r['달러']):,.2f}</td><td>{won(float(r['수익']), True) if r['수익'] else '-'}</td></tr>"
        for r in rows) or "<tr><td colspan=5>아직 거래가 없어요</td></tr>"
    c = grid.c
    if s["price"] is None:
        cards = [("현재 환율", "첫 환율을 기다리는 중")]
    else:
        cards = make_cards(s, m, c, grid)
    html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="60">
<title>달러 그리드 가상 계좌</title><style>
body{{font-family:'Malgun Gothic',sans-serif;max-width:860px;margin:32px auto;padding:0 16px;background:#f5f6f4;color:#1d2622}}
h1{{font-size:24px;margin-bottom:4px}}p{{color:#5a6660;margin-top:0}}
.g{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin:20px 0}}
.c{{background:#fff;border:1px solid #dde2de;border-radius:8px;padding:12px}}.c span{{font-size:13px;color:#5a6660}}
.c b{{display:block;font-size:18px;margin-top:4px}}.t{{overflow-x:auto;background:#fff;border:1px solid #dde2de;border-radius:8px}}
table{{width:100%;border-collapse:collapse;white-space:nowrap}}td,th{{padding:9px 12px;text-align:right;border-bottom:1px solid #eceeec}}
td:first-child,th:first-child{{text-align:left}}
.st{{background:#fff;border:1px solid #dde2de;border-left:6px solid #8a948e;border-radius:8px;padding:12px 14px;line-height:1.6}}
.st b{{font-size:18px;margin-right:8px}}.st i{{font-style:normal;color:#5a6660}}.st small{{display:block;font-size:13px;color:#5a6660}}
.on{{border-left-color:#1f8a5b}}.on b{{color:#187048}}.off{{border-left-color:#c0392b}}.off b{{color:#b03024}}</style></head><body>
<h1>달러 {c['step']:g}원 그리드 가상 계좌</h1><p>환율 기준 시각 {s['time'] or '-'} / 계좌 시작 {s['started'] or '-'}</p>
<div class="st" id="st" data-beat="{int(run['beat'].timestamp() * 1000)}"><b>확인 중</b><i>마지막 신호 {run['beat']:%m-%d %H:%M}</i>
<small>환율: {run['feed']}</small><small>운영 시간: {hhmm(c['open'])}~{hhmm(c['close'])}</small><small>이번에 켜진 시각: {run['since']:%m-%d %H:%M} ({run['how']})</small>
<small>윈도우 자동 실행: {'등록됨' if autostart_on() else '등록 안 됨'}</small></div>
<div class="g">{''.join(f'<div class="c"><span>{k}</span><b>{v}</b></div>' for k, v in cards)}</div>
<div class="t"><table><tr><th>시각</th><th>구분</th><th>환율</th><th>달러</th><th>수익</th></tr>{body}</table></div>
{STATUS_JS}</body></html>"""
    write_safely(PAGE, html)


def write_status(grid, run):
    """네아(AI 주식 프로그램)가 읽을 수 있게 현재 상태를 data/status.json 에 남깁니다."""
    s, m, c = grid.s, grid.summary(), grid.c
    held = bool(s["lots"])
    data = {
        "종류": "가상 계좌", "마지막신호": run["beat"].isoformat(timespec="seconds"),
        "환율상태": run["feed"], "환율": s["price"], "환율시각": s["time"],
        "총자산": round(m["total"]), "전체손익": round(m["pnl"]), "수익률": round(m["pct"], 3),
        "확정수익": round(s["realized"]), "평가손익": round(m["unrealized"]),
        "낸수수료": round(s["fees"]), "현금": round(s["cash"]), "보유달러": m["usd"],
        "매수횟수": s["buys"], "매도횟수": s["sells"], "보유칸": len(s["lots"]), "최대칸": c["max"],
        "다음매수가": (s["base"] - c["step"]) if s["base"] and grid.can_buy(s["base"] - c["step"]) else None,
        "다음매도가": s["lots"][-1]["target"] if held else None,
        "간격": c["step"], "한번에살달러": c["usd"],
        "운영시간": f"{hhmm(c['open'])}~{hhmm(c['close'])}",
    }
    DATA.mkdir(exist_ok=True)
    write_safely(DATA / "status.json", json.dumps(data, ensure_ascii=False, indent=2))


def git(*args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    return subprocess.run(["git", *args], cwd=HERE, env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=90)


def publish():
    """index.html 하나만 깃허브에 올립니다. data 폴더는 PC에만 남습니다."""
    if not (HERE / ".git").exists():   # github_setup.bat 을 아직 안 했으면 PC에서만 봅니다
        return
    try:
        git("add", "index.html")
        git("commit", "-m", "update dashboard", "--", "index.html")
        done = git("push", "origin", "HEAD:main")
        if done.returncode:
            print("   깃허브에 못 올렸어요:", done.stderr.strip()[-300:])
        else:
            print("   깃허브 화면을 새로 올렸어요")
    except Exception as e:
        print("   깃허브에 못 올렸어요:", e)


def only_one():
    """두 개가 동시에 켜져 기록이 꼬이는 것을 막습니다."""
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 47613))
        lock.listen(1)
    except OSError:
        raise SystemExit("이미 켜져 있어요. 작업 표시줄에서 최소화된 창을 확인해 주세요. 이 창은 닫으셔도 됩니다.")
    return lock


def main():
    lock = only_one()  # 끝날 때까지 들고 있습니다
    once, cfg, api = "--once" in sys.argv, load_settings(), AccountAPI()
    ignore = HERE / ".gitignore"
    if not ignore.exists():
        ignore.write_text(".env\nsettings.ini\ndata/\n__pycache__/\n", encoding="utf-8")
    if cfg["mode"] == "실전" and not api.READY:
        raise SystemExit("실전 모드는 아직 쓸 수 없어요. 계좌 API 연결이 비어 있습니다.\n"
                         "settings.ini 의 모드를 가상으로 돌려 주세요.")
    if cfg["mode"] == "실전":
        raise SystemExit("실전 주문 연결은 아직 만들어지지 않았어요.")
    grid = load(cfg)
    pending, opened, published, waiting = None, False, None, False
    print("달러 그리드 가상 계좌를 시작합니다. 끄려면 Ctrl+C 를 누르세요.")
    base = f"{cfg['base']:,.2f}원" if cfg["base"] else "자동(처음 받은 환율)"
    print(f"기준 가격 {base} / 한 번에 {cfg['usd']:,g}달러 / 간격 {cfg['step']:g}원 / 최대 {cfg['max']}회")
    print(f"운영 시간 {hhmm(cfg['open'])}~{hhmm(cfg['close'])} (그 밖의 시간에는 켜져 있어도 사고팔지 않아요)")
    print("계좌 API 키:", "입력됨 (아직 주문에는 쓰지 않음)" if api.has_keys() else "비어 있음")
    for note in grid.notes:
        print("알림:", note)
    run = {"since": datetime.now(KST), "how": "자동 실행" if "--auto" in sys.argv else "직접 켬"}
    was_open = None
    while True:
        now = datetime.now(KST)
        opened_now = is_open(cfg, now)
        if opened_now != was_open:
            print(f"{now:%m-%d %H:%M} " + ("운영을 시작할게요" if opened_now
                  else f"{why_closed(cfg, now)}이라 쉬어요. {next_open(cfg, now)}에 다시 시작할게요"))
            waiting = waiting or was_open is not None   # 바뀐 상태를 깃허브에도 바로 반영
            was_open = opened_now
        run["beat"], run["feed"] = now, "정상적으로 받는 중"
        if opened_now:
            try:
                price, stamp = fetch_rate()
                last, fresh = grid.s["price"], now - stamp.astimezone(KST) < timedelta(minutes=30)
                jump = last and abs(price / last - 1) > 0.01
                confirmed = pending and abs(price / pending - 1) < 0.003
                if not fresh:
                    run["feed"] = "외환시장이 쉬는 중"
                    print(f"{now:%m-%d %H:%M} 외환시장이 쉬는 중이에요 (마지막 환율 {price:,.2f}원)")
                elif jump and not confirmed:
                    pending = price
                    run["feed"] = "크게 변해서 재확인 중"
                    print(f"{now:%m-%d %H:%M} {price:,.2f}원: 갑자기 크게 변해서 한 번 더 확인할게요")
                    if once:
                        print("--once 로는 재확인을 못 하니 계속 실행 모드로 켜 주세요.")
                else:
                    pending = None
                    trades = grid.update(price, stamp.astimezone(KST).strftime("%Y-%m-%d %H:%M"))
                    save(grid, trades)
                    waiting = waiting or bool(trades)
                    m = grid.summary()
                    print(f"{now:%m-%d %H:%M} 환율 {price:,.2f}원 / 총 자산 {won(m['total'])} ({m['pct']:+.2f}%)")
                    for t in trades:
                        print(f"   {t['구분']} {t['달러']:,.2f}달러 @ {t['환율']:,.2f}원 {('수익 ' + won(t['수익'], True)) if t['수익'] != '' else ''}")
            except Exception as e:
                print(f"{now:%m-%d %H:%M} 이번에는 건너뛸게요: {e}")
                run["feed"] = "못 받는 중 (계속 다시 시도해요)"
        else:
            run["feed"] = f"{why_closed(cfg, now)}이라 쉬는 중 (다음 운영 {next_open(cfg, now)})"
        # 환율을 못 받거나 시장이 쉬어도, 켜져 있다는 신호는 계속 남깁니다.
        try:
            write_page(grid, run)
            write_status(grid, run)
            # 깃허브 페이지는 시간당 약 10번까지만 갱신되므로 거래가 있어도 6분은 띄웁니다
            gap = 6 if waiting else PUBLISH_MIN
            if published is None or now - published >= timedelta(minutes=gap):
                publish()
                published, waiting = now, False
            if not opened and not once and "--auto" not in sys.argv:
                webbrowser.open(PAGE.as_uri())
                opened = True
        except Exception as e:
            print("   화면을 만들지 못했어요:", e)
        if once:
            break
        time.sleep(INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n종료했습니다. 다음에 켜면 이어서 진행돼요.")
