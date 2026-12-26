import csv
import json
import sqlite3

import pytest

from mt1 import value_daily as vd
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_financial_report import LABELS, material, replay, write_audit


DAY = '2026-12-25'
FROZEN = '2026-12-25T16:30:00+08:00'
AT = '2026-12-26T10:10:00+08:00'


def facts(**marks):
    row = dict(flags={**dict.fromkeys(LABELS, False), **marks}, history=None, bridge=None, shares=None,
               period=None, sources=[], proxy=None, notes=[], gaps=['缺营运资本配对'])
    if marks.get('financial'):
        row['gaps'] = ['金融口径']
    if marks.get('proxy'):
        row.update(period='20260930', proxy=0)
    if marks.get('fcff_inputs'):
        row.update(
            history=dict(period='20260630', ebit=100, tax=.2, nopat=80, da=10, capex=70, lease=0,
                         end_wc=40, start_wc=20, fcff=0),
            bridge=dict(period='20260630', debt=10, cash=11, net_debt=-1, nci=0, nonop=5),
            notes=[dict(source='半年报p10', ann_date='20260817', first_seen_at=AT, basis='按合并报表')],
            sources=[dict(source='半年报p10', api='PDF', first_seen_at=AT)],
            shares=100, gaps=['缺折现率'])
    return row


@pytest.fixture
def audit(tmp_path):
    epoch = 'test-97fe'
    target = tmp_path / 'financial' / epoch / DAY / 'first'
    after = facts(full=True, statements=True, normalized=True, fcff_inputs=True,
                  notes=True, bridge=True, shares=True)
    rows = {
        'A': dict(name='甲', hit=True, industry='设备', before=facts(), after=after),
        'B': dict(name='乙', hit=False, industry='设备', before=facts(), after=facts(proxy=True)),
        'C': dict(name='丙', hit=False, industry='银行', before=facts(financial=True), after=facts(financial=True)),
        'D': dict(name='丁', hit=True, industry='建筑', before=facts(), after=facts(failed=True)),
    }
    summary = write_audit(target, rows, DAY, FROZEN, AT)
    atomic_json(target.parents[1] / 'latest.json', dict(path=str(target), asof=DAY, at=AT))
    return target, summary, rows, epoch


def test_audit_same_denominators_sources_dates_and_real_zero(audit):
    target, summary, rows, epoch = audit
    assert read(target / 'summary.json') == summary
    assert summary['pool']['total'] == 4 and summary['hits']['total'] == 2
    assert summary['pool']['before']['fcff_inputs'] == 0
    assert summary['industries']['设备']['hits']['after']['fcff_inputs'] == 1
    assert summary['industries']['银行']['hits']['total'] == 0
    assert summary['industries']['银行']['pool']['after']['missing'] == 0
    assert summary['industries']['建筑']['hits']['after']['failed'] == 1
    assert summary['hits']['after']['proxy'] == 0
    assert [summary['pool']['after'][x] for x in ('fcff_inputs', 'proxy', 'financial', 'missing')] == [1]*4
    with (target / 'companies.csv').open(encoding='utf-8-sig') as fp:
        a, b, c, d = csv.DictReader(fp)
    assert a['历史FCFF元'] == '0' and a['债减现等元'] == '-1'
    assert b['CFO减购建元'] == '0' and b['历史FCFF元'] == ''
    assert AT in a['来源及首见'] and a['冻结·附注原件'] == '0'
    assert '缺折现率' in a['增补后缺项']
    assert len((target / 'industries.csv').read_text().splitlines()) == 7
    assert [json.loads(x)['code'] for x in (target / 'facts.jsonl').read_text().splitlines()] == list(rows)
    text = (target / 'audit.md').read_text()
    assert '半年报p10' in text and '净债：10.00 − 11.00 = -1.00' in text


def test_error_is_not_zero_coverage(tmp_path):
    assert material(tmp_path, 'test') is None
    path = tmp_path / 'financial/test/latest.json'
    atomic_json(path, dict(path=str(tmp_path / 'missing')))
    assert '读取失败' in material(tmp_path, 'test')['text']


def test_stream_same_as_mapping(audit):
    target, summary, rows, _ = audit
    streamed = target.parent / 'stream'
    assert write_audit(streamed, iter(rows.items()), DAY, FROZEN, AT) == summary
    for file in ('audit.md', 'facts.jsonl', 'companies.csv', 'industries.csv'):
        assert (target / file).read_bytes() == (streamed / file).read_bytes()


def test_readers_preserve_original_finding_and_isolate_errors(tmp_path, audit, monkeypatch):
    from mt1 import value_financial_pool
    from mt1.value_shadow import company_pack

    target, summary, rows, epoch = audit
    root = tmp_path
    source = root / 'forward' / epoch / DAY
    scope = tmp_path / 'scope.json'
    monkeypatch.setenv('MT1_TRACKING_SCOPE', str(scope))
    monkeypatch.setattr(vd, 'ROOT', root)
    atomic_json(scope, dict(scope_epoch=epoch, reset_at='2026-01-01T00:00:00Z',
                            active_candidates=[], confirmed_holdings=[]))
    ready = dict(scope_epoch=epoch, price_asof=DAY.replace('-', ''))
    finding = dict(routes={'growth': {'growth': 3}}, risk=dict(status='unknown', reasons=[]),
                   questions=[], valuation=dict(basis='旧口径'))
    atomic_json(source / 'receipt.json', dict(registered=ready))
    atomic_json(source / 'coverage.json', dict(status={'A': 'hit'}))
    atomic_json(source / 'value_v2_shadow.json', dict(findings={'A': finding}))
    atomic_json(source / 'evidence.json', {})
    dest = tmp_path.parent / (tmp_path.name + '-consumer')

    def company(root, ready, code, at):
        assert at.isoformat() in (AT, FROZEN)
        return rows[code]['before' if at.isoformat() == FROZEN else 'after']

    monkeypatch.setattr(value_financial_pool, 'company_facts', company)
    receipt = replay(dest, ['A'])
    assert receipt['not_published'] and receipt['audit'] == str(target)
    assert receipt['observed']['before']['A']['fcff'] is None
    assert receipt['observed']['after']['A']['fcff'] == 0
    pack, = read(dest / 'company-packs.json')
    prior, = read(dest / 'company-packs-frozen.json')
    assert prior['routes'] == pack['routes'] and prior['financial_facts'] == rows['A']['before']
    assert pack['valuation_model'] == finding['valuation'] and pack['routes'] == finding['routes']
    assert pack['financial_facts'] == rows['A']['after']
    assert read(dest / 'value-tracking.json')['financial_audit']['pool'] == summary['pool']
    for name in ('original-report.md', 'value-tracking.md'):
        text = (dest / name).read_text()
        assert '历史FCFF 0→1' in text and '半年报p10' in text and '缺折现率' in text

    for error in (OSError, sqlite3.OperationalError):
        def unavailable(*args):
            raise error('数据页读取失败')

        monkeypatch.setattr(value_financial_pool, 'company_facts', unavailable)
        pack = company_pack(root, ready, dict(code='A', selection=dict(cohort=str(source), status='hit')))
        assert pack['routes'] == finding['routes'] and '数据页读取失败' in pack['financial_error']
        assert 'financial_facts' not in pack
