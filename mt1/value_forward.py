"""Forward observations for frozen CN research cohorts, never trades.

Each day is registered once. Missing sessions, prices or corporate action
clearance remain visible; no synthetic close, exit, promotion or total return.
"""
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from subprocess import TimeoutExpired

from .candidates import day, number
from .data import api, atomic_json
from .forward import CONTRACT as MT11
from .research_tasks import timeline
from .research_work import lock, read
from .review_time import CN, instant

CSI = '000300.SH'
CONTRACT = {
    'basis': 'CNY，不复权收盘；事实发生日之后首个有成交收盘的交易日，仅作观察',
    'horizons': ['20d', '40d', '60d', '6m', '12m'],
    'maturity': '基准日后交易日数；自然月末截尾，遇休市顺至首个交易日',
    'indices': '沪深300、冻结的申万三级；同日价格指数，不含红利',
    'drawdown': '基准到观察日不复权收盘相对区间内前高的最小变动',
    'entry_bps': MT11['entry_cost_bps'], 'exit_bps': MT11['exit_cost_bps'],
    'fees': '沿用 MT11 单边费用假设，不是实际费率或成交收益',
    'actions': '因子变动仅提示公司行动，不能证明分红税及再投资；未取得全窗核实不计算净收益',
}


def _session(asof, daily, factors, indices, sources):
    def values(rows, field):
        return {r['ts_code']: v for r in rows if r['trade_date'] == asof.replace('-', '')
                and (v := number(r[field])) is not None and v > 0}
    prices = values([r for r in daily if (number(r['vol']) or 0) > 0], 'close')
    if not prices:
        raise ValueError('no traded unadjusted closes for ' + asof)
    return {'date': asof, 'closes': prices, 'factors': values(factors, 'adj_factor'),
            'indices': values(indices, 'close'), 'sources': sources, 'gaps': []}


def session_from_panel(panel, asof, index_asof):
    stamp = asof.replace('-', '')
    files = [Path(panel) / f'{name}-{d}.json' for name, d in
             [('daily', stamp), ('adj_factor', stamp), ('index_daily', index_asof.replace('-', ''))]]
    return _session(asof, *(read(p)['rows'] for p in files), [str(p) for p in files])


def record_session(root, asof, *, panel=None, calendar=None):
    """Reuse the MT11 per-API files or fetch only today's independent cross-section."""
    dest = Path(root) / 'sessions' / (asof + '.json')
    date_key = asof.replace('-', '')
    with lock(dest.parent):
        if dest.exists():
            return read(dest)
        raw = Path(root) / 'market' / asof
        sources = []

        def get(name, **params):
            path = raw / (name + '-' + date_key + '.json')
            if panel and name in ('daily', 'adj_factor', 'index_daily') and (Path(panel) / path.name).exists():
                path = Path(panel) / path.name
            if not path.exists():
                rows = api(name, **params)
                atomic_json(path, {'api': name, 'params': params, 'rows': rows,
                                   'fetched_at': datetime.now(timezone.utc).isoformat()})
            sources.append(str(path))
            return read(path)['rows']

        if calendar is None:
            calendar = get('trade_cal', exchange='SSE', start_date=date_key, end_date=date_key)
        previous = next((r.get('pretrade_date') for r in calendar if r['cal_date'] == date_key), None)
        if not previous:
            raise ValueError('missing SSE previous session: ' + asof)
        daily = get('daily', trade_date=date_key, fields='ts_code,trade_date,close,vol')
        gaps, aux = [], {}
        for name, extra in (('adj_factor', {}), ('index_daily', {'ts_code': CSI}), ('sw_daily', {})):
            try:
                aux[name] = get(name, trade_date=date_key, **extra)
            except (RuntimeError, TimeoutExpired, ValueError) as err:
                gaps.append(f'{name}: {err}')
                aux[name] = []
        row = _session(asof, daily, aux['adj_factor'], aux['index_daily'] + aux['sw_daily'], sources)
        row.update(previous=day(previous).isoformat(), gaps=gaps)
        atomic_json(dest, row)
        return row


def _month(d, n):
    year, m = divmod(d.month - 1 + n, 12)
    year += d.year
    return date(year, m + 1, min(d.day, monthrange(year, m + 1)[1])).isoformat()


