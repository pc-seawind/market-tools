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


METRICS = {'revenue': 'income', 'n_income': 'income', 'n_cashflow_act': 'cashflow'}


def _quarter_ends(baseline, cutoff, targets):
    """Keep earlier forecast targets separate from the ordinary forward calendar."""
    yield from sorted(d for d in targets if d <= baseline)
    year, month = baseline.year, ((baseline.month - 1) // 3 + 1) * 3
    while True:
        end = date(year, month, monthrange(year, month)[1])
        if end > baseline:
            yield end
            if end >= cutoff:
                return
        if month == 12:
            year, month = year + 1, 3
        else:
            month += 3


def _realization(at, asof, evidence, estimate):
    """Observe future quarters and already ended targets not published at freeze."""
    frozen = instant(at)
    baseline = frozen.astimezone(CN).date()
    cutoff = day(asof)
    reports = {}
    for r in evidence.get('periods', []):
        end = day(r['end_date'])
        if end >= cutoff:
            continue
        # The income statement and cash flow statement can arrive on different dates.
        clocks = r.get('disclosures', {})
        visible = {k: v for k, v in clocks.items() if day(v) < cutoff}
        if not visible and day(r['ann_date']) >= cutoff:
            continue
        report = dict(r, disclosures=visible, ann_date=max(visible.values(), default=r['ann_date']))
        for field, api in (*METRICS.items(), ('profit_dedt', 'fina_indicator')):
            if clocks and api not in visible:
                report[field] = None
        reports[end] = report

    # The first production vintage froze only the full-year net income proxy.
    # Never refit the other two measures to an old cohort.
    predictions = list(estimate.get('forecasts', []))
    if estimate.get('independent') is not None:
        predictions.append({'end_date': f"{estimate['fiscal_year']}1231", 'metric': 'n_income',
                            'value': estimate['independent'], 'basis': 'consolidated_ytd',
                            'unit': 'CNY', 'method': estimate.get('method')})
    targets = {}
    for p in predictions:
        if p.get('end_date') and p['metric'] in METRICS:
            stamp = p.get('frozen_at', estimate.get('frozen_at', at))
            forecast = dict(p, frozen_at=stamp.isoformat() if isinstance(stamp, datetime) else stamp)
            targets.setdefault(day(p['end_date']), {}).setdefault(p['metric'], []).append(forecast)
    results = []
    ends = set(_quarter_ends(baseline, cutoff, targets))
    for end in sorted(ends.union(targets)):
        if results and end > cutoff and end not in targets:
            continue
        actual = reports.get(end, {})
        prior = reports.get(end.replace(year=end.year - 1), {})
        if (prior.get('basis', 'consolidated_ytd') != actual.get('basis', 'consolidated_ytd')
                or prior.get('unit', 'CNY') != actual.get('unit', 'CNY')):
            prior = {}
        record = {'period': end.isoformat(), 'basis': actual.get('basis', 'consolidated_ytd'),
                  'unit': actual.get('unit', 'CNY'),
                  'status': ('not_matured' if cutoff < end else
                             'disclosed' if actual else 'awaiting_disclosure_or_evidence'),
                  'ann_date': actual.get('ann_date'), 'disclosures': actual.get('disclosures', {}),
                  'observed_asof': actual.get('observed_asof'),
                  'sources': actual.get('sources', evidence.get('sources', [])) if actual else [], 'metrics': {}}
        for field, api in METRICS.items():
            value = actual.get(field)
            seen = actual.get('observed_by_table', {}).get(api)
            metric = {'first_seen_at': actual.get('first_seen_by_table', {}).get(api),
                      'observed_asof': seen, 'actual': value, 'prior_year': prior.get(field),
                      'disclosed': record['disclosures'].get(api, actual.get('ann_date') if value is not None else None),
                      'frozen_estimate': None, 'difference': None, 'gaps': []}
            if value is None:
                metric['gaps'].append('actual_missing')
            forecasts = targets.get(end, {}).get(field, [])
            # Date-only actuals become readable the following day, but a
            # forecast made on the publication date cannot prove precedence.
            if forecasts and metric['disclosed'] and day(metric['disclosed']) <= baseline:
                metric['gaps'].append('not_pre_disclosure')
                record['metrics'][field] = metric
                continue
            matched = [p for p in forecasts if p['basis'] == record['basis'] and p['unit'] == record['unit']
                       and p['value'] is not None
                       and instant(p['frozen_at']) <= frozen
                       and instant(p.get('first_seen_at', estimate.get('first_seen_at', at))) <= frozen]
            if len(matched) == 1:
                metric.update(frozen_estimate=matched[0]['value'], forecast=matched[0])
                if value is not None:
                    metric['difference'] = value - matched[0]['value']
            else:
                metric['gaps'].append('no_frozen_forecast' if not forecasts else
                                      'incomparable_forecast' if not matched else 'ambiguous_forecast')
            record['metrics'][field] = metric
        if end <= baseline and not any(m['frozen_estimate'] is not None for m in record['metrics'].values()):
            continue
        profit = record['metrics']['n_income']
        record.update(cumulative_net_income=profit['actual'], prior_year_cumulative=profit['prior_year'],
                      profit_dedt=actual.get('profit_dedt'), frozen_estimate=profit['frozen_estimate'],
                      difference=profit['difference'])
        results.append(record)
    return results


def _members(cohort):
    return dict.fromkeys(cohort['v1'] + cohort['v2'] + cohort.get('common_comparison', {}).get('v1', []))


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


def _distribution(items):
    from statistics import median
    values = [v for v in items if v is not None]
    if not values:
        return {'n': 0}
    return dict(n=len(values), mean=sum(values)/len(values), worst=min(values),
                median=median(values), best=max(values))


def _summary(rows, group, contract):
    result = {}
    for horizon in contract['horizons']:
        values = [rows[c]['horizons'][horizon] for c in group]
        counts = Counter(v['status'] for v in values)
        stats = {'counts': counts, 'members': len(group), 'clock': 'table_first_seen_at_close'}
        for key in ('price_return', 'net_return'):
            numbers = [v.get(key) for v in values]
            stats[key] = sum(numbers) / len(group) if group and None not in numbers else None
        stats['csi'] = _distribution(v.get('price_excess', {}).get('csi300') for v in values)
        stats['peers'] = _distribution(v.get('peer_group', {}).get('excess') for v in values)
        stats['drawdown'] = _distribution(v.get('max_drawdown') for v in values)
        stats['exits'] = 0
        forecasts = {field: dict(frozen=0, actual=0, pending=0, missing=0, above=0, equal=0, below=0) for field in METRICS}
        for code, window in zip(group, values):
            row = rows[code]
            end = window.get('end')
            if any(e['stage'] == 'exit' and (not end or instant(e['at']) <= instant(end+'T15:00:00+08:00'))
                           for e in row.get('events', [])):
                stats['exits'] += 1
            for q in row.get('quarters', []):
                for field, m in q['metrics'].items():
                    if m['frozen_estimate'] is None:
                        continue
                    tally = forecasts[field]
                    tally['frozen'] += 1
                    delta = m['difference']
                    seen = m.get('first_seen_at')
                    if window['status'] == 'not_matured' or (end and day(q['period']) > day(end)):
                        tally['pending'] += 1
                        continue
                    if (not end or delta is None or not m['disclosed'] or day(m['disclosed']) >= day(end)
                            or not seen or instant(seen, date_bound='end') > instant(end+'T15:00:00+08:00')
                            or (m.get('observed_asof') and day(m['observed_asof']) > day(end))):
                        tally['missing'] += 1
                        continue
                    tally['actual'] += 1
                    tally['above' if delta > 0 else 'below' if delta < 0 else 'equal'] += 1
        stats['forecasts'] = forecasts
        result[horizon] = stats
    return result


def report_windows(base, asof):
    """Project the recorded observation. No refresh, replay or cohort writes."""
    if not asof or not (base / 'registry.json').exists():
        return {}
    dates = [d for d in read(base / 'registry.json') if d <= asof]
    if not dates:
        return {}
    # A registered freeze can precede the session observation; consume only published days.
    complete = next((d for d in reversed(dates) if (base/d/'daily.json').exists()), None)
    if complete is None:
        return {}
    observation = read(base / 'observations' / (complete + '.json'))
    reports = {}
    for stamp, observed in observation['cohorts'].items():
        cohort = read(base / stamp / 'receipt.json')
        if cohort['mode'] != 'forward':
            continue
        rows = observed['rows']
        groups = dict(cohort['routes'])
        common = cohort.get('common_comparison')
        if common is None:
            # First vintage: derive membership only from the immutable freeze.
            from .value_shadow import coverage_report
            folder = base / stamp
            common = coverage_report(read(folder/'long_term_value_v1.json')['ranking'],
                                     read(folder/'evidence.json'),
                                     read(folder/'value_v2_shadow.json')['findings'], {})['common_comparison']
            comparison = dict(common_origin='reconstructed', reconstructed_common=common)
        else:
            groups.update(common_v1=common['v1'], common_v2=common['v2'])
            comparison = dict(common_origin='frozen', eligible=common['eligible'], overlap=common['overlap'])
        table = {}
        for key, members in groups.items():
            saved = observed['summary'].get(key)
            if saved and next(iter(saved.values())).get('clock') == 'table_first_seen_at_close':
                table[key] = saved
                continue
            for c in members:
                if 'quarters' not in rows[c]:
                    rows[c]['quarters'] = _realization(cohort['frozen_at'], observation['asof'], {},
                                                       cohort['estimates'].get(c, {}))
            table[key] = _summary(rows, members, cohort['contract'])
        multiplicity = Counter(c for group in cohort['routes'].values() for c in group)
        reports[stamp] = dict(asof=observation['asof'], **comparison,
                              route_unique=len(multiplicity),
                              multi_route=sum(n > 1 for n in multiplicity.values()), table=table)
    return reports


def render_windows(reports):
    if not reports:
        return ''
    labels = dict(repair='修复', growth='成长', cycle='周期', expectation='预期',
                  common_v1='同池V1', common_v2='同池V2')
    lines = ['**冻结前瞻｜V1 原序与 V2 四路对照，不代表实配，不含历史重建**',
             '超额为不复权价格差的有效样本均值；同行剔除自身，非申万指数。回撤为个股最差/中位/最好，不是组合回撤；括号为有效数。',
             '退出仍保留在发现组（未满窗统计至观察日）。依次列收入、合并净利、经营现金流：窗末可比数/冻结预测数（高/平/低；未到期/未披露或缺失），无冻结预测记 —。']

    def show(d, keys):
        return '/'.join(f'{d[k]:.1%}' for k in keys) + f"({d['n']})" if d['n'] else '—(0)'

    # Keep the newest cohort plus the most recent mature vintage per horizon.
    latest = max(reports)
    horizons = reports[latest]['table']['repair']
    include = {latest: set(horizons)}
    for h in horizons:
        for stamp in sorted(reports, reverse=True):
            if any(g[h]['counts'].get('observed_raw') for g in reports[stamp]['table'].values()):
                include.setdefault(stamp, set()).add(h)
                break
    for stamp in sorted(include, reverse=True):
        r = reports[stamp]
        heading = f"{stamp} → {r['asof']}｜四路去重 {r['route_unique']}，多路重合 {r['multi_route']}。"
        if r['common_origin'] == 'frozen':
            heading += f"事前冻结同池可评 {r['eligible']}，等预算交集 {len(r['overlap'])}。"
        else:
            heading += '本批未事前冻结同池组合，仅列四路。'
        lines += ['', heading,
                  '|窗口|组|总/未满/缺价或锚点/退出|沪深300超额|同行超额|个股最大回撤|兑现/冻结（高/平/低；待/缺）|',
                  '|---|---|---|---|---|---|---|']
        for h in r['table']['repair']:
            if h not in include[stamp]:
                continue
            for key, group in r['table'].items():
                s = group[h]
                pending = s['counts'].get('not_matured', 0)
                missing = s['members'] - pending - s['counts'].get('observed_raw', 0)
                f = '；'.join(f"{m['actual']}/{m['frozen']}({m['above']}/{m['equal']}/{m['below']};{m['pending']}/{m['missing']})"
                             if m['frozen'] else '—/0' for m in (s['forecasts'][k] for k in METRICS))
                lines.append(f"|{h}|{labels[key]}|{s['members']}/{pending}/{missing}/{s['exits']}|"
                             f"{show(s['csi'], ['mean'])}|{show(s['peers'], ['mean'])}|"
                             f"{show(s['drawdown'], ['worst','median','best'])}|{f}|")
    for stamp, r in reports.items():
        if r['common_origin'] == 'reconstructed':
            common = r['reconstructed_common']
            lines += ['', '**同池事后重建｜不计入冻结前瞻，不统计表现**',
                      f"{stamp} 共同可评 {common['eligible']}，V1/V2 各 {common['matched_budget']}，"
                      f"交集 {len(common['overlap'])}。"]
    return '\n'.join(lines)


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
        members = {code for r in cohorts for code in _members(r)}
        # Use the original vintage, not whatever is classified in the same sector today.
        groups_by_date = {}
        prices_needed = members.copy()
        for cohort in cohorts:
            original = read(Path(cohort['path']) / 'evidence.json')
            groups = {code: original[code].get('sw', {}).get('peer_codes', [])
                      for code in _members(cohort) if code in original}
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
            for code in _members(cohort):
                sw = cohort['sw'].get(code)
                peers = groups_by_date[stamp].get(code, ())
                clearance = clearances.get(code)
                row = observe(code, at, asof, sessions, sw=sw, peers=peers, contract=contract, clearance=clearance)
                row['stage'] = 'discovery'
                row['quarters'] = _realization(at, asof, evidence.get(code, {}), cohort['estimates'].get(code, {}))
                row['quarter'] = next((q for q in reversed(row['quarters']) if q['status'] == 'disclosed'), row['quarters'][-1])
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
            if 'common_comparison' in cohort:
                groups.update({'common_' + name: cohort['common_comparison'][name] for name in ('v1', 'v2')})
            outcomes[stamp] = {'frozen_at': at, 'rows': rows,
                               'summary': {k: _summary(rows, members, contract) for k, members in groups.items()}}
        result = {'asof': asof, 'path': str(dest), 'cohorts': outcomes,
                  'recorded_at': datetime.now(timezone.utc).isoformat(), 'mode': 'forward_observation_only'}
        atomic_json(dest, result)
        return result
