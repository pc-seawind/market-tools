from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_forward import _events, observe, record_session, update
from mt1.value_shadow import company_pack, evaluate, freeze

NOW = datetime(2026, 12, 12, 16, tzinfo=timezone.utc)  # Beijing: Dec 13


def sample():
    annual = [dict(end_date=f'{2022+i}1231', ann_date=f'{2023+i}0420', profit_dedt=i*1e6,
                   n_income=i*1e6, revenue=i*8e6, netprofit_margin=12.5, roic=13,
                   roe=14, fcf=i*1e6) for i in (1, 2, 3)]
    periods = [dict(end_date=f'{2023+i}0930', ann_date=f'{2023+i}1020', n_income=i*1e6,
                    grossprofit_margin=(25, 22, 23)[i-1], inventories=1e6/i, inv_turn=1.2*i,
                    capex=100000, revenue=i*8e6, debt_to_assets=83) for i in (1, 2, 3)]
    return {
        'annual': annual, 'periods': periods, 'business': '测试原文',
        'current': {'close': 10, 'total_mv': 2000, 'pe_ttm': None, 'pb': 1},
        'history': {'3y': {'pe_ttm': {'median': 15}, 'pb': {'median': 1.5}}},
        'sw': {'l1_name': '电子', 'l3_code': 'a.SI', 'peers': {'pb': {'median': 1.3}}},
        'forecasts': [{'org_name': 'A', 'fy': 1, 'fiscal_year': 2026,
                       'nprofit': 3.6e6, 'change_30d': None, 'change_90d': None}],
        'sources': ['annual.json'],
    }


def setup(tmp_path):
    path = tmp_path / 'registered.json'
    atomic_json(path, [{'code': 'B'}, {'code': 'A'}])
    ready = {'batch': str(path), 'price_asof': '20261211', 'scope_epoch': 'current'}
    scope = tmp_path / 'scope.json'
    atomic_json(scope, {'epoch': 'current'})
    return ready, scope


def test_four_independent_routes_dedup_risk_and_company_pack(tmp_path):
    ready, scope = setup(tmp_path)
    data = {'A': sample(), 'watch': sample()}
    receipt = freeze(tmp_path, ready, data, now=NOW)
    assert receipt['v1'] == ['B', 'A']
    assert receipt['coverage'] == 1
    assert receipt['v2'] == ['A']
    assert receipt['route_counts'] == {'repair': 1, 'growth': 1, 'cycle': 1, 'expectation': 1}
    report = read(Path(receipt['path']) / 'value_v2_shadow.json')
    finding = report['findings']['A']
    assert finding['risk']['status'] == 'reject'
    assert finding['risk']['debt_to_assets'] == 83
    assert 'coverage' in report['findings']['B']['questions']
    assert finding['independent']['independent'] == 4e6
    assert 'estimates' in finding['questions']  # no invented revisions
    assert finding['routes']['expectation']['upward_revisions'] == []
    pack = company_pack(tmp_path, ready, {'code': 'watch', 'prior': {'business_logic': '研究判断',
                                                                    'next_review': '2026-12-14'}})
    assert pack['business_logic'] == '研究判断' and pack['main_business_original'] == '测试原文'
    assert pack['next_review'] == '2026-12-14'
    valuation = pack['valuation_model']
    assert valuation['range'] == pytest.approx([7.5, 22.5])
    assert valuation['scenarios']['base']['safety_margin'] == pytest.approx(1/3)
    assert valuation['implied'] == pytest.approx(2e7/15)
    assert all(q['question'] and q['use'] and q['source'] for q in pack['questions'])
    assert pack['not_a_recommendation'] and pack['invalidation'] is None
    assert freeze(tmp_path, ready, {}, now=NOW + timedelta(days=1)) == receipt
    history = freeze(tmp_path, ready, {}, now=NOW, reconstructed=True)
    assert history['mode'] == 'reconstruction' and history['path'] != receipt['path']
    result = update(tmp_path, scope, '2026-12-11', data)
    cohort = result['cohorts']['2026-12-11']
    assert cohort['summary']['v1']['20d']['counts'] == {'not_matured': 2}
    assert cohort['summary']['v2']['20d']['price_return'] is None
    assert cohort['rows']['A']['quarter']['status'] == 'not_matured'
    assert cohort['rows']['A']['events'] == []


