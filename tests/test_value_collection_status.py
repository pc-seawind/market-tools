"""Exercise date-wide and issuer acquisition status in the original local readers."""
from datetime import datetime
from pathlib import Path

import pytest

from mt1 import value_daily, value_financial_archive as archive, value_financial_pool as pool
from mt1 import value_inventory as vi
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_financial_report import material, replay
from mt1.value_shadow import company_pack
from test_value_archive_recovery import rollover
from test_value_financial_archive import CODE, DAY, cohort as cohort, page


@pytest.mark.parametrize('fail_scope', ['events', 'issuer'])
def test_live_failure_then_recovery_in_original_readers(cohort, monkeypatch, fail_scope):
    root, base, _, ready = cohort
    scope = root / 'scope.json'
    atomic_json(scope, dict(scope_epoch='pool', reset_at='2026-01-01T00:00:00Z',
                            active_candidates=[], confirmed_holdings=[]))
    monkeypatch.setenv('MT1_TRACKING_SCOPE', str(scope))
    monkeypatch.setattr(value_daily, 'ROOT', root)
    error = 'error-' + fail_scope

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.fromisoformat(day + 'T19:00:00+08:00').astimezone(tz)

    monkeypatch.setattr(archive, 'datetime', Clock)
    monkeypatch.setattr(pool, 'datetime', Clock)

    def fetch(path, api, **params):
        if api == 'dividend':
            if fail_scope == 'events' and day == '2026-01-06' and params.get('imp_ann_date') == '20260105':
                raise RuntimeError(error)
            if fail_scope == 'issuer' and day == DAY and params.get('ts_code') == CODE:
                raise RuntimeError(error)
        # Same endpoint, different scope. An implementation-day row precedes
        # the per-issuer retry and cannot heal it.
        seen = day + ('T18:10:00+08:00' if 'imp_ann_date' in params else 'T18:30:00+08:00')
        return page(path, api, params, seen=seen)

    monkeypatch.setattr(vi, 'fetch', fetch)
    reports = {}
    for day in [DAY, '2026-01-06', '2026-01-07']:
        if day != DAY:
            rollover(root, base, ready, day)
        info = vi.idle(root, 'pool', day)
        dest = root.parent / f'{root.name}-{day}'
        receipt = replay(dest, [CODE])
        assert receipt['not_published']
        result = material(root, 'pool')
        pack, = read(dest / 'company-packs.json')
        frozen, = read(dest / 'company-packs-frozen.json')
        assert result['text'] in (dest / 'original-report.md').read_text()
        reports[day] = result, pack['financial_facts'], frozen['financial_facts']
        print(day, 'errors', len(info['financial']['errors']),
              'company_failed', pack['financial_facts']['flags']['failed'],
              'report', ' '.join(s for s in result['text'].splitlines()
                                 if '增补后：' in s or '请求：' in s))
    failed_day, resolved_day = ((DAY, '2026-01-06') if fail_scope == 'issuer'
                                else ('2026-01-06', '2026-01-07'))
    failure, stock, before = reports[failed_day]
    recovery, after, during = reports[resolved_day]
    assert error in failure['text']
    assert error not in recovery['text']
    assert error not in str(before)
    stream = 'sections' if fail_scope == 'events' else 'collection'
    assert not failure[stream]['before']['history']
    assert failure[stream]['after'] == recovery[stream]['before']
    incident, = failure[stream]['after']['failed']
    assert incident['recovered_at'] is None
    assert incident['key'] == (DAY if fail_scope == 'events' else CODE)
    closed, = recovery[stream]['after']['history']
    assert closed['failed_at'] == incident['failed_at'] and closed['recovered_at'].startswith(resolved_day)
    assert read(Path(closed['recovered_path']))['fetched_at'] == closed['recovered_at']
    assert not after['flags']['failed'] and not after['flags']['paginated']
    assert recovery['pool']['after']['failed'] == 0
    assert '已恢复 1' in recovery['text']
    if fail_scope == 'issuer':
        assert stock['flags']['failed'] and during['flags']['failed']
        assert any(error in s for s in stock['gaps'])
        assert not any(error in s for s in after['gaps'])
        assert any(s.get('error') == error for s in after['sources'])
        assert failure['pool']['after']['failed'] == 1
        item = dict(code=CODE, selection=dict(cohort=str(base / resolved_day), status='uncovered'))
        pack = company_pack(root, dict(ready, price_asof='20260106'), item,
                            research_at=datetime.fromisoformat('2026-01-06T18:20:00+08:00'))
        assert pack['financial_facts']['flags']['failed']
    else:
        assert not stock['flags']['failed'] and not during['flags']['failed']
        assert failure['pool']['after']['failed'] == 0
        assert '实施日' in failure['text'] and DAY in failure['text']
        assert error in str(stock['sections']) and error in str(during['sections'])
        assert not any(error in s for s in stock['gaps'])
    # Old packs and the original report remain reproducible after recovery.
    for day, (audit, saved, frozen) in reports.items():
        item = dict(code=CODE, selection=dict(cohort=str(base / day), status='uncovered'))
        for clock, expected in [('frozen_at', frozen), ('at', saved)]:
            pack = company_pack(root, dict(ready, price_asof=day.replace('-', '')), item,
                                research_at=datetime.fromisoformat(audit[clock]))
            assert pack['financial_facts'] == expected
        assert read(Path(audit['path']) / 'summary.json')['pool'] == audit['pool']


