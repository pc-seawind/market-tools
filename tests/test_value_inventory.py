from datetime import datetime, timezone
from pathlib import Path

import pytest

from mt1 import value_daily as daily, value_evidence as ve, value_forward as vf
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_business import cycle_drivers
from mt1.value_inventory import inventory, idle


def test_daily_reuses_unselected_and_recovers_by_table(tmp_path, monkeypatch):
    scope = tmp_path / 'scope.json'
    atomic_json(scope, dict(scope_epoch='pool', reset_at='2025-01-01T00:00:00Z',
                            active_candidates=[], confirmed_holdings=[]))
    base = tmp_path / 'forward/pool'
    monkeypatch.setattr(vf, 'record_session', lambda *a, **k: {'gaps': []})
    monkeypatch.setattr(vf, 'update', lambda *a, **k: {'path': 'isolated'})
    monkeypatch.setattr(ve, 'seller_codes', lambda *a: [])
    monkeypatch.setattr(ve.seller, 'estimates', lambda *a: [])
    monkeypatch.setattr(ve, '_sync_seller', lambda *a: dict(errors=[], gaps=[]))
    calls = []
    sessions = []
    original = ve.collect
    monkeypatch.setattr(ve, 'collect', lambda *a, **k: original(*a, raw=raw, **k))

    def raw(path, api, **params):
        code = params['ts_code']
        calls.append((code, api))
        if api == 'daily_basic':
            rows = [dict(trade_date='20251231', pb=2)]
        elif code == 'A' and api == 'income' and len(sessions) == 5:
            raise RuntimeError('income outage')
        else:
            rows = [dict(dict.fromkeys(ve.FINANCE[api], len(sessions)), ann_date='20251001',
                         end_date='20250930')]
        doc = dict(rows=rows, has_more=False)
        atomic_json(path, doc)
        return doc

    def run(n, price, *, remove=False, disclosed=False):
        asof = f'2026-01-0{n}'
        key = asof.replace('-', '')
        sessions.append(key)
        active = [f'P{i}' for i in range(12)] + ([] if remove else ['A'])
        sweep = tmp_path / 'sweeps' / asof
        atomic_json(sweep / 'stock_basic.json', [dict(ts_code=c) for c in active])
        batch = sweep / 'batch.json'
        atomic_json(batch, [dict(code=c, industry='设备') for c in active])
        prices = {c: dict(trade_date=key, total_mv=100, close=price, pb=price if c == 'A' else n)
                  for c in active if c != 'A' or price is not None}
        members = {c: dict(l3_code='S', name=c) for c in prices}
        monkeypatch.setattr(ve, 'market_inputs', lambda *a: (prices, sessions, members, {}))
        result = dict(asof=asof, calendar=[], sweep=dict(actual_disclosure_codes=['A'] if disclosed else []),
                      scan=dict(scope_epoch='pool', price_asof=key, batch=str(batch), source=str(sweep)))
        calls.clear()
        out = daily.shadow(result, tmp_path, scope, root=tmp_path)
        path = Path(out['cohort'])
        return read(path / 'evidence.json').get('A'), read(path / 'coverage.json'), read(path / 'selection.json')

    old, _, selection = run(1, 1)
    assert 'A' in selection['codes'] and old['history']['3y']['pb']['pct'] == 0
    row, report, selection = run(2, 4)
    assert selection['reuse'] == ['A'] and 'A' not in selection['codes'] and not calls
    assert row['history']['3y']['pb']['pct'] == 1 and row['current']['close'] == 4
    assert row['sw']['peers']['pb']['median'] == 2 and 'A' not in row['sw']['peer_codes']
    assert 'A' in report['common_codes']
    row, report, _ = run(3, None)
    assert not row['current'] and 'A' not in report['common_codes']
    row, report, _ = run(4, 3, remove=True, disclosed=True)
    assert row is None and 'A' not in report['status'] and inventory(base)['A']['refresh']
    row, report, _ = run(5, 1)
    assert report['status']['A'] == 'provider_error' and row['errors'] == ['income outage']
    assert row['periods'][0]['roic'] == 5
    row, report, _ = run(6, 1)
    assert calls == [('A', 'income')] and 'A' in report['common_codes']
    assert row['periods'][0]['revenue'] == 6 and row['periods'][0]['roic'] == 5
    assert read(base / '2026-01-01/evidence.json')['A'] == old
    with pytest.raises(ValueError, match='最新'):
        idle(tmp_path, 'pool', '2026-01-01')


