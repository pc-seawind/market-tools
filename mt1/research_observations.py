"""Append price evidence, never a research decision. Scope/epoch isolate each ledger."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from .data import atomic_json
from . import value_supplements
from .review_time import instant, CN
from .value_forward import CONTRACT, CSI, interval, observe, session_from_panel

ROOT = Path.home() / 'work/data/market-tools/value-v2'


def ledger(path):
    return Path(str(path) + '.value-v2.sqlite3')


def local_day(at):
    return instant(at).astimezone(CN).date().isoformat()


def legs(events):
    """Pending/watch ends the recommendation, not the admission. Only exited is exit."""
    active = {}
    result = []
    for event in events:
        code, state = event['code'], event['state']
        if state == 'recommended':
            if code in active:
                continue  # maintain retains the original observation clock
            leg = {'start': event, 'kind': 'recommendation', 'stop': None}
            active[code] = leg
            result.append(leg)
        else:
            if code in active:
                active.pop(code)['stop'] = event
                if state != 'exited':
                    result.append({'start': event, 'kind': 'post_withdrawal', 'stop': None})
            if state == 'exited':
                result.append({'start': event, 'kind': 'post_exit', 'stop': None})
    return result


def append(path, pool, sessions, daily, *, references=None, reconstructed=False, membership=None, clearances=None):
    """One transaction. No replaces, no changes to a successful session or original event."""
    stamp = datetime.now(timezone.utc).isoformat()
    epoch = pool['scope_epoch']
    observed = legs(pool['events'])
    if reconstructed and 'asof' in daily:
        cutoff = instant(daily['asof'])
        observed = [leg for leg in observed if instant(leg['start']['recorded_at']) <= cutoff]
    codes = {leg['start']['code'] for leg in observed}
    quotes = [{k: v for k, v in row.items() if k in {
        'code', 'name', 'market', 'holding_status', 'quote_date', 'close', 'source',
        'fetched_at', 'status', 'error', 'kdj', 'kdj_basis', 'kdj_status', 'kdj_bars', 'kdj_period'
    }} for row in daily['rows']]
    with closing(sqlite3.connect(ledger(path))) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS sessions(epoch TEXT, day TEXT, payload TEXT, PRIMARY KEY(epoch,day))')
        db.execute('CREATE TABLE IF NOT EXISTS origins(epoch TEXT, event TEXT, payload TEXT, PRIMARY KEY(epoch,event))')
        value_supplements.schema(db)
        db.execute('BEGIN IMMEDIATE')
        registered = value_supplements.register(db, epoch, observed, stamp, membership=membership,
                                                clearances=clearances, reconstructed=reconstructed)
        groups, _ = value_supplements.read(db, epoch)
        peers = {c for group in groups.values() for c in group['peers']}
        for session in sessions:
            payload = {**session, 'registered_at': stamp, 'reconstructed': reconstructed}
            payload.pop('sw', None)  # original classification lives on the event, not the day
            for name, required in (('closes', codes | peers), ('factors', codes)):
                payload[name] = {c: v for c, v in session[name].items() if c in required}
            if session['date'] == sessions[-1]['date']:
                payload['quotes'] = quotes
            db.execute('INSERT INTO sessions VALUES (?,?,?) ON CONFLICT DO NOTHING',
                       (epoch, session['date'], json.dumps(payload, ensure_ascii=False, allow_nan=False)))
        for leg in observed:
            event = leg['start']
            key = event['request_id']
            ref = (references or {}).get(key)
            if ref and ref['quote'] not in event[ref['field']]:
                raise ValueError(f'原事件没有所附参考价摘录：{key}')
            origin = {'registered_at': stamp, 'reconstructed': reconstructed,
                      'reference': ref, 'contract': CONTRACT,
                      'sw': groups[key]['sw'] if key in groups and not groups[key]['after_event'] else None}
            db.execute('INSERT INTO origins VALUES (?,?,?) ON CONFLICT DO NOTHING',
                       (epoch, key, json.dumps(origin, ensure_ascii=False, allow_nan=False)))
        return {'path': str(ledger(path)), 'inserted': db.total_changes, 'at': stamp, **registered}


def _read(path, epoch):
    p = ledger(path)
    if not p.exists():
        return [], {}, {}, {}
    with closing(sqlite3.connect(p.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        sessions = [json.loads(raw) for raw, in db.execute(
            'SELECT payload FROM sessions WHERE epoch=? ORDER BY day', (epoch,))]
        origins = {k: json.loads(raw) for k, raw in db.execute(
            'SELECT event,payload FROM origins WHERE epoch=?', (epoch,))}
        groups, actions = value_supplements.read(db, epoch)
    return sessions, origins, groups, actions


def _measure(leg, sessions, origin, group=None, actions=()):
    event, stop = leg['start'], leg['stop']
    code = event['code']
    # Never infer an exit price from a withdrawal. Stop inclusion on its actual
    # timestamp; subsequent observations are a separate counterfactual.
    available = sessions
    if stop:
        stopped = instant(stop['recorded_at'])
        available = [s for s in sessions if instant(s['date'] + 'T15:00:00+08:00') <= stopped]
    end = available[-1]['date'] if available else local_day(event['recorded_at'])
    contract = origin.get('contract', CONTRACT)
    sw = origin.get('sw')
    peers = {'peers': group['peers'], 'peer_since': group['visible_at']} if group else {}
    result = observe(code, event['recorded_at'], end, available, sw=sw, contract=contract,
                     clearance=actions, **peers)
    result['peer_origin'] = group
    result['official_industry_status'] = 'missing_at_event' if not sw else 'registered'
    result.update(code=code, name=event.get('name'), kind=leg['kind'],
                  event_id=event['request_id'], recorded_at=event['recorded_at'],
                  episode_id=event.get('episode_id'), stop_event_id=stop and stop['request_id'],
                  original_reference_price=(origin.get('reference') or {}).get('price', event.get('reference_price')),
                  original_reference=origin.get('reference'), reconstructed=origin.get('reconstructed'),
                  registered_at=origin.get('registered_at'), contract=contract, asof=end,
                  completed_intervals=None, latest=None)
    anchor = result['anchor_date']
    if anchor:
        window = [s for s in available if anchor <= s['date']]
        result['anchor_sources'] = window[0]['sources']
        result['anchor_registered_at'] = window[0]['registered_at']
        result['anchor_csi300'] = window[0]['indices'].get(CSI)
        result['anchor_factor'] = window[0]['factors'].get(code)
        if not result.get('missing_session'):
            result['completed_intervals'] = len(window) - 1
            result['latest'] = interval(code, sw, window, contract, actions, **peers)
            result['latest_sources'] = window[-1]['sources']
    if stop:
        for h in result['horizons'].values():
            if h['status'] == 'not_matured':
                h['status'] = 'closed_before_horizon'
    return result


def project(pool, path):
    sessions, origins, groups, actions = _read(path, pool['scope_epoch'])
    latest = sessions[-1] if sessions else {}
    quotes = latest.get('quotes', [])
    prices = {q['code']: q for q in quotes}
    observations = [_measure(leg, sessions, origins.get(leg['start']['request_id'], {}),
                             groups.get(leg['start']['request_id']), actions.get(leg['start']['code'], ()))
                    for leg in legs(pool['events']) if leg['start']['code'].endswith(('.SH', '.SZ', '.BJ'))]
    pool['value_observations'] = observations
    active = {v['code']: v for v in observations if v['kind'] == 'recommendation' and not v['stop_event_id']}
    summary = {'asof': latest.get('date'), 'recommendation_watchlist': [], 'watch': [],
               'withdrawn': [], 'exited': [], 'pending_checks': [],
               'holdings_kdj': [r for r in quotes if r['holding_status'] == 'confirmed']}
    tasks = {t['code']: t for t in pool['tasks']['rows']}
    for r in pool['rows']:
        code = r['code']
        info = {k: r.get(k) for k in ('code', 'name', 'state', 'request_id', 'next_review', 'check_at', 'review_overdue')}
        t = tasks.get(code, {})
        info.update(original_due=t.get('original_due'), due=t.get('due'), task_status=t.get('effective_status'))
        if r['state'] in {'recommended', 'watch'}:
            info['quote'] = prices.get(code)
            if code in active:
                info['observation'] = active[code]
            summary['watch' if r['state'] == 'watch' else 'recommendation_watchlist'].append(info)
        elif r['state'] == 'pending' and r.get('check_at'):
            summary['pending_checks'].append(info)
    summary['task_checks'] = [{k: t[k] for k in ('code', 'effective_status', 'check_at', 'due')}
                              for t in tasks.values() if t['effective_status'] in {'waiting', 'blocked'}]
    for item in observations:
        if item['kind'] != 'recommendation':
            summary['withdrawn' if item['kind'] == 'post_withdrawal' else 'exited'].append(item)
    pool['value_tracking'] = summary
    pool['recommendation_watchlist'] = [
        {**r, 'observation': active.get(r['code']), 'quote': prices.get(r['code'])}
        for r in pool['recommendation_watchlist']]


def attach_daily(path, daily, out, root=ROOT, *, state=None):
    """Daily-track CLI writer. A missing sidecar does not block the daily price."""
    cn = daily.get('markets', {}).get('CN')
    if not cn or not cn['allowed']:
        return
    day = cn['expected_date']
    pool = daily['research_pool']
    session_path = root / 'sessions' / (day + '.json')
    try:
        session = json.loads(session_path.read_text())
    except FileNotFoundError:
        previous = max(r['date'] for r in cn['calendar_input']['days'] if r['is_open'] and r['date'] < day)
        closes = {r['code']: r['close'] for r in daily['rows'] if r['market'] == 'CN'
                  and r['status'] == 'ok' and r['quote_date'] == day
                  and daily['inputs'][r['code']]['provider_parsed_bars'][-1]['vol'] > 0}
        session = {'date': day, 'previous': previous, 'closes': closes, 'factors': {}, 'indices': {},
                   'sources': [str(out)], 'gaps': ['无当日市场快照，仅使用 daily-track 实际成交收盘']}
    members = root / 'evidence' / 'raw' / day / 'membership.json'
    source = Path(state) / 'forward' / 'issuer-clearances.json' if state else None
    daily['value_registration'] = append(
        path, pool, [session], daily,
        membership=json.loads(members.read_text()) if members.exists() else None,
        clearances=json.loads(source.read_text()) if source and source.exists() else None)
    daily['read_only'] = False  # observation append only, never holdings/recommendations
    project(pool, path)
    pool['performance']['value_observations'] = pool['value_observations']
    daily['research_performance'] = pool['performance']
    reviews = {r['code']: r for r in pool['rows']}
    active = {r['code']: r for r in pool['value_tracking']['recommendation_watchlist']}
    for row in daily['rows']:
        code = row['code']
        item = reviews.get(code, {})
        row['review_due'] = item.get('next_review') or item.get('check_at')
        observation = active.get(code, {}).get('observation')
        if observation:
            row.update(observation=observation, original_reference_price=observation['original_reference_price'],
                       original_recommendation_date=local_day(observation['recorded_at']))


def render_summary(summary):
    lines = ['**价值研究观察｜非成交**',
             '收盘观察截至 ' + str(summary['asof'] or '—') + '；原始参考与事后观察分列，重建记录不作实盘。',
             '', '|标的|状态|原判断参考价|观察起点（不复权）|已过交易日|应复核|',
             '|---|---|---|---|---|---|']
    if summary.get('priority'):
        from .value_priority import describe
        lines.insert(2, describe(summary['priority']))
    c = summary.get('shadow_coverage')
    if c:
        den = c['denominator']
        top = sorted(c['industries'].items(), key=lambda x: -x[1]['registered'])[:5]
        lines[2:2] = [
            f"V2 证据登记｜{c['price_asof']} 冻结可评 {c['eligible']}/{c['universe']}，"
            f"未覆盖 {den['uncovered']}，失败 {den['provider_error']}。",
            f"采集 {c['recorded_at'][:10]} 池内当日新增 {len(c['today_new'])}，"
            f"本批{'冻结后增补' if c['idle'] else '首次采集'} {len(c['new'])}，"
            f"累计唯一 {c['all_unique']}，在池登记 {c['registered']}，未登记 {c['remaining']}，"
            f"有缺项 {c['with_gaps']}，采集失败 {len(c['failed'])}。",
            '登记最多行业（登记/池）︰' + '、'.join(f"{k} {v['registered']}/{v['pool']}" for k,v in top),
            '首采来源（可重合）︰' + '、'.join(f"{k} {sum(v.values())}" for k,v in c['origins'].items()),
            c['bias'],
        ]
    for row in summary['recommendation_watchlist'] + summary['watch']:
        obs = row.get('observation') or {}
        anchor = f"{obs['anchor_date']} / {obs['anchor_close']}" if obs.get('anchor_date') else '—'
        status = '推荐' if row['state'] == 'recommended' else '观察'
        if obs.get('reconstructed'):
            status += '·历史重建'
        if row['review_overdue']:
            status += '·待复核'
        ref = obs.get('original_reference_price')
        n = obs.get('completed_intervals')
        name = f"{row['name']}（{row['code']}）" if row['name'] and row['name'] != row['code'] else row['code']
        lines.append(f"|{name}|{status}|{ref if ref is not None else '—'}|{anchor}|{n if n is not None else '—'}|{row['next_review']}|")
    lines.append('')
    if summary['recommendation_watchlist']:
        immature = [r for r in summary['recommendation_watchlist']
                    if 'observation' in r and r['observation']['horizons']['20d']['status'] == 'not_matured']
        if immature:
            lines.append(f"- {len(immature)} 项尚未满 20 个交易日，不计入到期表现。")
        lines.append('- 沪深300与个股同日价格变动分列；未经公司行动核验不报费用后净收益。')
    for key, label in [('withdrawn', '撤回推荐后观察（非退出）'), ('exited', '明确退出后观察')]:
        for item in summary[key]:
            lines.append(f"- {item.get('name') or item['code']}：{label}，{local_day(item['recorded_at'])} 起单列。")
    intervals = [r['observation'] for r in summary['recommendation_watchlist'] if 'observation' in r]
    intervals += summary['withdrawn'] + summary['exited']
    if intervals:
        covered = sum(bool((r.get('peer_origin') or {}).get('peers')) for r in intervals)
        matched = sum(((r.get('latest') or {}).get('peer_group') or {}).get('status') == 'observed'
                      for r in intervals)
        lines.append(f"- 同业成员已登记 {covered}/{len(intervals)} 段，首见后有完整两端对照 {matched} 段；"
                     "同业与官方申万指数、公司行动与费用后情景分别见 research-performance。")
    for key, label in [('pending_checks', '待核验检查点'), ('task_checks', '等待／受阻任务检查点')]:
        if summary[key]:
            ordered = sorted(summary[key], key=lambda r: instant(r['check_at']))
            lines.append(label + '：' + '；'.join(f"{r['code']} {r['check_at']}" for r in ordered))
    if summary.get('windows'):
        from .value_forward import render_windows
        lines.extend(['', render_windows(summary['windows'])])
    return '\n'.join(lines)


def backfill(path, daily_path, panel, since, references):
    """Explicit historical import, never invoked by an ordinary report read."""
    from .scope import load
    from .daily_tracking import dated_bars, kdj
    pool = load(path)['research_pool']
    daily = json.loads(Path(daily_path).read_text())
    if daily['tracking_scope']['scope_epoch'] != pool['scope_epoch']:
        raise ValueError('daily source belongs to a different epoch')
    day = daily['markets']['CN']['expected_date']
    days = sorted(r['date'] for r in daily['markets']['CN']['calendar_input']['days'] if r['is_open'])
    selected = [(prev, d) for prev, d in zip(days, days[1:]) if since <= d <= day]
    if not selected or selected[-1][1] != day:
        raise ValueError('no complete session in supplied historical range')
    db_path = ledger(path)
    registered = set()
    if db_path.exists():
        with closing(sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            registered = {d for d, in db.execute(
                'SELECT day FROM sessions WHERE epoch=? AND day BETWEEN ? AND ?',
                (pool['scope_epoch'], since, day))}
    sessions = []
    for previous, d in selected:
        if d not in registered:
            s = session_from_panel(panel, d, day)
            sessions.append({**s, 'previous': previous, 'sources': [*s['sources'], str(daily_path)]})
    if not sessions:
        return {'path': str(db_path), 'inserted': 0, 'at': datetime.now(timezone.utc).isoformat()}
    if day in registered:
        daily['rows'] = []  # gap-only import; never attach today's quotes to an older day
    for row in daily['rows']:
        if row['status'] == 'ok':
            bars = daily['inputs'][row['code']]['provider_parsed_bars']
            row.update(kdj(dated_bars(bars, row['quote_date']), row['market']))
    return append(path, pool, sessions, daily, references=references, reconstructed=True)


def main():
    p = argparse.ArgumentParser(description='追加既有日线与原事件摘录，不记研究决定')
    p.add_argument('--scope', required=True)
    p.add_argument('--daily', required=True)
    p.add_argument('--panel', required=True)
    p.add_argument('--since', required=True)
    p.add_argument('--references', required=True)
    p.add_argument('--out', required=True)
    args = p.parse_args()
    result = backfill(args.scope, args.daily, args.panel, args.since, json.loads(Path(args.references).read_text()))
    atomic_json(args.out, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
