"""研究层追加登记。只在原覆盖交接结束之后消费该批剩余的时间和请求。"""

from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic

from .data import atomic_json
from .research_work import lock, read
from .review_time import CN
from .value_evidence import PROVIDER_ERRORS
from .value_inventory import inventory, stratified
from .value_statement_fields import FIELDS, IDENTITY, TABLES


def _columns(body):
    if 'fields' in body:
        return body['fields']
    return list(body['rows'][0]) if body['rows'] else []


def _add(series, path, page, *, base=None, offset=0):
    """One revision can span pages. Old rows retain their own page clock."""
    if offset:
        group = series[-1]
    else:
        group = dict(paths=[], missing=[], params=page['params'], base_path=base, count=0)
        series.append(group)
    api = page['api']
    expected = FIELDS.get(api, ['ts_code', 'trade_date', 'total_share'])
    missing = set(expected) - set(_columns(page))
    if base:
        missing.intersection_update(series[-2]['missing'])
    group['missing'] = sorted(set(group['missing']).union(missing))
    group['paths'].append(str(path))
    group['count'] += len(page['rows'])
    group['more'] = page['has_more']
    group['seen'] = page['fetched_at']
    return group


def _capture(root, book, entries, asof):
    """Bootstrap from issued rows once; later consume only writer registrations."""
    issuers = book['issuers']
    gaps = []

    def capture_gap(key, api, path, group):
        if not (group['missing'] or group['more'] or not group['count']):
            return
        gap = dict(key=key, api=api, missing=group['missing'], rows=group['count'], more=group['more'])
        rejection = Path(path).with_suffix('.rejected.json')
        if rejection.exists():
            failure = read(rejection)
            book['errors'].setdefault(key, []).append(failure)
            gap['error'] = failure['error']
        gaps.append(gap)

    for code, item in entries.items():
        if 'statement_pages' in item:
            refs = item['statement_pages']
        elif code not in issuers:
            names = {f'{api}-{code}.json' for api in TABLES}
            refs = [p for p in read(Path(item['path']))['sources'] if Path(p).name in names]
        else:
            continue
        tables = issuers.setdefault(code, {})
        for ref in refs:
            api = Path(ref).name.split('-')[0]
            series = tables.setdefault(api, [])
            if not any(ref in g['paths'] for g in series):
                g = _add(series, ref, read(Path(ref)))
                capture_gap(code, api, ref, g)

    if asof not in book['market']:
        path = root / 'evidence/raw' / asof / 'market.json'
        g = _add(book['market'].setdefault(asof, []), path, read(path))
        capture_gap(asof, 'daily_basic', path, g)
        if g['missing'] or g['more'] or not g['count']:
            book.setdefault('market_pending', []).append(asof)
    return gaps


def _plan(book, ranked, status, asof, preferred):
    """Round-robin industry strata within hit / other; don't let failures pin the head."""
    strata = [[], []]
    for row in ranked:
        code = row['code']
        tables = book['issuers'].get(code, {})
        if not all(tables.get(api) for api in TABLES):
            continue  # V2 coverage owns initial acquisition.
        strata[int(status[code] != 'hit')].append(row)

    orders = []
    for group in strata:
        done = set()
        for r in group:
            c = r['code']
            if not _needs(book['issuers'][c]):
                done.add(c)
        order = stratified(group, done, len(group))
        order.sort(key=lambda c: book['last'].get(c, ''))
        orders.append(order)
    if book.get('next_other'):
        orders.reverse()
    queue = list(preferred)
    # A 148-request coverage day cannot finish three pages in one go.
    # Continue the partially served issuer before opening another one.
    if book.get('resume'):
        queue.append(book['resume'])
    for i in range(max(map(len, orders))):
        queue.extend(order[i] for order in orders if i < len(order))
    # A new price day does not replace an unfinished older cross-section.
    todo = [(key, 'daily_basic') for key in reversed(book.get('market_pending', []))]
    # Implementation dates include intervening weekends. Alternate the
    # additional catch-up slot so history continues even during a backlog.
    cursor = date.fromisoformat(book['next_event'])
    events = []
    while cursor.isoformat() < asof:
        events.append((cursor.isoformat(), 'events'))
        cursor += timedelta(days=1)
    split = 2 if book.get('catch_up') else 1
    todo.extend(events[:split])
    for code in dict.fromkeys(queue):
        if code in status and code in book['issuers']:
            todo.extend((code, api) for api in _needs(book['issuers'][code]))
    todo.extend(events[split:])
    return todo


