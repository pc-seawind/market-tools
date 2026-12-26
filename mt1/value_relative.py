"""Offline only. One completed forward cohort -> one separate research directory."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from itertools import zip_longest
from pathlib import Path
from statistics import median

from .data import atomic_json
from .research_work import read
from .value_shadow import FINANCIAL, INVENTORY_CYCLE, ROUTES, round_robin


def visible(timestamp, cutoff):
    return bool(timestamp) and datetime.fromisoformat(timestamp) <= datetime.fromisoformat(cutoff)


def seller(rows, day, cutoff):
    # Frozen report_rc already resolves revisions; never count authors twice.
    orgs = {1: set(), 2: set()}
    for r in rows:
        fy = r['fiscal_year'] - int(day[:4]) + 1
        if (
            fy in orgs
            and r['report_date'] <= day
            and visible(r['first_seen_at'], cutoff)
            and (r['nprofit'] is not None or r['eps'] is not None)
        ):
            name = ''.join((r['org_name'] or '').split())
            if name:
                orgs[fy].add(name)
    return {f'FY{k}': sorted(v) for k, v in orgs.items()}


def rolling(rows, year, md, key):
    dates = [f'{year}{md}']
    if md != '1231':
        dates += [f'{year - 1}1231', f'{year - 1}{md}']
    values = [rows.get(d, {}).get(key) for d in dates]
    if None not in values:
        return sum(values[:2]) - sum(values[2:])


def profits(rows, cycle):
    latest = max(rows)
    y, md = int(latest[:4]), latest[4:]
    # Non-overlapping trailing years. Cycle uses four earlier full FYs
    # ending before the latest trailing period instead of extrapolating a peak.
    windows = [(y, md)]
    if cycle:
        end = y - (1 if md == '1231' else 2)
        windows += [(end - i, '1231') for i in range(4)]
    else:
        windows += [(y - i, md) for i in (1, 2)]
    return [
        dict(
            end=f'{yr}{suffix}',
            parent=rolling(rows, yr, suffix, 'n_income_attr_p'),
            recurring=rolling(rows, yr, suffix, 'profit_dedt'),
        )
        for yr, suffix in windows
    ]


def research(data, day, cutoff, financial=False, cycle=False):
    out = dict(relative=None, intrinsic=None, state='证据不足', gaps=[], fields={})

    def stop(reason):
        out['gaps'].append(reason)
        return out

    if not data:
        return stop('无扩展快照')
    if data['asof'].replace('-', '') != day or not visible(data['frozen_at'], cutoff):
        return stop('冻结时点不符')
    clocks = data['fetched_by_table']
    if not all(
        visible(clocks.get(k), data['frozen_at'])
        for k in ('income', 'fina_indicator', 'balancesheet', 'cashflow')
    ):
        return stop('报表首见缺失或越界')
    if data['errors'] or data['incomplete_statement']:
        return stop('接口或已披露报表缺项')
    out.update(
        seen=clocks,
        snapshot=data['frozen_at'],
        sources=data['sources'],
        forecasts=[
            r
            for r in data['forecasts']
            if r['report_date'] <= day
            and visible(r['first_seen_at'], data['frozen_at'])
            and r['fiscal_year'] in (int(day[:4]), int(day[:4]) + 1)
        ],
        orgs=seller(data['forecasts'], day, data['frozen_at']),
    )
    rows = {
        p['end_date']: p
        for p in data['periods']
        if p['end_date'] < day
        and p['ann_date']
        and p['ann_date'] < day
        and all(d and d < day for d in p['disclosures'].values())
    }
    if not rows:
        return stop('无已披露期间')
    p = rows[max(rows)]
    cur, sw = data['current'], data['sw']
    history = data['history']['3y']
    fields = out['fields']
    for k in ('n_income_attr_p', 'profit_dedt', 'roe', 'capex', 'n_cashflow_act', 'inventories'):
        fields[k] = p.get(k)
    out.update(
        period=max(rows),
        disclosed=p['disclosures'],
        industry=sw.get('l3_name'),
        inputs=[
            {k: t.get(k) for k in ('end_date', 'disclosures', 'n_income_attr_p', 'profit_dedt', 'roe')}
            for t in rows.values()
        ],
    )
    if cur.get('trade_date') != day or (cur.get('close') or 0) <= 0 or (cur.get('total_mv') or 0) <= 0:
        return stop('缺当日价格或市值')
    price = cur['close']
    shares = cur['total_mv'] * 10000 / price
    fields.update(shares=shares, price=price, mv_wan=cur['total_mv'], dv_ttm=cur.get('dv_ttm'))
    metric = 'pb' if financial else 'pe_ttm'
    hist, peer = history[metric], sw.get('peers', {}).get(metric, {})
    out.update(
        metric=metric,
        history=hist,
        sw_l3=sw.get('l3_code'),
        peer_examples=sw.get('business_contrast', []),
        peer=peer,
        history_start=history['earliest'],
        history_end=history['latest'],
        peer_codes=sw.get('peer_codes', []),
        adapter='金融' if financial else '周期' if cycle else '一般',
    )
    if not (
        history['latest']
        and history['latest'] < day
        and hist['n'] >= 250
        and hist['median']
        and hist['median'] > 0
    ):
        out['gaps'].append('历史不足')
    if not (
        sw.get('l3_code')
        and sw.get('in_date')
        and sw['in_date'] <= day
        and len(set(out['peer_codes'])) >= 3
        and data['code'] not in out['peer_codes']
        and peer.get('n', 0) >= 3
        and peer.get('median')
        and peer['median'] > 0
    ):
        out['gaps'].append('同业不可比')
    if financial:
        year = int(max(rows)[:4]) - int(not max(rows).endswith('1231'))
        roe = [rows.get(f'{year - i}1231', {}).get('roe') for i in range(3)]
        out['roe_pct'] = roe
        if None in roe or not cur.get('pb') or cur['pb'] <= 0 or p.get('roe') is None:
            return stop('缺PB或ROE')
        if p.get('n_income_attr_p') is None:
            return stop('缺最新归母')
        if min(*roe, p['roe'], p['n_income_attr_p']) <= 0:
            return stop('ROE或归母非正')
        unit = price / cur['pb']
        out.update(bvps_proxy=unit, current_pb=cur['pb'], normal_roe_pct=median(roe))
        factors = [r / median(roe) for r in sorted(roe)]
        out['falsifier'] = 'ROE跌出历史区间、减值或资本补充改变每股净资产'
    else:
        series = profits(rows, cycle)
        out['windows'] = series
        if any(None in (w['parent'], w['recurring']) for w in series):
            return stop('缺归母或扣非窗口')
        if min(series[0]['parent'], series[0]['recurring']) <= 0:
            return stop('滚动亏损或扣非非正')
        # Typical parent bridge, not current one-off gains, applied across scenarios.
        bridge = median(w['parent'] - w['recurring'] for w in series)
        earnings = sorted(w['recurring'] + bridge for w in series)
        out.update(
            normal_parent=median(earnings),
            bridge=bridge,
            latest_gap=series[0]['parent'] - series[0]['recurring'],
        )
        if min(earnings) <= 0 or any(min(w['parent'], w['recurring']) <= 0 for w in series):
            return stop('跨期亏损，PE区间不适用')
        unit = 1 / shares
        factors = [min(earnings), median(earnings), max(earnings)]
        out['falsifier'] = (
            '周期未完整、库存与价差转向；' if cycle else ''
        ) + '扣非跌破低档、非经常项不复现或新增摊薄'
    out['anchors'] = {}
    for name, multiple in [('history', hist['median']), ('peer', peer.get('median'))]:
        if (name == 'history' and '历史不足' in out['gaps']) or (
            name == 'peer' and '同业不可比' in out['gaps']
        ):
            continue
        anchor = dict(multiple=multiple, base=unit * factors[1] * multiple)
        if financial:
            anchor['implied_roe_pct'] = price / unit / multiple * median(roe)
        else:
            anchor['implied_parent'] = price * shares / multiple
        out['anchors'][name] = anchor
    if out['gaps']:
        return out
    # Midpoint of the two independent reference medians; retain disagreement.
    multiples = sorted([hist['median'], peer['median']])
    multiples.insert(1, median(multiples))
    scenarios = {}
    for label, factor, multiple in zip(('low', 'mid', 'high'), factors, multiples):
        value = unit * factor * multiple
        scenarios[label] = dict(factor=factor, multiple=multiple, value=value, margin=1 - price / value)
    out.update(
        implied_mid=price / unit / multiples[1] * (median(roe) if financial else 1),
        relative=scenarios,
        interval=[scenarios[k]['value'] for k in ('low', 'high')],
        peer_vs_history=peer['median'] / hist['median'] - 1,
        state='中值不便宜' if scenarios['mid']['value'] <= price else '中值有折价',
    )
    return out


def priority(pack):
    # Stable ties inherit registered discovery order; no price drawdown or ticker.
    if not pack['relative']:
        return 3
    if pack['risk']['status'] == 'reject':
        return 2
    if all(a['base'] > pack['fields']['price'] for a in pack['anchors'].values()):
        return 0
    return 1


def route_key(route, pack):
    # Within a tier prefer direct evidence for that route's research question.
    fields = pack['fields']
    if route == 'expectation':
        orgs = pack.get('orgs', {})
        strength = len(set(orgs.get('FY1', [])) & set(orgs.get('FY2', [])))
    elif route == 'cycle':
        strength = all(fields.get(k) is not None for k in ('inventories', 'capex'))
    elif route == 'growth':
        windows = pack.get('windows', [])
        strength = bool(
            len(windows) >= 2
            and windows[0]['recurring'] is not None
            and windows[1]['recurring'] is not None
            and windows[0]['recurring'] > windows[1]['recurring']
        )
    else:
        strength = pack.get('history', {}).get('n', 0)
    return priority(pack), -strength


def compare(routes, packs):
    new = {route: sorted(routes[route], key=lambda code: route_key(route, packs[code])) for route in ROUTES}
    merged = list(dict.fromkeys(c for group in zip_longest(*(new[k] for k in ROUTES)) for c in group if c))
    old = round_robin(routes)
    return dict(
        code_order=old,
        research_order=merged,
        routes=new,
        moved=sum(a != b for a, b in zip(old, merged, strict=True)),
        common_top10=len(set(old[:10]) & set(merged[:10])),
        by_route={
            k: dict(
                code_order=sorted(routes[k]), common_top10=len(set(sorted(routes[k])[:10]) & set(new[k][:10]))
            )
            for k in ROUTES
        },
    )


def counts(codes, packs):
    group = [packs[k] for k in codes]
    old = [p['old_base'] for p in group if p['old_base']]
    both = [p for p in group if p['relative'] and p['old_base']]
    return dict(
        n=len(group),
        estimated=sum(bool(p['relative']) for p in group),
        old=len(old),
        old_not_cheap=sum(x['safety_margin'] <= 0 for x in old),
        paired=len(both),
        changed_sign=sum(
            (p['old_base']['safety_margin'] > 0) != (p['relative']['mid']['margin'] > 0) for p in both
        ),
        states=Counter(p['state'] for p in group),
        risks=Counter(p['risk']['status'] for p in group),
        gaps=Counter(g for p in group for g in p['gaps']),
        available=Counter(k for p in group for k, v in p['fields'].items() if v is not None),
        org_coverage=Counter(k for p in group for k, v in p.get('orgs', {}).items() if v),
    )


def run(source, output):
    meta = read(source / 'receipt.json')
    daily = read(source / 'daily.json')
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError('输出不得写入冻结目录')
    if daily['provider_errors'] or meta['mode'] != 'forward' or daily['asof'] != meta['price_asof']:
        raise ValueError('需要完整 forward 批')
    batch = read(Path(meta['registered']['batch']))
    status = read(source / 'coverage.json')['status']
    evidence = read(source / 'evidence.json')
    findings = read(source / 'value_v2_shadow.json')['findings']
    day = meta['registered']['price_asof']
    packs, sectors, groups = {}, defaultdict(list), defaultdict(list)
    for row in batch:
        code = row['code']
        data, finding = evidence.get(code), findings[code]
        sw = data['sw'] if data else {}
        pack = research(
            data,
            day,
            meta['frozen_at'],
            finding['risk']['adapter'] == 'financial' or sw.get('l1_name') in FINANCIAL,
            sw.get('l1_name') in INVENTORY_CYCLE or 'cycle' in finding['routes'],
        )
        old = finding.get('valuation') or {}
        pack.update(
            code=code,
            name=row['name'],
            price_day=day,
            v2=status[code],
            old_base=old.get('scenarios', {}).get('base'),
            risk=finding['risk'],
            risk_pending=finding['risk']['status'] != 'pass',
            sector=row['industry'],
            basic=row['value_inputs'],
            routes=list(finding['routes']),
        )
        pack['sort_keys'] = {k: route_key(k, pack) for k in pack['routes']}
        packs[code] = pack
        sectors[row['industry']].append(code)
        groups[status[code]].append(code)
    comparison = compare(meta['routes'], packs)
    comparison['uncovered'] = groups['uncovered']
    comparison['evaluated_miss'] = groups['evaluated_miss']
    summary = dict(
        source=str(source),
        frozen_at=meta['frozen_at'],
        all=counts(packs, packs),
        basic_missing=Counter(k for p in packs.values() for k, v in p['basic'].items() if v is None),
        by_status={k: counts(v, packs) for k, v in groups.items()},
        by_route={k: counts(v, packs) for k, v in meta['routes'].items()},
        by_industry={k: counts(v, packs) for k, v in sectors.items()},
        missing_all=[
            '股本变动/摊薄',
            '有息债',
            '货币资金',
            '完整经营营运资本',
            '分红实施金额',
            '有依据的折现率及终值假设',
        ],
    )
    output.mkdir(parents=True, exist_ok=False)
    atomic_json(output / 'companies.json', packs)
    atomic_json(output / 'comparison.json', comparison)
    atomic_json(output / 'audit.json', summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    run(args.source, args.output)
