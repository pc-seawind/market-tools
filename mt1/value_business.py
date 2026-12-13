"""Optional analyst-supplied operating bridge; no research-event or cohort writes."""
import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re

from .data import atomic_json
from .research_work import lock, read, scope_epoch
from .review_time import CN, instant


def register(scope, asof, source):
    """Publish one dated research input, never a forecast or a decision."""
    from .value_daily import ROOT

    epoch = scope_epoch(scope.read_bytes())
    note = read(source)
    code = note['code']
    if not re.fullmatch(r'[A-Za-z0-9_-]+', epoch) or not re.fullmatch(r'[0-9]{6}\.(SH|SZ|BJ)', code):
        raise ValueError('无效的研究范围或证券代码')
    day = asof.isoformat()
    path = ROOT / 'business' / epoch / day / (code + '.json')
    with lock(path.parent):
        if path.exists():
            return {'status': 'already_registered', 'path': str(path), **read(path).get('registration', {})}
        now = datetime.now(timezone.utc)
        prepared = instant(note['recorded_at'])
        if prepared > now or asof > now.astimezone(CN).date():
            raise ValueError('底稿制表时间或价格日尚未到达')
        sources = note['sources']
        for key in ('shares', 'ytd', 'driver'):
            index = note['facts'][key]['source']
            if not 0 <= index < len(sources):
                raise ValueError(f'{key} 无对应披露来源')
            record = sources[index]
            if not record['url'] or not record['excerpt'] or date.fromisoformat(record['date']) > prepared.astimezone(CN).date():
                raise ValueError(f'{key} 缺少原文依据或来源日期晚于制表日')
        # Reject unusable assumptions before first publication, using the actual price vintage.
        snapshot = read(ROOT / 'forward' / epoch / day / 'evidence.json')[code]
        for label in ('bear', 'base', 'bull'):
            scenario(note['facts'], note['scenarios'][label], snapshot['current']['close'])
        registration = {
            'code': code, 'scope_epoch': epoch, 'price_asof': day, 'source': str(source.resolve()),
            'registered_at': now.isoformat(), 'research_only': True,
            'use': '假设情景，仅供研究；不作为事前预测、投资判断或复核任务',
        }
        atomic_json(path, {**note, 'registration': registration})
        return {'status': 'registered', 'path': str(path), **registration}


def scenario(facts, assumptions, close):
    """Calendar-year YTD actuals + independently modelled remainder, CNY."""
    ytd, driver = facts['ytd'], facts['driver']
    drag = assumptions['gross_to_parent_drag']
    shares = facts['shares']['count'] + assumptions['incremental_shares']
    payout = assumptions['distributable_fraction']
    discount = assumptions['cost_of_equity'] - assumptions['growth']
    if discount <= 0 or not 0 < payout <= 1 or shares <= 0:
        raise ValueError('权益折现率须高于永续增长率，可分配比例须在 (0,1]，稀释后股数须为正')
    implied = close * shares * discount / payout
    needed = implied - ytd['n_income_attr_p']
    if driver['kind'] == 'units':
        units = driver['units'] * assumptions['volume_factor']
        asp = driver['sales'] / driver['units'] * assumptions['price_factor']
        cost = driver['cost'] / driver['units'] * assumptions['unit_cost_factor']
        other_sales, other_gross = assumptions['other_sales'], assumptions['other_gross']
        sales = units * asp + other_sales
        gross = units * (asp - cost) + other_gross
        contribution = asp * (1 - drag) - cost
        quantity = (needed - other_gross + drag * other_sales) / contribution if contribution > 0 else None
        detail = {'units': units, 'asp': asp, 'unit_cost': cost, 'implied_units': quantity}
    elif driver['kind'] == 'projects':
        pool = driver['orders_cny']
        sales = pool * assumptions['recognition_factor']
        gross = sales * assumptions['gross_margin']
        margin = assumptions['gross_margin'] - drag
        required = needed / (pool * margin) if margin > 0 else None
        detail = {'implied_recognition_factor': required}
    else:
        raise ValueError('未知经营驱动：' + driver['kind'])
    remaining_profit = gross - sales * drag
    annual_profit = ytd['n_income_attr_p'] + remaining_profit
    equity = annual_profit * payout / discount if annual_profit > 0 else None
    price = equity / shares if equity is not None else None
    return {
        'assumptions': assumptions,
        'remaining': {**detail, 'sales': sales, 'gross': gross,
                      'n_income_attr_p': remaining_profit, 'required_n_income_attr_p': needed},
        'annual': {'revenue': ytd['revenue'] + sales, 'n_income_attr_p': annual_profit,
                   'implied_n_income_attr_p': implied, 'profit_gap_vs_implied': annual_profit - implied},
        'diluted_shares': shares, 'equity': equity, 'price': price,
        'safety_margin': 1 - close / price if price is not None else None,
        'status': 'scenario' if price is not None else 'nonpositive_profit_not_capitalized',
    }


def cycle_drivers(root, epoch, code, asof, research_at):
    """Research supplement, never an input to a frozen rank or forward return."""
    path = Path(root) / 'drivers' / epoch / (code + '.json')
    if not path.exists():
        return []
    visible = {}
    for row in read(path):
        if row['source_date'] < asof and instant(row['registered_at']) <= research_at:
            visible[row['period']] = dict(row)
            if 'driver' not in row:  # Original thermal coal series, million CNY / Mt
                visible[row['period']]['gross_per_tonne'] = (row['sales'] - row['cost']) / row['volume']
    return list(visible.values())


def operating_case(root, epoch, asof, code, current):
    """A dated working paper is optional. Never use a later vintage or a seller estimate."""
    path = Path(root) / 'business' / epoch / asof / (code + '.json')
    try:
        note = read(path)
    except FileNotFoundError:
        return {'status': 'not_registered', 'gap': '未登记该截面经营底稿；历史敏感性不能代替经营测算'}
    facts = note['facts']
    price = current.get('close')
    output = {
        'path': str(path), 'research_only': True,
        'registration': note.get('registration'),
        'source_material': note, 'price_asof': asof, 'close': price,
        'year_end': facts['ytd']['end_date'][:4] + '1231',
        'basis': '人民币元；累计实绩＋余期毛利减营业收入×毛利至归母扣减率。'
                 '此年归母利润作为正常年度代理，权益值＝正常年度归母×可分配比例÷（股权成本−永续增速）；'
                 '直接计股东价值不再扣债，不含独立非经营资产溢价。'
                 '反推量或验收系数固定其余假设，非正边际贡献留空；安全边际＝1−现价/正情景价。',
    }
    if price is None or price <= 0:
        return {**output, 'status': 'missing_price'}
    scenarios = {case: scenario(facts, note['scenarios'][case], price) for case in ('bear', 'base', 'bull')}
    prices = [s['price'] for s in scenarios.values() if s['price'] is not None]
    return {**output, 'status': 'modelled', 'scenarios': scenarios,
            'range': [min(prices), max(prices)] if len(prices) == 3 else None}


def main(argv=None):
    cmd = argparse.ArgumentParser(description='仅追加指定价格截面的经营假设底稿，不登记研究结论')
    cmd.add_argument('action', choices=['register'])
    cmd.add_argument('--scope', required=True, type=Path)
    cmd.add_argument('--asof', required=True, type=date.fromisoformat)
    cmd.add_argument('--input', required=True, type=Path)
    args = cmd.parse_args(argv)
    print(json.dumps(register(args.scope, args.asof, args.input), ensure_ascii=False))


if __name__ == '__main__':
    main()