def test_market_and_event_pages_are_not_issuer_tasks(cohort, monkeypatch):
    root, base, _, ready = cohort
    page(root / 'evidence/raw' / DAY / 'market.json', 'daily_basic',
         dict(fields='ts_code,trade_date', trade_date='20260105'), seen=DAY + 'T16:00:00+08:00')

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return cls.fromisoformat(day + 'T20:00:00+08:00').astimezone(tz)

    monkeypatch.setattr(archive, 'datetime', Clock)
    monkeypatch.setattr(pool, 'datetime', Clock)

    def fetch(path, api, **params):
        key = params.get('imp_ann_date') or params.get('trade_date')
        seen = day + 'T18:00:00+08:00'
        if key == '20260105':
            if 'offset' not in params:
                return page(path, api, params, more=True, seen=seen)
            assert params['offset'] == 1
            if (api, day) in [('daily_basic', DAY), ('dividend', '2026-01-06')]:
                raise RuntimeError('interrupted-' + api)
        return page(path, api, params, seen=seen)

    monkeypatch.setattr(vi, 'fetch', fetch)
    reports = {}
    for day, endpoint in [(DAY, 'daily_basic'), ('2026-01-06', 'dividend'), ('2026-01-07', None)]:
        if day != DAY:
            rollover(root, base, ready, day)
        vi.idle(root, 'pool', day)
        audit = material(root, 'pool')
        reports[day] = audit['sections']
        assert audit['pool']['after']['failed'] == audit['pool']['after']['paginated'] == 0
        current = audit['sections']['after']
        facts = pool.company_facts(root, dict(ready, price_asof=day), CODE, datetime.fromisoformat(audit['at']))
        assert facts['sections'] == current
        if endpoint:
            for k in ('failed', 'paginated'):
                assert [(s['api'], s['key']) for s in current[k]] == [(endpoint, DAY)]
            assert '截面请求：未恢复 1，分页未完 1' in audit['text']
            assert f'interrupted-{endpoint}' in audit['text']
        else:
            assert not current['failed'] and not current['paginated']
            assert '已恢复 2 次' in audit['text']
            assert 'interrupted-' not in audit['text']
    # Both streams used key 01/05, including the implementation-date query.
    # After the last page closes, historical reports must still show the old cursor.
    book = read(root / 'financial/pool/catalog.json')
    for day, snapshots in reports.items():
        assert pool.section_status(book, day, day + 'T20:00:00+08:00') == snapshots['after']
        prior = pool.section_status(book, day, read(base / day / 'receipt.json')['frozen_at'])
        assert prior == snapshots['before']
    assert [s['recovered_at'] for s in current['history']] == [
        '2026-01-06T18:00:00+08:00', '2026-01-07T18:00:00+08:00']


def test_distinct_dates_empty_response_and_repeated_failures():
    def failure(h):
        return dict(api='dividend', path=f'{h}.json', fetched_at=f'2026-01-08T{h}:00:00+08:00',
                    error=f'failure-{h}', has_more=False)

    # Two failed attempts are one outstanding request. An unrelated empty
    # response and a partial response on the same day cannot clear it.
    book = dict(market={}, issuers={}, errors={DAY: [failure(10), failure(11)]}, events={})
    at = '2026-01-08T15:00:00+08:00'
    status = pool.section_status(book, '2026-01-08', at)
    assert len(status['failed']) == 1 and len(status['history']) == 2
    group = dict(seen='2026-01-08T12:00:00+08:00', paths=['complete'], missing=[], more=False, count=0)
    book['events'] = {'2026-01-06': [group], DAY: [dict(group, more=True, paths=['partial'])]}
    status = pool.section_status(book, '2026-01-08', at)
    assert len(status['failed']) == len(status['paginated']) == 1
    book['events'][DAY] = [group]
    status = pool.section_status(book, '2026-01-08', at)
    assert not status['failed'] and not status['paginated']
    assert [event['recovered_at'] for event in status['history']] == [group['seen']] * 2
