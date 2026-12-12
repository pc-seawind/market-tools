import json
import sqlite3
from datetime import date, datetime

import pytest

from mt1 import value_evidence as data
from mt1 import value_forecasts as seller
from mt1.data import atomic_json


def test_metric_applicability_midrank_and_peer_exclusion():
    prior = [
        {'pe_ttm': p, 'dv_ttm': d, 'pb': b}
        for p, d, b in ((-1, 0, 1), (10, 3, 0), (10, None, 2), (None, None, 3))
    ]
    values = data.distribution(prior, {'pe_ttm': 10, 'dv_ttm': 0, 'pb': -1})
    assert values['pe_ttm']['n'] == 2
    assert values['pe_ttm']['pct'] == 0.5
    assert values['dv_ttm']['n'] == 2 and values['dv_ttm']['pct'] == 0.25
    assert values['pb']['n'] == 3 and values['pb']['pct'] is None
    assert values['ps_ttm']['n'] == 0 and values['ps_ttm']['median'] is None
    members = {n: {'l3_code': sector, 'name': n} for n, sector in zip('ABC', '112')}
    prices = {n: {'total_mv': 10, 'pb': pb} for n, pb in zip('ABC', [1, 3, 2])}
    sw = data.comparables('A', prices, members, {'B': '同行产品'}, [])
    assert sw['peers']['pb']['median'] == 3
    assert sw['peer_codes'] == ['B'] and sw['business_contrast'][0]['business'] == '同行产品'


def test_date_only_visibility_revisions_conflicts_and_missing_capex():
    def cash(ann, op, capex):
        return dict(
            end_date='20251231',
            ann_date='20260201',
            f_ann_date=ann,
            n_cashflow_act=op,
            c_pay_acq_const_fiolta=capex,
        )

    gaps = []
    rows = {'cashflow': [cash('20260301', 8, 3), cash('20260301', None, 3), cash('20260302', 9, 2)]}
    assert data.financial_rows(rows, date(2026, 3, 1), gaps) == []
    (before,) = data.financial_rows(rows, date(2026, 3, 2), gaps)
    assert before['fcf'] == 5 and before['ann_date'] == '20260301'
    (after,) = data.financial_rows(rows, date(2026, 3, 3), gaps)
    assert after['fcf'] == 7 and after['ann_date'] == '20260302' and not gaps
    rows['cashflow'].append(cash('20260302', 9, 1))
    (after,) = data.financial_rows(rows, date(2026, 3, 3), gaps)
    assert after['fcf'] is None and gaps
    (partial,) = data.financial_rows({'cashflow': [cash('20260303', 12, None)]}, date(2026, 3, 4), [])
    assert partial['fcf'] is None


def estimate(report_date, profit, org='甲', fiscal='2027Q4', author='A'):
    return {
        'ts_code': 'X',
        'report_date': report_date,
        'org_name': org,
        'quarter': fiscal,
        'np': profit,
        'eps': 1,
        'author_name': author,
        'report_title': '标题,含标点',
        'create_time': None,
    }


def when(value):
    return datetime.fromisoformat(value + 'T18:00:00+08:00')


def test_forecast_real_seen_not_report_date_rollover_changes(tmp_path):
    old = estimate('20260918', 10)
    middle = estimate('20261120', 12)
    new = estimate('20261230', 9)
    batches = [
        [old, estimate('20260918', 800, fiscal='2026Q4')],
        [middle, estimate('20261120', 50, org='乙')],
        [
            new,
            estimate('20261230', 9, org=' 甲 ', author='B'),
            estimate('20261230', 20, fiscal='2028Q4'),
            estimate('20261230', 20, fiscal='2027Q1'),
        ],
    ]
    for day, rows in zip(['2026-09-19', '2026-11-21', '2027-01-03'], batches):

        def page(path, api, **kwargs):
            assert api == 'report_rc'
            return dict(fetched_at=when(day).isoformat(), rows=rows, has_more=False)

        seller.update(tmp_path, day, page, when(day))
    with sqlite3.connect(tmp_path / 'forecasts.db') as db:
        estimates = seller.estimates(db, 'X', '2027-01-02', when('2027-01-02'))
        assert next(r for r in estimates if r['org_name'] == '甲')['nprofit'] == 120000
        result = seller.estimates(db, 'X', '2027-01-03', when('2027-01-03'))
        assert len(result) == 3
        company = next(r for r in result if r['org_name'] == '甲' and r['fy'] == 1)
        assert company['report_title'] == '标题,含标点' and company['fiscal_year'] == 2027
        assert company['change_30d'] == -0.25 and company['change_90d'] == -0.1
        assert company['base_90d']['first_seen_at'] == when('2026-09-19').isoformat()
        assert next(r for r in result if r['fy'] == 2)['change_30d'] is None


