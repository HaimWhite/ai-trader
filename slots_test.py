"""동시 보유 종목 수 시험 (python slots_test.py)
gap_year 결과에서 2023년은 오른 종목(에코프로·엔비디아·메타)을 대부분 들고 있었고 현금도 거의 없었는데(주식비중 98%) 보유보다 63%p 낮았어요.
돈이 놀아서가 아니라 '10종목만 들 수 있어서' 생긴 차이일 수 있어요. 동시 보유를 5·8·10·15·20·30종목으로 바꿔서 세 목록에서 2019·2023·2025년 격차가 줄어드는지 봐요.
(종목이 많아질수록 한 종목 비중이 작아지고, 거래 수와 비용이 늘어요. 낙폭도 같이 보세요.)
- 실제 매매 설정은 바꾸지 않아요 (분석만). 결과는 화면과 data/slots_test.txt 에 남아요."""
import filter_test as ft

ft.OUT_NAME = "slots_test.txt"
ft.HALVES = True
ft.YEARS = [2019, 2023, 2025]
ft.FOCUS = []
ft.VARIANTS = [
    ("5종목", dict(maxpos=5)),
    ("8종목", dict(maxpos=8)),
    ("10종목 (지금 설정)", dict(maxpos=10)),
    ("15종목", dict(maxpos=15)),
    ("20종목", dict(maxpos=20)),
    ("30종목", dict(maxpos=30)),
]

if __name__ == "__main__":
    ft.run()
