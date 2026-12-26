import pytest

from mt1.value_relative import ROUTES, compare, profits, research, seller

DAY = '20261225'
NOW = '2026-12-25T16:45:00+08:00'
LATE = '2026-12-25T08:46:00+00:00'


@pytest.fixture
def data():
    periods = [
        dict(
            end_date=f'{y}1231',
            ann_date=f'{y + 1}0401',
            disclosures={'income': f'{y + 1}0401'},
            n_income_attr_p=n,
            profit_dedt=d,
            roe=10,
        )
        for y, n, d in [(2021, 5, 5), (2022, 8, 8), (2023, 10, 10), (2024, 20, 20), (2025, 130, 30)]
    ]
    anchors = {k: dict(n=500, median=10) for k in ('pe_ttm', 'pb')}
    return dict(
        asof='2026-12-25',
        frozen_at=NOW,
        periods=periods,
        errors=[],
        incomplete_statement=[],
        code='self',
        sources=[],
        forecasts=[],
        current=dict(trade_date=DAY, close=10, total_mv=0.01, pb=2),
        fetched_by_table=dict.fromkeys(['income', 'cashflow', 'balancesheet', 'fina_indicator'], NOW),
        history={'3y': dict(anchors, earliest='20240101', latest='20261224')},
        sw=dict(
            l3_code='x',
            in_date='20200101',
            peer_codes=['a', 'b', 'c'],
            peers={k: dict(median=20, n=3) for k in anchors},
        ),
    )


def test_units_oneoff_and_margin(data):
    x = research(data, DAY, NOW)
    assert x['fields']['shares'] == 10
    assert x['normal_parent'] == 20 and x['latest_gap'] == 100
    assert x['interval'] == [10, 60]
    assert x['relative']['mid']['margin'] == pytest.approx(2 / 3)
    assert x['anchors']['peer']['implied_parent'] == 5
    assert x['intrinsic'] is None


def test_clocks(data):
    data['periods'].append(dict(data['periods'][-1], end_date='20260930', ann_date=DAY))
    assert research(data, DAY, NOW)['period'] == '20251231'
    data['fetched_by_table']['income'] = LATE
    assert not research(data, DAY, NOW)['relative']
    r = dict(org_name='A B', fiscal_year=2026, report_date='20261220', first_seen_at=NOW, nprofit=1, eps=None)
    assert seller([r, dict(r, org_name='AB'), dict(r, fiscal_year=2027, first_seen_at=LATE)], DAY, NOW) == {
        'FY1': ['AB'],
        'FY2': [],
    }


@pytest.mark.parametrize('problem', ['short', 'self', 'industry', 'loss', 'missing', 'future'])
def test_not_applicable(data, problem):
    if problem == 'short':
        data['history']['3y']['pe_ttm']['n'] = 24
    elif problem == 'self':
        data['sw']['peer_codes'].append('self')
    elif problem == 'industry':
        data['sw']['l3_code'] = None
    elif problem == 'loss':
        data['periods'][-1]['n_income_attr_p'] = -1
    elif problem == 'missing':
        data['periods'][-1]['profit_dedt'] = None
    else:
        data['history']['3y']['latest'] = DAY
    x = research(data, DAY, NOW)
    assert x['state'] == '证据不足' and x['relative'] is None


def test_ttm_and_adapters(data):
    rows = {p['end_date']: p for p in data['periods']}
    for y in range(2023, 2027):
        rows[f'{y}0930'] = dict(n_income_attr_p=y - 2020, profit_dedt=y - 2020)
    assert profits(rows, False)[0]['parent'] == 131
    assert research(data, DAY, NOW, cycle=True)['normal_parent'] == 10
    assert research(data, DAY, NOW, financial=True)['bvps_proxy'] == 5


def test_ties_and_round_robin(data):
    x = research(data, DAY, NOW)
    x['risk'] = dict(status='unknown')
    packs = dict.fromkeys('zabc', x)
    routes = dict(zip(ROUTES, [['z', 'a'], ['a', 'b'], ['c'], ['z']]))
    result = compare(routes, packs)
    assert result['research_order'] == ['z', 'a', 'c', 'b']
    assert result['code_order'][0] == 'a'


def test_single_anchor_and_pending_risk(data):
    data['sw']['peers'] = {}
    x = research(data, DAY, NOW)
    assert list(x['anchors']) == ['history'] and x['relative'] is None


