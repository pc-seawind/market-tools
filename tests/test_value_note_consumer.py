"""V2.5 与旧研究链的交接边界；不发请求，不启动系统服务。"""

import json
import runpy
import subprocess
import sys

from mt1 import value_daily, value_financial_pool, value_inventory
from mt1.data import HERE, atomic_json
from mt1.research_work import read
from mt1.value_financial_report import company_line, material, published_note, replay
from test_value_financial_report import AT, DAY, FROZEN, audit as audit

LATER = '2026-12-26T21:50:00+08:00'


def test_original_daily_submits_isolated_slice(tmp_path, monkeypatch, capsys):
    import mt1.value_priority

    epoch = 'scope'
    active = tmp_path / 'financial' / epoch / 'v25/active.json'
    calls = []
    monkeypatch.setattr(value_daily, 'ROOT', tmp_path)
    monkeypatch.setattr(value_daily, 'run', lambda *a: dict(scan=dict(scope_epoch=epoch)))
    monkeypatch.setattr(value_daily, 'shadow', lambda *a, **kw: dict(provider_errors={}))
    monkeypatch.setattr(mt1.value_priority, 'publish_priority', lambda *a, **kw: 'original')
    monkeypatch.setattr(value_inventory, 'launch', lambda *a: 'already_closed')
    monkeypatch.setattr(sys, 'argv', ['mt1.py', 'value-daily', '--with-shadow'])
    monkeypatch.setenv('MT1_TRACKING_SCOPE', str(tmp_path / 'scope'))

    def submit(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) > 1:
            raise subprocess.TimeoutExpired(cmd, kwargs['timeout'])

    def run():
        runpy.run_path(str(HERE / 'mt1.py'), run_name='__main__')
        result = json.loads(capsys.readouterr().out)
        assert result['priority'] == 'original' and result['idle_dispatch'] == 'already_closed'
        return result['notes_dispatch']

    monkeypatch.setattr(value_inventory.subprocess, 'run', submit)
    assert run() == 'not_active'
    atomic_json(active, dict(pending=0))
    assert run() == 'already_closed' and not calls
    atomic_json(active, dict(pending=3, asof=DAY, frozen_at=FROZEN))
    assert run() == 'submitted'
    cmd, = calls
    assert '--no-block' in cmd and '--property=RuntimeMaxSec=720' in cmd
    assert cmd[cmd.index('-m'):] == [
        '-m', 'mt1.value_notes', '--root', str(tmp_path), '--epoch', epoch,
        '--seconds', '600', '--limit', '60',
    ]
    assert run().startswith('dispatch_error')


def register(root, epoch):
    directory = root / 'financial' / epoch / 'v25'
    atomic_json(directory / 'summary.json',
                dict(at=LATER, frozen_at=FROZEN, text='新增历史FCFF 1 家', asof=DAY))
    path = directory / 'companies/A.json'
    row = dict(at=LATER, first_seen_at=AT, ann_date='20260819', period='20260630',
               status='已核算', history=dict(fcff=-1.23), bridge=dict(net_debt=0), proxy=None,
               gaps=['无再投资路径'], source='报告A', evidence='p100')
    atomic_json(path, row)
    return path, row


def test_visibility_latest_version_no_fill_from_previous(tmp_path):
    path, row = register(tmp_path, 'epoch')
    ready = dict(price_asof='20261228', scope_epoch='epoch')
    assert published_note(tmp_path, ready, 'A', AT) is None
    note = published_note(tmp_path, ready, 'A', LATER)
    assert note['origin_asof'] == DAY and note['history']['fcff'] == -1.23
    assert '债减现等 0.00' in company_line(dict(note_research=note))
    for edit in [dict(first_seen_at='2026-12-26T22:00:00+08:00'), dict(ann_date='20261228')]:
        atomic_json(path, dict(row, **edit))
        assert published_note(tmp_path, ready, 'A', LATER) is None
    atomic_json(path, dict(row, first_seen_at=None, status='更正全文不可用'))
    note = published_note(tmp_path, ready, 'A', LATER)
    assert note['status'] == '更正全文不可用' and 'history' not in note
    atomic_json(path, dict(row, history=None, proxy=0, status='代理'))
    note = published_note(tmp_path, ready, 'A', LATER)
    assert 'CFO减购建 0.00元，不是FCFF' in company_line(dict(note_research=note))


def test_real_readers_separate_manual_and_automatic(audit, tmp_path, monkeypatch):
    target, prior, rows, epoch = audit
    source = tmp_path / 'forward' / epoch / DAY
    scope = tmp_path / 'scope.json'
    atomic_json(scope, dict(scope_epoch=epoch, reset_at='2026-01-01T00:00:00Z',
                            active_candidates=[], confirmed_holdings=[]))
    monkeypatch.setenv('MT1_TRACKING_SCOPE', str(scope))
    monkeypatch.setattr(value_daily, 'ROOT', tmp_path)
    monkeypatch.setattr(value_financial_pool, 'company_facts',
                        lambda root, ready, code, at: rows[code]['before' if at.isoformat() == FROZEN else 'after'])
    atomic_json(source / 'receipt.json', dict(registered=dict(scope_epoch=epoch, price_asof='20261225')))
    atomic_json(source / 'coverage.json', dict(status={'A': 'hit'}))
    finding = dict(routes={'repair': {}}, risk={}, questions=[], valuation={'basis': '旧口径'})
    atomic_json(source / 'value_v2_shadow.json', dict(findings={'A': finding}))
    atomic_json(source / 'evidence.json', {})
    path, row = register(tmp_path, epoch)
    dest = tmp_path.parent / (tmp_path.name + '-v25-consumer')
    receipt = replay(dest, ['A'])
    assert receipt['not_published'] and receipt['at'] == LATER and receipt['financial_audit_at'] == AT
    assert 'note_research' not in receipt['observed']['before']['A']
    assert receipt['observed']['after']['A']['fcff'] == 0
    assert receipt['observed']['after']['A']['note_research']['history'] == row['history']
    pack, = read(dest / 'company-packs.json')
    assert pack['financial_facts'] == rows['A']['after'] and pack['routes'] == finding['routes']
    report = (dest / 'original-report.md').read_text()
    assert '新增历史FCFF 1 家' in report and '半年累计历史FCFF -1.23元' in report
    assert read(target / 'summary.json') == prior
    (path.parents[1] / 'summary.json').write_text('{')
    broken = material(tmp_path, epoch)
    assert '补证读取失败' in broken['text'] and broken['pool'] == prior['pool']