def test_finance_no_industrial_leverage_or_inventory_cycle():
    row = {'industry': '银行'}
    signal = evaluate(row, sample())
    assert 'cycle' not in signal['routes']
    assert 'capital' in signal['questions']
    assert signal['risk']['status'] == 'unknown'
    assert 'roe' in signal['routes']['repair']
    assert not evaluate({'dived': -80}, {})['routes']


def test_independent_fy3_revision_no_future_year_comparison():
    data = sample()
    data['forecasts'] = [{'fy': 3, 'org_name': 'P', 'fiscal_year': 2028, 'nprofit': 1e5,
                          'change_30d': None, 'change_90d': .03}]
    result = evaluate({}, data)
    channel = result['routes']['expectation']
    assert channel['above_individual_reports'] == []
    assert channel['upward_revisions'][0]['fiscal_year'] == 2028
    data['forecasts'][0]['change_90d'] = None
    data['annual'][0]['end_date'] = '20221231'
    assert set(evaluate({}, data)['routes']) == {'cycle'}


def sessions():
    days = [date(2026, 12, 11) + timedelta(days=i) for i in range(375)]
    days = [d.isoformat() for d in days if d.weekday() < 5]
    return [{'date': d, 'previous': days[i], 'closes': ({'A': 8 if i == 4 else 10 + i}
                                                       if i else {}),
             'indices': {'000300.SH': 100+i, 'a.SI': 50+i}, 'factors': {'A': 1}}
            for i, d in enumerate(days[1:])]


def test_forward_next_available_drawdown_costs_actions_benchmarks_and_sessions():
    rows = sessions()
    def run(**options):
        return observe('A', NOW, rows[-1]['date'], rows, sw='a.SI', **options)

    result = run()
    assert result['missing_before_anchor'] == ['2026-12-14']
    assert result['anchor_date'] == '2026-12-15'
    h = result['horizons']
    assert h['20d']['price_return'] == pytest.approx(31/11 - 1)
    assert h['20d']['index_return']['industry'] == pytest.approx(71/51 - 1)
    assert h['20d']['max_drawdown'] == pytest.approx(8/13 - 1)
    assert h['20d']['net_return'] is None
    assert h['6m']['end'] == '2027-06-15' and h['12m']['end'] == '2027-12-15'
    clear = {'start_date': '2026-12-15', 'end_date': '2027-12-15', 'code': 'A',
             'checked_at': '2027-12-15T18:00:00+08:00', 'listing_status': 'listed',
             'suspension_status': 'none_verified',
             'actions_status': 'none_verified', 'sources': ['a']}
    assert run(clearance=clear)['horizons']['20d']['net_return'] == pytest.approx(31*.999/(11*1.001)-1)
    rows[3]['factors']['A'] = 1.05
    assert run(clearance=clear)['horizons']['20d']['net_return'] is None
    del rows[2]
    assert run()['horizons']['20d']['status'] == 'session_missing'


def test_reentry_and_exit_are_distinct_facts():
    def event(rid, state, episode):
        return ('research', {'request_id': rid, 'recorded_at': NOW.isoformat(), 'code': 'A',
                             'state': state, 'episode_id': episode, 'scope_epoch': 'e'})

    start = ('research-task', {'request_id': 's', 'recorded_at': NOW.isoformat(),
                               'code': 'A', 'action': 'start'})
    rows = _events([start, event('r', 'recommended', 1), event('q', 'recommended', 1),
                    event('x', 'exited', 1), event('w', 'pending', 1), event('n', 'recommended', 2)])
    assert [e['request_id'] for e in rows] == ['s', 'r', 'x', 'n']


