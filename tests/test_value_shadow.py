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


def test_multi_quarter_visibility_period_unit_and_frozen_estimates():
    from mt1.value_forward import _realization

    evidence = {'periods': [
        dict(end_date='20261231', ann_date='20270329', n_income=10, revenue=20, n_cashflow_act=10),
        dict(end_date='20270331', ann_date='20270429', n_income=15, revenue=30, n_cashflow_act=15),
        dict(end_date='20270630', ann_date='20270812', n_income=29, revenue=58, n_cashflow_act=29,
             disclosures={'income': '20270810', 'cashflow': '20270812'}),
    ]}
    estimates = {'fiscal_year': 2026, 'independent': 11}
    early = _realization(NOW, '2027-03-29', evidence, estimates)
    assert early[0]['status'] == 'awaiting_disclosure_or_evidence' and early[0]['difference'] is None
    partial = _realization(NOW, '2027-08-12', evidence, estimates)[2]['metrics']
    assert partial['revenue']['actual'] == 58 and partial['n_cashflow_act']['actual'] is None
    quarters = _realization(NOW, '2027-08-15', evidence, estimates)
    assert [q['period'] for q in quarters] == ['2026-12-31', '2027-03-31', '2027-06-30']
    assert quarters[0]['difference'] == -1
    assert quarters[1]['metrics']['n_income']['gaps'] == ['no_frozen_forecast']
    assert quarters[2]['metrics']['n_cashflow_act']['actual'] == 29
    assert all(m['difference'] is None for q in quarters[1:] for m in q['metrics'].values())

    pred = dict(metric='revenue', end_date='20270331', basis='consolidated_ytd', value=27, unit='CNY')
    for invalid in [dict(unit='USD'), dict(basis='standalone_quarter'), dict(end_date='20271231'),
                    dict(first_seen_at='2026-12-14T00:00:00Z'), dict(frozen_at='2027-05-01T00:00:00Z')]:
        estimates['forecasts'] = [{**pred, **invalid}]
        q = _realization(NOW, '2027-08-15', evidence, estimates)[1]
        assert q['metrics']['revenue']['difference'] is None and q['metrics']['revenue']['gaps']
    estimates['forecasts'] = [pred, dict(pred, metric='n_cashflow_act', value=0)]
    q = _realization(NOW, '2027-08-15', evidence, estimates)[1]
    assert q['metrics']['revenue']['difference'] == 3 and q['metrics']['n_cashflow_act']['difference'] == 15
    assert q['metrics']['n_income']['difference'] is None


def test_new_vintage_freezes_three_metrics_and_keeps_disclosed_quarters():
    from mt1.value_forward import _realization
    from mt1.value_daily import merge_disclosures

    data = sample()
    for period in data['annual'] + data['periods']:
        period['n_cashflow_act'] = period['revenue'] / 2
    estimates = evaluate({}, data)['independent']
    first = dict(end_date='20261231', ann_date='20270301', n_income=5e6, revenue=31e6,
                 disclosures={'income': '20270301'})
    cash = dict(first, revenue=89e6, n_cashflow_act=16e6, ann_date='20270302',
                disclosures={'cashflow': '20270302', 'income': '20270302'})
    old = merge_disclosures({}, dict(asof='2027-03-02', periods=[first], sources=['a']))
    merged = merge_disclosures(old, dict(asof='2027-03-03', periods=[cash], sources=['b']))
    merged = merge_disclosures(merged, dict(asof='2027-05-03', periods=[], sources=['c']))
    annual, q1 = _realization(NOW, '2027-05-03', merged, estimates)
    assert annual['metrics']['revenue']['difference'] == -1e6
    assert annual['metrics']['n_cashflow_act']['difference'] == 0
    assert annual['metrics']['n_income']['difference'] == 1e6
    assert q1['status'] == 'awaiting_disclosure_or_evidence'


