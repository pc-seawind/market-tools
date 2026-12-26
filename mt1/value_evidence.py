"""A 股 V2 研究证据：读取已有 sweep，独立归档新增字段，不触碰研究结论。"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta
from statistics import median
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from .candidates import number
from .data import HERE, atomic_json
from . import value_forecasts as seller
from .value_statement_fields import FIELDS

DEFAULT_ROOT = Path.home() / 'work/data/market-tools/value-v2/evidence'


def fetch(path, endpoint, **params):
    """保留 JSON 字段与文本；CLI CSV 模式无法无损传递含逗号的作者或业务描述。"""
    if path.exists():
        return json.loads(path.read_text())
    if endpoint == 'report_rc':
        # 账户实测同时限制 1 次/分钟；重启后也遵守间隔。
        next_call = path.parent / 'next_call.json'
        if next_call.exists():
            time.sleep(max(0, json.loads(next_call.read_text()) - time.time()))
        atomic_json(next_call, time.time() + 61)
    else:
        time.sleep(0.8)
    args = [
        sys.executable,
        str(HERE / 'tushare.py'),
        endpoint,
        '--no-cache',
        *(f'--fields={v}' if k == 'fields' else f'{k}={v}' for k, v in params.items()),
    ]
    p = subprocess.run(
        args, capture_output=True, text=True, timeout=25, env={**os.environ, 'TUSHARE_NO_RETRY': '1'}
    )
    if p.returncode:
        raise RuntimeError(f'{endpoint} exit={p.returncode}: {p.stderr[-300:]}')
    result = json.loads(p.stdout)
    data = result['data']
    required = endpoint in ('index_member_all', 'trade_cal') or (
        endpoint == 'daily_basic' and 'trade_date' in params
    )
    if required and not data['items']:
        raise RuntimeError(f'{endpoint} 空截面')
    doc = {
        'api': endpoint,
        'params': params,
        'request_id': result['request_id'],
        'fetched_at': datetime.now(seller.BJ).isoformat(),
        'has_more': data['has_more'],
        'fields': data['fields'],
        'rows': [dict(zip(data['fields'], items, strict=True)) for items in data['items']],
    }
    atomic_json(path, doc)
    return doc


METRICS = ('pe_ttm', 'pb', 'ps_ttm', 'dv_ttm')
FINANCE = {
    'fina_indicator': (
        'profit_dedt',
        'roic',
        'roe',
        'eps',
        'grossprofit_margin',
        'netprofit_margin',
        'debt_to_assets',
        'inv_turn',
    ),
    'income': ('revenue', 'n_income_attr_p', 'n_income'),
    'cashflow': ('n_cashflow_act', 'c_pay_acq_const_fiolta'),
    'balancesheet': ('inventories',),
}
PROVIDER_ERRORS = (RuntimeError, subprocess.TimeoutExpired)


def _wide(raw, path, api, required, fields, **params):
    """Only an explicit rejection of the field selection warrants the old projection.

    Both attempts go through the caller's budget. Do not retry an API denial,
    quota or transport error; never replace a successful page.
    """
    rejected = path.with_suffix('.rejected.json')
    if not rejected.exists():
        try:
            return raw(path, api, fields=fields, **params)
        except RuntimeError as exc:
            message = str(exc).lower()
            if '40203' in message or not any(k in message for k in ('字段', 'invalid field', 'unknown field')):
                raise
            atomic_json(rejected, dict(api=api, path=str(rejected), fetched_at=datetime.now(seller.BJ).isoformat(),
                                      fields=fields, error=str(exc), has_more=False, rows=[]))
    return raw(path, api, fields=required, **params)


def start(day, years):
    # 窗口包含起算日，不包含当日，闰日取 2 月最后一天。
    return f'{day.year - years:04d}' + ('0228' if (day.month, day.day) == (2, 29) else day.strftime('%m%d'))


def financial_inputs(base, code, asof, sweep, previous, raw, sources, gaps, errors):
    """以 sweep 已抓到的实际公告日期为增量键，缺 PE 不会触发财务请求。"""
    indicator = sweep / f'financial-{code}.json'
    seeded = json.loads(indicator.read_text()) if indicator.exists() else []
    disclosures = {(r.get('end_date'), r.get('f_ann_date') or r['ann_date'])
                   for r in seeded if r.get('f_ann_date') or r.get('ann_date')}
    announcements = sorted(f'{end}:{ann}' for end, ann in disclosures)
    announced = max((ann for _, ann in disclosures), default=None)
    # A correction to an older period need not move the maximum announcement.
    updated = (announced and announced > (previous.get('announcement') or '')) or (
        'announcements' in previous and not set(announcements).issubset(previous['announcements']))
    cutoff = asof.strftime('%Y%m%d')
    latest = max((end for end, actual in disclosures if end and actual < cutoff), default=None)
    inputs, paths, missing, fetched = {}, {}, [], {}
    for api, fields in FINANCE.items():
        if api == 'fina_indicator' and seeded and set(fields) <= seeded[0].keys():
            inputs[api] = seeded
            sources.append(str(indicator))
            continue
        path = base / f'{api}-{code}.json'
        if not updated and api in previous.get('statements', {}):
            path = Path(previous['statements'][api])
            body = json.loads(path.read_text())
        else:
            args = {'ts_code': code, 'start_date': start(asof, 5)}
            names = ['ts_code', 'ann_date', 'end_date']
            if api != 'fina_indicator':
                names += ['f_ann_date', 'report_type']
                args['report_type'] = '1'
            try:
                # FINANCE remains the *formal projection*. Never widen that
                # projection (or replay a successful old narrow page).
                original = ','.join([*names, *fields])
                body = (_wide(raw, path, api, original, ','.join(FIELDS[api]), **args)
                        if api in FIELDS else raw(path, api, fields=original, **args))
            except PROVIDER_ERRORS as exc:
                errors.append(str(exc))
                continue
        sources.append(str(path))
        if body['rows'] and 'fields' in body and not set(fields).issubset(body['fields']):
            errors.append(f'{api} 缺少原 V2 必需列：{sorted(set(fields) - set(body["fields"]))}')
            continue
        fetched[api] = body.get('fetched_at')
        if latest and not any(r['end_date'] == latest and latest <=
                              (r.get('f_ann_date') or r.get('ann_date') or '') < cutoff
                              for r in body['rows']):
            missing.append(api)
            gaps.append(f'{api} 未含已披露的 {latest}；待补该表')
        else:
            paths[api] = str(path)
        if body['has_more']:
            gaps.append(f'{api} 返回不完整，财报覆盖限于所列报告期')
        inputs[api] = body['rows']
        if not body['rows']:
            gaps.append(f'{api} 无记录；查公司定期报告')
    if not announced:
        announced = max(
            (r['ann_date'] for r in inputs.get('fina_indicator', []) if r.get('ann_date')), default=None
        )
    return inputs, {'announcement': announced, 'announcements': announcements, 'statements': paths,
                    'missing': missing, 'fetched_by_table': fetched}


def financial_rows(inputs, day, gaps):
    """严格早于价格日才计入；仅有披露日、没有时分的财报沿用 V1 次日可见。"""
    cutoff = day.strftime('%Y%m%d')
    revisions = defaultdict(list)
    blank = dict.fromkeys(key for keys in FINANCE.values() for key in keys)
    for api, rows in inputs.items():
        for r in rows:
            actual = r.get('f_ann_date') or r.get('ann_date')
            period = r.get('end_date')
            if actual and period and start(day, 5) <= period <= actual < cutoff:
                revisions[period, api].append((actual, r))
    periods = {}
    for (end, api), rows in sorted(revisions.items()):
        row = periods.setdefault(end, dict(blank, end_date=end, ann_date='', disclosures={}))
        latest = max(ann for ann, _ in rows)
        row['disclosures'][api] = latest
        row['ann_date'] = max(row['ann_date'], latest)
        for field in FINANCE[api]:
            values = {number(r[field]) for ann, r in rows if ann == latest} - {None}
            if len(values) == 1:
                row[field] = values.pop()
            elif values:
                gaps.append(f'{end} {field} 同日披露数值冲突；查更正公告')
    for r in periods.values():
        r['capex'] = r.pop('c_pay_acq_const_fiolta')
        op, capex = r['n_cashflow_act'], r['capex']
        r['fcf'] = op - capex if op is not None and capex is not None else None
    return list(periods.values())


def applicable(metric, value):
    return value is not None and (value > 0 or (metric == 'dv_ttm' and value == 0))


def distribution(rows, current):
    out = {}
    for field in METRICS:
        values = sorted(v for r in rows if applicable(field, v := number(r.get(field))))
        n = len(values)
        value = number(current.get(field))
        pct = (
            (bisect_left(values, value) + bisect_right(values, value)) / (2 * n)
            if n and applicable(field, value)
            else None
        )
        out[field] = {
            'median': median(values) if n else None,
            'n': n,
            'pct': pct,
            'basis': '非负股息率（%）' if field == 'dv_ttm' else '正倍数',
        }
    return out


def valuation(base, code, day, previous, current, sessions, raw, sources, gaps, errors):
    """五年原表仅首取；相邻交易日用全市截面，轮转间隙只取缺失日期。"""
    key = day.strftime('%Y%m%d')
    since = start(day, 5)
    old = previous.get('history', {})
    rows = [r for r in old.get('rows', []) if since <= r['trade_date'] < key]
    missing = [d for d in sessions if old.get('through', '') < d < key]
    history_sources = list(old.get('sources', []))
    if missing or not old:
        page = base / f'history-{code}.json'
        try:
            data = raw(
                page,
                'daily_basic',
                ts_code=code,
                start_date=missing[0] if old else since,
                end_date=missing[-1] if old else key,
                fields='ts_code,trade_date,pe_ttm,pb,ps_ttm,dv_ttm',
            )
            rows += [r for r in data['rows'] if r['trade_date'] < key]
            history_sources.append(str(page))
            if data['has_more']:
                gaps.append('估值历史截断；查每日指标')
        except PROVIDER_ERRORS as exc:
            errors.append(str(exc))
            return {}, old
    prior = {r['trade_date']: r for r in rows}
    sources.extend(history_sources)
    # 独立计算节点返回的同批结果直接使用。
    cached = base / f'distribution-{code}.json'
    if cached.exists():
        result = json.loads(cached.read_text())
        sources.append(str(cached))
        computed = result['items']
    else:
        computed = {}
    history = {}
    for years in (3, 5):
        since = start(day, years)
        sample = [r for d, r in prior.items() if d >= since]
        if since in computed:
            values = {
                k: {
                    'n': v['n'],
                    'median': v['prior_median'],
                    'pct': v['midrank'],
                    'basis': '非负股息率（%）' if k == 'dv_ttm' else '正倍数',
                }
                for k, v in computed[since]['fields'].items()
            }
        else:
            values = distribution(sample, current)
        days = [d for d in sessions if since <= d < key]
        n = len(sample)
        for metric in METRICS:
            raw_values = [number(r.get(metric)) for r in sample]
            values[metric].update(missing=raw_values.count(None),
                                  nonpositive=sum(v is not None and v <= 0 for v in raw_values))
        values.update(
            latest=max((r['trade_date'] for r in sample), default=None),
            n_prior=n,
            earliest=min((r['trade_date'] for r in sample), default=None),
            start=since,
            expected_sessions=len(days),
        )
        if n < len(days):
            gaps.append(f'{years}年历史短缺：有值日 {n}/{len(days)}，查上市日期与停牌记录')
        for field in METRICS:
            if not values[field]['n']:
                gaps.append(f'{years}年 {field} 无适用样本；查每日指标及对应财报')
        history[f'{years}y'] = values
    if current:
        prior[key] = current
        history_sources.append(str(base / 'market.json'))
    return history, {
        'through': key,
        'rows': list(prior.values()),
        'sources': list(dict.fromkeys(history_sources)),
    }


def listed_membership(membership, sweep):
    stock = Path(sweep) / 'stock_basic.json'
    listed = {r['ts_code'] for r in json.loads(stock.read_text())}
    return {**membership, 'members': {c: v for c, v in membership['members'].items() if c in listed},
            'sources': [*membership['sources'], str(stock)]}


def market_inputs(base, day, raw, sources, gaps, errors, sweep):
    key = day.strftime('%Y%m%d')

    def get(name, api, **params):
        path = base / (name + '.json')
        data = raw(path, api, **params)
        sources.append(str(path))
        return data

    original = 'ts_code,trade_date,close,pe_ttm,pb,ps_ttm,dv_ttm,total_mv'
    path = base / 'market.json'
    market = _wide(raw, path, 'daily_basic', original, original + ',total_share', trade_date=key)
    sources.append(str(path))
    if not market['rows'] or market['has_more']:
        raise RuntimeError('daily_basic 全市估值截面缺失或截断')
    prices = {r['ts_code']: r for r in market['rows'] if r['trade_date'] == key}
    sessions = get(
        'sessions',
        'trade_cal',
        exchange='SSE',
        start_date=start(day, 5),
        end_date=key,
        is_open=1,
        fields='cal_date,is_open',
    )
    days = sorted(r['cal_date'] for r in sessions['rows'] if r['is_open'] == 1)
    if not days or days[-1] != key or sessions['has_more'] or not prices:
        raise RuntimeError('估值截面或交易日历缺少当日记录')
    members, membership, pages, clocks = {}, {}, [], []
    offset = 0
    try:
        while True:
            sw = get(
                f'sw-{offset}',
                'index_member_all',
                is_new='Y',
                limit=2000,
                offset=offset,
                fields='ts_code,l1_code,l1_name,l2_code,l2_name,l3_code,l3_name,name,in_date,out_date',
            )
            if not sw['rows']:
                raise RuntimeError('申万成分返回空页')
            pages.append(str(base / f'sw-{offset}.json'))
            clocks.append(sw['fetched_at'])
            membership.update({r['ts_code']: [r['l3_code'], r['l3_name']] for r in sw['rows']
                               if r['in_date'] and r['in_date'] <= key})
            members.update(
                {
                    r['ts_code']: r
                    for r in sw['rows']
                    if r['in_date'] and r['in_date'] <= key and r['ts_code'] in prices
                }
            )
            if not sw['has_more']:
                break
            offset += len(sw['rows'])
    except PROVIDER_ERRORS as exc:
        errors.append(str(exc))
        members.clear()
    else:
        # Include suspended listed peers even if today's price is missing.
        data = {'asof': day.isoformat(), 'members': membership, 'visible_at': max(clocks), 'sources': pages}
        if not (base / 'membership.json').exists():
            atomic_json(base / 'membership.json', listed_membership(data, sweep))
    companies = {}
    for exchange in ('SSE', 'SZSE', 'BSE'):
        try:
            data = get(
                'business-' + exchange,
                'stock_company',
                exchange=exchange,
                fields='ts_code,com_name,main_business',
            )
            companies.update({r['ts_code']: r['main_business'] for r in data['rows']})
            if data['has_more'] or not data['rows']:
                gaps.append(exchange + ' 业务资料不完整；查公司年报分部披露')
        except PROVIDER_ERRORS as exc:
            errors.append(str(exc))
    return prices, days, members, companies


def comparables(code, prices, members, companies, gaps):
    if code not in members:
        gaps.append('无对应申万三级或当日行情；查申万行业成分及个股停复牌')
        return {}
    sw = members[code]
    peer_codes = [c for c, r in members.items() if c != code and r['l3_code'] == sw['l3_code']]
    if not peer_codes:
        gaps.append('申万三级无同日可比行情；须核实细分行业和产品')
    # 倍数用全体同业（剔除自己），业务原文另列三家市值相近公司，不能视作业务完全可比。
    mv = prices[code]['total_mv']
    nearest = sorted(
        (c for c in peer_codes if mv and prices[c]['total_mv']), key=lambda c: abs(prices[c]['total_mv'] - mv)
    )[:3]
    return {
        **sw,
        'peer_count': len(peer_codes),
        'peer_codes': peer_codes,
        'peers': distribution([prices[c] for c in peer_codes], prices[code]),
        'business_contrast': [
            {'code': c, 'name': members[c]['name'], 'business': companies.get(c)} for c in nearest
        ],
    }


@contextmanager
def _lock(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _sync_seller(root, asof, raw):
    path = root / 'raw' / asof / 'report-status.json'
    if path.exists():
        return json.loads(path.read_text())
    now = datetime.now(seller.BJ)
    receipt = {'checked_at': now.isoformat(), 'errors': [], 'gaps': []}
    try:
        gap = seller.update(root, asof, raw, now)
    except PROVIDER_ERRORS as exc:
        receipt['errors'].append(str(exc))
    else:
        if gap:
            receipt['gaps'].append(gap)
    with closing(sqlite3.connect(root / 'forecasts.db')) as db:
        receipt['first_day'], receipt['through'], receipt['rows'] = db.execute(
            'SELECT min(report_date), (SELECT max(day) FROM pages WHERE done=1), count(*) FROM reports'
        ).fetchone()
    if receipt['first_day']:
        receipt['first_day'] = datetime.strptime(receipt['first_day'], '%Y%m%d').date().isoformat()
    atomic_json(path, receipt)
    return receipt


def seller_codes(root, asof):
    """同一交易日只刷新一次，按最近七日机构数选独立样本，不作为推荐。"""
    day = date.fromisoformat(asof)
    root = Path(root)
    with _lock(root), closing(sqlite3.connect(root / 'forecasts.db')) as db:
        _sync_seller(root, asof, fetch)
        return [
            r[0]
            for r in db.execute(
                """SELECT code FROM reports
                    WHERE report_date BETWEEN ? AND ? AND fiscal_year BETWEEN ? AND ?
                    GROUP BY code ORDER BY count(DISTINCT org) DESC, max(report_date) DESC, code""",
                (
                    (day - timedelta(days=6)).strftime('%Y%m%d'),
                    day.strftime('%Y%m%d'),
                    day.year,
                    day.year + 2,
                ),
            )
        ]


def collect(root, asof, codes, *, sweep=None, raw=fetch, output=None, refresh=(), commit=nullcontext):
    """独立于技术窗口和每日交接锁；每股断点只写本目录。供应商失败单列，绝不编造一致预期。"""
    day = date.fromisoformat(asof)
    root = Path(root)
    base = root / 'raw' / asof
    sweep = Path(sweep) if sweep is not None else HERE / '.cron_state/mt1/sweeps' / asof
    codes = list(dict.fromkeys(codes))
    if not codes:
        raise ValueError('研究证据采集名单为空')
    results = {}
    with _lock(output or root), closing(sqlite3.connect(root / 'forecasts.db')) as db:
        pending = []
        for code in codes:
            path = (output or root / asof) / f'{code}.json'
            if path.exists():
                results[code] = json.loads(path.read_text())
            else:
                pending.append(code)
        if not pending:
            return results
        # The idle path must never reserve a report_rc attempt, even on a missing page.
        status = base / 'report-status.json'
        rc = json.loads(status.read_text()) if output else _sync_seller(root, asof, raw)
        common_sources = [str(status)]
        common_gaps, common_errors = list(rc['gaps']), list(rc['errors'])
        prices, sessions, members, companies = market_inputs(
            base, day, raw, common_sources, common_gaps, common_errors, sweep
        )
        for code in pending:
            pointer = root / 'rolling' / f'{code}.json'
            previous = json.loads(pointer.read_text()) if pointer.exists() else {}
            if previous.get('asof', '') > asof:
                raise ValueError(f'{code} 不可用未来档案回填历史截面')
            sources, gaps, errors = list(common_sources), list(common_gaps), list(common_errors)
            current = prices.get(code, {})
            if not current.get('close'):
                gaps.append('无当日每日指标；核对停牌状态')
            for metric in METRICS:
                if not applicable(metric, current.get(metric)):
                    gaps.append(f'当日 {metric} 缺失或不适用，查财报及分红公告')
            history, saved = valuation(
                base, code, day, previous, current, sessions, raw, sources, gaps, errors
            )
            if code in refresh and previous.get('asof') != asof:
                previous.pop('statements', None)
            inputs, cache = financial_inputs(base, code, day, sweep, previous, raw, sources, gaps, errors)
            periods = financial_rows(inputs, day, gaps)
            annual = [r for r in periods if r['end_date'].endswith('1231')]
            quality = ('revenue', 'profit_dedt', 'n_cashflow_act', 'roic')
            counts = {k: sum(r[k] is not None for r in annual[-3:]) for k in quality}
            for field, n in counts.items():
                if n < 3:
                    gaps.append(f'近三年报 {field} 仅 {n} 期；查定期报告及财务指标')
            sw = comparables(code, prices, members, companies, gaps)
            if not companies.get(code):
                gaps.append('主营业务资料缺失；查年报产品构成')
            frozen_at = datetime.now(seller.BJ)
            forecasts = seller.estimates(db, code, asof, frozen_at)
            if not forecasts:
                gaps.append('已采样研报无该股 FY1–3 预测；补券商原文，不推断一致预期')
            for field in ('change_30d', 'change_90d'):
                if forecasts and not any(r[field] is not None for r in forecasts):
                    gaps.append(f'{field} 无可比基期；按首次可见日持续采集同机构同财年预测')
            sources.extend(r['source'] for r in forecasts)
            row = dict(
                code=code,
                asof=asof,
                frozen_at=frozen_at.isoformat(),
                fetched_by_table=cache.pop("fetched_by_table"),
                basis='当前采集版本，非历史时点还原；财报严格早于价格日，预测按实际首见时钟',
                missing_price=not current.get('close'),
                incomplete_statement=cache['missing'],
                current=current,
                history=history,
                sw=sw,
                business=companies.get(code),
                annual=annual,
                periods=periods,
                annual_counts=counts,
                forecasts=forecasts,
                sources=list(dict.fromkeys(sources)),
                gaps=gaps,
                errors=errors,
                status='provider_error' if errors else 'available_with_gaps' if gaps else 'available',
            )
            with commit():
                atomic_json(pointer, dict(asof=asof, history=saved, **cache))
                atomic_json((output or root / asof) / f'{code}.json', row)
            results[code] = row
    return results
