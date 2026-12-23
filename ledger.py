"""실전 입출금 장부와 실전 점검표 (하임님 개인 기록용)
계획: 매일 2만원 입금 · 한 달 수익의 5% 인출 · 손실 난 달은 인출 없음 (config 가 아니라 장부 파일의 설정으로 바꿀 수 있어요).
증권사 실전 계좌는 이 프로그램과 연결돼 있지 않아서, 입금·인출·평가금액은 하임님이 직접 적어 넣어요 (몇 초면 돼요).

  python ledger.py --deposit 20000            오늘 2만원 입금했어요 (날짜를 바꾸려면 --date 2026-12-22)
  python ledger.py --withdraw 5000            인출했어요
  python ledger.py --equity 1234567           지금 실전 계좌 평가금액(주식+현금 총액)을 기록
  python ledger.py --status                   입금·인출·손익·이번 달 인출 권장액
  python ledger.py --checklist                실전 점검표 (자동 확인 + 하임님이 직접 확인할 것)
  python ledger.py --check 키 / --uncheck 키    직접 확인 항목 표시 (키는 점검표에 나와요)
  python ledger.py --set daily=20000 rate=0.05   설정 바꾸기
  python ledger.py --list                     최근 기록 보기
  python ledger.py --notify                   --status 내용을 디스코드 DM 으로 보내기

개인 정보 주의: 장부는 깃허브에 올라가지 않도록 ledger_private.json 에만 저장하고 .gitignore 에 자동으로 추가해요.
(대시보드와 관리자 대화창은 공개 저장소를 거치기 때문에, 실제 돈 금액은 여기에 연결하지 않았어요.)
이 프로그램은 기록과 계산만 해요. 주문은 하지 않고, 투자 권유나 수익 보장이 아니에요."""
import json
import sys
from datetime import datetime, timedelta

import config

PATH = config.BASE_DIR / "ledger_private.json"
DEFAULT = {"settings": {"daily": 20000, "rate": 0.05}, "entries": [], "checks": {}}

MANUAL = {   # 하임님이 직접 판단해서 표시하는 항목
    "money": "잃어도 생활에 지장이 없는 돈만 넣는다 (실전 금액이 생활비·비상금이 아니다)",
    "manual": "시스템은 신호만 알려 주고, 주문은 내가 직접 넣는다는 걸 이해했다 (자동 주문 없음)",
    "limit": "한 달 손실이 이만큼(예: -10%) 넘으면 쉰다는 선을 정해 두었다",
    "mdd": "백테스트의 최대낙폭만큼(예: -35%) 평가금액이 줄어도 버틸 수 있다",
    "account": "증권사 실전 계좌를 만들었고, 소수점 거래·최소 주문 금액 등 조건을 확인했다",
    "tax": "세금(양도세·배당세·미국주식 환전)과 수수료 구조를 확인했다",
}


def load():
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    for k, v in DEFAULT.items():
        d.setdefault(k, json.loads(json.dumps(v)))
    return d


def save(d):
    PATH.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    gi = config.BASE_DIR / ".gitignore"   # 장부가 공개 저장소에 올라가지 않게
    try:
        txt = gi.read_text(encoding="utf-8") if gi.exists() else ""
        if "ledger_private.json" not in txt:
            gi.write_text(txt.rstrip("\n") + "\nledger_private.json\n", encoding="utf-8")
    except Exception:
        pass


def won(v):
    return f"{round(v):,}원"


def add(d, kind, amount, date=None, note=""):
    d["entries"].append({"date": date or datetime.now().strftime("%Y-%m-%d"), "kind": kind, "amount": round(float(amount)), "note": note})
    d["entries"].sort(key=lambda e: e["date"])


def month_of(date):
    return date[:7]


def prev_month(m):
    y, mo = int(m[:4]), int(m[5:7])
    return f"{y - 1}-12" if mo == 1 else f"{y}-{mo - 1:02d}"


def equity_at(d, date_le):
    """date_le 이하의 마지막 평가금액 기록 (없으면 None)"""
    eq = [e for e in d["entries"] if e["kind"] == "equity" and e["date"] <= date_le]
    return eq[-1] if eq else None


