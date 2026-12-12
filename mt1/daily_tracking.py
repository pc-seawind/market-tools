"""Read-only holdings/current-scope quotes, independent of legacy recommendation P&L."""
from datetime import datetime, timezone
import math
from .scope import load, counts
from .calendar import gate
from .data import cn_calendar, foreign_calendar


def market_of(code):
    return 'HK' if code.endswith('.HK') else 'CN' if code.endswith(('.SH', '.SZ', '.BJ')) else 'US'


def calendars(now):
    result = {}
    for market in ('CN', 'HK', 'US'):
        try:
            snapshot = cn_calendar(now) if market == 'CN' else foreign_calendar(now, market)
            result[market] = {**gate(snapshot, market, 'evening', now), 'calendar_input':snapshot}
        except Exception as e:
            result[market] = {'market': market, 'allowed': False, 'expected_date': None,
                              'reason': 'calendar_failed', 'error': str(e)}
    return result


def dated_bars(bars, expected):
    if not expected:
        raise ValueError('calendar expected_date missing')
    def day(row):
        d = str(row.get('date') or row.get('trade_date') or '').replace('-', '')
        return d
    target = expected.replace('-', '')
    rows = sorted((r for r in bars if day(r) <= target), key=day)
    if not rows or day(rows[-1]) != target:
        raise ValueError('quote_stale_or_missing: expected ' + expected)
    if not math.isfinite(float(rows[-1]['close'])) or float(rows[-1]['close']) <= 0:
        raise ValueError('invalid close')
    return rows


def kdj(bars, market):
    """Display only. Never used to gate research or change a plan."""
    rows = bars[-120:]
    series = rows[-1].get('series') if rows else None
    basis = {'CN': 'Tushare daily 不复权', 'US': 'Yahoo chart 原始收盘',
             'HK': {'qfqday': '腾讯 qfqday 前复权', 'day': '腾讯 day 原始日线（请求前复权）'}.get(
                 series, '腾讯请求前复权，历史归档未保留响应分支')}[market]
    result = {'kdj': None, 'kdj_basis': basis, 'kdj_status': 'insufficient_history',
              'kdj_period': '日线 9,3,3；至多120根，第9根前 K=D=50；仅作择时参考',
              'kdj_bars': len(rows)}
    if len(rows) < 9:
        return result
    k = d = 50.
    prices = []
    for row in rows:
        values = (row.get('high'), row.get('low'), row.get('close'))
        if any(v is None or not math.isfinite(float(v)) or float(v) <= 0 for v in values):
            return {**result, 'kdj_status': 'missing_ohlc'}
        high, low, close = map(float, values)
        if not low <= close <= high:
            return {**result, 'kdj_status': 'invalid_ohlc'}
        prices.append((high, low))
        if len(prices) < 9:
            continue
        hi = max(x[0] for x in prices[-9:])
        lo = min(x[1] for x in prices[-9:])
        if hi == lo:
            return {**result, 'kdj_status': 'zero_range'}
        k = (2 * k + 100 * (close - lo) / (hi - lo)) / 3
        d = (2 * d + k) / 3
    return {**result, 'kdj_status': 'ok', 'kdj': {'K': k, 'D': d, 'J': 3*k - 2*d}}


def track(scope_path=None, now=None, fetch=None, gates=None):
    from thesis_enrich_daily import fetch_daily_bars
    scope = load(scope_path)
    if scope is None:
        raise ValueError('daily tracking requires explicit scope')
    now = now or datetime.now(timezone.utc)
    gates = calendars(now) if gates is None else gates
    fetch = fetch or fetch_daily_bars
    rows = []
    inputs = {}
    monitor = scope.get('research_pool', {}).get('monitor_rows', [])
    for code, item in {**{r['code']: r for r in scope.get('research_pool', {}).get('monitor_rows', [])}, **scope['candidates'], **scope['recommendations'], **scope['holdings']}.items():
        market = market_of(code)
        g = gates[market]
        row = {'code': code, 'name': item.get('name'), 'market': market,
               'holding_status': 'confirmed' if code in scope['holdings'] else 'not_held',
               'research_pool_state': item.get('effective_state', 'watch' if code in scope['candidates'] else 'recommended' if code in scope['recommendations'] else None),
               'research_recorded_state': item.get('state', 'recommended' if code in scope['recommendations'] else 'watch'),
               'research_event_id': item.get('research_event_id') or item.get('request_id'),
               'research_only': code not in scope['holdings'],
               'research_monitor_episodes': [{'episode_id': r['episode_id'], 'state': r['state'], 'event_id': r['request_id']} for r in monitor if r['code'] == code],
               'actual_cost': None, 'original_recommendation_date': None, 'original_reference_price': None,
               'recommendation_return': None, 'personal_pnl': None,
               'condition_status': 'not_verified_no_current_research_evidence',
               'quote_date': None, 'close': None, 'market_gate': g, 'kdj': None, 'kdj_status': 'quote_unavailable',
               'basis': 'provider_daily_close_adjustment_not_verified; fees_not_included; not_total_return',
               'source': 'thesis_enrich_daily.fetch_daily_bars', 'fetched_at': now.isoformat()}
        try:
            raw_bars = fetch(code)
            inputs[code] = {'provider_parsed_bars':raw_bars,'raw_http_body':'not_captured','fetched_at':now.isoformat()}
            bars = dated_bars(raw_bars, g.get('expected_date'))
            row.update(kdj(bars, market))
            row.update(status='ok', quote_date=g['expected_date'], close=float(bars[-1]['close']),
                       pct_today=(float(bars[-1]['close'])/float(bars[-2]['close'])-1)*100 if len(bars)>1 and float(bars[-2]['close'])>0 else None)
        except Exception as e:
            row.update(status='failed', error=str(e))
        rows.append(row)
    errors = [r for r in rows if r['status'] == 'failed']
    return {'asof': now.isoformat(), 'tracking_scope': counts(scope), 'markets': gates,
            'research_pool': scope.get('research_pool'),
            'research_performance': scope.get('research_pool', {}).get('performance'),
            'research_review_queue': scope.get('research_pool', {}).get('review_queue', []),
            'status': 'partial' if errors else 'ok', 'rows': rows, 'inputs':inputs,
            'failed': errors, 'historical_performance_included': False, 'read_only': True}
