"""Offline company_pack reader: separate frozen results from later observations."""

import argparse
from datetime import date, datetime
from pathlib import Path

from . import value_shadow
from .data import atomic_json
from .research_work import read
from .value_evidence import FINANCE, comparables, distribution, financial_rows
from .value_forecasts import BJ
from .value_relative import research, seller

OUTSIDE = '688195.SH'


def share_check(raw, code, day, proxy):
    path = raw / f'daily_basic-{code}.json'
    doc = read(path)
    row = next(r for r in doc['rows'] if r['trade_date'] == day)
    total = row['total_share'] * 10000 if row['total_share'] is not None else None
    return dict(
        source=str(path),
        seen=doc['fetched_at'],
        day=day,
        shares=total,
        proxy=proxy,
        delta_shares=None if total is None else total - proxy,
    )


def supplement(raw, base, day, at):
    # The four single-name statements were acquired AFTER the original cohort.
    paths = {api: raw / f'{api}-{OUTSIDE}.json' for api in FINANCE}
    paths['daily_basic'] = raw / f'daily_basic-{OUTSIDE}.json'
    docs = {k: read(p) for k, p in paths.items()}
    clocks = {k: v['fetched_at'] for k, v in docs.items()}
    if any(datetime.fromisoformat(t) > at for t in clocks.values()):
        raise ValueError('补查尚不可见')
    gaps = []
    periods = financial_rows({k: docs[k]['rows'] for k in FINANCE}, date.fromisoformat(day), gaps)
    series = [r for r in docs['daily_basic']['rows'] if r['trade_date'] < day]
    dates = [r['trade_date'] for r in series]
    # Reuse the frozen SW3 constituents and close, not a new market pull.
    market = base / 'market.json'
    pages = sorted(base.glob('sw-*.json'))
    prices = {r['ts_code']: r for r in read(market)['rows'] if r['trade_date'] == day}
    members = {
        r['ts_code']: r
        for page in pages
        for r in read(page)['rows']
        if r['ts_code'] in prices and r['in_date'] and r['in_date'] <= day
    }
    peers = comparables(OUTSIDE, prices, members, {}, gaps)
    current = prices[OUTSIDE]
    hist = dict(distribution(series, current), earliest=min(dates), latest=max(dates))
    snapshot = dict(
        code=OUTSIDE,
        asof=day,
        frozen_at=at.isoformat(),
        fetched_by_table=clocks,
        periods=periods,
        history={'3y': hist},
        current=current,
        sw=peers,
        forecasts=[],
        sources=[str(p) for p in [*paths.values(), market, *pages]],
        errors=[],
        incomplete_statement=[k for k, v in docs.items() if v['has_more']],
    )
    result = research(
        snapshot, day, at.isoformat(), cycle=peers.get('l1_name') in value_shadow.INVENTORY_CYCLE
    )
    result.update(
        source_gaps=gaps,
        vintage='post_freeze',
        price_day=day,
        limitations=['未核股本变动及稀释、完整周期和同业主营可比性', '未补采卖方预测及折现假设'],
    )
    return result


def describe(pack):
    if not pack['relative']:
        return '缺项：' + '；'.join(pack['gaps'])
    h, p = (pack['anchors'][k]['base'] for k in ('history', 'peer'))
    price = pack['fields']['price']
    verdict = '冲突' if (h > price) != (p > price) else '同向'
    scenarios = pack['relative']
    values = ' / '.join(f'{scenarios[k]["value"]:.2f}' for k in ('low', 'mid', 'high'))
    return (
        f'现价 {price:.2f}，历史 {h:.2f}、同行 {p:.2f}（{verdict}）；'
        f'低/中/高 {values} 元，中档边际 {scenarios["mid"]["margin"]:.2%}。{pack["falsifier"]}'
    )