def test_cycle_facts_are_visible_only_after_publication_and_registration(tmp_path):
    row = dict(period='FY', source_date='2026-03-31', registered_at='2026-12-13T00:00:00Z',
               sales=11, cost=5, volume=2)
    atomic_json(tmp_path / 'drivers/pool/A.json', [row])
    before = datetime(2026, 12, 12, tzinfo=timezone.utc)
    after = datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert not cycle_drivers(tmp_path, 'pool', 'A', '2026-12-11', before)
    assert not cycle_drivers(tmp_path, 'pool', 'A', '2026-03-31', after)
    assert cycle_drivers(tmp_path, 'pool', 'A', '2026-12-14', after)[0]['gross_per_tonne'] == 3


def test_late_cashflow_is_not_a_success_and_only_missing_table_reopens(tmp_path):
    from datetime import date
    atomic_json(tmp_path / 'financial-A.json', [dict(ann_date='20261001', end_date='20260930')])
    calls = []

    def raw(path, api, **params):
        calls.append(api)
        period = '20260630' if api == 'cashflow' and calls.count(api) == 1 else '20260930'
        doc = dict(rows=[dict(end_date=period, ann_date='20261001')], has_more=False)
        atomic_json(path, doc)
        return doc

    _, first = ve.financial_inputs(tmp_path/'first', 'A', date(2026, 10, 2), tmp_path, {}, raw, [], [], [])
    assert first['missing'] == ['cashflow'] and 'cashflow' not in first['statements']
    _, second = ve.financial_inputs(tmp_path/'next', 'A', date(2026, 10, 3), tmp_path, first, raw, [], [], [])
    assert calls == [*ve.FINANCE, 'cashflow'] and not second['missing']


def test_idle_registration_never_changes_today_or_consumes_next_fifo(tmp_path, monkeypatch):
    from mt1 import value_inventory as vi
    from mt1.value_shadow import freeze
    batch = tmp_path / 'batch.json'
    atomic_json(batch, [dict(code=str(i), industry='行业') for i in range(60)])
    ready = dict(scope_epoch='pool', price_asof='20261211', batch=str(batch), source=str(tmp_path))
    cohort = freeze(tmp_path, ready, {})
    path = Path(cohort['path'])
    atomic_json(path/'selection.json', dict(groups={}, codes=[]))
    atomic_json(path/'daily.json', dict(asof=path.name))

    def collect(root, asof, codes, *, output, **kw):
        rows = {c: dict(asof=asof, errors=[], gaps=['估值'], frozen_at='2026-12-13T05:00:00+08:00')
                for c in codes}
        for c, row in rows.items():
            atomic_json(output/(c+'.json'), row)
        return rows

    monkeypatch.setattr(vi, 'collect', collect)
    receipt = idle(tmp_path, 'pool', path.name)
    monkeypatch.setattr(vi, 'collect', lambda *a, **kw: pytest.fail('重复调用'))
    assert receipt == idle(tmp_path, 'pool', path.name)
    s = receipt['summary']
    assert s['registered'] == s['remaining'] == 30 and s['eligible'] == 0
    assert s['denominator']['uncovered'] == 60 and s['origins']['idle']['uncovered'] == 30
    assert read(path/'receipt.json') == cohort and not read(path/'evidence.json')
    assert len(inventory(path.parent)) == 30
