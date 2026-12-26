"""No vendor traffic: exercise the actual daily projection, idle ownership and reader."""
from datetime import date, datetime
from pathlib import Path
import sqlite3

import pytest

from mt1 import value_evidence as evidence
from mt1 import value_inventory as vi
from mt1.data import atomic_json
from mt1.research_work import lock, read
from mt1.review_time import CN
from mt1.value_financial_archive import _add, _needs, _plan, extend
from mt1.value_financial_pool import company_facts, finish_audit
from mt1.value_shadow import freeze
from mt1.value_statement_fields import TABLES, FIELDS, IDENTITY

CODE = '000100.SZ'
DAY = '2026-01-05'
AT = '2026-01-06T09:00:00+08:00'


def page(path, api, params, more=False, seen=AT, exclude=()):
    fields = [x for x in params['fields'].split(',') if x not in exclude]
    data = dict(ts_code=CODE, ann_date='20251020', f_ann_date='20251020',
                end_date='20250930', report_type='1', trade_date='20260105',
                total_share=1300, revenue=7, n_income_attr_p=2, n_income=3,
                n_cashflow_act=9, c_pay_acq_const_fiolta=4, inventories=1, operate_profit=5,
                div_proc='预案', cash_div_tax=4)
    value = dict(api=api, fetched_at=seen, params=params, fields=fields, has_more=more,
                 rows=[{k: data.get(k) for k in fields}])
    atomic_json(path, value)
    return value


def test_daily_wide_request_only_once_and_older_restatement(tmp_path):
    calls = []

    def raw(path, api, **kw):
        calls.append(api)
        assert kw['report_type'] == '1' and kw['fields'].split(',') == FIELDS[api]
        return page(path, api, kw, exclude=['use_right_asset_dep'])

    def collect(serial, prior, earlier):
        seeded = [dict(dict.fromkeys(evidence.FINANCE['fina_indicator'], 1),
                       end_date='20250930', ann_date='20251020'),
                  dict(dict.fromkeys(evidence.FINANCE['fina_indicator'], 1), end_date='20250630', ann_date=earlier)]
        atomic_json(tmp_path / f'financial-{CODE}.json', seeded)
        errors = []
        rows, meta = evidence.financial_inputs(tmp_path / serial, CODE, date.fromisoformat(DAY),
                                               tmp_path, prior, raw, [], [], errors)
        assert not errors
        return rows, meta

    rows, first = collect('1', {}, '20250811')
    assert calls == list(TABLES)
    assert 'lease_liab' in rows['balancesheet'][0]
    assert 'fin_exp_int_exp' in rows['income'][0]
    actual = evidence.financial_rows(rows, date.fromisoformat(DAY), [])[-1]
    assert actual['fcf'] == 5 and actual['revenue'] == 7 and 'lease_liab' not in actual
    calls.clear()
    _, cached = collect('2', first, '20250811')
    assert not calls and cached['statements'] == first['statements']
    _, newer = collect('3', cached, '20250812')
    assert calls == list(TABLES)
    assert cached['announcement'] == newer['announcement']
    assert Path(first['statements']['income']).exists()
    assert newer['statements']['income'] != first['statements']['income']


