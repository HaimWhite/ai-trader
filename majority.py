"""다수결: ① 다수결 계좌(여러 계좌의 의견을 모아 합의로 매매) ② 통합 현황(모든 계좌·작업·모델 상태)
- 다수결 계좌: 본 전략, 코드이터 V(상승 추세), 모든 AI 계좌(Ollama·M·FT·V+·R), 리서치 의견이 '표'를 던져요.
  종목마다 표를 가중해 합의 점수(-1 ~ +1)를 내고, 합의가 높은 종목을 사고 합의가 사라지거나 손실이 크면 팔아요. (규칙은 아래 상수. Ollama 는 쓰지 않아서 항상 켜져 있어요)
- 이 계좌도 가상 계좌예요 (data/ai_account_majority.json). 본 전략·다른 계좌에는 영향이 없어요.
- 통합 현황: data/majority.json 에 계좌 성적, 작업 상태, 모델·버전, 학습 데이터, 뉴스 보관함 현황을 모아서 대시보드 'AI 연구' 탭의 다수결 칸에 보여줘요 (읽기 전용).
- 실행: python majority.py            (시세를 받아 합의 계산 + 다수결 계좌 매매 + 통합 현황 갱신)
        python majority.py --panel    (통합 현황만 갱신, 시세·매매 없음)
        python majority.py --status   (결과 요약 출력)"""
import json
import sys
from datetime import datetime

import pandas as pd

import config
from broker import _read_json, _write_json

W_MAIN = 2.0      # 본 전략의 표 무게 (나머지는 1)
W_V = 1.0         # 코드이터 V 상승 추세
W_AI = 1.0        # AI 계좌 하나당
W_R = 1.0         # 리서치 의견
BUY_MIN = 0.40    # 이 점수 이상이면 사요
SELL_MAX = 0.10   # 보유 중인데 이 점수 이하로 떨어지면 팔아요
MAX_ORDERS = 3
SLUG = "_majority"
OUT = config.DATA_DIR / "majority.json"


def _load(name, default):
    return _read_json(config.DATA_DIR / name, default)


def _ai_label(path_name):
    """ai_account_v-codeeater-ft-latest.json -> 'V+codeeater-ft-latest' 같은 이름표"""
    s = path_name[len("ai_account"):-len(".json")]
    if not s:
        return "Ollama(기본)"
    s = s[1:]
    for pre, lab in (("vr-", "V+R+"), ("v-", "V+"), ("r-", "R+")):
        if s.startswith(pre):
            return lab + s[len(pre):]
    return s


def _ai_files():
    old = {"ai_account_master.json", f"ai_account{SLUG}.json"}   # 처음 만들 때 이름이 master 였던 계좌의 낡은 파일은 투표·현황에서 빼요
    return sorted(p for p in config.DATA_DIR.glob("ai_account*.json") if p.name not in old)


def gather_votes(frames, day):
    """종목마다 누가 어떤 표를 던졌는지 모아요. {코드: [(누가, 표(-1~+1), 무게), ...]}, 전체 무게"""
    votes = {c: [] for c in frames}
    total = 0.0

    def hold_votes(who, acc, w):
        pos, pend = set((acc.get("positions") or {})), (acc.get("pending") or {})
        for c in votes:
            v = 1.0 if c in pos else 0.0
            o = pend.get(c, {})
            if o.get("side") == "BUY":
                v = 1.0
            elif o.get("side") == "SELL":
                v = -1.0 if c in pos else v
            if v:
                votes[c].append((who, v, w))

    acc = _load("account.json", {})
    hold_votes("본 전략", acc, W_MAIN)
    total += W_MAIN
    for p in _ai_files():
        hold_votes(_ai_label(p.name), _read_json(p, {}), W_AI)
        total += W_AI
    try:   # 코드이터 V 의 상승 추세 (이동평균 조건)
        import ai_trader
        vg = ai_trader.v_genome()
        if vg:
            vset = ai_trader.v_bullish(frames, vg[1])
            for c in vset:
                if c in votes:
                    votes[c].append((f"V{vg[0]} 추세", 1.0, W_V))
            total += W_V
    except Exception:
        pass
    try:   # 리서치 의견 (오늘 요약이 있을 때만)
        import research
        ent = research.today_entries(day)
        if ent:
            total += W_R
            for c, e in ent.items():
                if c in votes and e.get("stance") in ("호재", "악재"):
                    votes[c].append(("리서치 " + e["stance"], 1.0 if e["stance"] == "호재" else -1.0, W_R))
    except Exception:
        pass
    return votes, total


def scores(votes, total):
    out = {}
    for c, vs in votes.items():
        out[c] = round(sum(v * w for _, v, w in vs) / total, 3) if total else 0.0
    return out


def _who(vs, sign):
    return ", ".join(n for n, v, _ in vs if (v > 0) == (sign > 0) and v != 0)


