"""Independent value-discovery diagnostics on the *registered* V1 universe.

No scoring blend, recommendation writer, order, or state promotion.  Comparisons
are on financial periods, not a technical price window. Monetary units: CNY.
"""
from collections import Counter
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
import sqlite3
from statistics import median

from .candidates import day
from .data import atomic_json
from .parallel import METHOD
from .research_work import lock, read
from .value_forward import CONTRACT

ROUTES = ('repair', 'growth', 'cycle', 'expectation')
FINANCIAL = {'银行', '证券', '保险', '多元金融', '非银金融'}
# SW sectors where physical inventory and expansion spending can indicate a supply cycle.
INVENTORY_CYCLE = {'煤炭', '石油石化', '有色金属', '钢铁', '基础化工', '建筑材料', '机械设备',
                   '汽车', '电子', '电力设备', '农林牧渔', '轻工制造', '纺织服饰', '家用电器'}
QUESTIONS = {
    'coverage': ('三年经营实绩、估值与机构预期如何？', '四路筛查尚缺扩展样本', '定期报告、申万分类、研报原文'),
    'history': ('估值折价相对哪段历史及哪些同业成立？', '核对同口径折价', 'daily_basic、申万三级成分及主营分部'),
    'business': ('何种业务赚钱，竞争对手的产品、渠道、客户结构有何不同？', '验证护城河及可比性', '年报分部、招股书、同行年报'),
    'quality': ('连续三年扣非净利和资本回报能否持续？', '分离经营成长与低基数', '年报、财报附注及指标明细'),
    'cash': ('经营现金流减资本支出后能否覆盖派息？', '排除利润失真和不可持续分红', '现金流量表、分红实施公告'),
    'capital': ('资本充足率、资产质量、减值及偿付能力如何？', '评估金融业风险，不能套工业杠杆', '监管资本报告、年报'),
    'cycle': ('库存、价格、销量、产能利用率和资本开支如何变化？', '验证是否真实去库及供给约束', '同季财报、行业协会产销及价差数据'),
    'estimates': ('FY1–3 逐机构原文和同财年 30/90 天修正是否完备？', '避免把单篇或跨年错配当成一致预期', 'report_rc、原始研报'),
    'independent': ('同口径实际盈利与独立估算相差多少？', '区分机构修正与兑现', '定期报告及事先留档的业务假设'),
    'risk': ('负债期限、现金缺口、诉讼或停牌风险是否成立？', '复核已有风险，不据此自动改变状态', '最新财报和交易所公告'),
}


def _triplet(years, key):
    values = [r.get(key) for r in years]
    return values if len(values) == 3 and None not in values else []


def _positive(*values):
    return all(v is not None and v > 0 for v in values)


def _same_period(periods, prior):
    latest = periods[-1]['end_date']
    key = str(int(latest[:4]) - prior) + latest[4:]
    return next((p for p in periods if p['end_date'] == key), {})


def _estimate(periods, years, forecasts):
    """A mechanical independent estimate, not a backdated analyst forecast."""
    if not periods:
        return {}
    last = periods[-1]
    base = _same_period(periods, 1)
    older = _same_period(periods, 2)
    current, prior, prev = [r.get('n_income') for r in (last, base, older)]
    data = {'period': last['end_date'], 'actual': current, 'prior': prior}
    if None not in (current, prior, prev):
        data.update(same_period_linear=2 * prior - prev, surprise=current - (2 * prior - prev),
                    basis='事后重建：上两年同期累计净利润线性外推，非事先预测')
    fy = int(last['end_date'][:4])
    annual = next((r for r in years if int(r['end_date'][:4]) == fy-1), {})
    if not last['end_date'].endswith('1231'):
        data['forecasts'] = []
        for metric in ('revenue', 'n_cashflow_act'):
            ytd, full, prior_ytd = (r.get(metric) for r in (last, annual, base))
            if None not in (ytd, full, prior_ytd):
                data['forecasts'].append({
                    'metric': metric, 'value': ytd + full - prior_ytd,
                    'end_date': f'{fy}1231', 'unit': 'CNY', 'basis': 'consolidated_ytd',
                    'method': '冻结时已披露累计值 + 上年全年值 − 上年同期累计值',
                    'inputs': [dict(period=r['end_date'], disclosed=r['ann_date'], value=r[metric])
                               for r in (last, annual, base)]})
    previous = annual.get('n_income')
    if None not in (current, prior, previous) and not last['end_date'].endswith('1231'):
        estimate = current + previous - prior
        data.update(fiscal_year=fy, independent=estimate,
                    method='当年已披露累计净利润 + 上年余下期间实际净利润（元）',
                    comparability='report_rc.np 未区分归母，须查原文核对少数股东损益；非一致预期',
                    comparisons=[{'org_name': r['org_name'], 'forecast': r['nprofit'],
                                  'difference': estimate - r['nprofit']}
                                 for r in forecasts if r['fiscal_year'] == fy and r.get('nprofit') is not None])
    return data