def interval(code, sw, rows, contract, clearance, *, peers=(), peer_since=None):
    first, last = rows[0], rows[-1]
    start, end = first['date'], last['date']
    prices = [r['closes'].get(code) for r in rows]
    factors = [r['factors'].get(code) for r in rows]
    result = {'end': end, 'end_close': prices[-1], 'price_return': None, 'net_return': None,
              'max_drawdown': None, 'index_return': {}, 'price_excess': {}}
    if peers:
        # An event predating the first visible membership keeps its own anchor.
        # Only compare the overlapping period, including for withdrawal and exit.
        eligible = [r for r in rows if (not peer_since or
                    instant(r['date'] + 'T15:00:00+08:00') >= instant(peer_since))]
        start_row = next((r for r in eligible if code in r['closes']), None)
        comparison = {'members': len(peers), 'paired': 0, 'price_return': None,
                      'excess': None, 'visible_at': peer_since, 'start': None,
                      'end': end, 'status': 'awaiting_visible_close'}
        if start_row:
            a = start_row['closes']
            comparison.update(start=start_row['date'], status='anchor_only',
                              paired=sum(c in a and c in last['closes'] for c in peers))
            if start_row['date'] < end:
                stock = prices[-1] / a[code] - 1 if prices[-1] is not None else None
                comparison.update(peer_comparison(peers, a, last['closes'], stock))
                comparison.update(stock_price_return=stock, status=(
                    'stock_missing' if stock is None else
                    'peer_missing' if comparison['price_return'] is None else 'observed'))
        result['peer_group'] = comparison
    result['price_return_after_fees'] = None
    if prices[-1] is None:
        return {**result, 'status': 'end_price_missing', 'corporate_actions': 'incomplete_price_window'}
    if start == end:
        return {**result, 'status': 'anchor_only', 'corporate_actions': 'not_verified'}
    price_return = prices[-1] / prices[0] - 1
    result.update(status='observed_raw', price_return=price_return,
                  missing_prices=[r['date'] for r, p in zip(rows, prices) if p is None])
    if not result['missing_prices']:
        peak, maximum = prices[0], 0.
        for p in prices:
            peak = max(peak, p)
            maximum = min(maximum, p / peak - 1)
        result['max_drawdown'] = maximum
    for key, index in [('csi300', CSI), ('industry', sw)]:
        a, b = first['indices'].get(index), last['indices'].get(index)
        result['index_return'][key] = b / a - 1 if a and b else None
        result['price_excess'][key] = price_return - (b / a - 1) if a and b else None
    # Appended reviews are newest first. An unresolved overlapping review
    # cannot be bypassed by an older clearance.
    if isinstance(clearance, (list, tuple)):
        clearance = next((r for r in clearance if day(r['end_date']) >= day(start)
                          and day(r['start_date']) <= day(end)), None)
    if clearance:
        # Preserve the finding even when this interval cannot use it for net performance.
        result['action_review'] = clearance
    action = 'not_verified'
    if len(set(factors) - {None}) > 1:
        action = 'adjustment_changed'
    elif None in factors:
        action = 'missing_factor'
    elif result['missing_prices']:
        action = 'incomplete_price_window'
    elif (clearance and clearance['actions_status'] == 'none_verified'
          and clearance.get('code') == code
          and clearance.get('listing_status') == 'listed'
          and clearance.get('suspension_status') == 'none_verified'
          and clearance.get('checked_at')
          and instant(clearance['checked_at']) >= instant(end + 'T15:00:00+08:00')
          and day(clearance['start_date']) <= day(start) and day(clearance['end_date']) >= day(end)
          and clearance['sources']):
        action = 'none_verified'
        result['price_return_after_fees'] = prices[-1] * (1 - contract['exit_bps']/10000) / (
            prices[0] * (1 + contract['entry_bps']/10000)) - 1
        result['net_return'] = result['price_return_after_fees']
        result['action_sources'] = clearance['sources']
        result['checked_at'] = clearance.get('checked_at')
    result['corporate_actions'] = action
    return result


def peer_comparison(peers, first, last, stock_return):
    """Separate from the SW index. Do not drop suspended peers from the denominator."""
    changes = [last[c] / first[c] - 1 for c in peers if first.get(c) and last.get(c)]
    value = sum(changes) / len(peers) if peers and len(changes) == len(peers) else None
    return {'basis': '冻结的申万三级同业（剔除自身），等权不复权价格变动，非申万指数',
            'members': len(peers), 'paired': len(changes), 'price_return': value,
            'excess': stock_return - value if stock_return is not None and value is not None else None}