def _needs(tables):
    todo = []
    for api in TABLES:
        if tables.get(api):
            last = tables[api][-1]
            if last['more'] or last['missing'] or not last['count']:
                todo.append(api)
    div = tables.get('dividend')
    if not div or div[-1]['more'] or div[-1]['missing']:
        todo.append('dividend')
    return todo


def _params(series, api, key):
    if series and series[-1]['more']:
        last = series[-1]
        return dict(last['params'], offset=last['count']), last['base_path']
    if api == 'daily_basic':
        return dict(trade_date=key.replace('-', ''), fields='ts_code,trade_date,total_share'), None
    if api in ('dividend', 'events'):
        query = {'ts_code': key} if api == 'dividend' else {'imp_ann_date': key.replace('-', '')}
        return dict(query, fields=','.join(FIELDS['dividend'])), None
    last = series[-1]
    base = last['paths'][0]
    cols = last['missing'] if last['count'] else FIELDS[api]
    return dict(last['params'], fields=','.join(dict.fromkeys([*IDENTITY, *cols]))), base


def _series(book, key, api):
    if api == 'daily_basic':
        return book['market'][key]
    if api == 'events':
        return book['events'].setdefault(key, [])
    return book['issuers'][key].setdefault(api, [])


def _record(book, stats, queue, asof, status, page, error):
    """Apply one reserved request. The catalog can be one commit ahead of progress."""
    pending = stats.pop('pending')
    key, api = queue[stats['cursor']]
    path = pending['path']
    if page is not None and page['has_more'] and not page['rows']:
        error = '空的未完分页'
    if error is not None:
        errors = book['errors'].setdefault(key, [])
        if not errors or errors[-1]['path'] != path:
            seen = page['fetched_at'] if page is not None else datetime.now(CN).isoformat()
            errors.append(dict(api='dividend' if api == 'events' else api, path=path, error=error,
                               fetched_at=seen, has_more=page is not None and page['has_more'], rows=[]))
        stats['errors'].append(dict(key=key, **errors[-1]))
        if key in book['issuers']:
            book.pop('resume', None)
        stats['cursor'] += 1
    else:
        series = _series(book, key, api)
        if not series or path not in series[-1]['paths']:
            _add(series, path, page, base=pending['origin'], offset=pending['params'].get('offset', 0))
        last = series[-1]
        if not last['more']:
            if last['missing'] or not last['count']:
                stats['gaps'].append(dict(api=api, key=key, missing=last['missing'], rows=last['count']))
            elif api == 'daily_basic' and key in book['market_pending']:
                book['market_pending'].remove(key)
            if api == 'events':
                book['next_event'] = (date.fromisoformat(key) + timedelta(days=1)).isoformat()
            stats['completed'].append([key, api])
            stats['cursor'] += 1
        if key in book['issuers']:
            nxt = stats['cursor']
            book['resume'] = key if nxt < len(queue) and queue[nxt][0] == key else None
    if key in book['issuers']:
        book['last'][key] = asof
        book['next_other'] = status[key] == 'hit'