def test_session_keeps_missing_index_and_is_reentrant(tmp_path, monkeypatch):
    calls = []
    def api(name, **kw):
        calls.append(name)
        if name == 'sw_daily':
            raise RuntimeError('no permission')
        return [{'ts_code': kw.get('ts_code', 'A'), 'trade_date': '20261214',
                 'adj_factor': 1, 'vol': 3, 'close': 13}]

    monkeypatch.setattr('mt1.value_forward.api', api)
    session = record_session(tmp_path, '2026-12-14', calendar=[{'cal_date': '20261214',
                                                              'pretrade_date': '20261211'}])
    assert session['closes']['A'] == 13 and 'no permission' in session['gaps'][0]
    assert record_session(tmp_path, '2026-12-14') == session
    assert len(calls) == 4


def test_forward_quarter_disclosure_and_fee_scenario_are_separate(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime(2027, 6, 1, tzinfo=tz)

    monkeypatch.setattr('mt1.value_forward.datetime', Clock)
    ready, scope = setup(tmp_path)
    data = sample()
    freeze(tmp_path, ready, {'A': data}, now=NOW)
    rows = sessions()[:80]
    for row in rows:
        atomic_json(tmp_path / 'sessions' / (row['date'] + '.json'), row)
    result = update(tmp_path, scope, rows[21]['date'], {'A': data}, state=tmp_path)
    a = result['cohorts']['2026-12-11']['rows']['A']
    assert a['quarter']['status'] == 'awaiting_disclosure_or_evidence'
    assert a['horizons']['20d']['price_return'] is not None
    assert a['horizons']['20d']['price_return_after_fees'] is None
    assert a['horizons']['20d']['net_return'] is None

    atomic_json(tmp_path / 'forward' / 'issuer-clearances.json',
                {'A': {'start_date': '20261215', 'end_date': rows[-1]['date'],
                       'code': 'A', 'checked_at': '2027-05-01T18:00:00+08:00',
                       'listing_status': 'listed', 'suspension_status': 'none_verified',
                       'actions_status': 'none_verified', 'sources': ['test']}})
    data['periods'].append({'end_date': '20261231', 'ann_date': '20270310', 'n_income': 4.5e6})
    result = update(tmp_path, scope, rows[-1]['date'], {'A': data}, state=tmp_path)
    a = result['cohorts']['2026-12-11']['rows']['A']
    assert a['quarter']['difference'] == 500000
    assert a['horizons']['20d']['net_return'] == pytest.approx(31*.999/(11*1.001)-1)
    assert a['horizons']['20d']['net_return'] == a['horizons']['20d']['price_return_after_fees']
    assert result['cohorts']['2026-12-11']['summary']['v1']['20d']['net_return'] is None


def test_balanced_observation_not_automatic_promotion(tmp_path):
    ready, scope = setup(tmp_path)
    receipt = freeze(tmp_path, ready, {'A': sample()}, now=NOW)
    assert receipt['comparison']['v1'] == ['B']
    assert receipt['comparison']['v2'] == ['A']
    assert receipt['comparison']['overlap'] == []
    assert receipt['comparison']['only_v1'] == ['B']
    assert receipt['comparison']['only_v2'] == ['A']
    pack = company_pack(tmp_path, ready, {'code': 'A'})
    assert pack['forecast_coverage'][2026]['institutions'] == 1
    assert pack['forecast_coverage'][2026]['range'] is None and pack['not_a_recommendation']


def test_peer_prices_are_not_an_official_sw_index_or_a_survivor_sample():
    rows = sessions()
    for i, row in enumerate(rows):
        row['indices'].pop('a.SI')
        row['closes'].update(B=10+i, C=20)
    def measure():
        result = observe('A', NOW.isoformat(), rows[-1]['date'], rows, sw='a.SI', peers=['B','C'])
        return result['horizons']['20d']
    item = measure()
    assert item['index_return']['industry'] is None
    assert item['peer_group']['price_return'] == pytest.approx((31 / 11 - 1) / 2)
    assert item['peer_group']['excess'] == pytest.approx(item['price_return']-item['peer_group']['price_return'])
    del rows[21]['closes']['C']
    item = measure()
    assert item['peer_group']['members'] == 2 and item['peer_group']['paired'] == 1
    assert item['peer_group']['price_return'] is None and item['peer_group']['excess'] is None