def decide(broker, sc, votes, feat):
    """다수결 계좌의 주문. 사는 건 합의 점수 순, 파는 건 합의가 식었거나 손실이 클 때."""
    pos = broker.account["positions"]
    orders, held, free = [], set(pos), config.MAX_POSITIONS - len(pos)
    for code in list(pos):
        price = feat.get(code, {}).get("price", pos[code]["avg_price"])
        pct = (price / pos[code]["avg_price"] - 1) * 100
        if len(orders) < MAX_ORDERS and (sc.get(code, 0) <= SELL_MAX or pct <= config.STOP_LOSS_PCT * 100):
            why = f"손실 {pct:+.1f}% 로 손절" if pct <= config.STOP_LOSS_PCT * 100 else f"합의 점수 {sc.get(code, 0):+.2f} 로 식음"
            orders.append({"side": "SELL", "code": code, "reason": why})
            held.discard(code)
            free += 1
    for code in sorted((c for c in sc if c not in held), key=lambda c: sc[c], reverse=True):
        if len(orders) >= MAX_ORDERS or free <= 0 or sc[code] < BUY_MIN:
            break
        orders.append({"side": "BUY", "code": code, "reason": f"합의 {sc[code]:+.2f} ({_who(votes[code], 1)})"[:80]})
        free -= 1
    return orders


def run(frames, lframes=None, panel_only=False):
    import ai_trader
    from ai_trader import AIBroker
    feat = ai_trader.features(frames)
    prices = {c: f["price"] for c, f in feat.items()}
    day = max(df.index[-1] for df in frames.values()).strftime("%Y-%m-%d")
    votes, total = gather_votes(frames, day)
    sc = scores(votes, total)
    broker = AIBroker(SLUG)
    log_f = config.DATA_DIR / f"ai_decisions{SLUG}.json"
    decisions = _read_json(log_f, [])
    if not panel_only:
        ai_trader.execute_pending(broker, frames, prices)
        eq = broker.equity(prices)
        broker.record_history(eq)
        orders = decide(broker, sc, votes, feat)
        for o in orders:
            broker.account.setdefault("pending", {})[o["code"]] = {"side": o["side"], "reason": o["reason"], "date": day,
                                                                  "created": datetime.now().strftime("%Y-%m-%d %H:%M")}
        note = f"투표 참여 {total:g}표 무게, 매수선 {BUY_MIN:+.2f}, 매도선 {SELL_MAX:+.2f}"
        decisions = [d for d in decisions if d["date"] != day]
        decisions.append({"date": day, "note": note, "orders": [{**o, "name": config.SYMBOLS[o["code"]]} for o in orders]})
        broker.save()
        _write_json(log_f, decisions[-200:])
        print(f"다수결 계좌: 총 자산 {eq:,.0f}원, 보유 {len(broker.account['positions'])}종목, 새 주문 {len(broker.account.get('pending', {}))}건")
    out = ai_trader.summary(broker, feat, decisions, "다수결")
    picks = []
    for c in sorted(sc, key=lambda x: sc[x], reverse=True)[:10]:
        vs = votes[c]
        picks.append({"code": c, "name": config.SYMBOLS[c], "score": sc[c], "yes": _who(vs, 1), "no": _who(vs, -1), "held": c in broker.account["positions"]})
    out["pending"] = broker.account.get("pending") or {}
    out["picks"], out["total_weight"] = picks, total
    out["conflicts"] = conflicts(votes, sc)
    out["report"] = report(picks, out, day)
    out["panel"] = panel(prices)
    out["rules"] = {"buy_min": BUY_MIN, "sell_max": SELL_MAX, "w_main": W_MAIN, "w_ai": W_AI, "w_v": W_V, "w_r": W_R}
    out["date"] = day
    _write_json(OUT, out)
    return out


def conflicts(votes, sc):
    """의견이 갈리는 종목: 찬성과 반대가 모두 있고 점수가 애매한 것"""
    rows = []
    for c, vs in votes.items():
        up, dn = _who(vs, 1), _who(vs, -1)
        if up and dn:
            rows.append({"code": c, "name": config.SYMBOLS[c], "score": sc[c], "yes": up, "no": dn})
    return sorted(rows, key=lambda r: abs(r["score"]))[:6]


def report(picks, out, day):
    """말로 쓴 오늘의 총괄 보고 (규칙으로 만든 글이라 항상 같은 형식이에요)"""
    top = [p for p in picks if p["score"] >= BUY_MIN]
    lines = [f"{day} 기준 합의 점수 1위는 " + (f"{picks[0]['name']} ({picks[0]['score']:+.2f})" if picks else "없음") + "예요."]
    if top:
        lines.append(f"매수선({BUY_MIN:+.2f}) 이상은 {len(top)}종목: " + ", ".join(f"{p['name']} {p['score']:+.2f}" for p in top[:5]) + ".")
    else:
        lines.append(f"매수선({BUY_MIN:+.2f})을 넘는 종목이 없어서 새로 사지 않아요. (표가 여러 계좌에서 겹쳐야 점수가 올라요)")
    pend = list((out.get("pending") or {}).items())
    if pend:
        lines.append("내일 시가 주문: " + ", ".join(f"{o['side']} {config.SYMBOLS.get(c, c)}" for c, o in pend))
    return " ".join(lines)


