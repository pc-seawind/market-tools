"""Synthetic fixtures: no provider calls, real assignments or publication."""
from datetime import datetime, timedelta

import pytest

from mt1 import research_observations as obs
from mt1.daily_tracking import kdj
from mt1.research_pool import episodes_from_events
from mt1.research_tasks import fold, queue


CODE = '999999.SZ'


def event(key, state, day=1, hour=18, **fields):
    stamp = f'2026-12-{day:02}T{hour:02}:00:00+08:00'
    return {'scope_epoch': 'test', 'request_id': key, 'episode_id': 'episode',
            'code': CODE, 'state': state, 'recorded_at': stamp, 'reviewed_at': stamp,
            'version': day, 'next_review': '2026-12-14T18:00:00+08:00', **fields}


def pool(*events):
    return {'scope_epoch': 'test', 'events': list(events), 'episodes': episodes_from_events(events),
            'tasks': {'rows': []}, 'rows': [events[-1]], 'performance': {},
            'recommendation_watchlist': [events[-1]] if events[-1]['state'] == 'recommended' else []}


def session(day, price):
    return {'date': f'2026-12-{day:02}', 'previous': f'2026-12-{day-1:02}',
            'closes': {CODE: price} if price else {}, 'factors': {CODE: 1},
            'indices': {'000300.SH': 100 + day}, 'sources': ['synthetic']}


def test_immutable_import_delayed_quote_reentry_and_withdrawal(tmp_path):
    path = tmp_path / 'scope'
    first = event('r1', 'recommended', valuation='原文价 9 元')
    data = pool(first, event('m', 'recommended', 2), event('withdraw', 'pending', 3, 1),
                event('r2', 'recommended', 4), event('exit', 'exited', 7),
                event('r3', 'recommended', 8, episode_id='another'))
    refs = {'r1': {'price': 9, 'field': 'valuation', 'quote': '原文价 9 元'}}
    sessions = [session(i, i if i != 5 else None) for i in range(1, 11)]
    assert obs.append(path, data, sessions, {'rows': []}, references=refs, reconstructed=True)['inserted'] == 15
    assert obs.append(path, data, [session(2, 999)], {'rows': []})['inserted'] == 0
    obs.project(data, path)
    a, pulled, b, post, c = data['value_observations']
    assert (a['event_id'], a['stop_event_id']) == ('r1', 'withdraw')
    assert a['original_reference_price'] == 9 and a['anchor_close'] == 2 and a['reconstructed']
    assert a['completed_intervals'] == 0 and a['horizons']['20d']['status'] == 'closed_before_horizon'
    assert pulled['kind'] == 'post_withdrawal' and pulled['anchor_date'] == '2026-12-04'
    assert b['anchor_close'] == 6 and b['missing_before_anchor'] == ['2026-12-05']
    assert post['kind'] == 'post_exit' and post['anchor_close'] == 8
    assert c['episode_id'] == 'another' and c['anchor_close'] == 9
    assert c['latest']['net_return'] is None and c['horizons']['20d']['status'] == 'not_matured'
    assert c['latest']['index_return']['csi300'] == pytest.approx(110/109 - 1)
    assert data['recommendation_watchlist'][0]['observation']['event_id'] == 'r3'
    assert data['episodes'][0]['exit']['request_id'] == 'exit'
    assert 'performance_contract' not in first


def test_preclose_withdrawal_never_admits_a_postwithdrawal_price(tmp_path):
    data = pool(event('r1', 'recommended'), event('pull', 'pending', 2, hour=1))
    obs.append(tmp_path/'s', data, [session(2, 3), session(3, 4)], {'rows': []})
    obs.project(data, tmp_path/'s')
    original, counterfactual = data['value_observations']
    assert original['anchor_date'] is None
    assert not data['recommendation_watchlist'] and not data['value_tracking']['exited']
    assert counterfactual['anchor_close'] == 4 and counterfactual['kind'] == 'post_withdrawal'


def test_missing_session_not_an_implied_anchor_or_return(tmp_path):
    data = pool(event('r1', 'recommended'))
    obs.append(tmp_path/'s', data, [session(3, 100)], {'rows': []})
    obs.project(data, tmp_path/'s')
    row = data['value_observations'][0]
    assert row['missing_session'] == '2026-12-02' and row['latest'] is None
    assert row['anchor_date'] is None and row['horizons']['20d']['status'] == 'session_missing'


