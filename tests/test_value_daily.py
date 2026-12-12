from datetime import datetime, timedelta
import json

import pytest

from mt1 import value_daily as vd, research_work as rw
from mt1.review_time import CN
from mt1.scope import load
from mt1.sweep import sweep


@pytest.fixture
def market(tmp_path, monkeypatch):
    monkeypatch.setattr('mt1.sweep.time.sleep', lambda _: None)
    scope = tmp_path / 'scope.json'
    scope.write_text(json.dumps({'scope_epoch': 'pool', 'reset_at': '2025-01-01T00:00:00Z',
                                 'active_candidates': [], 'confirmed_holdings': []}))
    calls = []
    now = datetime(2026, 1, 5, 16, 45, tzinfo=CN)
    codes = [f'{k:06}.SZ' for k in range(1, 17)]

    def provider(api, **kw):
        if api == 'trade_cal':
            today = kw['end_date']
            return [{'cal_date': '20260102', 'is_open': '1'}, {'cal_date': today, 'is_open': '1'}]
        if api == 'stock_basic':
            return [dict(ts_code=c, industry='设备', name=c) for c in codes]
        if api == 'daily_basic':
            return [dict(ts_code=c, trade_date=kw['trade_date'], turnover_rate=1, pb=3,
                         pe_ttm=None if c == codes[-1] else 18) for c in codes]
        if api == 'disclosure_date':
            return ([dict(ts_code=codes[0], actual_date=kw['actual_date'], end_date='20250930')]
                    if kw['actual_date'] == '20260105' else [])
        assert api == 'fina_indicator'
        calls.append(kw['ts_code'])
        return [dict(ts_code=kw['ts_code'], ann_date='20251015', end_date='20250930', roe=8,
                     eps=1, ocfps=1, debt_to_assets=85)]

    return now, scope, codes, provider, calls


def test_latest_completed_not_calendar_today(market):
    now, _, _, provider, _ = market
    assert vd.latest_session(now.replace(hour=14), provider)[0] == '2026-01-02'
    with pytest.raises(ValueError):
        vd.latest_session(now, lambda *a, **kw: [])


def test_no_panel_no_pe_reserve_and_disclosure_delta(tmp_path, market):
    now, scope, codes, provider, calls = market
    r = vd.run(tmp_path, scope, now=now, provider=provider)
    assert r['scan']['batch_size'] == 16 and r['sweep']['unavailable'] == 1
    assert vd.run(tmp_path, scope, now=now, provider=provider) == r
    assert len(calls) == 16
    snapshot = load(scope)
    snapshot['holdings'] = dict.fromkeys(codes[:-1])
    result = rw.assign(tmp_path, snapshot, 'isolated')
    item, = result['items']
    assert item['code'] == codes[-1] and item['discovery']['value_inputs']['pe_ttm'] is None
    assert item['discovery']['risk']['status'] == 'reject'
    calls.clear()
    newer = vd.run(tmp_path, scope, now=now + timedelta(days=1), provider=provider)
    assert newer['sweep']['financial_reused'] == 15 and calls == [codes[0]]
    assert rw.assign(tmp_path, snapshot, 'isolated') == result
    assert vd.run(tmp_path, scope, now=now, provider=provider) == r
    assert rw.read(rw.pointer(tmp_path, 'pool')) == newer['scan']


def test_errors_never_publish_resume_only_provider_errors(tmp_path, market):
    now, scope, codes, provider, calls = market

    def outage(api, **kw):
        if api == 'fina_indicator' and kw['ts_code'] == codes[0]:
            raise RuntimeError('provider outage')
        return provider(api, **kw)
    stamp = now.date().isoformat()
    first = sweep(tmp_path, stamp, attempts=1, provider=outage)
    assert first['provider_failures'] == [codes[0]]
    r = vd.run(tmp_path, scope, now=now, provider=provider)
    assert r['sweep']['total_requests'] == 17
    assert calls.count(codes[-1]) == 1
    with pytest.raises(RuntimeError, match='provider_error=1'):
        vd.run(tmp_path, scope, now=now + timedelta(days=1), provider=outage)
    assert rw.read(rw.pointer(tmp_path, 'pool')) == r['scan']
    assert not (tmp_path / 'research-work').exists()


def test_same_session_does_not_replace_batch(tmp_path, market):
    now, scope, _, provider, _ = market
    r = vd.run(tmp_path, scope, now=now, provider=provider)
    newer = dict(r['scan'], source_run_id='second', decision_at=vd.stamp())
    assert rw.publish(tmp_path, load(scope), newer, lambda: pytest.fail('rerank')) == r['scan']


def test_no_empty_success(tmp_path, market):
    now, scope, _, provider, _ = market
    with pytest.raises(ValueError, match='no usable current'):
        vd.run(tmp_path, scope, now=now, provider=lambda api, **kw: [] if api == 'fina_indicator' else provider(api, **kw))
    assert not rw.pointer(tmp_path, 'pool').exists()


def test_shadow_closes_once_and_attaches_to_real_assign(tmp_path, market, monkeypatch):
    from mt1 import value_evidence as ve, value_forward as vf
    now, scope, codes, provider, calls = market
    result = vd.run(tmp_path, scope, now=now, provider=provider)
    root = tmp_path / 'shadow'
    monkeypatch.setattr(vd, 'ROOT', root)
    monkeypatch.setattr(ve, 'seller_codes', lambda *a: codes[-1:])
    monkeypatch.setattr(vf, 'record_session', lambda *a, **kw: {'gaps': []})
    def sample(root, asof, codes, **kw):
        return {c: {'business': '来源原文', 'asof': asof, 'periods': [], 'errors': []} for c in codes}
    monkeypatch.setattr(ve, 'collect', sample)
    out = vd.shadow(result, tmp_path, scope, root=root)
    assert out['coverage'] == len(codes) and not out['provider_errors']
    monkeypatch.setattr(ve, 'collect', lambda *a, **kw: pytest.fail('repeated evidence'))
    assert vd.shadow(result, tmp_path, scope, root=root) == out
    plan = rw.assign(tmp_path, load(scope), 'isolated')
    assert plan['items'][0]['value_research']['main_business_original'] == '来源原文'
    assert plan['items'][0]['value_research']['risk']['status'] == 'reject'
    assert rw.assign(tmp_path, load(scope), 'isolated') == plan


def test_exhausted_failure_resumes_without_repeating_other_stocks(tmp_path, market):
    now, scope, codes, provider, calls = market
    def fail_one(api, **kw):
        if api == 'fina_indicator' and kw['ts_code'] == codes[0]:
            raise RuntimeError('outage')
        return provider(api, **kw)
    with pytest.raises(RuntimeError, match='provider_error=1'):
        vd.run(tmp_path, scope, now=now, provider=fail_one)
    calls.clear()
    result = vd.run(tmp_path, scope, now=now, provider=provider)
    assert calls == [codes[0]]
    assert result['sweep']['total_requests'] == len(codes) + 3


def test_new_financial_dimensions_do_not_change_v1():
    rows = [dict(end_date='20250930', ann_date='20251015', eps=1, roic=x) for x in (0, 20)]
    assert vd.financial(rows, '20260101')['current']['eps'] == 1
    rows[0]['eps'] = 3
    assert vd.financial(rows, '20260101')['current'] is None
