from mt1.value_research import value_batch


def stock(code, pe=None, growth=10, roe=16, cash=1, asof='20261127'):
    return {'code': code, 'name': code, 'industry': 'test industry',
            'daily': {'pe_ttm': pe, 'trade_date': asof},
            'technical': {'rs60': -1}, 'timing': {'status': 'unknown'}, 'channels': [],
            'financial': {'positive_eps_base': growth is not None,
                          'current': {'end_date': '20260930', 'eps': 1, 'ocfps': cash, 'netprofit_yoy': growth},
                          'annual': {'end_date': '20251231', 'roe': roe}}}


def test_valuation_fundamentals_and_partial_information_not_short_term_motion():
    scope = {'holdings': {'held': {}}, 'candidates': {}, 'recommendations': {'recommended': {}},
             'research_pool': {'rows': [], 'tasks': {'rows': [{'code': 'pending'}]}}}
    companies = [stock('held', pe=20), stock('recommended', pe=25), stock('pending', pe=30),
                 stock('discount', pe=10, growth=15), stock('notcheap', pe=32, growth=-5),
                 stock('missing', pe=None, growth=20), stock('cigar', pe=.2, growth=-40, roe=-5, cash=-.8)]
    batch, count = value_batch(companies, scope)
    assert count == 4
    assert [r['code'] for r in batch] == ['discount', 'missing', 'notcheap', 'cigar']
    v = batch[0]['value_inputs']
    assert v['price_asof'] == '20261127'
    assert v['industry_peer_pe_ttm_median'] == 22.5
    assert v['industry_pe_sample_count'] == 6
    assert v['discount_to_peer_median'] > 0
    assert batch[1]['value_inputs']['missing_information'] == ['个股滚动市盈率']
    for i, row in enumerate(companies):
        row.update(technical={'rs60': i * 1000}, channels=['TREND'],
                   timing={'status': 'trigger'}, risk={'status': 'reject'})
        row['daily']['pct_chg'] = i * -10
    assert (batch, count) == value_batch(companies, scope)
