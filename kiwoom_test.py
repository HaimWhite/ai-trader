"""키움 REST API 로그인만 확인합니다. 잔고 조회, 환전, 주문은 하지 않습니다."""
import json
import urllib.error
import urllib.request

from account_api import load_keys

HOST = "https://api.kiwoom.com"


def get_token(keys, host=HOST):
    body = {"grant_type": "client_credentials",
            "appkey": keys["FX_API_KEY"], "secretkey": keys["FX_API_SECRET"]}
    req = urllib.request.Request(host + "/oauth2/token", json.dumps(body).encode(),
                                 {"Content-Type": "application/json;charset=UTF-8"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} {e.read().decode('utf-8', 'replace')[:300]}")
    if not data.get("token"):
        raise RuntimeError(data.get("return_msg") or "키움이 토큰을 주지 않았어요")
    return data["token"], data.get("expires_dt", "")


def main():
    keys = load_keys()
    empty = [n for n in ("FX_API_KEY", "FX_API_SECRET") if not keys.get(n)]
    if empty:
        print(".env 파일에 아직 비어 있는 칸이 있어요:", ", ".join(empty))
        return
    try:
        _, expires = get_token(keys)
        print("연결 성공! 키움 REST API 로그인이 됐어요. (토큰 만료:", expires + ")")
    except Exception as e:
        print("연결 실패:", e)
        print("IP 등록, 키 앞뒤 공백, 실전용 키인지 확인해 주세요.")


if __name__ == "__main__":
    main()
