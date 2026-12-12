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
        summary = sweep(state, asof, attempts=3, provider=provider)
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
