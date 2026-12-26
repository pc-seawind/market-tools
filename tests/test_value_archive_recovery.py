"""Isolated hard-stop probes for the real idle entrypoint; never call a provider."""
from datetime import datetime
from pathlib import Path

import pytest

from mt1 import value_financial_archive as archive
from mt1 import value_inventory as vi
from mt1.data import atomic_json
from mt1.research_work import lock, read
from mt1.value_evidence import _lock
from mt1.value_financial_pool import company_facts
from mt1.value_shadow import freeze
from mt1.value_statement_fields import FIELDS
from test_value_financial_archive import AT, CODE, DAY, cohort as cohort, page


NEXT = '2026-01-06'


def rollover(root, base, ready, asof=NEXT):
    with lock(base / 'acquisition', blocking=False):
        vi.recover(base, asof)
        key = asof.replace('-', '')
        freeze(root, dict(ready, price_asof=key), {}, now=datetime.fromisoformat(asof + 'T17:00:00+08:00'))
        atomic_json(base / asof / 'daily.json', dict(observation='tracking', provider_errors={}))
        atomic_json(base / asof / 'selection.json', dict(groups={}))
        page(root / 'evidence/raw' / asof / 'market.json', 'daily_basic',
             dict(fields='ts_code,trade_date,total_share', trade_date=key))


@pytest.mark.parametrize('supplement', [False, True])
@pytest.mark.parametrize('more', [True, False])
def test_cross_day_pending(cohort, monkeypatch, supplement, more):
    root, base, side, ready = cohort
    if supplement:
        atomic_json(side.parent / 'receipt.json', {'summary': {'recorded_at': DAY}, 'remaining': []})
        side = base / 'supplement' / DAY / 'financial'
    calls = []

    def fetch(path, api, **kw):
        with lock(base / 'acquisition', blocking=False):
            calls.append((api, kw.get('offset', 0)))
        if len(calls) == 1:
            page(path, api, kw, more=more)
            raise KeyboardInterrupt
        return page(path, api, kw, seen='2026-01-06T19:00:00+08:00')

    monkeypatch.setattr(vi, 'fetch', fetch)
    with pytest.raises(KeyboardInterrupt):
        vi.idle(root, 'pool', DAY, supplement=supplement)
    old = read(side / 'progress.json')
    raw = old['pending']['path']
    rollover(root, base, ready)
    result = vi.idle(root, 'pool', NEXT)['financial']
    offsets = [offset for api, offset in calls if api == 'income']
    print('supplement', supplement, 'more', more, 'income offsets', offsets,
          'charged', old['total_calls'], result['total_calls'])
    assert offsets == ([0, 1] if more else [0])
    group = read(Path(result['catalog']))['issuers'][CODE]['income'][-1]
    assert group['paths'][0] == raw and read(Path(raw))['fetched_at'] == AT
    assert len(group['paths']) == group['count'] == (2 if more else 1)
    assert not group['more']
    assert old['total_calls'] == 1 and result['total_calls'] == len(calls) - 1
    recovered = read(side / 'progress.json')
    assert 'pending' not in recovered and recovered['total_calls'] == 1
    assert recovered['cursor'] == (0 if more else 1)


@pytest.mark.parametrize('next_day', [False, True])
@pytest.mark.parametrize('event', [False, True])
@pytest.mark.parametrize('more', [False, True])
def test_catalog_ahead_of_cursor(cohort, monkeypatch, next_day, event, more):
    root, base, side, ready = cohort
    day, tomorrow = DAY, NEXT
    calls = []

    def get(path, api, **kw):
        calls.append((api, kw.get('imp_ann_date'), kw.get('offset', 0)))
        return page(path, api, kw, more=more and len(calls) == 1 and ('imp_ann_date' in kw or not event))

    monkeypatch.setattr(vi, 'fetch', get)
    if event:
        vi.idle(root, 'pool', DAY)
        calls.clear()
        day, tomorrow = NEXT, '2026-01-07'
        rollover(root, base, ready, day)
        side = base / 'idle' / day / 'financial'

    def stop(path, data):
        atomic_json(path, data)
        if path.name == 'catalog.json' and calls:
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(archive, 'atomic_json', stop)
        with pytest.raises(KeyboardInterrupt):
            vi.idle(root, 'pool', day)
    saved = read(side / 'progress.json')['pending']['path']
    if next_day:
        rollover(root, base, ready, tomorrow)
    result = vi.idle(root, 'pool', tomorrow if next_day else day)['financial']
    book = read(Path(result['catalog']))
    if event:
        target = 'dividend', '20260105'
        group = book['events'][DAY][0]
    else:
        target = 'income', None
        group = book['issuers'][CODE]['income'][-1]
    assert [c[-1] for c in calls if c[:2] == target] == ([0, 1] if more else [0])
    assert group['paths'][0] == saved and len(group['paths']) == group['count'] == 1 + int(more)
    assert not group['more']
    progress = read(side / 'progress.json')
    assert 'pending' not in progress
    completed = result if more and next_day else progress
    assert ([DAY, 'events'] if event else [CODE, 'income']) in completed['completed']


