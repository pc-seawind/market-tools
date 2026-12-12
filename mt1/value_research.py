"""Prioritize company research by value, separate from the MT11 shadow signals."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from statistics import median

from .candidates import number


def value_batch(records, scope, limit=10):
    """Cross-sectional positive TTM P/E, not an automatic recommendation."""
    peers = defaultdict(list)
    for row in records:
        pe = number(row['daily'].get('pe_ttm'))
        if row['industry'] and pe is not None and pe > 0:
            peers[row['industry']].append(pe)
    benchmarks = {industry: (median(values), len(values)) for industry, values in peers.items()
                  if len(values) > 1}
    pool = scope['research_pool']
    known = (set(scope['holdings']) | set(scope['candidates']) | set(scope['recommendations'])
             | {row['code'] for row in pool['rows']} | {row['code'] for row in pool['tasks']['rows']})
    candidates = []
    for row in records:
        if row['code'] in known:
            continue
        daily, financial = row['daily'], row['financial']
        current, annual = financial['current'] or {}, financial['annual'] or {}
        pe = number(daily.get('pe_ttm'))
        peer_pe, peer_count = benchmarks.get(row['industry'], (None, len(peers[row['industry']])))
        discount = 1 - pe / peer_pe if pe is not None and pe > 0 and peer_pe is not None else None
        growth = number(current.get('netprofit_yoy')) if financial['positive_eps_base'] else None
        roe = number(annual.get('roe'))
        eps, ocfps = number(current.get('eps')), number(current.get('ocfps'))
        cash_conversion = ocfps / eps if eps is not None and eps > 0 and ocfps is not None else None
        notes = (['个股滚动市盈率'] if pe is None else [])
        if pe is not None and pe <= 0:
            notes.append('滚动市盈率不适用，需用其他估值口径')
        if peer_pe is None:
            notes.append('可比行业滚动市盈率')
        if growth is None:
            notes.append('正盈利基数下的同比增速')
        if roe is None:
            notes.append('年报 ROE')
        if cash_conversion is None:
            notes.append('同期每股经营现金流与每股收益的比较')
        inputs = {'pe_ttm': pe, 'price_asof': daily.get('trade_date'),
                  'pb': number(daily.get('pb')), 'total_mv': number(daily.get('total_mv')),
                  'debt_to_assets': number(current.get('debt_to_assets')),
                  'industry_peer_pe_ttm_median': peer_pe, 'industry_pe_sample_count': peer_count,
                  'discount_to_peer_median': discount,
                  'comparable_profit_yoy_pct': growth, 'financial_period': current.get('end_date'),
                  'annual_roe_pct': roe, 'annual_period': annual.get('end_date'),
                  'operating_cash_per_share_to_eps': cash_conversion,
                  'missing_information': notes}
        candidates.append({'code': row['code'], 'name': row['name'], 'industry': row['industry'],
                           'channels': ['VALUE'], 'value_inputs': inputs})

    # Bounded valuation and fundamental ranks stop tiny profit bases or an
    # abnormally low multiple from overwhelming the other dimensions.
    distributions = {
        k: sorted(v for row in candidates if (v := row['value_inputs'][k]) is not None)
        for k in ('comparable_profit_yoy_pct', 'annual_roe_pct', 'operating_cash_per_share_to_eps')
    }

    def priority(row):
        values = row['value_inputs']
        discount = values['discount_to_peer_median']
        # 1 / (1 + peer_relative_PE); no evidence of a discount is neutral.
        score = 2 / (2 - discount) if discount is not None else 1
        for key, dist in distributions.items():
            v = values[key]
            pct = (bisect_left(dist, v) + bisect_right(dist, v)) / (2 * len(dist)) if v is not None else .5
            score += pct
        return -score, row['code']

    candidates.sort(key=priority)
    return candidates[:limit], len(candidates)