# ---------------- 통합 현황 ----------------
def _equity_row(label, kind, account, history, trades_n):
    h = history or []
    eq = h[-1]["equity"] if h else config.INITIAL_CASH
    day = round((h[-1]["equity"] / h[-2]["equity"] - 1) * 100, 2) if len(h) >= 2 and h[-2]["equity"] else None   # 직전 기록 대비 변동 %
    return {"label": label, "kind": kind, "equity": eq, "day": day, "ret": round((eq / config.INITIAL_CASH - 1) * 100, 2), "pos": len((account or {}).get("positions") or {}),
            "pend": len((account or {}).get("pending") or {}), "trades": trades_n, "last": h[-1]["date"] if h else "-"}


def panel(prices=None):
    rows = [_equity_row("본 전략", "main", _load("account.json", {}), _load("history.json", []), len(_load("trades.json", [])))]
    for p in _ai_files():
        s = p.name[len("ai_account"):-len(".json")]
        rows.append(_equity_row(_ai_label(p.name), "ai", _read_json(p, {}), _load(f"ai_history{s}.json", []), len(_load(f"ai_trades{s}.json", []))))
    rows.append(_equity_row("다수결", "majority", _load(f"ai_account{SLUG}.json", {}), _load(f"ai_history{SLUG}.json", []), len(_load(f"ai_trades{SLUG}.json", []))))
    tasks = [{"name": k, "time": v.get("time", ""), "ok": v.get("ok", True), "note": v.get("note", "")} for k, v in sorted(_load("status.json", {}).items())]
    ce, kn = _load("codeeater.json", {}), _load("ce_knowledge.json", {})
    pool = ce.get("pool") or {}
    vers = ce.get("versions") or []
    bt = _load("ai_bt.json", {})
    prog = [{"model": k, "done": v.get("done", 0), "total": bt.get("total_weeks", 0)} for k, v in (bt.get("models") or {}).items() if not k.startswith("v:")]
    models = []
    try:
        import ai_trader
        models = sorted(ai_trader._installed_models() or [])
    except Exception:
        pass
    news_days, news_last = 0, ""
    try:
        root = config.BASE_DIR / "news"
        ds = sorted(d.name for d in root.iterdir() if d.is_dir()) if root.exists() else []
        news_days, news_last = len(ds), (ds[-1] if ds else "")
    except Exception:
        pass
    rs = _load("research.json", {})
    return {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"), "accounts": rows, "tasks": tasks,
            "codeeater": {"v": vers[-1]["v"] if vers else None, "versions": len(vers), "tests": pool.get("tests"), "rounds": pool.get("rounds"),
                          "cands": len(pool.get("cands") or []), "need": pool.get("need")},
            "knowledge": {"tips": len(kn.get("tips") or []), "read": (kn.get("stats") or {}).get("read", 0), "train": (kn.get("train") or {}).get("new", (kn.get("train") or {}).get("count", 0)),
                          "train_status": (kn.get("train") or {}).get("status", ""), "m": [m.get("tag") for m in kn.get("models") or []],
                          "ft": ["FT%d" % f["f"] for f in kn.get("ft") or []]},
            "bt": {"weeks": bt.get("total_weeks", 0), "period": bt.get("period"), "models": prog},
            "ollama": models, "news": {"days": news_days, "last": news_last, "research_days": len((_load("research_state.json", {}) or {}).get("days", {})),
                                       "research_date": rs.get("date")}}


def status():
    d = _read_json(OUT, None)
    if not d:
        print("아직 기록이 없어요. python majority.py 를 한 번 실행하세요.")
        return
    print(d.get("report", ""))
    for p in d.get("picks", [])[:6]:
        print(f"  {p['name']:<10} {p['score']:+.2f}  찬성: {p['yes'] or '-'}  반대: {p['no'] or '-'}")
    for r in (d.get("panel") or {}).get("accounts", []):
        print(f"  [{r['label']}] 총 자산 {r['equity']:,.0f}원 ({r['ret']:+.2f}%) 보유 {r['pos']}종목")


def main():
    if "--status" in sys.argv:
        return status()
    if "--panel" in sys.argv:   # 시세 없이 통합 현황만 갱신
        d = _read_json(OUT, {})
        d["panel"] = panel()
        _write_json(OUT, d)
        return status()
    import market
    start = (datetime.now() - pd.Timedelta(days=400)).strftime("%Y-%m-%d")
    frames = {}
    for code in config.SYMBOLS:
        try:
            frames[code] = market.load_prices(code, start)
        except Exception as e:
            print(f"[{config.SYMBOLS[code]}] 시세 실패(건너뜀): {str(e)[:50]}")
    run(frames)
    status()


if __name__ == "__main__":
    main()
