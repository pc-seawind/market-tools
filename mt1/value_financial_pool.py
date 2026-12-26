"""单写端按登记路径准备原值，逐公司计算，最后原子发布独立的研究截面。"""

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
import sqlite3
from time import monotonic

from .data import atomic_json
from .research_work import lock, read
from .review_time import CN
from .value_business import cycle_drivers
from .value_financial_facts import build, collection_status
from .value_financial_report import write_audit
from .value_forecasts import estimates
from .value_note_cases import notes_for


def register_previous(directory, work, receipt):
    """复用既有 V2.3 条件测算及 V2.1 价格日补页，不把条件迁移到其他日期。"""
    previous = read(receipt)
    raw = work / 'r2/raw'
    pages = defaultdict(list)
    for path in raw.glob('*.json'):
        api, code = path.stem.split('-', 1)
        if api != 'fina_indicator':
            pages[code].append(str(path))
    record = dict(asof=date.fromisoformat(previous['price_day']).isoformat(),
                  source=str(receipt), at=previous['research_at'], pages=pages,
                  cases=[k for k, v in previous['intrinsic'].items() if v['cells'] and not v['gaps']])
    with lock(directory):
        path = directory / 'previous.json'
        if path.exists():
            raise FileExistsError(path)
        atomic_json(path, record)


def _pages(series):
    for group in series:
        for path in group['paths']:
            page = read(Path(path))
            yield dict(page, path=path, full_fields=not group['missing'],
                       complete_at=group['seen'], has_more=group['more'], page_more=page['has_more'],
                       base_path=group['base_path'],
                       missing_fields=sorted(set(page['params']['fields'].split(',')) - set(page['fields']))
                       if 'fields' in page else [])


def section_status(book, asof, at):
    """按查询日期登记一次，包括无行或失败、无法拆到任何公司的请求。"""
    clock = datetime.fromisoformat(at)
    # A failed request need not have produced a section or even one row.
    observations = [(key, failure) for key, failures in book['errors'].items()
                    if key not in book['issuers'] and key <= asof
                    for failure in failures if key < asof or failure['api'] == 'daily_basic']
    for api, groups in [('daily_basic', book['market']), ('dividend', book['events'])]:
        for day, series in groups.items():
            if day > asof or (api == 'dividend' and day == asof):
                continue
            for group in series:
                paths = group['paths']
                if len(paths) > 1 and datetime.fromisoformat(group['seen']) > clock:
                    # At this cut only earlier pages can attest pagination.
                    for path in paths[:-1]:
                        page = read(Path(path))
                        observations.append((day, dict(api=api, path=path, fetched_at=page['fetched_at'],
                                                       has_more=page['has_more'])))
                else:
                    observations.append((day, dict(api=api, path=paths[-1], fetched_at=group['seen'],
                                                   has_more=group['more'], missing_fields=group['missing'])))
    visible = [(key, page) for key, page in observations if datetime.fromisoformat(page['fetched_at']) <= clock]
    return collection_status(sorted(visible, key=lambda pair: datetime.fromisoformat(pair[1]['fetched_at'])))


def _cross_sections(book, asof):
    by_code = defaultdict(list)
    groups = [book['market'][asof]]
    groups.extend(series for day, series in book['events'].items() if day < asof)
    for series in groups:
        for page in _pages(series):
            rows = defaultdict(list)
            for r in page.pop('rows'):
                rows[r['ts_code']].append(r)
            for code, items in rows.items():
                by_code[code].append(dict(page, rows=items))
    return by_code


def inputs(root, epoch, asof, clocks, *, single=None, book=None):
    """Read the same immutable pool and visibility rules for a company or an audit."""
    directory = root / 'financial' / epoch
    if book is None:
        book = read(directory / 'catalog.json')
    source = root / 'forward' / epoch / asof
    ready = read(source / 'receipt.json')['registered']
    status = read(source / 'coverage.json')['status']
    ranked = read(Path(ready['batch']))
    extra = directory / 'previous.json'
    previous = read(extra) if extra.exists() else {}
    if previous.get('asof') != asof:
        previous = {}
    if single and asof not in book['market']:
        # The main writer can hand off the day's company pack before idle
        # has begun. Read its registrations, never launch a provider here.
        from .value_financial_archive import _capture
        from .value_inventory import inventory
        entries = inventory(source.parent)
        _capture(root, book, {single: entries[single]} if single in entries else {}, asof)
    market = _cross_sections(book, asof)
    if single:
        ranked = [next((r for r in ranked if r['code'] == single), dict(code=single))]
    url = (root / 'evidence/forecasts.db').as_uri() + '?mode=ro'
    with closing(sqlite3.connect(url, uri=True)) as db:
        for row in ranked:
            code = row['code']
            pages = list(market[code])
            for series in book['issuers'].get(code, {}).values():
                pages.extend(_pages(series))
            for path in previous.get('pages', {}).get(code, []):
                pages.append(dict(read(Path(path)), path=path))
            pages.extend(book['errors'].get(code, []))
            cuts = {}
            for cut, clock in clocks.items():
                at = datetime.fromisoformat(clock)
                drivers = cycle_drivers(root, epoch, code, asof, at)
                forecasts = estimates(db, code, asof, at)
                forward = code in previous.get('cases', []) and at >= datetime.fromisoformat(previous['at'])
                cuts[cut] = dict(at=clock, drivers=drivers, forecasts=forecasts, forward=forward)
            yield dict(code=code, name=row.get('name'), industry=row.get('industry') or '—',
                       hit=status.get(code) == 'hit', asof=asof, pages=pages, notes=notes_for(code),
                       clocks=cuts, case_source=previous.get('source'))