@pytest.mark.parametrize('stamp', ['2026-12-30', '2026-12-31', '2027-01-05'])
def test_frozen_fy_crosses_year_until_each_statement_is_disclosed(tmp_path, stamp):
    """A completed fiscal year is not the same thing as a published annual report."""
    ready, scope = setup(tmp_path)
    data = sample()
    for r in data['annual'] + data['periods']:
        r['n_cashflow_act'] = r['revenue'] / 2
    clock = datetime.fromisoformat(stamp + 'T20:30:00+08:00')
    cohort = freeze(tmp_path, ready, {'A': data}, now=clock)
    receipt = Path(cohort['path']) / 'receipt.json'
    original = read(receipt)
    assert len(original['estimates']['A']['forecasts']) == 2
    data['periods'].extend([
        dict(end_date='20261231', ann_date='20270402', n_income=5e6, revenue=34e6, n_cashflow_act=18e6,
             disclosures={'income': '20270329', 'cashflow': '20270402'}),
        dict(end_date='20270331', ann_date='20270429', n_income=3e6, revenue=20e6, n_cashflow_act=2e6)])

    def quarters(asof):
        result = update(tmp_path, scope, asof, {'A': data})
        return result['cohorts']['2026-12-11']['rows']['A']['quarters']

    pending = quarters('2027-01-06')[0]
    assert pending['period'] == '2026-12-31' and pending['status'] == 'awaiting_disclosure_or_evidence'
    assert all(m['difference'] is None for m in quarters('2027-03-29')[0]['metrics'].values())
    income = quarters('2027-04-02')[0]['metrics']
    assert income['revenue']['difference'] == 2e6 and income['n_income']['difference'] == 1e6
    assert income['n_cashflow_act']['actual'] is None and income['n_cashflow_act']['disclosed'] is None
    annual, q1 = quarters('2027-05-05')
    assert annual['metrics']['n_cashflow_act']['difference'] == 2e6
    assert all(m['forecast']['frozen_at'] == clock.isoformat() for m in annual['metrics'].values())
    assert q1['period'] == '2027-03-31' and all(m['difference'] is None for m in q1['metrics'].values())
    assert read(receipt) == original


def test_only_unpublished_metrics_are_eligible_for_the_elapsed_period():
    from mt1.value_forward import _realization

    def forecast(field):
        return dict(end_date='20261231', unit='CNY', basis='consolidated_ytd', metric=field, value=1)

    estimate = {'fiscal_year': 2026, 'independent': 1,
                'forecasts': [forecast('revenue'), forecast('n_cashflow_act')]}
    evidence = {'periods': [dict(end_date='20261231', ann_date='20270405', revenue=2, n_income=2,
                                disclosures={'income': '20270329', 'cashflow': '20270405'}, n_cashflow_act=1)]}
    for date in ('2027-03-29', '2027-03-30'):
        annual = _realization(date+'T22:00:00+08:00', '2027-05-05', evidence, estimate)[0]
        assert annual['period'] == '2026-12-31'
        for field in ('revenue', 'n_income'):
            metric = annual['metrics'][field]
            assert metric['actual'] == 2 and metric['difference'] is metric['frozen_estimate'] is None
            assert 'not_pre_disclosure' in metric['gaps']
        assert annual['metrics']['n_cashflow_act']['difference'] == 0
    after = _realization('2027-04-06T10:00:00+08:00', '2027-05-05', evidence, estimate)
    assert all(q['period'] != '2026-12-31' for q in after)
    assert all(q['period'] != '2026-12-31' for q in _realization(
        '2027-01-05T11:00:00+08:00', '2027-05-05', evidence, {}))


def test_ended_target_keeps_original_clock_and_never_attaches_late_forecasts():
    from mt1.value_forward import _realization
    at = '2027-01-05T12:00:00+08:00'
    original = '2026-12-31T17:00:00+08:00'
    late = '2027-01-05T12:00:01+08:00'
    prediction = dict(end_date='20261231', unit='CNY', basis='consolidated_ytd', frozen_at=original,
                      metric='n_cashflow_act', value=0)
    estimate = {'forecasts': [prediction, dict(prediction, metric='revenue', first_seen_at=late)],
                'fiscal_year': 2026, 'independent': 40, 'frozen_at': late}
    reports = {'periods': [dict(end_date='20261231', ann_date='20270329', n_income=41,
                                revenue=39, n_cashflow_act=3)]}
    q = _realization(at, '2027-05-05', reports, estimate)[0]
    assert q['period'] == '2026-12-31'
    metrics = q['metrics']
    assert metrics['n_cashflow_act']['forecast']['frozen_at'] == original
    assert metrics['n_cashflow_act']['difference'] == 3
    assert all(metrics[k]['difference'] is None for k in ('n_income', 'revenue'))


