"""CN value research producer. Only the existing investment report jobs claim work."""
from datetime import datetime, timedelta
from pathlib import Path

from .candidates import day
from .data import atomic_json
from .parallel import financial, risks
from .research_work import lock, publish, read
from .review_time import CN
from .scope import load
from .sweep import fetch, stamp, sweep

ROOT = Path.home() / 'work/data/market-tools/value-v2'


def latest_session(now, provider):
    today = now.astimezone(CN).date()
    rows = provider('trade_cal', exchange='SSE', start_date=(today - timedelta(days=30)).strftime('%Y%m%d'),
                    end_date=today.strftime('%Y%m%d'), fields='cal_date,is_open,pretrade_date')
    if not any(day(r['cal_date']) == today for r in rows):
        raise ValueError('SSE calendar missing today')
    complete = [day(r['cal_date']) for r in rows if r['is_open'] == '1'
                and (day(r['cal_date']) < today or now.astimezone(CN).hour >= 15)]
    if not complete:
        raise ValueError('no completed SSE session')
    return max(complete).isoformat(), rows


def financial_index(state, asof, stocks):
    """Register financial source paths independently of PE or technical eligibility."""
    directory = state / 'sweeps'
    path = directory / 'financial-latest.json'
    root = directory / asof
    with lock(directory):
        if path.exists() and read(path)['asof'] >= asof:
            return
        symbols = {}
        for stock in stocks:
            code = stock['ts_code']
            meta = read(root / 'symbols' / (code + '.json'))
            if 'provider_error' in meta['reasons']:
                continue
            symbols[code] = {'path': meta.get('reused_from') or str(root / f'financial-{code}.json'),
                             'data_hash': meta['data_hash'], 'fetched_at': meta['fetched_at']}
        atomic_json(path, {'asof': asof, 'symbols': symbols})


def snapshot_rows(directory, stocks, asof):
    daily = {r['ts_code']: r for r in read(directory / 'daily_basic.json')}
    rows = []
    for stock in stocks:
        code = stock['ts_code']
        quote = daily.get(code, {})
        reports = read(directory / f'financial-{code}.json')
        f = financial(reports, asof)
        rows.append({'code': code, 'name': stock['name'], 'industry': stock.get('industry'),
                     'daily': quote, 'financial': f, 'risk': risks(stock, quote, f, asof)})
    if not any(row['financial']['current'] for row in rows):
        raise ValueError('no usable current financial statements')
    return rows


def register_day(state, scope_path, asof, provider=fetch):
    directory = state / 'sweeps' / asof
    summary_path = directory / 'summary.json'
    summary = read(summary_path) if summary_path.exists() else None
    if not summary or not summary['complete'] or summary['unavailable_reasons'].get('provider_error'):
        summary = sweep(state, asof, attempts=3, provider=provider, resume_errors=True)
    if not summary['complete'] or summary['unavailable_reasons'].get('provider_error'):
        raise RuntimeError(f"sweep incomplete: remaining={summary['pending']}, "
                           f"provider_error={summary['unavailable_reasons'].get('provider_error', 0)}; {summary_path}")
    scope = load(scope_path)
    stocks = read(directory / 'stock_basic.json')
    key = asof.replace('-', '')
    scan = publish(state, scope, {
        'scope_epoch': scope['epoch'], 'price_asof': key, 'source_run_id': 'value-' + key,
        'decision_at': stamp(), 'universe': summary['universe_size'], 'ranking': 'long_term_value_v1',
        'source': str(directory),
    }, lambda: snapshot_rows(directory, stocks, key))
    if scan['price_asof'] > key:
        raise ValueError('a newer value batch is already registered')
    financial_index(state, asof, stocks)
    return {'asof': asof, 'scan': scan, 'sweep': summary, 'registered_at': stamp()}