def _valuation(current, history, years, finance):
    """Sensitivity only. No arbitrary multiple, cost of capital or growth plug."""
    price, cap = current.get('close'), current.get('total_mv')
    if not _positive(price, cap):
        return None
    cap *= 10000
    if finance:
        pb, ref = current.get('pb'), history.get('pb', {}).get('median')
        roe = _triplet(years, 'roe')
        if not _positive(pb, ref) or not roe or min(roe) <= 0:
            return None
        # Re-rate current book value only under an explicit constant P/B-to-ROE hypothesis.
        unit = ref / median(roe)
        implied, series, scale = pb / unit, roe, price / pb * unit
        model = '金融：假设 PB/ROE 恒为三年 PB 中位数÷三年 ROE 中位数，净资产不变；反推 ROE（%）'
    else:
        pe = history.get('pe_ttm', {}).get('median')
        profits = _triplet(years, 'profit_dedt')
        if not _positive(pe) or not profits or min(profits) <= 0:
            return None
        implied, series, scale = cap / pe, profits, price / cap * pe
        model = '假设三年正 PE(TTM) 中位数适用于可持续扣非利润（非同口径事实），股本不变；反推利润（元）'
    scenarios = {}
    for label, v in zip(('bear', 'base', 'bull'), sorted(series)):
        fair = v * scale
        scenarios[label] = {'assumption': v, 'price': fair, 'safety_margin': 1 - price / fair}
    return {'basis': model, 'price': price, 'implied': implied,
            'scenario_basis': '近三年年报最低、中位、最高值敏感性，不是目标价；安全边际=1−现价/情景价',
            'scenarios': scenarios, 'range': [scenarios[k]['price'] for k in ('bear', 'bull')]}


