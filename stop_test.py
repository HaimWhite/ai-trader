"""손절선 시험 (python stop_test.py)
cooldown_test 에서 '갭 끄기 + 손절 -10%'가 세 목록 모두, 앞 절반·뒤 절반 모두에서 현재 설정보다 좋았어요.
그게 -10% 한 점에서만 좋은 건지, 손절선을 넓힐수록 좋아지는 흐름인지(또는 손절 자체가 문제인지) 보려고
갭 필터를 끈 채로 손절선을 -7%부터 없음까지 바꿔 봐요. 이웃 값들이 비슷하게 좋아야 믿을 수 있어요.
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/stop_test.txt 에 남아요."""
import filter_test as ft

ft.OUT_NAME = "stop_test.txt"
ft.HALVES = True
ft.VARIANTS = [
    ("현재 설정 (갭 건너뜀, 손절 -7%)", {}),
    ("갭 끄기, 손절 -7%", dict(gap_mode=None)),
    ("갭 끄기, 손절 -8%", dict(gap_mode=None, stop=-0.08)),
    ("갭 끄기, 손절 -10%", dict(gap_mode=None, stop=-0.10)),
    ("갭 끄기, 손절 -12%", dict(gap_mode=None, stop=-0.12)),
    ("갭 끄기, 손절 -15%", dict(gap_mode=None, stop=-0.15)),
    ("갭 끄기, 손절 -20%", dict(gap_mode=None, stop=-0.20)),
    ("갭 끄기, 손절 없음 (추세 이탈로만 매도)", dict(gap_mode=None, stop=None)),
    ("갭 끄기, 손절 -10% + 재진입 10일", dict(gap_mode=None, stop=-0.10, stop_cooldown=10)),
    ("갭 10%로 완화, 손절 -10%", dict(gap_thr=0.10, stop=-0.10)),
]

if __name__ == "__main__":
    ft.run()