def run(state, scope_path, *, now=None, provider=fetch):
    """Recover a completed seed in place. Never claim an investment run_id."""
    state = Path(state).resolve()
    now = now or datetime.now(CN)
    asof, calendar = latest_session(now, provider)
    root = state / 'research-handoff' / load(scope_path)['epoch'] / 'daily'
    with lock(root):
        receipt = root / (asof + '.json')
        if receipt.exists():
            return read(receipt)
        result = register_day(state, scope_path, asof, provider)
        result['calendar'] = calendar
        atomic_json(receipt, result)
        return result


def rotation(base, asof, ranked, priority, resume=()):
    """FIFO by code, with first attempts ahead of repeats. Consume only frozen days."""
    registry = base / 'registry.json'
    dates = read(registry) if registry.exists() else []
    prior = next((d for d in reversed(dates) if d < asof), None)
    pending, served = [], []
    if prior:
        last = read(base / prior / 'selection.json')
        if 'rotation_state' in last:
            pending = last['rotation_state']['pending']
            served = last['rotation_state']['served']
        else:
            # The original 12/11 selection was frozen before the FIFO existed.
            served = last['codes']
    # Preserve wait order through listing, removal, ranking and sector changes.
    # A failed attempt joins the tail too; it cannot consume all the next slots.
    active = set(ranked) - priority
    pending = list(dict.fromkeys(code for code in (*resume, *pending) if code in active))
    pending.extend(sorted(active.difference(pending, served)))
    selected = (pending + [code for code in served if code in active])[:24]
    attempted = priority.union(selected)
    state = {'prior': prior,
             'pending': pending[len(selected):],
             'served': [c for c in served if c not in attempted] + sorted(attempted)}
    return selected, state


def merge_disclosures(previous, row):
    """Keep first disclosed statements as the vendor window rolls or an API fails."""
    from .value_forward import METRICS
    periods = {r['end_date']: r for r in previous.get('periods', [])}
    # The original row snapshot is a witnessed registration for its contents
    # when there is no page clock map. A price date alone is not such a witness.
    def seen(api):
        if 'fetched_by_table' in row:
            return row['fetched_by_table'].get(api)
        return row.get('frozen_at')

    for r in row['periods']:
        end = r['end_date']
        if end not in periods:
            periods[end] = dict(r, sources=row['sources'], observed_asof=row['asof'],
                                first_seen_by_table={k: seen(k) for k in r['disclosures']},
                                observed_by_table={k: row['asof'] for k in r['disclosures']})
            continue
        prior = periods[end]
        additions = {k: v for k, v in r['disclosures'].items() if k not in prior['disclosures']}
        if additions:
            merged = dict(prior, disclosures={**prior['disclosures'], **additions},
                          ann_date=max(prior['ann_date'], *additions.values()),
                          sources=list(dict.fromkeys(prior.get('sources', previous['sources']) + row['sources'])),
                          observed_asof=row['asof'])
            merged['first_seen_by_table'] = {**prior.get('first_seen_by_table', {}),
                                              **{k: seen(k) for k in additions}}
            clocks = prior.get('observed_by_table', {})
            merged['observed_by_table'] = {**clocks, **{k: row['asof'] for k in additions}}
            for field, api in (*METRICS.items(), ('profit_dedt', 'fina_indicator')):
                if api in additions:
                    merged[field] = r.get(field)
            periods[end] = merged
    return {'asof': row['asof'], 'periods': [periods[d] for d in sorted(periods)],
            'sources': previous.get('sources', [])}


