"""Frozen per-code coverage and FIFO under additions, removals and outages."""
from pathlib import Path

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_daily import rotation
from mt1.value_forward import update
from mt1.value_shadow import coverage_report, freeze


def evidence(pb):
    return {
        'current': {'pb': pb},
        'history': {'3y': {'pb': {'median': 2}}},
        'annual': [{'end_date': f'{y}1231', 'profit_dedt': 5} for y in (2023, 2024, 2025)],
        'sw': {'peers': {'pb': {'median': 2}}},
        'errors': [],
    }


def test_identical_budget_only_for_assessed_intersection(tmp_path):
    path = tmp_path / 'pool.json'
    ranking = ['uncovered', 'failed', 'context'] + [f'u{i}' for i in range(7)] + ['m0', 'm1', 'B', 'A']
    atomic_json(path, [{'code': c} for c in ranking])
    ready = {'batch': str(path), 'price_asof': '20261211', 'scope_epoch': 'current'}
    rows = {f'm{i}': evidence(3) for i in range(2)}
    rows.update(failed={**evidence(1), 'errors': ['outage']}, context={'business': '资料'},
                A=evidence(1), B=evidence(1), outside=evidence(1))
    cohort = freeze(tmp_path, ready, rows, groups={'formal': ranking[:12], 'manual': ['B','A','outside']})
    report = read(Path(cohort['path']) / 'coverage.json')
    assert report['denominator'] == cohort['denominator'] == dict(uncovered=9, provider_error=1,
                                                                 evaluated_miss=2, hit=2)
    assert sum(report['denominator'].values()) == len(ranking)
    assert report['groups']['manual']['hit'] == 2
    assert cohort['v1'] == ranking[:10] and cohort['v2'] == ['B', 'A']
    assert cohort['comparison']['v1'] == ranking[:2]
    assert report['common_codes'] == ranking[10:]
    common = cohort['common_comparison']
    assert common['eligible'] == 4 and common['matched_budget'] == 2
    assert common['v1'] == ['m0', 'm1'] and common['v2'] == ['A', 'B']
    assert common['bias'] and common['route_counts']['repair'] == 2
    # Keep raw partial findings; never mix them into assessed hit counts.
    findings = read(Path(cohort['path']) / 'value_v2_shadow.json')['findings']
    assert 'repair' in findings['failed']['routes']
    assert coverage_report(ranking, rows, findings, {})['status'] == report['status']
    assert freeze(tmp_path, ready, {}) == cohort
    scope = tmp_path / 'scope.json'
    atomic_json(scope, {'epoch': 'current'})
    measured = update(tmp_path, scope, '2026-12-11', rows)['cohorts']['2026-12-11']
    assert 'm0' in measured['rows'] and 'm0' not in cohort['v1'] + cohort['v2']
    assert measured['summary']['common_v1']['20d']['members'] == 2
    assert measured['summary']['common_v2']['20d']['members'] == 2
    assert measured['summary']['common_v2']['20d']['price_return'] is None


def test_empty_common_group_is_not_a_zero_return_or_filled_from_outside():
    result = coverage_report(['A'], {}, {'A': {}}, {})
    assert result['denominator']['uncovered'] == 1
    assert result['common_comparison']['eligible'] == result['common_comparison']['matched_budget'] == 0
    assert not result['common_codes']


def test_fifo_seed_then_churn_and_failed_attempts_not_repeated(tmp_path):
    days = ['2026-12-11']
    atomic_json(tmp_path / 'registry.json', days)
    atomic_json(tmp_path / days[0] / 'selection.json', {'codes': ['prior']})
    stable = [f'X{i:03}' for i in range(100)]
    seen = []
    for i in range(5):
        date = f'2026-12-{14+i}'
        # Add earlier-sorting names, remove already served names, reverse the ranking.
        added = [f'A{j:02}' for j in range(20*i)]
        pool = list(reversed(stable[2*i:] + added + ['prior', 'formal']))
        selected, state = rotation(tmp_path, date, pool, {'formal'})
        assert len(selected) == 24 and not set(seen).intersection(selected)
        assert 'prior' not in selected and 'formal' not in selected
        # Even if every selected name fails, tomorrow starts on other companies.
        assert rotation(tmp_path, date, pool, {'formal'}) == (selected, state)
        atomic_json(tmp_path / date / 'selection.json', {'rotation_state': state, 'codes': selected})
        days.append(date)
        atomic_json(tmp_path / 'registry.json', days)
        seen.extend(selected)
    assert seen[:len(stable)] == stable
    assert seen[100:] == [f'A{j:02}' for j in range(20)]


def test_fifo_returning_code_and_small_pool_no_duplicates(tmp_path):
    codes = [f'X{i:03}' for i in range(30)]
    first, state = rotation(tmp_path, '2026-12-11', codes, set())
    assert first == codes[:24]
    atomic_json(tmp_path / '2026-12-11/selection.json', {'rotation_state': state})
    atomic_json(tmp_path / 'registry.json', ['2026-12-11'])
    second, state = rotation(tmp_path, '2026-12-14', codes[2:], set())
    assert second == codes[24:] + codes[2:20]
    assert not state['pending']
    atomic_json(tmp_path / '2026-12-14/selection.json', {'rotation_state': state})
    atomic_json(tmp_path / 'registry.json', ['2026-12-11', '2026-12-14'])
    third, state = rotation(tmp_path, '2026-12-15', codes[:3] + ['new'], set())
    assert third == ['new'] + codes[:3]
