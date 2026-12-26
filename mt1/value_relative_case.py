"""Independent read-only cache audit. Never augment a forward cohort."""

import argparse
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3

from .data import atomic_json
from .research_work import read
from .value_forecasts import estimates
from .value_relative import seller, visible


def audit(source, root, output, code):
    if output.exists() or output.resolve().is_relative_to(source.resolve()):
        raise ValueError('仅允许独立新产物')
    meta = read(source / 'receipt.json')
    asof, cutoff = meta['price_asof'], meta['frozen_at']
    day = asof.replace('-', '')
    sweep = Path(meta['registered']['source'])
    raw = root / 'raw' / asof / 'market.json'
    clock = read(sweep / 'symbols' / f'{code}.json')['fetched_at']
    market = read(raw)
    if not visible(clock, cutoff) or not visible(market['fetched_at'], cutoff):
        raise ValueError('缓存晚于主批冻结')
    prices = {r['ts_code']: r for r in market['rows'] if r['trade_date'] == day}
    quote = prices.get(code)
    shares = None
    if quote and quote['close'] and quote['total_mv']:
        shares = quote['total_mv'] * 10000 / quote['close']
    path = sweep / f'financial-{code}.json'
    periods = [r for r in read(path) if r['ann_date'] and r['ann_date'] < day and r['end_date'] < day]
    with closing(sqlite3.connect((root / 'forecasts.db').as_uri() + '?mode=ro', uri=True)) as db:
        forecasts = estimates(db, code, asof, datetime.fromisoformat(cutoff))
    members = read(source / 'long_term_value_v1.json')['ranking']
    result = dict(
        code=code,
        in_batch=code in members,
        quote=quote,
        shares_proxy=shares,
        asof=asof,
        cutoff=cutoff,
        sources=[str(raw), str(path)],
        fetched_at=clock,
        market_seen=market['fetched_at'],
        periods=periods,
        forecasts=forecasts,
        orgs=seller(forecasts, day, cutoff),
        relative=None,
        intrinsic=None,
        gaps=['基础快照缺扣非、归母及历史/同业双锚；不从PE倒推盈利再估值'],
        market_coverage={
            k: sum(prices.get(c, {}).get(k) is not None for c in members)
            for k in ('close', 'total_mv', 'dv_ttm', 'total_share')
        },
    )
    atomic_json(output, result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('source', 'root', 'output'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('code')
    args = parser.parse_args()
    audit(args.source, args.root.resolve(), args.output, args.code)