def observe(code, at, asof, sessions, *, sw=None, peers=(), peer_since=None, contract=CONTRACT, clearance=None):
    """Only use ordered SSE trading sessions already observed by asof."""
    since = instant(at).astimezone(CN).date().isoformat()
    result = {'observed_from': at, 'sw': sw, 'anchor_date': None,
              'missing_before_anchor': [], 'horizons': {
                  h: {'status': 'not_matured', 'net_return': None} for h in contract['horizons']}}
    rows = []
    for s in sessions:
        if not since < s['date'] <= asof:
            continue
        if s['previous'] > (rows[-1]['date'] if rows else since):
            result['missing_session'] = s['previous']
            break
        rows.append(s)
    if not result.get('missing_session') and asof > since and (not rows or rows[-1]['date'] != asof):
        result['missing_session'] = asof
    idx = next((i for i, s in enumerate(rows) if code in s['closes']), len(rows))
    result['missing_before_anchor'] = [s['date'] for s in rows[:idx]]
    rows = rows[idx:]
    if rows:
        anchor = rows[0]['date']
        result.update(anchor_date=anchor, anchor_close=rows[0]['closes'][code])
        for h in contract['horizons']:
            n = int(h[:-1])
            if h.endswith('m'):
                boundary = _month(day(anchor), n)
                n = next((i for i, s in enumerate(rows) if s['date'] >= boundary), len(rows))
            if n < len(rows):
                result['horizons'][h] = interval(code, sw, rows[:n+1], contract, clearance,
                                                 peers=peers, peer_since=peer_since)
    if result.get('missing_session') or (not rows and result['missing_before_anchor']):
        for r in result['horizons'].values():
            if r['status'] == 'not_matured':
                r['status'] = 'session_missing' if result.get('missing_session') else 'anchor_missing'
    return result


def _realization(at, asof, evidence, estimate):
    """First subsequent disclosed quarter: actual, not annualised or backfilled."""
    baseline = instant(at).astimezone(CN).date()
    year, quarter = baseline.year, (baseline.month - 1) // 3
    end = date(year, quarter * 3 + 3, (31, 30, 30, 31)[quarter])
    if end <= baseline:
        end = day(_month(end, 3))
        end = end.replace(day=monthrange(end.year, end.month)[1])
    result = {'period': end.isoformat(), 'status': 'not_matured'}
    if day(asof) <= end:
        return result
    reports = {day(r['end_date']): r for r in evidence.get('periods', []) if day(r['ann_date']) <= day(asof)}
    if end not in reports:
        return {**result, 'status': 'awaiting_disclosure_or_evidence'}
    actual = reports[end]
    prior = reports.get(end.replace(year=end.year-1), {})
    result.update(status='disclosed', ann_date=actual['ann_date'], cumulative_net_income=actual.get('n_income'),
                  prior_year_cumulative=prior.get('n_income'), profit_dedt=actual.get('profit_dedt'),
                  sources=evidence['sources'])
    if end.month == 12 and estimate.get('fiscal_year') == end.year:
        result['frozen_estimate'] = estimate['independent']
        if actual.get('n_income') is not None:
            result['difference'] = actual['n_income'] - estimate['independent']
    return result


def _events(entries):
    """Event identity, not latest status: exits do not erase earlier admissions."""
    result = [{'stage': 'start', 'request_id': r['request_id'], 'at': r['recorded_at'], 'code': r['code']}
              for kind, r in entries if kind == 'research-task' and r['action'] == 'start']
    from .research_observations import legs
    for leg in legs([r for kind, r in entries if kind == 'research']):
        event, stop = leg['start'], leg['stop']
        stage = 'exit' if leg['kind'] == 'post_exit' else leg['kind']
        result.append({'stage': stage, 'request_id': event['request_id'], 'at': event['recorded_at'],
                       'code': event['code'], 'episode_id': event.get('episode_id'),
                       'stop_at': stop and stop['recorded_at']})
    return sorted(result, key=lambda r: instant(r['at']))