def test_frozen_batch_isolation(tmp_path, data):
    from mt1.data import atomic_json
    from mt1.research_work import read
    from mt1.value_relative import run

    source = tmp_path / 'frozen'
    dest = tmp_path / 'other'
    batch = source / 'batch.json'
    atomic_json(batch, [dict(code=k, name=k, industry='餐饮', value_inputs={}) for k in ['self', 'missing']])
    atomic_json(
        source / 'receipt.json',
        dict(
            registered=dict(batch=str(batch), price_asof=DAY),
            mode='forward',
            price_asof='2026-12-25',
            frozen_at=NOW,
            routes={k: ['self'] if k == 'repair' else [] for k in ROUTES},
        ),
    )
    atomic_json(source / 'daily.json', dict(provider_errors=[], asof='2026-12-25'))
    atomic_json(source / 'coverage.json', dict(status=dict(self='hit', missing='uncovered')))
    atomic_json(source / 'evidence.json', dict(self=data))
    risk = dict(status='unknown', adapter='nonfinancial')
    atomic_json(
        source / 'value_v2_shadow.json',
        dict(
            findings={'self': dict(risk=risk, routes={'repair': {}}), 'missing': dict(risk=risk, routes={})}
        ),
    )
    before = {p: p.read_bytes() for p in source.iterdir()}
    run(source, dest)
    assert read(dest / 'comparison.json')['uncovered'] == ['missing']
    assert read(dest / 'companies.json')['self']['risk_pending']
    assert before == {p: p.read_bytes() for p in source.iterdir()}
    with pytest.raises(ValueError):
        run(source, source / 'new')
    with pytest.raises(FileExistsError):
        run(source, dest)


def test_distinct_institutions_by_year_keep_raw(data):
    reports = [
        dict(org_name=name, fiscal_year=year, report_date='20261220', first_seen_at=NOW, nprofit=1, eps=None)
        for year in (2026, 2027)
        for name in (None, '', '  ', '甲 乙', '甲乙', '丙' if year == 2027 else '甲乙')
    ]
    data['forecasts'] = reports
    pack = research(data, DAY, NOW)
    assert pack['orgs'] == {'FY1': ['甲乙'], 'FY2': ['丙', '甲乙']}
    assert pack['forecasts'] == reports and len(reports) == 12
    assert [r['org_name'] for r in pack['forecasts'][:3]] == [None, '', '  ']


def test_report_from_company_pack_separates_late_data(tmp_path, monkeypatch, data):
    from mt1 import value_relative_report as report
    from mt1.data import atomic_json
    from mt1.research_work import read

    root = tmp_path / 'original'
    source = root / 'forward' / 'epoch' / '2026-12-25'
    work = tmp_path / 'isolated'
    dest = work / 'output'
    codes = ['600132.SH', '600377.SH', '600519.SH']
    ready = dict(scope_epoch='epoch', price_asof=DAY)
    atomic_json(source / 'receipt.json', dict(registered=ready))
    atomic_json(source / 'evidence.json', {})
    finding = dict(routes={}, risk=dict(status='unknown', reasons=[]), questions=[])
    atomic_json(source / 'value_v2_shadow.json', dict(findings=dict.fromkeys(codes, finding)))
    x = research(data, DAY, NOW)
    x.update(v2='hit', name='样本')
    x['anchors']['peer']['base'] = 5
    atomic_json(work / 'research/companies.json', dict.fromkeys(codes, x))
    atomic_json(work / '688195.SH.json', dict(shares_proxy=10, relative=None, gaps=['未补录']))
    for c in [*codes[:2], report.OUTSIDE]:
        atomic_json(
            work / f'r2/raw/daily_basic-{c}.json',
            dict(fetched_at=LATE, rows=[dict(trade_date=DAY, total_share=0.001)]),
        )
    monkeypatch.setattr(
        report,
        'supplement',
        lambda *args: dict(relative=None, gaps=['事后仍缺'], source_gaps=[], limitations=[]),
    )
    with pytest.raises(ValueError):
        report.report(source, work, source / 'side')
    before = {p: p.read_bytes() for p in root.rglob('*.json')}
    report.report(source, work, dest)
    packs = read(dest / 'company-packs.json')
    assert all(p['not_a_recommendation'] for p in packs)
    assert packs[-1]['relative_frozen']['gaps'] == ['未补录']
    assert packs[-1]['post_freeze']['gaps'] == ['事后仍缺']
    assert packs[0]['post_freeze_shares']['delta_shares'] == 0
    assert '冲突' in (dest / 'company-report.md').read_text()
    assert before == {p: p.read_bytes() for p in root.rglob('*.json')}
