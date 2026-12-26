"""Acquisition ledger separate from immutable trading-session decisions."""
from collections import Counter, defaultdict
from contextlib import contextmanager
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from time import monotonic

from .data import HERE, atomic_json
from .research_work import lock, read
from .review_time import CN
from .value_evidence import FINANCE, PROVIDER_ERRORS, _lock, collect, fetch


def register(entries, rows, groups, directory):
    for code, row in rows.items():
        item = entries.setdefault(code, {
            'first_at': row.get('frozen_at'), 'first_asof': row['asof'],
            'origin': [k for k, codes in groups.items() if code in codes],
        })
        item.update(asof=row['asof'], path=str(directory / (code + '.json')),
                    errors=row['errors'], gaps=row.get('gaps', []))
        # Publish immutable page references with the original single writer.
        # In particular a revision must not erase the old local first-seen.
        if 'sources' in row:
            names = {f'{api}-{code}.json' for api in FINANCE if api != 'fina_indicator'}
            refs = (p for p in row['sources'] if p.rsplit('/', 1)[-1] in names)
            item['statement_pages'] = list(dict.fromkeys([*item.get('statement_pages', []), *refs]))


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


def launch(root, result, scope):
    """After successful tracking only. Never wait for the collector or restart V1 on launch failure."""
    asof = result['asof']
    shadow = result['shadow']
    base = root / 'forward' / result['scan']['scope_epoch']
    if shadow['provider_errors'] or not shadow['observation'] or 'inventory' not in shadow:
        return 'not_eligible'
    target = base / 'idle' / asof
    if (target / 'receipt.json').exists() and not (
            (target / 'financial' / 'started.json').exists() and
            not (target / 'financial' / 'audit.json').exists()):
        return 'already_closed'
    cmd = ['systemd-run', '--user', '--no-block', '--collect', '--unit=mt1-value-idle-' + asof,
           '--property=RuntimeMaxSec=330', '--property=Nice=10', '--property=UMask=0077',
           '--working-directory=' + str(HERE), sys.executable, str(HERE / 'mt1_job.py'),
           '--scope', str(Path(scope).resolve()), 'value-idle', '--asof', asof]
    return _submit(cmd)


def launch_notes(root, epoch):
    """独立续接原冻结名单；不进 idle 锁、供应商凭据或请求预算。"""
    try:
        active = read(root / 'financial' / epoch / 'v25' / 'active.json')
        if not active['pending']:
            return 'already_closed'
    except FileNotFoundError:
        return 'not_active'
    except (OSError, ValueError, KeyError) as exc:
        return 'dispatch_error: ' + str(exc)
    return _submit([
        'systemd-run', '--user', '--no-block', '--collect', '--unit=mt1-value-notes',
        '--property=RuntimeMaxSec=720', '--property=Nice=10', '--property=UMask=0077',
        '--working-directory=' + str(HERE), '--setenv=PYTHONPATH=' + str(HERE),
        sys.executable, '-m', 'mt1.value_notes', '--root', str(root), '--epoch', epoch,
        '--seconds', '600', '--limit', '60',
    ])