def evaluate(row, data):
    """Return all evidenced routes, reasons, gaps and risk together (no veto)."""
    facts = row.get('value_inputs', {})
    sw = data.get('sw', {})
    finance = bool({row.get('industry'), sw.get('l1_name')} & FINANCIAL)
    years = data.get('annual', [])[-3:]
    if years and int(years[-1]['end_date'][:4]) - int(years[0]['end_date'][:4]) != 2:
        years = []  # Do not call non-consecutive observations three years of growth.
    periods = data.get('periods', [])
    current = data.get('current', {})
    history = data.get('history', {}).get('3y', {})
    peers = sw.get('peers', {})
    forecasts = data.get('forecasts', [])
    last = periods[-1] if periods else {}
    risk = dict(row.get('risk') or {'status': 'unknown', 'reasons': []})
    risk['reasons'] = list(risk['reasons'])
    debt = last.get('debt_to_assets')
    if debt is None:
        debt = facts.get('debt_to_assets')
    risk.update(debt_to_assets=debt, adapter='financial' if finance else 'nonfinancial')
    if not finance and debt is not None and debt > METHOD['risk_profiles']['nonfinancial']['debt_max']:
        reason = 'nonfinancial_leverage_shadow_limit'
        if reason not in risk['reasons']:
            risk['reasons'].append(reason)
        risk['status'] = 'reject'
    routes, gaps = {}, ['business']
    if risk['status'] != 'pass':
        gaps.append('risk')
    if finance:
        gaps.append('capital')
    if not data:
        return {'routes': {}, 'risk': risk, 'questions': ['coverage', *gaps]}

    # 1. Each discount compares like with like. A low multiple alone is not a discovery.
    discounts, checks = {}, []
    for key in (('pb', 'dv_ttm') if finance else ('pe_ttm', 'pb', 'ps_ttm', 'dv_ttm')):
        v, h, p = current.get(key), history.get(key, {}).get('median'), peers.get(key, {}).get('median')
        if _positive(v, h, p):
            checks.append(key)
            if (v > max(h, p) if key == 'dv_ttm' else v < min(h, p)):
                discounts[key] = {'current': v, 'median_3y': h, 'sw_l3_median': p}
    if not checks:
        gaps.append('history')
    profits = _triplet(years, 'profit_dedt')
    fcf = _triplet(years, 'fcf')
    returns = _triplet(years, 'roe' if finance else 'roic')
    if not finance and not fcf:
        gaps.append('cash')
    support = {}
    if finance and returns and min(returns) > 0:
        support['roe'] = returns
    if not finance:
        if profits and median(profits) > 0:
            support['normal_dedt'] = median(profits)
        if fcf and median(fcf) > 0:
            support['normal_fcf'] = median(fcf)
        if 'dv_ttm' in discounts and 'normal_fcf' not in support:
            del discounts['dv_ttm']
    if discounts and support:
        routes['repair'] = {'discounts': discounts, **support}

    # 2. Do not make missing analyst coverage a growth veto.
    revenues = _triplet(years, 'revenue')
    margins = _triplet(years, 'netprofit_margin')
    if not (revenues and profits and returns and margins):
        gaps.append('quality')
    elif (all(0 < v[0] < v[1] < v[2] for v in (revenues, profits))
          and min(returns) > 0 and min(margins) > 0 and margins[-1] >= margins[0]):
        routes['growth'] = {'revenue': revenues, 'profit_dedt': profits, 'netprofit_margin': margins,
                            'roe' if finance else 'roic': returns,
                            'fy1_fy2': [{k: r.get(k) for k in ('org_name', 'fiscal_year', 'nprofit', 'eps')}
                                        for r in forecasts if r['fy'] <= 2]}

    # 3. Inventory-bearing businesses: demand and realised margin plus destocking.
    # A capex move alone has no generic positive sign.
    if not finance and sw.get('l1_name') in INVENTORY_CYCLE:
        base = _same_period(periods, 1) if periods else {}
        earlier = _same_period(periods, 2) if periods else {}
        prior_margin = earlier.get('grossprofit_margin')
        pairs = {k: [base.get(k), last.get(k)] for k in
                 ('grossprofit_margin', 'inventories', 'inv_turn', 'capex', 'revenue')}
        margin, stock, turns, capex, sales = pairs.values()
        if (prior_margin is not None and None not in margin and prior_margin > margin[0] < margin[1]
                and _positive(*sales) and sales[1] > sales[0]
                and ((_positive(*stock) and stock[1] < stock[0]) or
                     (_positive(*turns) and turns[1] > turns[0]))):
            if None not in capex:
                pairs['capex_to_sales'] = [c/s for c, s in zip(capex, sales)]
            routes['cycle'] = {'periods': [base['end_date'], last['end_date']],
                               'pre_trough': {'period': earlier['end_date'], 'grossprofit_margin': prior_margin},
                               'basis': '同季毛利率自谷底回升、营收增长、库存减少或周转改善；资本开支强度单列',
                               **pairs}
        gaps.append('cycle')  # Price/volume and capacity explanations still require external evidence.

    # 4. Separate broker revisions (same firm, same fiscal year) from actuals.
    independent = _estimate(periods, years, forecasts)
    revisions = [{k: r.get(k) for k in ('org_name', 'fiscal_year', 'fy', 'change_30d', 'change_90d')}
                 for r in forecasts if any((r.get(f'change_{d}d') or 0) > 0 for d in (30, 90))]
    if (not {1, 2, 3}.issubset({r['fy'] for r in forecasts})
            or any(r.get(f'change_{d}d') is None for r in forecasts for d in (30, 90))):
        gaps.append('estimates')
    if independent.get('independent') is None:
        gaps.append('independent')
    beats = [r for r in independent.get('comparisons', []) if r['difference'] > 0]
    if revisions or beats:
        routes['expectation'] = {'upward_revisions': revisions, 'above_individual_reports': beats,
                                  'actual_vs_model': independent}
    return {'routes': routes, 'risk': risk, 'questions': gaps, 'independent': independent,
            'valuation': _valuation(current, history, years, finance)}


def _dir(root, ready, reconstructed=False):
    mode = 'reconstruction' if reconstructed else 'forward'
    return Path(root) / mode / ready['scope_epoch'] / day(ready['price_asof']).isoformat()


def round_robin(routes):
    # Round-robin across independent routes, not a second weighted score.
    return list(dict.fromkeys(c for group in zip_longest(
        *(sorted(routes[k]) for k in ROUTES)) for c in group if c))


def _comparison(ranking, routes):
    balanced = round_robin(routes)[:10]
    v1 = ranking[:len(balanced)]
    return {'budget': 10, 'v1': v1, 'v2': balanced,
            'overlap': sorted(set(v1) & set(balanced)),
            'only_v1': sorted(set(v1) - set(balanced)),
            'only_v2': sorted(set(balanced) - set(v1)),
            'selection': '四路按证券代码轮取并去重，不足十只则同比缩小，仅用于观察'}


