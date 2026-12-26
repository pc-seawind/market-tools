"""Registered discovery handoff and bounded investment work, not trade signals."""
import fcntl
import gzip
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .data import atomic_json
from .research_pool import db_path, instant, review_queue


@contextmanager
def lock(directory, *, blocking=True):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / '.lock').open('a') as fp:
        fcntl.flock(fp, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def read(path):
    return json.loads(path.read_text())


def pointer(state, epoch):
    return Path(state) / 'research-handoff' / epoch / 'value-latest.json'


def register(state, source, scope):
    """Publish a value-first batch from the already frozen discovery input."""
    if scope is None:  # Library mode without a tracking scope.
        return None
    source = Path(source).resolve()
    data = read(source / 'summary.json')
    coverage = data['research_coverage']
    epoch = coverage['scope_epoch']
    if epoch != scope['epoch']:
        raise ValueError('research handoff outside current scope epoch')
    ready = {
        'scope_epoch': epoch, 'price_asof': coverage['asof'], 'source_run_id': source.name,
        'decision_at': data['decision_at'], 'universe': coverage['universe'],
        'ranking': 'long_term_value_v1',
    }

    def records():
        from .candidates import day
        summary = Path(state) / 'sweeps' / str(day(ready['price_asof'])) / 'summary.json'
        if summary.exists():
            progress = read(summary)
            if not progress['complete'] or progress['unavailable_reasons'].get('provider_error'):
                raise ValueError('parallel discovery cannot publish an incomplete sweep')
        with gzip.open(source / 'funnel.json.gz', 'rt') as fp:
            return json.load(fp)

    return publish(state, scope, ready, records)


def publish(state, scope, ready, records):
    """One completed V1 vintage per session. Never replace a successful batch."""
    from .value_research import value_batch
    path = pointer(state, scope['epoch'])
    with lock(path.parent):
        if path.exists():
            prior = read(path)
            if prior['price_asof'] >= ready['price_asof']:
                return prior
        batch_path = path.parent / 'value-batches' / (ready['source_run_id'] + '.json')
        if batch_path.exists():  # interrupted after the immutable batch, before pointer
            batch = read(batch_path)
        else:
            frozen = records()
            if not frozen:
                raise ValueError('empty value snapshot')
            batch, _ = value_batch(frozen, scope, limit=None)
            # Preserve the formal V1 order. The risk record travels with research,
            # never as a filter, score or technical eligibility requirement.
            risks = {r['code']: r['risk'] for r in frozen if 'risk' in r}
            for row in batch:
                if row['code'] in risks:
                    row['risk'] = risks[row['code']]
            atomic_json(batch_path, batch)
        ready.update(batch=str(batch_path.resolve()), batch_size=len(batch), outside_backlog=len(batch))
        atomic_json(path, ready)
    return ready


def assignment_path(state, epoch, run_id):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}', run_id):
        raise ValueError('invalid research work run ID')
    return Path(state) / 'research-work' / epoch / (run_id + '.json')


def assign(state, scope, run_id, now=None):
    """Freeze at most two names: old review first, then one new start if available."""
    epoch = scope['epoch']
    path = assignment_path(state, epoch, run_id)
    with lock(path.parent):
        try:
            return read(path)
        except FileNotFoundError:
            pass
        from .value_priority import current
        ready, priority, active = current(state, epoch)
        batch = {r['code']: r for r in read(Path(ready['batch']))} if ready else {}
        order = active.get('order', [])
        new = []
        tasks = scope['research_pool']['tasks']['rows']
        held = scope['holdings']
        old = review_queue(scope, limit=2)
        overdue = sum(t['overdue'] and t['code'] not in held for t in tasks)
        # Scan-time selection is frozen. Do not assign a name already started,
        # newly held, or admitted since the batch was generated.
        if ready and overdue < 20:
            known = (set(held) | set(scope['candidates']) | set(scope['recommendations'])
                     | {r['code'] for r in scope['research_pool']['rows']}
                     | {t['code'] for t in tasks})
            for code in dict.fromkeys([*order, *batch]):
                if code not in known:
                    new.append(batch[code])
                    if len(new) == 2:
                        break
        names = [old[0], new[0]] if old and new else (old or new)[:2]
        by_code = {r['code']: r for r in scope['research_pool']['rows']}
        items = []
        for row in names:
            code = row['code']
            prior = by_code.get(code, {})
            review = 'task_status' in row
            items.append({
                'code': code, 'name': row.get('name') or prior.get('name') or code,
                'kind': 'review' if review else 'new', 'channels': row['channels'],
                'prior': ({k: prior[k] for k in ('state', 'reason', 'sources', 'source_archive',
                                                'business_logic', 'risk', 'next_review', 'valuation',
                                                'mispricing_case', 'missing_information', 'leadership',
                                                'invalidation', 'check_at') if k in prior}),
                'task': {k: row[k] for k in ('task_status', 'open_gaps', 'original_due', 'due', 'check_at',
                                            'next_action', 'review_reason') if k in row},
                'discovery': {k: row[k] for k in ('industry', 'value_inputs', 'risk') if k in row},
                'research_version': row['expected_version'] if review else 0,
                'task_version': row['expected_task_version'] if review else 0,
            })
        if ready:
            from .value_daily import ROOT
            from .value_shadow import company_pack
            for item in items:
                code = item['code']
                source = 'review' if item['kind'] == 'review' else 'v1'
                status = 'not_used'
                if priority['mode'] == 'v2':
                    status = ('hit' if code in order else 'evaluated_miss' if code in active['misses']
                              else 'uncovered' if code in batch else 'outside')
                    if source != 'review':
                        source = 'v2' if status == 'hit' else 'v1_fill_after_v2'
                item['selection'] = {**priority, 'source': source, 'status': status,
                                     'v2_rank': order.index(code) + 1 if code in order else None}
                item['value_research'] = company_pack(ROOT, ready, item, research_at=now)
        assigned_at = now or datetime.now(timezone.utc)
        plan = {'run_id': run_id, 'scope_epoch': epoch, 'registered_scan': ready, 'priority': priority, 'items': items,
                'assigned_at': assigned_at.isoformat(),
                'research_deadline_at': (assigned_at + timedelta(minutes=6)).isoformat()}
        atomic_json(path, plan)
        return plan


