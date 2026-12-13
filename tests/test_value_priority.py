from concurrent.futures import ThreadPoolExecutor

import pytest

from mt1 import research_work as rw, value_daily
from mt1.data import atomic_json
from mt1.value_priority import current, publish_priority
from mt1.value_shadow import ROUTES, freeze


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / 'frozen'
    monkeypatch.setattr(value_daily, 'ROOT', root)
    scope = dict(epoch='e', holdings={}, candidates={}, recommendations={},
                 research_pool={'rows': [], 'tasks': {'rows': []}})
    hits = [f'H{i:02}' for i in range(15)]
    codes = ['miss', 'unknown', *reversed(hits)]
    batch = [{'code': c, 'channels': ['VALUE']} for c in codes]
    evidence = {c: {'current': {}} for c in codes if c != 'unknown'}

    def finding(row, data):
        c = row['code']
        routes = {k: {'reason': c} for i, k in enumerate(ROUTES)
                  if c in hits and (i == hits.index(c) % 4 or c == hits[0])}
        return dict(routes=routes, risk={'status': 'reject', 'reasons': ['debt']}, questions=[])

    monkeypatch.setattr('mt1.value_shadow.evaluate', finding)

    def stage(n):
        stamp = f'202612{n}'
        scan = dict(price_asof=stamp, scope_epoch='e', source_run_id='run'+stamp,
                    batch=str(tmp_path / stamp), batch_size=len(batch))
        atomic_json(tmp_path / stamp, batch)
        atomic_json(rw.pointer(tmp_path, 'e'), scan)
        return scan

    def complete(scan):
        receipt = freeze(root, scan, evidence)
        daily = root / 'forward/e' / receipt['price_asof'] / 'daily.json'
        atomic_json(daily, dict(asof=receipt['price_asof'], cohort=receipt['path'], provider_errors={}))
        return daily

    def promote(**kw):
        return publish_priority(tmp_path, 'e', root, **kw)

    def assign(key):
        return rw.assign(tmp_path, scope, key)

    return stage, complete, promote, assign, scope, hits


def test_full_union_resume_fill_and_rollback(setup):
    stage, complete, promote, assign, scope, hits = setup
    scan = stage(11)
    old = assign('old')
    complete(scan)
    active = promote(mode='v2')
    assert active == promote(completed=scan)
    assert assign('old') == old
    order = active['order']
    assert len(order) == len(set(order)) == 15
    assert order[:5] == ['H00', 'H04', 'H01', 'H02', 'H03']
    plan = assign('fresh')
    pack = plan['items'][0]['value_research']
    assert set(pack['routes']) == set(ROUTES) and pack['risk']['status'] == 'reject'
    scope['candidates'] = dict.fromkeys(order[:10])
    assert assign('deep')['items'][0]['code'] == order[10]
    scope['holdings'] = dict.fromkeys(order[10:-1])
    last, fill = assign('tail')['items']
    assert last['code'] == order[-1] and fill['selection']['source'] == 'v1_fill_after_v2'
    scope['recommendations'] = {order[-1]: True}
    assert [r['selection']['status'] for r in assign('empty')['items']] == ['evaluated_miss', 'uncovered']
    rollback = promote(mode='v1')
    assert assign('fresh') == plan
    assert assign('rollback')['items'][0]['selection']['source'] == 'v1'
    next_scan = stage(12)
    complete(next_scan)
    assert promote(completed=next_scan) == rollback
    assert promote(mode='v2')['scan'] == next_scan


def test_pending_faults_and_concurrent_completion(setup, tmp_path):
    stage, complete, promote, assign, scope, hits = setup
    first = stage(11)
    complete(first)
    active = promote(mode='v2')
    second = stage(14)
    with pytest.raises(FileNotFoundError):
        promote(completed=second)
    pending = assign('waiting')
    assert pending['priority']['pending_v1'] == '20261214'
    assert pending['registered_scan'] == first
    daily = complete(second)
    meta = rw.read(daily)
    atomic_json(daily, dict(meta, provider_errors={'H00': ['timeout']}))
    with pytest.raises(ValueError):
        promote(completed=second)
    atomic_json(daily, meta)
    path = daily.with_name('receipt.json')
    receipt = rw.read(path)
    for bad in (dict(mode='reconstruction'), dict(price_asof='2026-12-11'),
                dict(registered=dict(second, scope_epoch='another')), dict(routes={})):
        atomic_json(path, dict(receipt, **bad))
        with pytest.raises((ValueError, KeyError)):
            promote(completed=second)
    assert current(tmp_path, 'e')[2] == active
    atomic_json(path, receipt)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda n: promote(completed=second if n % 2 else first), range(12)))
    assert results[-1]['scan'] == second
    assert promote(completed=first)['scan'] == second
    assert assign('waiting') == pending
    assert assign('after')['registered_scan'] == second


def test_original_daily_cli_promotes_cached_daily(setup, tmp_path, monkeypatch, capsys):
    import json
    import runpy
    import sys
    from mt1 import value_inventory
    from mt1.data import HERE
    stage, complete, promote, assign, scope, hits = setup
    scan = stage(11)
    daily = complete(scan)
    monkeypatch.setattr(value_daily, 'run', lambda *a: {'scan': scan})
    monkeypatch.setattr(value_daily, 'shadow', lambda *a, **kw: rw.read(daily))
    monkeypatch.setattr(value_inventory, 'launch', lambda *a: 'isolated')
    monkeypatch.setattr(sys, 'argv', ['mt1.py', '--state-dir', str(tmp_path),
                                      'value-daily', '--with-shadow'])
    monkeypatch.setenv('MT1_TRACKING_SCOPE', str(tmp_path / 'scope'))
    runpy.run_path(str(HERE / 'mt1.py'), run_name='__main__')
    assert json.loads(capsys.readouterr().out)['priority']['mode'] == 'v2'
    assert assign('auto')['items'][0]['code'] == 'H00'
