from datetime import date
import json

import pytest

from mt1.data import atomic_json
from mt1.value_business import scenario
from mt1.value_shadow import company_pack

DRIVER = {'kind': 'units', 'units': 10, 'sales': 100, 'cost': 60}
FACTS = {'driver': DRIVER, 'shares': {'count': 9},
         'ytd': {'end_date': '20260930', 'revenue': 120, 'n_income_attr_p': 18}}
ASSUMPTIONS = {'gross_to_parent_drag': .10, 'incremental_shares': 1,
               'distributable_fraction': .6, 'cost_of_equity': .12, 'growth': .02,
               'volume_factor': 2, 'price_factor': 1, 'unit_cost_factor': 1,
               'other_sales': 20, 'other_gross': 4}


def test_blended_units_bridge_and_reverse_with_dilution():
    result = scenario(FACTS, ASSUMPTIONS, 48)
    assert result['annual']['revenue'] == 340
    assert result['annual']['n_income_attr_p'] == 80
    assert result['remaining']['implied_units'] == pytest.approx(20)
    assert result['diluted_shares'] == 10
    assert result['price'] == pytest.approx(48)
    assert result['safety_margin'] == pytest.approx(0)
    loss = scenario(FACTS, dict(ASSUMPTIONS, unit_cost_factor=2), 48)
    assert loss['remaining']['implied_units'] is None
    assert loss['annual']['n_income_attr_p'] < 0
    assert loss['price'] is loss['safety_margin'] is None
    with pytest.raises(ValueError, match='股'):
        scenario(FACTS, dict(ASSUMPTIONS, growth=.12), 48)


def test_project_margin_drives_revenue_without_physical_units():
    facts = dict(FACTS, driver={'kind': 'projects', 'orders_cny': 1000})
    result = scenario(facts, dict(ASSUMPTIONS, recognition_factor=.15, gross_margin=.3), 28.8)
    assert result['annual']['revenue'] == 270
    assert result['annual']['n_income_attr_p'] == 48
    assert result['remaining']['implied_recognition_factor'] == pytest.approx(.15)


def test_research_pack_consumes_only_registered_vintage_not_sell_side_or_old_sensitivity(tmp_path):
    day = date(2026, 12, 11).isoformat()
    directory = tmp_path / 'forward' / 'scope' / day
    ready = {'scope_epoch': 'scope', 'price_asof': '20261211'}
    item = {'code': 'sample', 'prior': {'business_logic': '原判断', 'next_review': '原复核日'}}
    atomic_json(directory / 'receipt.json', {})
    atomic_json(directory / 'evidence.json', {'sample': {'current': {'close': 48}}})
    path = tmp_path / 'business' / 'scope' / day / 'sample.json'
    source = {'facts': FACTS, 'sources': [{'date': '2026-10-28', 'page': 7}],
              'scenarios': {name: dict(ASSUMPTIONS, volume_factor=factor)
                            for name, factor in zip(('bear','base','bull'), (1,2,3))}}
    atomic_json(tmp_path / 'business' / 'scope' / '2026-12-14' / 'sample.json', source)
    assert company_pack(tmp_path, ready, item)['operating_case']['status'] == 'not_registered'
    atomic_json(path, source)
    pack = company_pack(tmp_path, ready, item)
    assert pack['business_logic'] == '原判断' and pack['next_review'] == '原复核日'
    assert pack['valuation_model'] is None and pack['not_a_recommendation']
    case = pack['operating_case']
    assert case['year_end'] == '20261231'
    assert case['source_material']['sources'] == source['sources']
    assert case['range'] == pytest.approx([30, 66])
    assert case['scenarios']['base']['price'] == pytest.approx(48)
    atomic_json(directory / 'evidence.json', {'sample': {}})
    assert company_pack(tmp_path, ready, item)['operating_case']['status'] == 'missing_price'


def test_register_default_root_only_reaches_new_assignments(tmp_path, monkeypatch, capsys):
    from mt1 import research_work, value_daily
    from mt1.value_business import main

    root, state = tmp_path/'data', tmp_path/'state'
    monkeypatch.setattr(value_daily, 'ROOT', root)
    key = '920067.BJ'
    scope_file = tmp_path/'scope.json'
    scope = {'epoch': 'pool', 'holdings': {}, 'candidates': {}, 'recommendations': {},
             'research_pool': {'tasks': {'rows': []}, 'rows': []}}
    atomic_json(scope_file, scope)
    batch = tmp_path/'batch.json'
    atomic_json(batch, [{'code': key, 'channels': ['value']}])
    atomic_json(research_work.pointer(state, 'pool'),
                {'scope_epoch': 'pool', 'price_asof': '20251211', 'batch': str(batch)})
    directory = root/'forward/pool/2025-12-11'
    frozen = {'estimates': {key: {'independent': 10}}}
    atomic_json(directory/'receipt.json', frozen)
    atomic_json(directory/'evidence.json', {key: {'current': {'close': 48}}})
    old = research_work.assign(state, scope, 'before')
    assert old['items'][0]['value_research']['operating_case']['status'] == 'not_registered'

    source = tmp_path/'paper.json'
    facts = {k: dict(v, source=0) for k, v in FACTS.items()}
    facts['ytd']['end_date'] = '20250930'
    paper = {'code': key, 'recorded_at': '2025-12-15T00:00:00+08:00', 'facts': facts,
             'sources': [{'date': '2025-10-30', 'url': 'https://example.org/report', 'excerpt': 'p.8'}],
             'scenarios': {k: ASSUMPTIONS for k in ('bear', 'base', 'bull')}}
    argv = ['register', '--scope', str(scope_file), '--asof', '2025-12-11', '--input', str(source)]
    atomic_json(source, dict(paper, sources=[]))
    with pytest.raises(ValueError, match='披露来源'):
        main(argv)
    atomic_json(source, dict(paper, recorded_at='2025-10-01T00:00:00Z'))
    with pytest.raises(ValueError, match='来源日期'):
        main(argv)
    atomic_json(source, paper)
    main(argv)
    receipt = json.loads(capsys.readouterr().out)
    assert receipt['status'] == 'registered' and receipt['research_only']
    atomic_json(source, dict(paper, scenarios={}))
    main(argv)
    assert json.loads(capsys.readouterr().out) == dict(receipt, status='already_registered')
    assert research_work.assign(state, scope, 'before') == old
    pack = research_work.assign(state, scope, 'after')['items'][0]['value_research']
    case = pack['operating_case']
    assert case['status'] == 'modelled' and case['registration']['registered_at'] == receipt['registered_at']
    assert case['source_material']['recorded_at'] == paper['recorded_at']
    assert case['registration']['price_asof'] == '2025-12-11'
    assert case['scenarios']['base']['price'] == pytest.approx(48)
    assert pack['not_a_recommendation'] and pack['next_review'] is None
    assert research_work.read(directory/'receipt.json') == frozen
    assert research_work.read(scope_file) == scope
    assert not research_work.db_path(scope_file).exists()