@pytest.fixture
def cohort(tmp_path):
    root = tmp_path.resolve()
    batch = root / 'rank.json'
    atomic_json(batch, [dict(code=CODE, name='甲', industry='电器')])
    ready = dict(scope_epoch='pool', price_asof='20260105', batch=str(batch), source=str(root))
    frozen = freeze(root, ready, {}, now=datetime.fromisoformat('2026-01-05T18:00:00+08:00'))
    base = Path(frozen['path']).parent
    atomic_json(base / DAY / 'daily.json', dict(observation='tracking', provider_errors={}))
    atomic_json(base / DAY / 'selection.json', dict(groups={}))
    raw = root / 'evidence/raw' / DAY
    page(raw / 'market.json', 'daily_basic',
         dict(fields='ts_code,trade_date,total_share', trade_date='20260105'), seen='2026-01-05T16:00:00+08:00')
    refs = []
    for api in TABLES:
        path = raw / f'{api}-{CODE}.json'
        page(path, api, dict(ts_code=CODE, fields=','.join([*IDENTITY, *evidence.FINANCE[api]]),
                             report_type='1', start_date='20210105'), seen='2026-01-05T16:00:00+08:00')
        refs.append(str(path))
    atomic_json(base / 'inventory.json', {CODE: dict(statement_pages=refs, first_at=AT, origin=['idle'],
                                                    errors=[], gaps=[])})
    with sqlite3.connect(root / 'evidence/forecasts.db') as db:
        db.execute('CREATE TABLE reports(code,org,fiscal_year,report_date,first_seen_at,source,data)')
    return root, base, base / 'idle' / DAY / 'financial', ready


def test_delivery_at_tail_when_coverage_finished_and_no_extra_launch(cohort, monkeypatch):
    root, base, side, ready = cohort
    called = []
    before = read(base / DAY / 'receipt.json')

    def fetch(path, api, **kw):
        with lock(base / 'acquisition', blocking=False):
            assert (side.parent / 'receipt.json').exists()
        called.append(api)
        if api == 'dividend':
            raise RuntimeError('code=40203 没有接口访问权限')
        assert not set(kw['fields'].split(',')).intersection(evidence.FINANCE[api])
        return page(path, api, kw)

    monkeypatch.setattr(vi, 'fetch', fetch)
    info = vi.idle(root, 'pool', DAY)
    assert called == [*TABLES, 'dividend']
    assert info['financial']['total_calls'] == 4 and info['failures'] == {}
    assert '40203' in info['financial']['errors'][0]['error']
    assert read(base / DAY / 'receipt.json') == before
    report = read(Path(info['audit']['path']) / 'summary.json')['pool']
    assert report['before']['full'] == 0 and report['after']['full'] == 1
    assert report['before']['shares'] == 1 and report['after']['failed'] == 1
    enriched = company_facts(root, ready, CODE, datetime.now(CN))
    assert enriched['shares'] == 13_000_000
    assert enriched['proxy'] == 5 and not enriched['flags']['fcff_inputs']
    data = enriched['periods'][0]['tables']['income']
    assert data['values']['revenue'] == 7 and data['values']['operate_profit'] == 5
    assert len(data['origins']) == 2
    assert vi.idle(root, 'pool', DAY) == info and len(called) == 4