def coverage_report(ranking, evidence, findings, groups):
    """Use recorded decisions only, including for the original immutable cohort."""
    status, common = {}, []
    routes = {key: [] for key in ROUTES}
    for code in ranking:
        data, result = evidence.get(code), findings[code]
        if not data:
            status[code] = 'uncovered'
        elif data.get('errors') or data.get('status') == 'provider_error':
            status[code] = 'provider_error'
        elif data.get('missing_price') or data.get('incomplete_statement'):
            status[code] = 'uncovered'
        elif result['routes']:
            status[code] = 'hit'
            for key in result['routes']:
                routes[key].append(code)
        elif {'quality', 'history'}.issubset(result['questions']):
            # A company description alone is not a negative investment finding.
            status[code] = 'uncovered'
        else:
            status[code] = 'evaluated_miss'
        if status[code] in ('hit', 'evaluated_miss'):
            common.append(code)

    def counts(codes):
        totals = Counter(status[c] for c in codes if c in status)
        return {k: totals[k] for k in ('uncovered', 'evaluated_miss', 'hit', 'provider_error')}

    comparison = _comparison(common, routes)
    comparison.update(eligible=len(common), matched_budget=len(comparison['v2']),
                      route_counts={k: len(v) for k, v in routes.items()},
                      bias='仅共同可评子样本；V1 前排、研报覆盖、指定样本与轮转并非随机抽样，'
                           '各来源有重合，不能外推全池。V1 沿用登记实序，不改正式前十。')
    return {'universe': len(ranking), 'denominator': counts(ranking), 'status': status,
            'common_codes': common, 'common_comparison': comparison, 'routes': routes,
            'groups': {k: counts(set(v)) for k, v in groups.items()}}


def freeze(root, ready, evidence, *, now=None, reconstructed=False, groups=None):
    """First publication wins; both cohorts refer to one actual registered input."""
    directory = _dir(root, ready, reconstructed)
    dest = directory / 'receipt.json'
    with lock(directory.parent):
        registry = directory.parent / 'registry.json'
        dates = read(registry) if registry.exists() else []
        if dest.exists():
            if directory.name not in dates:
                atomic_json(registry, sorted(dates + [directory.name]))
            return read(dest)
        ranked = read(Path(ready['batch']))
        if not ranked:
            raise ValueError('cannot freeze empty research universe')
        frozen_at = (now or datetime.now(timezone.utc)).isoformat()
        v1 = []
        findings, coverage, risks, missing = {}, 0, Counter(), Counter()
        for row in ranked:
            code = row['code']
            v1.append(code)
            data = evidence.get(code, {})
            coverage += bool(data)
            result = evaluate(row, data)
            findings[code] = result
            risks[result['risk']['status']] += 1
            missing.update(result['questions'])
        report = coverage_report(v1, evidence, findings, groups or {})
        v2 = [code for code in v1 if report['status'][code] == 'hit']
        routes = report['routes']
        comparison = _comparison(v1, routes)
        common = report['common_comparison']
        atomic_json(directory / 'coverage.json', report)
        atomic_json(directory / 'long_term_value_v1.json', {'ranking': v1, 'members': v1[:10]})
        atomic_json(directory / 'value_v2_shadow.json',
                    {'members': v2, 'routes': routes, 'findings': findings, 'questions': QUESTIONS})
        atomic_json(directory / 'evidence.json', evidence)
        meta = {'path': str(directory), 'registered': ready, 'frozen_at': frozen_at,
                'mode': 'reconstruction' if reconstructed else 'forward',
                'contract': CONTRACT, 'price_asof': day(ready['price_asof']).isoformat(), 'universe': len(ranked),
                'denominator': report['denominator'], 'common_comparison': common,
                'coverage': coverage, 'comparison': comparison, 'v1': v1[:10], 'v2': v2, 'routes': routes,
                'route_counts': {k: len(v) for k, v in routes.items()},
                'missing': missing, 'risk_counts': risks,
                'sw': {code: data.get('sw', {}).get('l3_code') for code, data in evidence.items()},
                'estimates': {code: findings[code]['independent'] for code in set(v1[:10] + v2 + common['v1'])
                              if findings[code].get('independent')},
                'policy': 'V1 原序对照；V2 四路轮取用于新研究，前十比较仅观察，不是推荐。'}
        atomic_json(dest, meta)
        atomic_json(registry, sorted(dates + [directory.name]))
        return meta


