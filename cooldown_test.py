"""손절 뒤 재진입 시험 (python cooldown_test.py)
filter_test 에서 '갭 필터 끄기 + 손절 20일 뒤 재진입'이 세 목록 모두에서 수익이 올랐어요. 그게 우연인지 보려고
(1) 재진입 일수를 5·10·20·40일로 바꿔 보고 (2) 손절선을 -7%·-10%·-12%로 바꿔 보고 (3) 앞 절반/뒤 절반으로 나눠 봐요.
이웃 값에서도 비슷하게 좋으면 믿을 만하고, 딱 한 값에서만 좋으면 우연일 수 있어요.
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/cooldown_test.txt 에 남아요."""
import filter_test as ft

ft.OUT_NAME = "cooldown_test.txt"
ft.HALVES = True
ft.VARIANTS = [
    ("현재 설정", {}),
    ("갭 끄기", dict(gap_mode=None)),
    ("갭 끄기 + 재진입 5일", dict(gap_mode=None, stop_cooldown=5)),
    ("갭 끄기 + 재진입 10일", dict(gap_mode=None, stop_cooldown=10)),
    ("갭 끄기 + 재진입 20일", dict(gap_mode=None, stop_cooldown=20)),
    ("갭 끄기 + 재진입 40일", dict(gap_mode=None, stop_cooldown=40)),
    ("갭 끄기+20일+손절 -10%", dict(gap_mode=None, stop_cooldown=20, stop=-0.10)),
    ("갭 끄기+20일+손절 -12%", dict(gap_mode=None, stop_cooldown=20, stop=-0.12)),
    ("갭 끄기+손절 -10% (재진입 그대로)", dict(gap_mode=None, stop=-0.10)),
]

if __name__ == "__main__":
    ft.run()