def test_late_arrival_preserves_versions_and_first_seen(tmp_path):
    row = estimate('20261210', 5)

    def first(path, api, **kw):
        return dict(fetched_at=when('2026-12-11').isoformat(), rows=[row], has_more=False)

    def next_day(path, api, **kw):
        assert kw['start_date'] <= '20261210' < kw['end_date']
        return dict(fetched_at=when('2026-12-13').isoformat(), rows=[row, dict(row, np=7)], has_more=False)

    seller.update(tmp_path, '2026-12-11', first, when('2026-12-11'))
    seller.update(tmp_path, '2026-12-13', next_day, when('2026-12-13'))
    seller.update(tmp_path, '2026-12-13', lambda *a, **kw: pytest.fail('no repeat'), when('2026-12-13'))
    with sqlite3.connect(tmp_path / 'forecasts.db') as db:
        assert db.execute('SELECT count(*) FROM reports').fetchone() == (2,)
        (before,) = seller.estimates(db, 'X', '2026-12-11', when('2026-12-11'))
        (after,) = seller.estimates(db, 'X', '2026-12-13', when('2026-12-13'))
        assert before['nprofit'] == 50000 and before['first_seen_at'] == when('2026-12-11').isoformat()
        assert after['nprofit'] == 70000 and after['change_30d'] is None


def test_forecast_quota_charges_failures_and_resumes_same_page_next_day(tmp_path, monkeypatch):
    monkeypatch.setattr(seller, 'BUDGET', 2)
    calls = []

    def raw(path, api, **kw):
        calls.append((kw['end_date'], kw['offset']))
        if len(calls) == 2:
            raise RuntimeError('rate limit')
        return dict(
            fetched_at=when('2026-12-13').isoformat(),
            rows=[estimate('20261210', 9)],
            has_more=len(calls) == 1,
        )

    with pytest.raises(RuntimeError, match='rate limit'):
        seller.update(tmp_path, '2026-12-13', raw, when('2026-12-13'))
    assert '限量' in seller.update(tmp_path, '2026-12-13', raw, when('2026-12-13'))
    assert seller.update(tmp_path, '2026-12-14', raw, when('2026-12-14')) is None
    assert calls == [('20261212', 0), ('20261212', 1), ('20261212', 1), ('20261213', 0)]


def test_provider_errors_are_visible_and_real_same_day_repeat_uses_checkpoints(tmp_path):
    calls = []

    def raw(path, api, **kw):
        calls.append(api)
        if api in ('index_member_all', 'report_rc'):
            raise RuntimeError(api + ' 无权限')
        if api == 'daily_basic' and 'trade_date' in kw:
            rows = [dict(ts_code='X', trade_date=kw['trade_date'], pb=1, dv_ttm=None, pe_ttm=None)]
        elif api == 'trade_cal':
            rows = [
                dict(cal_date=d, is_open=1)
                for d in ('20261209', '20261210', '20261211')
                if d <= kw['end_date']
            ]
        elif api == 'daily_basic':
            rows = [dict(ts_code='X', trade_date='20261209', pe_ttm=8)]
        elif api == 'stock_company':
            rows = [dict(ts_code='X', main_business='业务')]
        else:
            rows = [dict(dict.fromkeys(data.FINANCE[api], 1), ann_date='20261023', end_date='20260930')]
        result = dict(rows=rows, has_more=False)
        atomic_json(path, result)
        return result

    source = tmp_path / 'sweep'
    atomic_json(source / 'financial-X.json', [{'ann_date': '20261023'}])
    first = data.collect(tmp_path, '2026-12-10', ['X', 'X'], sweep=source, raw=raw)
    assert first['X']['status'] == 'provider_error'
    assert set(first['X']['errors']) == {'index_member_all 无权限', 'report_rc 无权限'}
    assert first['X']['history']['3y']['pe_ttm']['pct'] is None
    count = len(calls)
    assert data.collect(tmp_path, '2026-12-10', ['X'], sweep=source, raw=raw) == first and len(calls) == count
    data.collect(tmp_path, '2026-12-11', ['X'], sweep=source, raw=raw)
    assert calls.count('daily_basic') == 3  # 相邻交易日不用再取五年
    assert all(calls.count(k) == 1 for k in data.FINANCE)
    atomic_json(source / 'financial-X.json', [{'ann_date': '20261101'}])
    data.financial_inputs(
        tmp_path / 'raw' / 'later',
        'X',
        date(2026, 12, 14),
        source,
        json.loads((tmp_path / 'rolling/X.json').read_text()),
        raw,
        [],
        [],
        [],
    )
    assert all(calls.count(k) == 2 for k in data.FINANCE)


