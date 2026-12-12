"""Acquisition ledger separate from immutable trading-session decisions."""
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from time import monotonic

from .data import atomic_json
from .research_work import lock, read
from .review_time import CN
from .value_evidence import collect, fetch


def register(entries, rows, groups, directory):
    for code, row in rows.items():
        item = entries.setdefault(code, {
            'first_at': row.get('frozen_at'), 'first_asof': row['asof'],
            'origin': [k for k, codes in groups.items() if code in codes],
        })
        item.update(asof=row['asof'], path=str(directory / (code + '.json')),
                    errors=row['errors'], gaps=row.get('gaps', []))


def inventory(base):
    path = base / 'inventory.json'
    if path.exists():
        return read(path)
    entries = {}
    # Bootstrap only from the pre-ledger frozen slice, never from seed scans.
    registry = base / 'registry.json'
    if registry.exists():
        last = base / read(registry)[-1]
        register(entries, read(last / 'evidence.json'), read(last / 'selection.json')['groups'],
                 base.parents[1] / 'evidence' / last.name)
    return entries


def publish(base, entries, cohort, new, *, idle=False):
    from .value_shadow import coverage_report
    directory = Path(cohort['path'])
    ranked = read(Path(cohort['registered']['batch']))
    codes = [r['code'] for r in ranked]
    path = directory / 'coverage.json'
    if path.exists():
        report = read(path)
    else:
        report = coverage_report(codes, read(directory / 'evidence.json'),
                                 read(directory / 'value_v2_shadow.json')['findings'],
                                 read(directory / 'selection.json')['groups'])
    industries, origins = defaultdict(Counter), defaultdict(Counter)
    pool = set(codes)
    for row in ranked:
        code = row['code']
        status = report['status'][code]
        counts = industries[row.get('industry') or '—']
        counts['pool'] += 1
        counts['registered'] += code in entries
        counts[status] += 1
        for origin in entries.get(code, {}).get('origin', []):
            origins[origin][status] += 1
    active = pool.intersection(entries)
    failures = [c for c in sorted(active) if entries[c]['errors']]
    recorded = datetime.now(CN)
    today = recorded.date().isoformat()
    acquired = [c for c in sorted(active) if (entries[c]['first_at'] or '')[:10] == today]
    summary = dict(today_new=acquired, price_asof=directory.name, universe=len(pool), new=sorted(pool.intersection(new)),
                   idle=idle, registered=len(active), all_unique=len(entries), remaining=len(pool-active),
                   failed=failures, with_gaps=sum(bool(entries[c]['gaps']) for c in active),
                   denominator=report['denominator'], eligible=len(report['common_codes']),
                   industries=industries, origins=origins, bias=report['common_comparison']['bias'],
                   recorded_at=recorded.isoformat())
    atomic_json(base / 'inventory.json', entries)
    atomic_json(base / 'coverage-latest.json', summary)
    return summary


def idle(root, epoch, asof):
    """One bounded extra slice per completed batch. Never call sweep, freeze or research."""
    base = root / 'forward' / epoch
    directory = base / asof
    target = base / 'idle' / asof
    receipt = target / 'receipt.json'
    with lock(base / 'acquisition'), lock(directory):
        if receipt.exists():
            return read(receipt)
        if read(base / 'registry.json')[-1] != asof or not (directory / 'daily.json').exists():
            raise ValueError('只允许最新已完成交易批次的空闲采集')
        cohort = read(directory / 'receipt.json')
        entries = inventory(base)
        selection = target / 'selection.json'
        if not selection.exists():
            codes = sorted(set(read(directory / 'long_term_value_v1.json')['ranking']) - entries.keys())
            atomic_json(selection, codes[:30])
        codes = read(selection)
        start = monotonic()
        calls = Counter()

        def raw(path, endpoint, **params):
            if not path.exists():
                # No seller quota, shared-market refill or spill into the next batch.
                if 'ts_code' not in params or monotonic() - start >= 300:
                    raise TimeoutError('空闲预算结束，保留已采集逐股断点')
                calls[endpoint] += 1
            return fetch(path, endpoint, **params)

        output = target / 'rows'
        rows = collect(root / 'evidence', asof, codes, output=output, raw=raw,
                       sweep=Path(cohort['registered']['source'])) if codes else {}
        register(entries, rows, {'idle': codes}, output)
        summary = publish(base, entries, cohort, codes, idle=True)
        result = dict(summary=summary, calls=calls, elapsed=monotonic()-start)
        atomic_json(receipt, result)
        return result