def _summary(rows, group, contract):
    result = {}
    for horizon in contract['horizons']:
        values = [rows[c]['horizons'][horizon] for c in group]
        counts = Counter(v['status'] for v in values)
        stats = {'counts': counts, 'members': len(group)}
        for key in ('price_return', 'net_return'):
            numbers = [v.get(key) for v in values]
            stats[key] = sum(numbers) / len(group) if group and None not in numbers else None
        result[horizon] = stats
    return result


def update(root, scope_path, asof, evidence, *, state=None):
    """One immutable observation per date, no company-state writes or historical replay."""
    scope = read(Path(scope_path))
    epoch = scope.get('epoch') or scope['scope_epoch']
    base = Path(root) / 'forward' / epoch
    dest = base / 'observations' / (asof + '.json')
    with lock(base):
        if dest.exists():
            return read(dest)
        index = read(base / 'registry.json')
        cohorts = [read(base / d / 'receipt.json') for d in index if d <= asof]
        first = min(r['price_asof'] for r in cohorts)
        members = {code for r in cohorts for code in r['v1'] + r['v2']}
        # Use the original vintage, not whatever is classified in the same sector today.
        groups_by_date = {}
        prices_needed = members.copy()
        for cohort in cohorts:
            original = read(Path(cohort['path']) / 'evidence.json')
            groups = {code: original[code].get('sw', {}).get('peer_codes', [])
                      for code in set(cohort['v1'] + cohort['v2']) if code in original}
            groups_by_date[cohort['price_asof']] = groups
            for peers in groups.values():
                prices_needed.update(peers)
        clearances = {}
        if state is not None:
            source = Path(state) / 'forward' / 'issuer-clearances.json'
            if source.exists():
                clearances = {code: entry for code, entry in read(source).items()
                              if entry.get('checked_at') and instant(entry['checked_at']) <= datetime.now(timezone.utc)}
        sessions, cursor = [], asof
        while cursor > first:
            path = Path(root) / 'sessions' / (cursor + '.json')
            if not path.exists():
                break
            session = read(path)
            for key, required in (('closes', prices_needed), ('factors', members)):
                session[key] = {c: v for c, v in session[key].items() if c in required}
            sessions.append(session)
            cursor = session['previous']
        sessions.reverse()
        events = _events([(kind, event) for kind, event in timeline(scope_path, epoch)
                          if instant(event['recorded_at']).astimezone(CN).date() <= day(asof)])
        outcomes = {}
        for cohort in cohorts:
            stamp, at = cohort['price_asof'], cohort['frozen_at']
            contract = cohort['contract']
            rows = {}
            for code in dict.fromkeys(cohort['v1'] + cohort['v2']):
                sw = cohort['sw'].get(code)
                peers = groups_by_date[stamp].get(code, ())
                clearance = clearances.get(code)
                row = observe(code, at, asof, sessions, sw=sw, peers=peers, contract=contract, clearance=clearance)
                row['stage'] = 'discovery'
                row['quarter'] = _realization(at, asof, evidence.get(code, {}), cohort['estimates'].get(code, {}))
                row['events'] = []
                for event in events:
                    if event['code'] != code or instant(event['at']) <= instant(at):
                        continue
                    stop = event.get('stop_at')
                    through = asof
                    if stop:
                        through = next((s['date'] for s in reversed(sessions)
                                        if instant(s['date'] + 'T15:00:00+08:00') <= instant(stop)),
                                       instant(event['at']).astimezone(CN).date().isoformat())
                    performance = observe(code, event['at'], through, sessions, sw=sw, peers=peers,
                                          contract=contract, clearance=clearance)
                    if stop:
                        for horizon in performance['horizons'].values():
                            if horizon['status'] == 'not_matured':
                                horizon['status'] = 'closed_before_horizon'
                    row['events'].append({**event, **performance})
                rows[code] = row
            groups = {'v1': cohort['v1'], 'v2': cohort['v2'], **cohort['routes']}
            groups.update({'equal_' + name: cohort['comparison'][name] for name in ('v1', 'v2')})
            outcomes[stamp] = {'frozen_at': at, 'rows': rows,
                               'summary': {k: _summary(rows, members, contract) for k, members in groups.items()}}
        result = {'asof': asof, 'path': str(dest), 'cohorts': outcomes,
                  'recorded_at': datetime.now(timezone.utc).isoformat(), 'mode': 'forward_observation_only'}
        atomic_json(dest, result)
        return result