def _recover_pending(book, base, catalog):
    """Only the idle owner replays its one open checkpoint, before capturing newer revisions."""
    if 'active_side' not in book:
        return
    side = Path(book['active_side'])
    progress = side / 'progress.json'
    if (side / 'receipt.json').exists() or not progress.exists():
        return
    stats = read(progress)
    if 'pending' not in stats:
        return
    queue = read(side / 'selection.json')
    key, _ = queue[stats['cursor']]
    path = stats['pending']['path']
    errors = book['errors'].get(key)
    if errors and errors[-1]['path'] == path:
        page, error = None, errors[-1]['error']
    elif Path(path).exists():
        page, error = read(Path(path)), None
    else:
        # Nothing on disk: the next owner issues it under its own budget.
        if key in book['issuers']:
            book['resume'] = key
        return
    prior = side.parent.name
    _record(book, stats, queue, prior, read(base / prior / 'coverage.json')['status'], page, error)
    atomic_json(catalog, book)
    atomic_json(progress, stats)


def extend(root, base, asof, side, coverage, fetch):
    receipt = side / 'receipt.json'
    if receipt.exists():
        return read(receipt)
    started = monotonic()
    directory = base / asof
    catalog = root / 'financial' / base.name / 'catalog.json'
    progress = side / 'progress.json'
    selection = side / 'selection.json'
    book = read(catalog) if catalog.exists() else dict(
        issuers={}, market={}, last={}, errors={}, events={}, next_event=asof)

    def owner():
        if read(base / 'registry.json')[-1] != asof:
            raise BlockingIOError('价格批次已交接')

    with lock(base / 'acquisition', blocking=False):
        owner()
        new = not selection.exists()
        if new:
            entries = inventory(base)
        elif book.get('active_side') != str(side):
            raise BlockingIOError('研究批次已交接')
    _recover_pending(book, base, catalog)
    stats = read(progress) if progress.exists() else dict(
        calls={}, elapsed=coverage['elapsed'], completed=[], errors=[], gaps=[], cursor=0)
    spent = stats['elapsed']
    calls = Counter(stats['calls'])
    regular = sum(coverage['calls'].values())

    def save(reserve=0):
        stats.update(elapsed=spent + monotonic() - started + reserve, calls=dict(calls),
                     total_calls=regular + sum(calls.values()))
        atomic_json(progress, stats)

    status = read(directory / 'coverage.json')['status']
    if new:
        stats['new_source_gaps'] = _capture(root, book, entries, asof)
        ranked = read(Path(read(directory / 'receipt.json')['registered']['batch']))
        # The one-off study used the existing supplement slot, not another timer.
        preferred = read(side / 'preferred.json') if (side / 'preferred.json').exists() else []
        queue = _plan(book, ranked, status, asof, preferred)
        book['catch_up'] = not book.get('catch_up', False)
        book['active_side'] = str(side)
        atomic_json(catalog, book)
        save()
        atomic_json(selection, queue)
    queue = read(selection)
    reason = 'complete'
    while stats['cursor'] < len(queue):
        key, api = queue[stats['cursor']]
        if api == 'events' and key != book['next_event']:
            stats.pop('pending', None)
            stats['cursor'] += 1
            continue
        series = _series(book, key, api)
        endpoint = 'dividend' if api == 'events' else api
        # Request identity is frozen before IO. Restart can consume a page
        # saved just before a kill without charging or requesting it again.
        if 'pending' not in stats:
            params, origin = _params(series, api, key)
            offset = params.get('offset', 0)
            path = side / 'raw' / f'{api}-{key}-{offset}.json'
            stats['pending'] = dict(path=str(path), params=params, origin=origin)
        pending = stats['pending']
        params, path = pending['params'], Path(pending['path'])
        with lock(base / 'acquisition', blocking=False):
            owner()
            if not path.exists():
                if regular + sum(calls.values()) >= 150 or spent + monotonic() - started >= 274:
                    reason = 'budget'
                    break
                calls[endpoint] += 1
                save(reserve=26)
        try:
            page = fetch(path, endpoint, **params)
        except PROVIDER_ERRORS as exc:
            _record(book, stats, queue, asof, status, None, str(exc))
        else:
            _record(book, stats, queue, asof, status, page, None)
        atomic_json(catalog, book)
        save()
    save()
    result = dict(stats, reason=reason, remaining=len(queue)-stats['cursor'],
                  coverage_calls=regular, catalog=str(catalog), asof=asof)
    atomic_json(receipt, result)
    return result