def scope_epoch(raw):
    data = json.loads(raw)
    return data.get('epoch') or data['scope_epoch']


def request_id(plan, code, kind):
    return f"research-work:{plan['scope_epoch']}:{plan['run_id']}:{code}:{kind}"


def lookup(scope_path, ids):
    if not ids:
        return {}
    try:
        db = sqlite3.connect(db_path(scope_path).resolve().as_uri() + '?mode=ro', uri=True)
    except sqlite3.OperationalError:
        if not db_path(scope_path).exists():
            return {}
        raise
    try:
        rows = db.execute('SELECT request_id, after_json FROM events WHERE request_id IN (' +
                          ','.join('?' for _ in ids) + ')', ids)
        return {key: json.loads(value) for key, value in rows}
    finally:
        db.close()


def record(state, scope_path, run_id, verdict):
    """Use the existing signed research/task writers; receipt and retry share a key."""
    raw = Path(scope_path).read_bytes()
    plan = read(assignment_path(state, scope_epoch(raw), run_id))
    code = verdict['code']
    item = next((row for row in plan['items'] if row['code'] == code), None)
    if item is None:
        raise ValueError('code not assigned to this research work run')
    kind = verdict['kind']
    payload = dict(verdict['result'])
    version = item['research_version']
    if kind == 'research':
        from .research_pool import apply
        if payload.get('state') == 'watch' and not (
                payload.get('price_condition') and payload.get('invalidation')):
            raise ValueError('new observation requires price condition and invalidation')
        if payload.get('state') == 'pending' and not (
                payload.get('next_action') and instant(payload['check_at']) > instant(payload['reviewed_at'])):
            raise ValueError('pending research requires next action and future check_at')
    elif kind == 'task':
        from .research_tasks import apply
        start = request_id(plan, code, 'start')
        research = request_id(plan, code, 'research')
        saved = lookup(scope_path, [start, research])
        kind = 'start' if payload['action'] == 'start' else 'task'
        version = item['task_version'] + (kind != 'start' and start in saved)
        payload['expected_research_version'] = item['research_version'] + (kind != 'start' and research in saved)
    else:
        raise ValueError('research result kind must be research or task')
    payload.update(domain='investment', code=code, name=item['name'],
                   scope_epoch=plan['scope_epoch'], scope_sha256=hashlib.sha256(raw).hexdigest(),
                   expected_version=version, request_id=request_id(plan, code, kind))
    return apply(scope_path, payload)


LABELS = {
    'watch': '进入／维持研究观察', 'recommended': '正式研究推荐（非交易信号）',
    'rejected': '研究后不合格', 'exited': '研究退出',
    'pending': '待核验', 'waiting': '等待证据', 'blocked': '补证受阻',
    'archived': '任务搁置（非否决）', 'started': '已开研、未有结论', 'unrecorded': '未执行或未写入',
}
CONCLUDED = {'watch', 'recommended', 'rejected', 'exited'}


