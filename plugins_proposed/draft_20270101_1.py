"""[초안 - 승인 전에는 설치·실행되지 않음] 전략 성과 요약 도구
"""
import re, json, math, statistics, datetime, collections, itertools, textwrap

def run(text: str) -> str:
    data = json.loads(text)
    results = data.get('results', [])
    
    summary = {
        '전략': [],
        '평균 수익률': 0,
        '표준편차': 0,
        '최대 손실': 0,
        '최대 이익': 0,
        '추가 전략': []
    }

    for result in results:
        summary['전략'].append(result['strategy'])
        summary['평균 수익률'] += result['avg_return']
        summary['표준편차'] += result['std_dev']
        summary['최대 손실'] = max(summary['최대 손실'], result['max_drawdown'])
        summary['최대 이익'] = max(summary['최대 이익'], result['max_gain'])

    summary['평균 수익률'] /= len(results)
    summary['표준편차'] /= len(results)

    # 복합 전략 추가
    summary['추가 전략'].append('RSI + MACD 복합 전략')
    
    # 요약 텍스트 생성
    text = textwrap.dedent('''
    전략 성과 요약:
    - 전략: {strategies}
    - 평균 수익률: {avg_return:.2f}%
    - 표준편차: {std_dev:.2f}%
    - 최대 손실: {max_drawdown:.2f}%
    - 최대 이익: {max_gain:.2f}%
    - 추가 전략: {additional_strategies}
    ''').format(
        strategies=', '.join(summary['전략']),
        avg_return=summary['평균 수익률'],
        std_dev=summary['표준편차'],
        max_drawdown=summary['최대 손실'],
        max_gain=summary['최대 이익'],
        additional_strategies=', '.join(summary['추가 전략'])
    )
    return text