def evaluate(item):
    result = {k: item[k] for k in ('name', 'industry', 'hit')}
    for cut, args in item['clocks'].items():
        at = datetime.fromisoformat(args['at'])
        pages = [dict(p, has_more=True, full_fields=False)
                 if 'complete_at' in p and datetime.fromisoformat(p['complete_at']) > at else p
                 for p in item['pages']]
        case = build(item['code'], item['industry'], item['asof'], pages=pages, notes=item['notes'], **args)
        if args['forward']:
            case['conditional_source'] = item['case_source']
        result[cut] = case
    return result


def company_facts(root, ready, code, at):
    epoch = ready['scope_epoch']
    directory = root / 'financial' / epoch
    if not (directory / 'catalog.json').exists():
        return None
    asof = date.fromisoformat(ready['price_asof']).isoformat()
    book = read(directory / 'catalog.json')
    (item,) = inputs(root, epoch, asof, {'after': at.isoformat()}, single=code, book=book)
    facts = evaluate(item)['after']
    facts['sections'] = section_status(book, asof, at.isoformat())
    return facts


def publish(root, epoch, asof, at, rows, *, book=None):
    directory = root / 'financial' / epoch
    base = root / 'forward' / epoch
    target = directory / asof / datetime.fromisoformat(at).strftime('%Y%m%dT%H%M%S.%f%z')
    target.mkdir(parents=True, exist_ok=False)
    frozen = read(base / asof / 'receipt.json')['frozen_at']
    if book is None:
        book = read(directory / 'catalog.json')
    sections = {cut: section_status(book, asof, t) for cut, t in [('before', frozen), ('after', at)]}
    write_audit(target, rows, asof, frozen, at, sections=sections)
    entry = dict(path=str(target), asof=asof, at=at)
    with lock(directory):
        pointer = directory / 'latest.json'
        if read(base / 'registry.json')[-1] == asof and (
                not pointer.exists() or datetime.fromisoformat(read(pointer)['at']) < datetime.fromisoformat(at)):
            atomic_json(pointer, entry)
    return entry


def audit(root, epoch, asof, *, deadline=None):
    frozen = read(root / 'forward' / epoch / asof / 'receipt.json')['frozen_at']
    at = datetime.now(CN).isoformat()
    book = read(root / 'financial' / epoch / 'catalog.json')
    items = inputs(root, epoch, asof, dict(before=frozen, after=at), book=book)
    def rows():
        for item in items:
            if deadline is not None and monotonic() >= deadline:
                from .value_inventory import BudgetEnd
                raise BudgetEnd
            yield item['code'], evaluate(item)

    return publish(root, epoch, asof, at, rows(), book=book)


def finish_audit(root, epoch, asof, side, elapsed):
    """No provider, no new clock on re-entry; never publish a partial denominator."""
    from .value_inventory import BudgetEnd
    path = side / 'audit.json'
    if path.exists():
        return read(path)
    start = monotonic()
    try:
        result = audit(root, epoch, asof, deadline=start + 300 - elapsed)
    except BudgetEnd:
        result = dict(asof=asof, reason='budget', published=False)
    result['elapsed_total'] = elapsed + monotonic() - start
    atomic_json(path, result)
    return result


if __name__ == '__main__':
    from .value_daily import ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('epoch')
    parser.add_argument('--register-previous', type=Path, metavar='V23_RECEIPT')
    options = parser.parse_args()
    if options.register_previous:
        register_previous(ROOT / 'financial' / options.epoch, options.register_previous.parents[2],
                          options.register_previous)
    else:
        latest = read(ROOT / 'forward' / options.epoch / 'registry.json')[-1]
        print(audit(ROOT, options.epoch, latest))
