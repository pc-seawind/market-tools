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


def shadow(result, state, scope_path, *, root=ROOT, seed=None):
    """Freeze real V1 first, then extend a bounded, restartable evidence slice."""
    from .research_pool import review_queue
    from .value_evidence import collect, seller_codes
    from .value_forward import record_session, update
    from .value_shadow import freeze

    asof, ready = result['asof'], result['scan']
    base = root / 'forward' / ready['scope_epoch']
    directory = base / asof
    receipt = directory / 'daily.json'
    evidence = root / 'evidence'
    with lock(directory):
        if receipt.exists():
            return read(receipt)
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
            changes = set(result['sweep'].get('actual_disclosure_codes', []))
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
            else:
                # Advance independently of V1 ranking and of technical eligibility.
                registry = base / 'registry.json'
                n = len(read(registry)) if registry.exists() else 0
                ordered = sorted(ranked)
                offset = n * 24 % len(ordered)
                selection['rotation'] = (ordered[offset:] + ordered[:offset])[:24]
            codes = list(dict.fromkeys(c for group in selection.values() for c in group if c in listed))
            atomic_json(inputs, {'groups': selection, 'codes': codes, 'selected_at': stamp()})
        codes = read(inputs)['codes']
        rows = collect(evidence, asof, codes, sweep=Path(state) / 'sweeps' / asof)
        errors = {code: r['errors'] for code, r in rows.items() if r['errors']}
        cohort = freeze(root, ready, rows)
        # Preserve the most recent disclosed quarter for previous groups even
        # on days a company is not rotated into today's research slice.
        with lock(base):
            history = base / 'observed-evidence.json'
            observed = read(history) if history.exists() else {}
            members = set(observed).union(cohort['v1'], cohort['v2'])
            for code in members.intersection(rows):
                if rows[code]['periods'] and asof >= observed.get(code, {}).get('asof', ''):
                    observed[code] = {k: rows[code][k] for k in ('asof', 'periods', 'sources')}
            atomic_json(history, observed)
        observed_day = update(root, scope_path, asof, observed, state=state)
        info = {'asof': asof, 'cohort': cohort['path'], 'universe': cohort['universe'],
                'coverage': cohort['coverage'], 'routes': cohort['route_counts'],
                'evidence_rows': len(rows), 'provider_errors': errors,
                'session_gaps': session['gaps'], 'observation': observed_day['path']}
        atomic_json(receipt, info)
        return info