def _submit(cmd):
    try:
        subprocess.run(cmd, check=True, timeout=5, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        return 'not_started: ' + exc.stderr[-300:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 'dispatch_error: ' + str(exc)
    return 'submitted'


class BudgetEnd(Exception):
    pass


def _finish(base, asof, reason, target=None):
    """Called under acquisition ownership, including after a killed idle process."""
    target = target or base / 'idle' / asof
    codes = read(target / 'selection.json')
    output = target / 'rows'
    rows = {c: read(output / (c + '.json')) for c in codes if (output / (c + '.json')).exists()}
    remaining = [c for c in codes if c not in rows]
    progress = target / 'progress.json'
    stats = read(progress) if progress.exists() else {'calls': {}, 'errors': {}}
    # A stop between two requests can leave one symbol without a row. Carry
    # successfully written pages forward even if tomorrow's FIFO selects it.
    if remaining and stats.get('code') == remaining[0]:
        code = remaining[0]
        evidence = base.parents[1] / 'evidence'
        raw = evidence / 'raw' / asof
        history = raw / f'history-{code}.json'
        pointer = evidence / 'rolling' / (code + '.json')
        saved = read(pointer) if pointer.exists() else {}
        if history.exists():
            saved['history'] = dict(through=asof.replace('-', ''), rows=read(history)['rows'],
                                    sources=[str(history)])
        statements = saved.setdefault('statements', {})
        for api in FINANCE:
            page = raw / f'{api}-{code}.json'
            if page.exists():
                statements[api] = str(page)
        if statements or saved.get('history'):
            saved.update(asof=asof, announcement=stats['announcement'])
            atomic_json(pointer, saved)
    # A triple can have two completed sibling pages beyond the current symbol.
    for code in remaining:
        evidence = base.parents[1] / 'evidence'
        page = evidence / 'raw' / asof / f'fina_indicator-{code}.json'
        pointer = evidence / 'rolling' / (code + '.json')
        if page.exists() and not pointer.exists():
            rows_saved = read(page)['rows']
            atomic_json(pointer, dict(asof=asof, statements={'fina_indicator': str(page)},
                        announcement=max((r['ann_date'] for r in rows_saved if r.get('ann_date')), default=None)))
    entries = inventory(base)
    register(entries, rows, {'idle': codes}, output)
    summary = publish(base, entries, read(base / asof / 'receipt.json'), rows, idle=True)
    result = dict(summary=summary, reason=reason, completed=list(rows), remaining=remaining,
                  failures={c: r['errors'] for c, r in rows.items() if r['errors']}, **stats)
    atomic_json(target / 'receipt.json', result)
    return result


def recover(base, asof):
    """Before selecting today's FIFO, seal the preceding idle slice once."""
    registry = base / 'registry.json'
    if not registry.exists():
        return []
    prior = read(registry)[-1]
    target = base / 'idle' / prior
    if prior >= asof or not (target / 'selection.json').exists():
        return []
    receipt = target / 'receipt.json'
    result = read(receipt) if receipt.exists() else _finish(base, prior, 'interrupted')
    return result.get('remaining', [])


def stratified(ranked, entries, limit):
    # Select the least-covered industry after each admission. Stable tie-break,
    # independent of V1 rank and exchange prefix.
    from hashlib import blake2s
    pools = defaultdict(list)
    total = Counter()
    for row in ranked:
        sector = row.get('industry') or '—'
        total[sector] += 1
        if row['code'] not in entries:
            pools[sector].append(row['code'])
    for pool in pools.values():
        pool.sort(key=lambda code: blake2s(code.encode()).digest())
    codes = []
    while pools and len(codes) < limit:
        sector = max(pools, key=lambda k: (len(pools[k])/total[k], total[k], k))
        codes.append(pools[sector].pop())
        if not pools[sector]:
            del pools[sector]
    return codes


def indicator_batch(path, codes, params, request):
    """Only this endpoint accepted comma lists. Keep all revisions per issuer."""
    batch = path.parent / ('indicators-' + '-'.join(codes) + '.json')
    page = request(batch, 'fina_indicator', **dict(params, ts_code=','.join(codes)))
    # A full/partial page cannot prove the last issuer's history complete.
    if page['has_more'] or len(page['rows']) >= 100:
        return
    for code in codes:
        rows = [r for r in page['rows'] if r['ts_code'] == code]
        if rows:
            atomic_json(path.parent / f'fina_indicator-{code}.json',
                        dict(page, rows=rows, batch_source=str(batch)))


def idle(root, epoch, asof, *, supplement=False):
    base = root / 'forward' / epoch
    target = base / ('supplement' if supplement else 'idle') / asof
    if supplement and not (base / 'idle' / asof / 'receipt.json').exists():
        raise ValueError('须先完成同日空闲批')
    try:
        with _lock(target), _lock(base / 'idle-owner'):
            side = target / 'financial'
            result = _idle(root, base, target, asof)
            if not (side / 'started.json').exists():
                return result
            from .value_financial_archive import extend
            from .value_financial_pool import finish_audit
            extra = extend(root, base, asof, side, result, fetch)
            audit = finish_audit(root, epoch, asof, side, extra['elapsed'])
            return dict(result, financial=extra, audit=audit)
    except BlockingIOError:
        # The main writer never waits on network IO. It consumes open checkpoints.
        return {'reason': 'busy', 'asof': asof}


def _idle(root, base, target, asof):
    directory = base / asof
    receipt = target / 'receipt.json'
    selection = target / 'selection.json'
    with lock(base / 'acquisition', blocking=False):
        if receipt.exists():
            return read(receipt)
        if read(base / 'registry.json')[-1] != asof or not (directory / 'daily.json').exists():
            raise ValueError('只允许最新已完成交易批次的空闲采集')
        daily = read(directory / 'daily.json')
        started = target / 'financial/started.json'
        if daily.get('observation') and not daily['provider_errors'] and not started.exists():
            if target.parent.name == 'supplement':
                prior = read(base / 'idle' / asof / 'receipt.json')
                if prior['summary']['recorded_at'][:10] == datetime.now(CN).date().isoformat():
                    raise ValueError('本自然日空闲预算已分配')
            atomic_json(started, {'asof': asof})
        cohort = read(directory / 'receipt.json')
        if not selection.exists():
            ranked = read(Path(cohort['registered']['batch']))
            atomic_json(selection, stratified(ranked, inventory(base), 30 if target.parent.name == 'supplement' else 34))
        codes = read(selection)

    @contextmanager
    def ownership():
        with lock(base / 'acquisition', blocking=False):
            if receipt.exists() or read(base / 'registry.json')[-1] != asof:
                raise BlockingIOError('idle handed off')
            yield

    sweep = Path(cohort['registered']['source'])
    progress = target / 'progress.json'
    stats = read(progress) if progress.exists() else dict(calls={}, errors={}, elapsed=0)
    calls = Counter(stats['calls'])
    start = monotonic()
    spent = stats['elapsed']

    def request(path, endpoint, **params):
        if path.exists():
            return fetch(path, endpoint, **params)
        with ownership():
            code = params.get('ts_code', '').split(',')[0]
            # Reserve the last 26s for fetch's 0.8s pacing and 25s subprocess timeout.
            if not code or spent + monotonic() - start >= 300 - 26 or sum(calls.values()) >= 150:
                raise BudgetEnd
            if stats.get('code') != code:
                source = sweep / f'financial-{code}.json'
                seeded = read(source) if source.exists() else []
                stats.update(code=code, announcement=max((r['ann_date'] for r in seeded
                                                          if r.get('ann_date')), default=None))
            calls[endpoint] += 1
            # Charge the entire in-flight allowance on a hard kill. Normal
            # completion below records only the actual elapsed duration.
            stats.update(calls=calls, elapsed=spent + monotonic() - start + 26)
            atomic_json(progress, stats)
        try:
            return fetch(path, endpoint, **params)
        except PROVIDER_ERRORS as exc:
            stats['errors'].setdefault(code, []).append(str(exc))
            atomic_json(progress, stats)
            raise

    def raw(path, endpoint, **params):
        if endpoint == 'fina_indicator' and not path.exists():
            code = params['ts_code']
            group = [code]
            for other in codes[codes.index(code)+1:]:
                if len(group) == 3:
                    break
                if ((path.parent / f'fina_indicator-{other}.json').exists()
                        or (root / 'evidence' / 'rolling' / (other+'.json')).exists()
                        or (target / 'rows' / (other+'.json')).exists()):
                    continue
                if (sweep / f'financial-{other}.json').exists():
                    group.append(other)
            if len(group) > 1:
                indicator_batch(path, group, params, request)
        return request(path, endpoint, **params)

    reason = 'complete'
    try:
        if codes:
            collect(root / 'evidence', asof, codes, output=target / 'rows', raw=raw,
                    sweep=sweep, commit=ownership)
    except BudgetEnd:
        reason = 'budget'
    with ownership():
        stats['elapsed'] = spent + monotonic() - start
        atomic_json(progress, stats)
        return _finish(base, asof, reason, target)