def month_profit(d, month):
    """그 달 손익 = 달말 평가금액 - 전달말 평가금액 - 그 달 입금 + 그 달 인출. 전달말 기록이 없으면 첫 입금 시작점으로 계산해요."""
    last_day = month + "-31"
    end = equity_at(d, last_day)
    if not end or month_of(end["date"]) != month:
        return None, "그 달의 평가금액 기록이 없어요"
    start = equity_at(d, prev_month(month) + "-31")
    dep = sum(e["amount"] for e in d["entries"] if e["kind"] == "deposit" and month_of(e["date"]) == month)
    wd = sum(e["amount"] for e in d["entries"] if e["kind"] == "withdraw" and month_of(e["date"]) == month)
    base = start["amount"] if start else 0.0
    if not start:
        dep_before = sum(e["amount"] for e in d["entries"] if e["kind"] == "deposit" and month_of(e["date"]) < month)
        base = dep_before   # 전달말 기록이 없으면 그 전까지 입금한 합계를 시작 금액으로 봐요 (대략값)
    return end["amount"] - base - dep + wd, ""


def weekdays(a, b):
    n, d = 0, a
    while d <= b:
        n += d.weekday() < 5
        d += timedelta(days=1)
    return n


def status_text(d=None):
    d = d or load()
    es = d["entries"]
    if not es:
        return "아직 기록이 없어요. 예) python ledger.py --deposit 20000  /  python ledger.py --equity 평가금액"
    s = d["settings"]
    dep = sum(e["amount"] for e in es if e["kind"] == "deposit")
    wd = sum(e["amount"] for e in es if e["kind"] == "withdraw")
    eq = equity_at(d, "9999")
    L = [f"입금 합계 {won(dep)}, 인출 합계 {won(wd)} (순 투입 {won(dep - wd)})."]
    deps = [e for e in es if e["kind"] == "deposit"]
    if deps:
        a = datetime.strptime(deps[0]["date"], "%Y-%m-%d")
        n = weekdays(a, datetime.now())
        want = n * s["daily"]
        L.append(f"평일 {n}일 동안 매일 {won(s['daily'])}을 넣었다면 {won(want)}인데 실제 입금은 {won(dep)}이에요 ({'목표 달성' if dep >= want else f'{won(want - dep)} 부족'}).")
    if eq:
        pl = eq["amount"] + wd - dep
        L.append(f"최근 평가금액 {won(eq['amount'])} ({eq['date']} 기록). 인출까지 합친 누적 손익은 {won(pl)}" + (f" ({pl / dep * 100:+.1f}%)." if dep else "."))
    else:
        L.append("평가금액 기록이 없어서 손익은 계산하지 못했어요. python ledger.py --equity 금액 으로 적어 주세요.")
    m = datetime.now().strftime("%Y-%m")
    for mm in (m, prev_month(m)):
        p, why = month_profit(d, mm)
        if p is None:
            continue
        rec = max(0.0, p) * s["rate"]
        done = sum(e["amount"] for e in es if e["kind"] == "withdraw" and month_of(e["date"]) == mm)
        if p > 0:
            L.append(f"{mm} 손익 {won(p)} → 인출 권장 {won(rec)} (수익의 {s['rate'] * 100:.0f}%), 이 달 인출한 금액 {won(done)}.")
        else:
            L.append(f"{mm} 손익 {won(p)} → 손실 난 달이라 인출은 하지 않아요 (인출한 금액 {won(done)}).")
    L.append("(월 손익은 달말 평가금액을 적어 둬야 정확해요. 달의 마지막 날에 --equity 로 기록해 주세요.)")
    return "\n".join(L)


def _status_file(name, max_h):
    try:
        v = json.loads((config.DATA_DIR / "status.json").read_text(encoding="utf-8")).get(name)
        t = datetime.strptime(v["time"][:16], "%Y-%m-%d %H:%M")
        return v.get("ok", True) and (datetime.now() - t).total_seconds() / 3600 <= max_h
    except Exception:
        return False


