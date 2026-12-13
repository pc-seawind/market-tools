"""Single atomic handoff for new work; discovery and forward cohorts stay immutable."""
from datetime import datetime, timezone

from .data import atomic_json
from .research_work import lock, pointer, read
from .value_shadow import _dir, coverage_report, round_robin


def publish_priority(state, epoch, root, *, mode=None, completed=None):
    """Explicit switch or automatic completion of the current daily batch."""
    path = pointer(state, epoch)
    target = path.with_name('research-priority.json')
    with lock(path.parent):
        prior = read(target) if target.exists() else {}
        if mode is None and prior.get('mode') == 'v1':
            return prior
        scan = read(path)
        if completed and completed != scan:
            return prior  # a later discovery has won the lock
        if mode == 'v1':
            if prior.get('mode') == 'v1':
                return prior
            active = {'mode': 'v1', 'activated_at': datetime.now(timezone.utc).isoformat()}
        else:
            if prior.get('mode') == 'v2' and prior['scan']['price_asof'] >= scan['price_asof']:
                return prior
            directory = _dir(root, scan)
            daily = read(directory / 'daily.json')
            receipt = read(directory / 'receipt.json')
            if (scan['scope_epoch'] != epoch or receipt['mode'] != 'forward'
                    or receipt['registered'] != scan or receipt['price_asof'] != directory.name
                    or daily['asof'] != directory.name or daily['cohort'] != str(directory)
                    or daily['provider_errors']):
                raise ValueError('not a complete matching forward daily batch')
            ranking = read(directory / 'long_term_value_v1.json')['ranking']
            # The first vintage predates coverage.json. Decompose its frozen
            # decisions once, never consult later inventory or run evaluate.
            coverage = directory / 'coverage.json'
            report = read(coverage) if coverage.exists() else coverage_report(
                ranking, read(directory / 'evidence.json'),
                read(directory / 'value_v2_shadow.json')['findings'], {})
            order = round_robin(receipt['routes'])
            den = report['denominator']
            if (not ranking or den['provider_error'] or report['routes'] != receipt['routes']
                    or len(ranking) != scan['batch_size']
                    or set(order) != {c for c in ranking if report['status'][c] == 'hit'}
                    or len(order) != den['hit']):
                raise ValueError('incomplete research queue')
            now = datetime.now(timezone.utc).isoformat()
            since = prior['activated_at'] if prior.get('mode') == 'v2' else now
            active = {'mode': 'v2', 'activated_at': since, 'published_at': now,
                      'scan': scan, 'cohort': str(directory), 'frozen_at': receipt['frozen_at'],
                      'order': order, 'misses': [c for c in ranking if report['status'][c] == 'evaluated_miss'],
                      'denominator': den, 'v1_first': ranking[0], 'v2_first': next(iter(order), None)}
        atomic_json(target, active)
        return active


def current(state, epoch):
    path = pointer(state, epoch)
    target = path.with_name('research-priority.json')
    if not path.exists() and not target.exists():
        return None, {}, {}
    with lock(path.parent):
        latest = read(path)
        active = read(target) if target.exists() else {'mode': 'v1'}
    scan = active.get('scan', latest)
    summary = {k: v for k, v in active.items() if k not in ('scan', 'order', 'misses')}
    summary.update(price_asof=scan['price_asof'], source_run_id=scan.get('source_run_id'),
                   universe=scan.get('batch_size'))
    if scan != latest:
        summary['pending_v1'] = latest['price_asof']
    return scan, summary, active


def describe(q):
    stamp = q.get('activated_at')
    source = f"{q['price_asof']} / {q['source_run_id']}"
    if q['mode'] == 'v1':
        if not stamp:
            return f"新研究 V1 原序｜{source}，未登记 V2 正式队列。"
        return f"新研究已回退 V1 原序｜{source}，生效 {stamp}。"
    d = q['denominator']
    pending = f"；{q['pending_v1']} V1 已到，V2 尚未完整发布，沿用上一完整批" if 'pending_v1' in q else ''
    return (f"新研究 V2 四路轮取｜{source}，切换 {stamp}，冻结 {q['frozen_at']}。"
            f"可评 {d['hit'] + d['evaluated_miss']}/{q['universe']}，命中 {d['hit']}、"
            f"已评未命中 {d['evaluated_miss']}、未覆盖 {d['uncovered']}、失败 {d['provider_error']}。"
            f"非随机覆盖，后续登记不回填；V1 对照，命中用尽才补位，不是推荐{pending}。")