def test_daily_append_without_sidecar_and_exact_event_association(tmp_path):
    data = pool(event('r', 'recommended', reference_price=10.5))
    result = {'research_pool': data, 'markets': {'CN': {'allowed': True, 'expected_date': '2026-12-02',
              'calendar_input': {'days': [{'date': '2026-12-01', 'is_open': True}]}}},
              'inputs': {CODE: {'provider_parsed_bars': [{'vol': 1}]}},
              'rows': [{'code': CODE, 'market': 'CN', 'quote_date': '2026-12-02',
                        'close': 11, 'status': 'ok', 'holding_status': 'not_held'}]}
    obs.attach_daily(tmp_path/'scope', result, tmp_path/'out', tmp_path)
    row = result['rows'][0]
    assert row['observation']['event_id'] == 'r' and row['observation']['anchor_close'] == 11
    assert row['original_reference_price'] == 10.5 and row['original_recommendation_date'] == '2026-12-01'
    assert result['research_performance']['value_observations'][0]['latest']['net_return'] is None
    assert row['review_due'] == '2026-12-14T18:00:00+08:00'
    obs.attach_daily(tmp_path/'scope', result, tmp_path/'out', tmp_path)
    assert result['value_registration']['inserted'] == 0


def test_clock_reopens_named_reviews_without_rolling_pending_check():
    due = '2026-12-14T18:00:00+08:00'
    entries = [('research', event('a', 'pending', 1, next_review=None, check_at=due)),
               ('research', event('b', 'pending', 5, next_review=None, check_at='2026-12-25T01:00:00+08:00')),
               ('research', event('w', 'watch', 6, code='W')),
               ('research', event('r', 'recommended', 7, code='R'))]
    now = datetime.fromisoformat(due)
    before, _ = fold(entries, now - timedelta(seconds=1))
    assert not before[CODE]['overdue'] and before['R']['status'] == 'completed'
    after, _ = fold(entries, now)
    assert after[CODE]['original_due'] == after[CODE]['due'] == due and after[CODE]['overdue']
    assert after[CODE]['check_at'].startswith('2026-12-25')
    rows = queue({'holdings': {}, 'research_pool': {'tasks': {'rows': list(after.values())}}})
    assert [r['code'] for r in rows] == ['R', 'W', CODE]
    assert rows[0]['review_event_id'] == 'r' and rows[0]['expected_version'] == 7


def test_kdj_uses_first_complete_nine_and_actual_series():
    bars = [{'high': 20, 'low': 10, 'close': 20, 'series': 'day'}] * 9
    result = kdj(bars, 'HK')
    assert result['kdj']['K'] == pytest.approx(200 / 3)
    assert result['kdj']['D'] == pytest.approx((100+200/3)/3)
    assert 'day' in result['kdj_basis'] and 'qfqday' not in result['kdj_basis']
    assert '不复权' in kdj(bars, 'CN')['kdj_basis']
    assert kdj(bars[:8], 'CN')['kdj_status'] == 'insufficient_history'
    assert kdj([dict(bars[0], low=20)] * 9, 'CN')['kdj_status'] == 'zero_range'
    assert kdj(bars + [{}], 'CN')['kdj'] is None


def test_report_materials_and_single_morning_table(tmp_path, monkeypatch):
    from mt1.action_integration import value_material
    from mt1.action_report import report_sections
    import json
    path = tmp_path / 'scope'
    path.write_text(json.dumps({'scope_epoch': 'synthetic', 'reset_at': '2025-01-01T00:00:00Z',
                                 'active_candidates': [], 'confirmed_holdings': []}))
    monkeypatch.setenv('MT1_TRACKING_SCOPE', str(path))
    material = value_material(tmp_path)
    assert 'watch' in material and (tmp_path / 'research-performance.md').is_file()
    company = tmp_path / 'company'
    company.write_text(json.dumps([{'code':CODE, 'name':'公司', 'direction':'待判断', 'basis':'—'}]))
    material['recommendation_watchlist'] = [dict(code=CODE, name='公司', state='recommended',
        next_review='2026-12-14T18:00:00+08:00',review_overdue=True)]
    material['watch'] = [dict(code='999998.SZ', name='观察', state='watch',
        next_review='2026-12-14T18:30:00+08:00',review_overdue=False)]
    section = tmp_path / 'market'
    section.write_text('市场')
    text = report_sections(section, section, company, morning=True, tracking=material)
    assert text.count(CODE) == 1 and text.count('|---') == 3
    assert '12/14 18:00 复核（已到期）' in text and '研究观察' in text
    assert '价值研究复核' in report_sections(section, section, section, tracking=material)