def company_pack(root, ready, item, *, research_at=None, intrinsic=None, outlook=None):
    """Attach to a research-work assignment; never overwrite a research event."""
    from .value_business import cycle_drivers, operating_case
    research_at = research_at or datetime.now(timezone.utc)
    code = item['code']
    directory = _dir(root, ready)
    prior = item.get('prior', {})
    snapshot = {}
    if item.get('selection', {}).get('cohort') or (directory / 'receipt.json').exists():
        snapshot = read(directory / 'evidence.json').get(code, {})
    row = {**item.get('discovery', {}), **item}
    selection = item.get('selection', {})
    if selection.get('cohort') and selection['status'] != 'outside':
        result = read(directory / 'value_v2_shadow.json')['findings'][code]
    else:
        result = evaluate(row, snapshot)
    sources = snapshot.get('sources', [])
    by_year = {}
    for report in snapshot.get('forecasts', []):
        year = report['fiscal_year']
        by_year.setdefault(year, []).append(report)
    forecasts = {}
    for year, statements in by_year.items():
        profits = [r['nprofit'] for r in statements if r.get('nprofit') is not None]
        dates = [r['report_date'] for r in statements if r.get('report_date')]
        forecasts[year] = {'institutions': len(statements), 'profit_count': len(profits),
                           'range': [min(profits), max(profits)] if len(profits) > 1 else None,
                           'coverage': [min(dates), max(dates)] if dates else None,
                           'paired': {key: sum(r.get(key) is not None for r in statements)
                                      for key in ('change_30d', 'change_90d')}}
    pack = {
        'selection': selection, 'business_logic': prior.get('business_logic'), 'main_business_original': snapshot.get('business'),
        'competitive_advantage': prior.get('leadership'),
        'mispricing_case': prior.get('mispricing_case'), 'valuation_model': result.get('valuation'),
        'prior_valuation': prior.get('valuation'), 'code': code,
        'research_at': research_at.isoformat(),
        'research_cycle_drivers': cycle_drivers(root, ready['scope_epoch'], code, directory.name, research_at),
        'operating_case': operating_case(root, ready['scope_epoch'], directory.name, code,
                                         snapshot.get('current', {})),
        'asof': day(ready['price_asof']).isoformat(), 'routes': result['routes'],
        'not_a_recommendation': True, 'risk': result['risk'], 'prior_risk': prior.get('risk'),
        'invalidation': prior.get('invalidation'), 'next_review': prior.get('next_review') or prior.get('check_at'),
        'review_node': item.get('task', {}).get('due'),
        'independent': result.get('independent'), 'financial_periods': snapshot.get('periods', []),
        'forecast_coverage': forecasts,
        'annual': snapshot.get('annual', []), 'forecast_reports': snapshot.get('forecasts', []),
        'sw': snapshot.get('sw'), 'history': snapshot.get('history'), 'current': snapshot.get('current'),
        'evidence_at': snapshot.get('frozen_at'), 'evidence_basis': snapshot.get('basis'),
        'provider_errors': snapshot.get('errors', []), 'raw_sources': sources, 'prior_sources': prior.get('sources', []),
        'questions': [dict(zip(('question', 'use', 'source'), QUESTIONS[k])) for k in result['questions']],
        'data_gaps': snapshot.get('gaps', []),
    }

    if intrinsic is not None:
        from .value_growth_report import attach
        from .value_intrinsic import build
        previous, work, cached = intrinsic
        pack['growth_lines'] = attach(pack, previous, work, research_at, cached)
        pack['intrinsic_research'] = build(pack, research_at, previous['post_freeze_shares'])
    from .value_financial_pool import company_facts
    try:
        facts = company_facts(root, ready, code, research_at)
        if facts is not None:
            pack['financial_facts'] = facts
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        pack['financial_error'] = f'{type(exc).__name__}: {exc}'
    note_at = research_at
    if outlook is not None:
        from .value_outlook_report import visible_layers
        layers = visible_layers(outlook, ready['scope_epoch'], pack['asof'], code, research_at)
        if layers:
            pack.update(layers)
            study = layers['outlook_research'] if 'outlook_research' in layers else layers['recheck_research']
            note_at = datetime.fromisoformat(study['note_at'])
    from .value_financial_report import published_note
    try:
        note = published_note(root, ready, code, note_at)
        if note is not None:
            pack['note_research'] = note
    except (OSError, ValueError, KeyError) as exc:
        pack['note_error'] = f'{type(exc).__name__}: {exc}'
    return pack