def test_new_disclosure_never_inherits_old_page_or_offset(cohort, monkeypatch):
    root, base, side, ready = cohort

    def stop(path, api, **kw):
        page(path, api, kw, more=True)
        raise KeyboardInterrupt

    monkeypatch.setattr(vi, 'fetch', stop)
    with pytest.raises(KeyboardInterrupt):
        vi.idle(root, 'pool', DAY)
    checkpoint = read(side / 'progress.json')['pending']
    rollover(root, base, ready)
    revised = root / 'evidence/raw' / NEXT / f'income-{CODE}.json'
    doc = page(revised, 'income', dict(ts_code=CODE, fields=','.join(FIELDS['income'])))
    doc['rows'][0].update(ann_date='20260105', f_ann_date='20260105', revenue=77)
    atomic_json(revised, doc)
    items = read(base / 'inventory.json')
    items[CODE]['statement_pages'].append(str(revised))
    atomic_json(base / 'inventory.json', items)

    def get(path, api, **kw):
        assert api != 'income'
        return page(path, api, kw)

    monkeypatch.setattr(vi, 'fetch', get)
    result = vi.idle(root, 'pool', NEXT)['financial']
    old, added, new = read(Path(result['catalog']))['issuers'][CODE]['income']
    assert added['paths'] == [checkpoint['path']] and added['base_path'] == old['paths'][0] and added['more']
    assert new['paths'] == [str(revised)] and not new['more'] and new['base_path'] is None
    facts = company_facts(root, dict(ready, price_asof=NEXT), CODE, datetime.fromisoformat(AT))
    current = facts['periods'][0]['tables']['income']
    assert current['actual'] == '20260105' and current['values']['revenue'] == 77
    assert not current['conflicts'] and not facts['flags']['paginated']


@pytest.mark.parametrize('written', [True, False])
def test_main_does_not_wait_and_replay_costs_no_quota(cohort, monkeypatch, written):
    root, base, side, ready = cohort

    def stop(path, api, **kw):
        # Simulate main process ownership transfer while an old fetch is in flight.
        rollover(root, base, ready)
        if written:
            page(path, api, kw, more=True)
        raise KeyboardInterrupt

    monkeypatch.setattr(vi, 'fetch', stop)
    with pytest.raises(KeyboardInterrupt):
        vi.idle(root, 'pool', DAY)
    raw = read(side / 'progress.json')['pending']['path']
    assert vi.idle(root, 'pool', DAY)['reason'] == 'busy'
    with _lock(base / 'idle-owner'):
        assert vi.idle(root, 'pool', NEXT)['reason'] == 'busy'
    with lock(base / 'acquisition'):
        assert vi.idle(root, 'pool', NEXT)['reason'] == 'busy'
    assert 'pending' in read(side / 'progress.json')
    atomic_json(base / 'idle' / NEXT / 'progress.json', dict(calls={'old': 150}, elapsed=80, errors={}))
    result = vi.idle(root, 'pool', NEXT)['financial']
    assert result['reason'] == 'budget' and result['total_calls'] == 150
    group = read(Path(result['catalog']))['issuers'][CODE]['income'][-1]
    assert (raw in group['paths']) == written

    def get(path, api, **kw):
        if api == 'income':
            assert kw.get('offset', 0) == int(written)
        return page(path, api, kw)

    tomorrow = '2026-01-07'
    rollover(root, base, ready, tomorrow)
    monkeypatch.setattr(vi, 'fetch', get)
    result = vi.idle(root, 'pool', tomorrow)['financial']
    assert [CODE, 'income'] in result['completed']


@pytest.mark.parametrize('written', [True, False])
def test_pending_market_uses_original_date(cohort, monkeypatch, written):
    root, base, side, ready = cohort
    page(root / 'evidence/raw' / DAY / 'market.json', 'daily_basic', dict(fields='ts_code,trade_date'))
    market_calls = []

    def get(path, api, **kw):
        if api == 'daily_basic':
            market_calls.append((kw['trade_date'], kw.get('offset', 0)))
            if len(market_calls) == 1:
                if written:
                    page(path, api, kw, more=True)
                raise KeyboardInterrupt
        return page(path, api, kw)

    monkeypatch.setattr(vi, 'fetch', get)
    with pytest.raises(KeyboardInterrupt):
        vi.idle(root, 'pool', DAY)
    rollover(root, base, ready)
    result = vi.idle(root, 'pool', NEXT)['financial']
    assert market_calls == [('20260105', 0), ('20260105', int(written))]
    book = read(Path(result['catalog']))
    assert not book['market_pending'] and len(book['market'][DAY][-1]['paths']) == 1 + int(written)


def test_empty_unfinished_event_page_is_not_success(cohort, monkeypatch):
    root, base, side, ready = cohort
    calls = []

    def get(path, api, **kw):
        doc = page(path, api, kw)
        if kw.get('imp_ann_date') == '20260105':
            calls.append(path)
            if len(calls) == 1:
                atomic_json(path, dict(doc, has_more=True, rows=[]))
                raise KeyboardInterrupt
            # The initial event group only existed in the killed process.
            book = read(root / 'financial/pool/catalog.json')
            assert DAY not in book['events']
            assert book['errors'][DAY][0]['path'] == str(calls[0])
        return doc

    monkeypatch.setattr(vi, 'fetch', get)
    vi.idle(root, 'pool', DAY)
    rollover(root, base, ready)
    with pytest.raises(KeyboardInterrupt):
        vi.idle(root, 'pool', NEXT)
    rollover(root, base, ready, '2026-01-07')
    result = vi.idle(root, 'pool', '2026-01-07')['financial']
    book = read(Path(result['catalog']))
    assert book['errors'][DAY][0]['error'] == '空的未完分页'
    assert book['errors'][DAY][0]['fetched_at'] == AT
    assert book['events'][DAY][0]['paths'] == [str(calls[1])]
    assert len(book['issuers'][CODE]['dividend']) == 1