def test_crash_after_page_before_registration_pagination_and_next_batch(cohort):
    root, base, side, ready = cohort
    calls = []
    def fetch(path, api, **kw):
        if path.exists():
            return read(path)
        calls.append((api, kw.get('offset', 0)))
        doc = page(path, api, kw, more=len(calls) == 1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return doc
    prior = dict(calls={'old': 148}, elapsed=120)
    with pytest.raises(KeyboardInterrupt):
        extend(root, base, DAY, side, prior, fetch)
    receipt = extend(root, base, DAY, side, prior, fetch)
    assert calls == [('income', 0), ('income', 1)]
    assert receipt['total_calls'] == 150 and receipt['remaining'] == 3
    book = read(Path(receipt['catalog']))
    tables = book['issuers'][CODE]
    assert len(tables['income'][-1]['paths']) == 2
    assert _needs(tables) == ['cashflow', 'balancesheet', 'dividend']
    assert extend(root, base, DAY, side, prior, fetch) == receipt
    assert len(calls) == 2
    assert not company_facts(root, ready, CODE, datetime.now(CN))['flags']['paginated']


def test_time_floor_cannot_publish_partial_audit(cohort):
    root, base, side, _ = cohort
    receipt = extend(root, base, DAY, side, dict(calls={}, elapsed=274), pytest.fail)
    assert receipt['reason'] == 'budget' and receipt['total_calls'] == 0
    assert finish_audit(root, 'pool', DAY, side, 301)['published'] is False
    assert not (root / 'financial/pool/latest.json').exists()


def test_priority_and_rollover_resume_do_not_starve_strata(tmp_path):
    ranked = [dict(code=str(i), industry=str(i % 10)) for i in range(400)]
    status = {r['code']: 'hit' if int(r['code']) < 200 else 'uncovered' for r in ranked}
    group = dict(missing=['x'], more=False, count=1)
    book = dict(issuers={c: {api: [group] for api in TABLES} for c in status},
                last={}, market={DAY: [dict(missing=[], more=False)]}, next_event='2026-01-03')
    plan = _plan(book, ranked, status, DAY, [])
    assert plan[0] == ('2026-01-03', 'events') and status[plan[1][0]] == 'hit'
    book['next_other'] = True
    other = _plan(book, ranked, status, DAY, [])[1][0]
    assert status[other] == 'uncovered'
    book['resume'] = plan[1][0]
    assert _plan(book, ranked, status, DAY, [])[1][0] == plan[1][0]
    book.pop('resume')
    book['last'] = {c: DAY for c in status if c != '399'}
    assert _plan(book, ranked, status, DAY, [])[1][0] == '399'
    series = []
    params = dict(fields=','.join(FIELDS['cashflow']))
    _add(series, 'src', page(tmp_path / 'src', 'cashflow', params, exclude=['use_right_asset_dep']))
    assert series[0]['missing'] == ['use_right_asset_dep']


def test_optional_field_rejection_is_isolated_but_not_an_api_permission_bypass(tmp_path):
    calls = []
    path = tmp_path / 'income-test.json'
    original = ','.join([*IDENTITY, *evidence.FINANCE['income']])

    def provider(p, api, **params):
        if p.exists():
            return read(p)
        calls.append(api)
        if params['fields'] != original:
            raise RuntimeError('invalid field: unsupported column')
        return page(p, api, params)

    for _ in range(2):
        doc = evidence._wide(provider, path, 'income', original, ','.join(FIELDS['income']))
        assert doc['rows'][0]['revenue'] == 7 and 'operate_profit' not in doc['fields']
    assert calls == ['income', 'income']
    assert 'invalid field' in read(path.with_suffix('.rejected.json'))['error']

    def denied(*args, **kwargs):
        calls.append('denied')
        raise RuntimeError('40203 字段/接口无权限')

    with pytest.raises(RuntimeError, match='40203'):
        evidence._wide(denied, tmp_path / 'blocked.json', 'income', original, ','.join(FIELDS['income']))
    assert calls.count('denied') == 1


def test_registered_versions_and_events_resume_at_next_offset(cohort):
    root, base, side, ready = cohort
    called = []

    def get(path, api, **params):
        called.append(api)
        return page(path, api, params, more=len(called) == 1)

    first = extend(root, base, DAY, side, dict(calls={'old': 149}, elapsed=5), get)
    assert first['reason'] == 'budget' and first['total_calls'] == 150
    assert company_facts(root, ready, CODE, datetime.fromisoformat(AT))['flags']['paginated']
    tomorrow = '2026-01-06'
    batch = dict(ready, price_asof='20260106')
    freeze(root, batch, {}, now=datetime.fromisoformat('2026-01-06T17:00:00+08:00'))
    path = root / 'evidence/raw' / tomorrow / 'market.json'
    page(path, 'daily_basic', dict(fields='ts_code,trade_date,total_share', trade_date='20260106'))
    second = extend(root, base, tomorrow, base / 'idle' / tomorrow / 'financial',
                    dict(calls={'old': 148}, elapsed=100), get)
    assert second['completed'] == [[DAY, 'events'], [CODE, 'income']]
    assert called == ['income', 'dividend', 'income']
    book = read(Path(second['catalog']))
    assert book['events'][DAY][0]['params']['imp_ann_date'] == '20260105'
    group = book['issuers'][CODE]['income'][-1]
    assert len(group['paths']) == 2 and read(Path(group['paths'][1]))['params']['offset'] == 1
    assert not group['more'] and not group['missing']