def shadow(result, state, scope_path, *, root=ROOT, seed=None):
    """Bound new acquisition, not the pool revalued at this close."""
    from .research_pool import review_queue
    from .value_evidence import collect, seller_codes
    from .value_forward import record_session, update
    from .value_shadow import freeze
    from . import value_inventory

    asof, ready = result['asof'], result['scan']
    base = root / 'forward' / ready['scope_epoch']
    directory = base / asof
    receipt = directory / 'daily.json'
    evidence = root / 'evidence'
    with lock(base / 'acquisition'), lock(directory):
        if receipt.exists():
            return read(receipt)
        resume = value_inventory.recover(base, asof)
        entries = value_inventory.inventory(base)
        changes = set(result['sweep'].get('actual_disclosure_codes', []))
        for code in changes.intersection(entries):
            entries[code]['refresh'] = True
        session = record_session(root, asof, panel=seed / 'panel' if seed else None,
                                 calendar=result['calendar'])
        inputs = directory / 'selection.json'
        if not inputs.exists():
            scope = load(scope_path)
            listed = {r['ts_code'] for r in read(Path(state) / 'sweeps' / asof / 'stock_basic.json')}
            ranked = [r['code'] for r in read(Path(ready['batch']))]
            origin = evidence / asof / 'samples.json'
            prior = base / 'observed-evidence.json'
            tracked = read(prior) if prior.exists() else {}
            # Calendar-day disclosures include the intervening weekend.
            selection = {
                'formal': ranked[:12],
                'reviews': [r['code'] for r in review_queue(scope, limit=2)],
                'monitored': [r['code'] for r in scope['research_pool']['rows']
                              if r['state'] in ('recommended', 'watch')],
                'disclosed': sorted(changes.intersection(tracked)),
                'reports': seller_codes(evidence, asof)[:10],
            }
            if origin.exists():
                selection['supplement'] = read(origin)
            priority = {c for group in selection.values() for c in group if c in listed}
            selection['rotation'], queue = rotation(base, asof, [c for c in ranked if c not in entries], priority, resume)
            codes = list(dict.fromkeys(c for group in selection.values() for c in group if c in listed))
            reuse = [c for c in ranked if c in entries and c not in priority]
            atomic_json(inputs, {'groups': selection, 'codes': codes, 'selected_at': stamp(),
                                 'reuse': reuse, 'new': [c for c in codes if c not in entries],
                                 'rotation_state': queue})
        selected = read(inputs)
        codes = list(dict.fromkeys(selected['codes'] + selected['reuse']))
        rows = collect(evidence, asof, codes, sweep=Path(state) / 'sweeps' / asof,
                       refresh=changes | {c for c in codes if entries.get(c, {}).get('refresh')})
        for code in rows:
            # Missing API paths are retried independently on the next session.
            if code in entries:
                entries[code].pop('refresh', None)
        value_inventory.register(entries, rows, selected['groups'], evidence / asof)
        errors = {code: r['errors'] for code, r in rows.items() if r['errors']}
        cohort = freeze(root, ready, rows, groups=selected['groups'])
        coverage = value_inventory.publish(base, entries, cohort, selected['new'])
        # Keep all disclosed quarters; even a member without initial statements
        # needs to be eligible when a subsequent disclosure arrives.
        with lock(base):
            history = base / 'observed-evidence.json'
            observed = read(history) if history.exists() else {}
            members = set(observed).union(cohort['v1'], cohort['v2'], cohort['common_comparison']['v1'])
            for code in members.intersection(rows):
                previous = observed.get(code, {})
                if asof >= previous.get('asof', ''):
                    observed[code] = merge_disclosures(previous, rows[code])
            for code in members.difference(observed):
                observed[code] = {'asof': asof, 'periods': [], 'sources': []}
            atomic_json(history, observed)
        observed_day = update(root, scope_path, asof, observed, state=state)
        info = {'asof': asof, 'cohort': cohort['path'], 'universe': cohort['universe'],
                'inventory': coverage, 'coverage': cohort['coverage'], 'routes': cohort['route_counts'],
                'denominator': cohort['denominator'], 'common_comparison': cohort['common_comparison'],
                'evidence_rows': len(rows), 'provider_errors': errors,
                'session_gaps': session['gaps'], 'observation': observed_day['path']}
        atomic_json(receipt, info)
        return info