def test_seed_carries_extended_financial_fields_no_second_request(tmp_path):
    record = dict(dict.fromkeys(data.FINANCE['fina_indicator'], 42), ann_date='20261110', end_date='20260930')
    atomic_json(tmp_path / 'financial-X.json', [record])
    requests = []

    def raw(path, api, **kw):
        requests.append(api)
        return dict(rows=[], has_more=False)

    inputs, meta = data.financial_inputs(
        tmp_path / 'data', 'X', date(2026, 12, 11), tmp_path, {}, raw, [], [], []
    )
    assert meta['announcement'] == '20261110'
    assert 'fina_indicator' not in requests and inputs['fina_indicator'] == [record]


def test_incomplete_market_never_publishes_success(tmp_path):
    def raw(path, api, **kw):
        return dict(rows=[], has_more=False)

    with pytest.raises(RuntimeError, match='全市估值截面缺失'):
        data.collect(tmp_path, '2026-12-11', ['X'], raw=raw)
    assert not (tmp_path / '2026-12-11/X.json').exists()


def test_incremental_valuation_only_requests_gap_not_asof_or_prior_day(tmp_path):
    old = {'history': {'through': '20261207', 'rows': [dict(trade_date='20261207', pe_ttm=10)]}}

    def missing(path, api, **kw):
        assert kw['start_date'] == '20261208' and kw['end_date'] == '20261210'
        return dict(rows=[dict(trade_date='20261210', pe_ttm=20)], has_more=False)

    sessions = ['20261207', '20261208', '20261209', '20261210', '20261211']
    gaps = []
    result, saved = data.valuation(
        tmp_path,
        'X',
        date(2026, 12, 11),
        old,
        dict(trade_date='20261211', pe_ttm=100),
        sessions,
        missing,
        [],
        gaps,
        [],
    )
    assert result['3y']['pe_ttm']['median'] == 15 and saved['through'] == '20261211'
    assert any('短缺' in x for x in gaps)


def test_membership_includes_suspended_listed_peers_at_last_page_clock(tmp_path):
    base = tmp_path / 'evidence/raw/2026-12-03'
    atomic_json(tmp_path / 'stock_basic.json', [{'ts_code': 'A'}, {'ts_code': 'B'}])
    def page(path, api, **params):
        rows = {'daily_basic': [dict(ts_code='A', trade_date='20261203')],
                'trade_cal': [dict(cal_date='20261203', is_open=1)],
                'stock_company': [dict(ts_code='A', main_business='公开披露')]}
        clock = '2026-12-03T16:45:00+08:00'
        if api != 'index_member_all':
            return dict(has_more=False, rows=rows[api], fetched_at=clock)
        offset = params['offset']
        members = [dict(ts_code=c, l3_code='S', l3_name='行业', in_date='20200101')
                   for c in ('A' if not offset else 'BC')]
        return dict(has_more=not offset, rows=members,
                    fetched_at='2026-12-03T16:46:00+08:00' if offset else clock)
    data.market_inputs(base, date(2026, 12, 3), page, [], [], [], tmp_path)
    result = json.loads((base/'membership.json').read_text())
    assert result['members'] == {'A': ['S', '行业'], 'B': ['S', '行业']}
    assert result['visible_at'] == '2026-12-03T16:46:00+08:00'
    assert len(result['sources']) == 3