def checklist_text(d=None):
    d = d or load()
    s = d["settings"]
    items = []   # (표시, 설명)
    try:
        h = json.loads((config.DATA_DIR / "history.json").read_text(encoding="utf-8"))
        days = len({x["date"] for x in h})
    except Exception:
        days = 0
    items.append((days >= 90, f"가상 계좌를 충분히 지켜봤다: 기록 {days}일 (목표 90일 이상)"))
    try:
        bt = json.loads((config.DATA_DIR / "backtest.json").read_text(encoding="utf-8"))
        mdd = (bt.get("metrics") or bt.get("strategy") or {}).get("mdd")
        items.append((mdd is not None and mdd > -40, f"백테스트 최대낙폭이 -40% 안쪽이다: {mdd if mdd is not None else '알 수 없음'}"))
    except Exception:
        items.append((False, "백테스트 자료(backtest.json)를 읽지 못했어요"))
    try:
        u = json.loads((config.DATA_DIR / "universe_test.json").read_text(encoding="utf-8"))
        hold, cur = u["rows"][0], u["rows"][1]
        items.append((cur["total"] > 0 and cur["mdd"] > hold["mdd"] - 10,
                      f"편향 없는 목록(2016년 대형주)에서도 전략이 플러스이고 낙폭이 보유보다 크게 나쁘지 않다: 전략 {cur['total']:+.0f}% (낙폭 {cur['mdd']:.0f}%), 보유 {hold['total']:+.0f}% (낙폭 {hold['mdd']:.0f}%)"))
    except Exception:
        items.append((False, "종목 목록 편향 점검을 아직 안 돌렸어요 (python universe_test.py)"))
    dep = sum(e["amount"] for e in d["entries"] if e["kind"] == "deposit") - sum(e["amount"] for e in d["entries"] if e["kind"] == "withdraw")
    per = (dep if dep > 0 else s["daily"] * 250) / max(1, config.MAX_POSITIONS)
    items.append((per >= 100000, f"종목당 금액이 충분하다: 넣은 돈{'(지금까지)' if dep > 0 else '(1년치 입금 가정)'} ÷ 동시 보유 {config.MAX_POSITIONS}종목 = 종목당 약 {won(per)} (한국 주식은 1주 단위라 10만원 이상을 권해요)"))
    items.append((_status_file("관리자 대화", 1), "관리자가 최근 1시간 안에 작동했다"))
    items.append((_status_file("codeeater", 24 * 9), "코드이터 주간 적용이 최근 9일 안에 정상으로 끝났다"))
    L = ["== 실전 점검표 =="]
    L.append("[자동으로 확인한 것]")
    for ok, t in items:
        L.append(f"  [{'O' if ok else ' '}] {t}")
    L.append("[하임님이 직접 확인할 것] (확인했으면 python ledger.py --check 키)")
    for k, t in MANUAL.items():
        L.append(f"  [{'O' if d['checks'].get(k) else ' '}] ({k}) {t}")
    auto_ok = sum(1 for ok, _ in items if ok)
    man_ok = sum(1 for k in MANUAL if d["checks"].get(k))
    total = len(items) + len(MANUAL)
    L.append(f"\n통과 {auto_ok + man_ok}/{total}. " + ("모두 통과했어요. 그래도 처음에는 아주 작은 금액으로 시작하세요." if auto_ok + man_ok == total else "빈 칸이 남아 있으면 실전은 아직 이르다는 신호로 보세요."))
    L.append("이 점검표는 참고용이고, 수익을 보장하거나 투자를 권유하는 것이 아니에요.")
    return "\n".join(L)


def list_text(d, n=15):
    rows = d["entries"][-n:]
    if not rows:
        return "기록이 없어요."
    K = {"deposit": "입금", "withdraw": "인출", "equity": "평가금액"}
    return "\n".join(f"{e['date']}  {K[e['kind']]:<5}{won(e['amount']):>14}  {e.get('note', '')}" for e in rows)


def main():
    a = sys.argv[1:]

    def val(flag):
        return a[a.index(flag) + 1] if flag in a and a.index(flag) + 1 < len(a) else None

    d = load()
    date, note = val("--date"), val("--note") or ""
    if date:
        datetime.strptime(date, "%Y-%m-%d")   # 형식 확인
    for flag, kind in (("--deposit", "deposit"), ("--withdraw", "withdraw"), ("--equity", "equity")):
        v = val(flag)
        if v is not None:
            amt = float(v.replace(",", ""))
            if amt < 0 or (kind != "equity" and amt == 0):
                print("금액이 이상해요:", v)
                return
            add(d, kind, amt, date, note)
            save(d)
            print(f"기록했어요: {({'deposit': '입금', 'withdraw': '인출', 'equity': '평가금액'})[kind]} {won(amt)}")
    if "--set" in a:
        for kv in a[a.index("--set") + 1:]:
            if "=" in kv and not kv.startswith("--"):
                k, v = kv.split("=", 1)
                if k in d["settings"]:
                    d["settings"][k] = float(v) if "." in v else int(v)
        save(d)
        print("설정:", d["settings"])
    for flag, on in (("--check", True), ("--uncheck", False)):
        k = val(flag)
        if k:
            if k not in MANUAL:
                print("없는 키예요. 가능한 키:", ", ".join(MANUAL))
                return
            d["checks"][k] = on
            save(d)
            print(f"({k}) {'확인' if on else '해제'}했어요")
    if "--list" in a:
        print(list_text(d))
    if "--checklist" in a:
        print(checklist_text(d))
    if "--status" in a or len(a) == 0:
        print(status_text(d))
    if "--notify" in a:
        import notify
        notify.send("하임님, 실전 장부 현황이에요.\n" + status_text(d))
        print("디스코드로 보냈어요")


if __name__ == "__main__":
    main()