def report(source, work, dest, *, growth_at=None):
    source = source.resolve()
    root = source.parents[2]
    if dest.resolve().is_relative_to(root) or not dest.resolve().is_relative_to(work.resolve()):
        raise ValueError('研究输出必须在正式数据根目录外')
    ready = read(source / 'receipt.json')['registered']
    day = ready['price_asof']
    at = growth_at or datetime.now(BJ)
    codes = ('600132.SH', '600377.SH', '600519.SH', OUTSIDE)
    if growth_at is not None:
        from .value_growth_pool import CUT
        from .value_growth_report import attach
        if at.tzinfo is None or at < CUT or day != '20261225':
            raise ValueError('须使用12/25冻结及以后的带时区研究时点')
        codes = ('600132.SH', OUTSIDE)
        previous = {p['code']: p for p in read(work / 'r2/consumer/company-packs.json')}
        cached = read(work.parent / 'value-6e4c/sample.json')
    else:
        frozen = read(work / 'research/companies.json')
        case = read(work / f'{OUTSIDE}.json')
    raw = work / 'r2/raw'
    output = []
    lines = [f'研究对照，非推荐。价格日 {day}；研究时间 {at.isoformat()}。风险 unknown 表示待核。']
    for code in codes:
        if growth_at is not None:
            row = previous[code]['relative_frozen']
        else:
            row = case if code == OUTSIDE else frozen[code]
        item = dict(
            code=code, selection=dict(cohort=str(source), status='outside' if code == OUTSIDE else row['v2'])
        )
        pack = value_shadow.company_pack(root, ready, item, research_at=at)
        pack['relative_frozen'] = row
        pack['research_orgs'] = seller(pack['forecast_reports'], day, pack['evidence_at'])
        risk = pack['risk']
        lines.append(f'**{code} {row.get("name", "腾景科技")}｜风险 {risk["status"]}**')
        if risk['reasons']:
            lines.append('；'.join(risk['reasons']))
        lines.append('冻结：' + describe(row))
        if growth_at is not None:
            lines.extend(attach(pack, previous[code], work, at, cached[code]))
            output.append(pack)
            continue
        if code == OUTSIDE:
            extra = supplement(raw, root / 'evidence/raw' / source.name, day, at)
            pack['post_freeze'] = extra
            lines.append('事后补查，不回填：' + describe(extra))
            if extra['relative']:
                lines.append(
                    f'最新滚动归母 {extra["windows"][0]["parent"] / 1e8:.4f} 亿元；'
                    f'周期正常化归母 {extra["normal_parent"] / 1e8:.4f} 亿元。'
                    f'现价在中档倍数下要求归母 {extra["implied_mid"] / 1e8:.4f} 亿元。'
                )
            lines.extend(extra['source_gaps'] + extra['limitations'])
        if code != '600519.SH':
            proxy = case['shares_proxy'] if code == OUTSIDE else row['fields']['shares']
            check = share_check(raw, code, day, proxy)
            pack['post_freeze_shares'] = check
            if check['shares'] is None:
                lines.append('总股本缺失，不能核对偏差。')
            else:
                lines.append(
                    f'补查 {check["seen"]}：总股本 {check["shares"]:,.0f} 股，'
                    f'直接值减代理 {check["delta_shares"]:.6f} 股。'
                )
        output.append(pack)
    dest.mkdir(parents=True, exist_ok=False)
    atomic_json(dest / 'company-packs.json', output)
    if growth_at is not None:
        atomic_json(dest / 'receipt.json', dict(
            source=str(source), research_at=at.isoformat(), price_day=day,
            reader='value_shadow.company_pack', sample=str(work.parent / 'value-6e4c/sample.json'),
            cases={p['code']: dict(gaps=p['growth_research']['gaps'],
                                   cells=sum(len(s['grid']) for s in
                                             p['growth_research'].get('cases', {}).values()))
                   for p in output}))
    (dest / 'company-report.md').write_text('\n\n'.join(lines) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('source', 'work', 'dest'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--growth-at', type=datetime.fromisoformat)
    report(**vars(parser.parse_args()))