def test_window_summary_paired_excess_drawdown_and_visibility():
    from mt1.value_forward import CONTRACT, CSI, _summary, interval, _realization
    # A: +20%, peak 150 to 120 (-20%); B: -10%, 100 to 90 (-10%).
    sessions = [dict(date=f'2027-04-0{i}', closes=dict(A=a, B=b, P=p),
                     factors={}, indices={CSI: index})
                for i, (a, b, p, index) in enumerate(
                    [(100,100,100,100), (150,95,100,105), (120,90,100,110)], 1)]
    rows = {}
    for c in ('A', 'B'):
        v = interval(c, None, sessions, CONTRACT, None, peers=['P'])
        q = _realization(NOW, '2027-05-01', {'periods': [
            dict(end_date='20261231', ann_date='20270401', n_income=12,
                 first_seen_by_table={'income': '2027-04-02T12:00:00+08:00' if c == 'A'
                                      else '2027-04-04T12:00:00+08:00'})]},
            dict(fiscal_year=2026, independent=10))
        rows[c] = dict(horizons={'2d': v}, quarters=q, events=[])
    rows['A']['events'] = [dict(stage='exit', at='2027-04-02T10:00:00+08:00')]
    rows['C'] = dict(horizons={'2d': dict(status='not_matured')})
    rows['D'] = dict(horizons={'2d': dict(status='end_price_missing')})
    s = _summary(rows, list(rows), dict(horizons=['2d']))['2d']
    assert s['members'] == 4 and s['exits'] == 1 and s['counts']['not_matured'] == 1
    assert s['net_return'] is None and s['price_return'] is None
    assert s['csi']['n'] == 2 and s['csi']['mean'] == pytest.approx(-.05)
    assert s['peers']['mean'] == pytest.approx(.05)
    assert [s['drawdown'][k] for k in ('worst','median','best')] == pytest.approx([-.2,-.15,-.1])
    assert s['forecasts']['n_income'] == dict(frozen=2, actual=1, pending=0, missing=1, above=1, equal=0, below=0)


def test_original_report_windows_overlap_and_unmatured(tmp_path):
    from mt1.value_forward import report_windows, render_windows
    ready, scope = setup(tmp_path)
    freeze(tmp_path, ready, {'A': sample()}, now=NOW)
    base = tmp_path/'forward/current'
    update(tmp_path, scope, '2026-12-11', {'A': sample()})
    assert not report_windows(base, '2026-12-11')
    atomic_json(base/'2026-12-11/daily.json', {})
    r = report_windows(base, '2026-12-11')
    actual = r['2026-12-11']
    assert actual['multi_route'] == actual['route_unique'] == 1
    assert actual['overlap'] == ['A']
    assert len(actual['table']) == 6
    assert actual['common_origin'] == 'frozen' and 'reconstructed_common' not in actual
    assert all(g['20d']['counts'] == {'not_matured': 1} for g in actual['table'].values())
    text = render_windows(r)
    assert '同池V1' in text and '同池V2' in text and '—(0)' in text
    assert not report_windows(base, '2026-12-10')


@pytest.mark.parametrize('seen,expected', [
    (None, 0), ('2027-04-16T00:01:00+08:00', 0), ('2027-04-15T07:00:01Z', 0),
    ('2027-04-15T07:00:00Z', 1), ('2027-04-14T15:00:00+08:00', 1)])