def report(state, scope_path, run_id):
    epoch = scope_epoch(Path(scope_path).read_bytes())
    plan = read(assignment_path(state, epoch, run_id))
    saved = lookup(scope_path, [request_id(plan, item['code'], part) for item in plan['items']
                                for part in ('research', 'task', 'start')])
    rows = []
    for item in plan['items']:
        code = item['code']
        result = saved.get(request_id(plan, code, 'research')) or {}
        task = saved.get(request_id(plan, code, 'task')) or {}
        task_status = task.get('task', {}).get('status')
        start = saved.get(request_id(plan, code, 'start'))
        status = result.get('state') or ('started' if start or task else 'unrecorded')
        if status not in CONCLUDED and task_status in {'waiting', 'blocked', 'archived'}:
            status = task_status
        rows.append({
            'selection': item.get('selection'), 'value_research': item.get('value_research'),
            'code': code, 'name': item['name'], 'kind': item['kind'], 'status': status,
            'reason': (task.get('disposition_basis') or result.get('gap_or_exit_basis')
                       or result.get('reason') or task.get('reason')),
            'next_action': task.get('next_action') or result.get('next_action'),
            'check_at': task.get('check_at') or result.get('check_at') or result.get('next_review'),
            'price_condition': result.get('price_condition'), 'invalidation': result.get('invalidation'),
            'mispricing_case': result.get('mispricing_case'), 'business_logic': result.get('business_logic'),
            'valuation': result.get('valuation'), 'missing_information': result.get('missing_information'),
            'growth': result.get('growth'), 'leadership': result.get('leadership'),
            'value_risk': result.get('risk') if result.get('state') == 'recommended' else None,
            'milestones': result.get('milestones', []),
            'source_urls': list(dict.fromkeys(s['url'] for event in (result, task)
                                            for s in event.get('sources', [])))[:3],
            'research_event_id': result.get('request_id'), 'task_event_id': task.get('request_id'),
        })
    return {**plan, 'items': rows, 'completed': sum(r['status'] in CONCLUDED for r in rows),
            'unrecorded': sum(r['status'] in {'started', 'unrecorded'} for r in rows)}


def render(value):
    from .value_financial_report import company_line

    source = value['registered_scan']
    scan = (f"发现数据日 {source['price_asof']}；本轮使用已登记批次 {source['source_run_id']}。"
            if source else '暂无已登记的发现批次；不代表市场没有机会。')
    items = value['items']
    lines = ['**持仓外研究｜本轮实际处理**',
             f"{scan} 分配 {len(items)} 只，研究完成 {value['completed']} 只，"
             f"未执行或未登记结果 {value['unrecorded']} 只。"]
    if value.get('priority'):
        from .value_priority import describe
        lines.append(describe(value['priority']))
    for row in items:
        lines.append(f"- **{row['name']}（{row['code']}）｜{LABELS[row['status']]}**"
                     + (f"：{row['reason']}" if row['reason'] else ''))
        if row.get('selection'):
            pick = row['selection']
            pack = row['value_research']
            origin = {'review': '旧复核', 'v2': 'V2 命中', 'v1': 'V1 原序',
                      'v1_fill_after_v2': 'V2 可分配命中耗尽，V1 补位'}[pick['source']]
            status = {'hit': '命中', 'evaluated_miss': '已评未命中', 'uncovered': '未覆盖',
                      'outside': '队列外', 'not_used': '不使用 V2'}[pick['status']]
            risk = pack['risk']
            lines.append(f"  - 来源：{origin}（{status}）；风险：{risk['status']} "
                         + '、'.join(risk['reasons']))
            if risk.get('debt_to_assets') is not None:
                lines.append(f"  - 资产负债率：{risk['debt_to_assets']}%")
            financial = company_line(pack)
            if financial:
                lines.append('  - ' + financial)
            if pick['status'] == 'hit':
                labels = {'repair': '低估修复', 'growth': '优质成长', 'cycle': '周期反转',
                          'expectation': '预期差'}
                for route, facts in pack['routes'].items():
                    lines.append(f"  - 冻结命中依据｜{labels[route]}：" + json.dumps(facts, ensure_ascii=False))
        for key, label in (('mispricing_case', '为什么低估'), ('business_logic', '盈利逻辑'),
                           ('valuation', '估值证据'), ('growth', '成长性'), ('leadership', '行业地位'),
                           ('price_condition', '价格条件'), ('invalidation', '什么会推翻判断'),
                           ('value_risk', '主要风险'),
                           ('next_action', '下一步'), ('check_at', '复核时间')):
            if row[key]:
                lines.append(f"  - {label}：{row[key]}")
        for node in row['milestones']:
            lines.append(f"  - 验证节点：{node['description']}（{node['at']}）")
        if row['source_urls']:
            lines.append('  - 原文：' + '、'.join(row['source_urls']))
        if row['missing_information']:
            lines.append('  - 待补信息（可提供信源）：' + '；'.join(row['missing_information']))
        if row['status'] == 'recommended':
            lines.append('  - 入账后加入报告的推荐关注列表，不等同持仓或买入。')
    return '\n'.join(lines) + '\n'