def test_window_requires_own_statement_witness(seen, expected):
    from mt1.value_forward import _summary
    m = dict(frozen_estimate=10, difference=2, disclosed='2027-04-10', observed_asof=None)
    if seen:
        m['first_seen_at'] = seen
    q = dict(period='2026-12-31', observed_asof='2027-04-11', metrics={'n_income': m})
    row = dict(horizons={'20d': dict(status='observed_raw', end='2027-04-15')}, quarters=[q])
    result = _summary({'A': row}, ['A'], {'horizons': ['20d']})['20d']['forecasts']['n_income']
    assert result['actual'] == result['above'] == expected
    assert result['missing'] == 1 - expected


def test_backfill_retains_statement_clocks_independently():
    from mt1.value_daily import merge_disclosures
    from mt1.value_forward import _summary, _realization
    first = dict(end_date='20261231', ann_date='20270410', n_income=12,
                 disclosures={'income': '20270410'})
    late = dict(first, n_income=90, n_cashflow_act=8,
                disclosures={'income': '20270410', 'cashflow': '20270410'})
    before, after = '2027-04-12T10:00:00+08:00', '2027-04-18T10:00:00+08:00'
    old = merge_disclosures({}, dict(asof='2027-04-11', sources=['i'], periods=[first],
                                     fetched_by_table={'income': before}))
    backfill = dict(asof='2027-04-13', sources=['c'], periods=[late], frozen_at=after)
    evidence = merge_disclosures(old, backfill)
    estimates = dict(independent=10, fiscal_year=2026, forecasts=[
        dict(metric='n_cashflow_act', end_date='20261231', basis='consolidated_ytd', unit='CNY', value=7)])
    qs = _realization(NOW, '2027-04-20', evidence, estimates)
    income = qs[0]['metrics']['n_income']
    cash = qs[0]['metrics']['n_cashflow_act']
    assert (income['actual'], income['observed_asof'], income['first_seen_at']) == (12, '2027-04-11', before)
    assert (cash['observed_asof'], cash['first_seen_at']) == ('2027-04-13', after)
    row = dict(horizons={'20d': dict(status='observed_raw', end='2027-04-15')}, quarters=qs)
    stats = _summary({'A': row}, ['A'], {'horizons': ['20d']})['20d']['forecasts']
    assert stats['n_income']['above'] == stats['n_cashflow_act']['missing'] == 1
    # A late sibling must never lend its clock to an undated historical income record.
    del old['periods'][0]['first_seen_by_table']
    merged = merge_disclosures(old, backfill)
    assert merged['periods'][0]['first_seen_by_table'] == {'cashflow': after}


def test_legacy_common_never_enters_mature_forward_table(tmp_path):
    from mt1.value_forward import report_windows, render_windows
    ready, scope = setup(tmp_path)
    stamp = '2026-12-11'
    data = {'A': sample()}
    cohort = freeze(tmp_path, ready, data, now=NOW)
    folder = Path(cohort['path'])
    cohort.pop('common_comparison')
    atomic_json(folder/'receipt.json', cohort)
    atomic_json(folder/'daily.json', {})
    observed = update(tmp_path, scope, stamp, data)
    vintage = observed['cohorts'][stamp]
    vintage['rows']['A']['horizons']['20d'] = dict(status='observed_raw', end='2027-04-15',
                                                   price_return=.12, price_excess={'csi300': .03})
    # Simulate an older consumer's persisted summary without a statement clock.
    vintage['summary']['repair']['20d'].pop('clock')
    vintage['summary']['common_v1'] = vintage['summary']['repair']
    atomic_json(Path(observed['path']), observed)
    report = report_windows(folder.parent, stamp)
    r = report[stamp]
    assert r['common_origin'] == 'reconstructed'
    assert r['reconstructed_common']['overlap'] == ['A']
    assert 'overlap' not in r and set(r['table']) == set(cohort['routes'])
    assert r['table']['repair']['20d']['csi']['mean'] == .03
    text = render_windows(report)
    assert '同池事后重建' in text and '不计入冻结前瞻' in text
    assert '|同池V1|' not in text and '|同池V2|' not in text
    assert read(folder/'receipt.json') == cohort
