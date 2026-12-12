"""Separate, bounded disclosure probes. No conversion to A-share metrics or tickers."""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import urllib.request as http
from urllib.error import URLError
from urllib.parse import urlencode, urljoin

SEC = 'https://data.sec.gov/'
HK = 'https://www1.hkexnews.hk/'
UA = 'MarketTools-Research/1.0 (https://github.com/pc-seawind/market-tools)'


def requests(through):
    for code, cik in (('AAPL', '0000320193'), ('MSFT', '0000789019')):
        yield 'US', code, 'submissions', SEC + f'submissions/CIK{cik}.json'
        yield 'US', code, 'companyfacts', SEC + f'api/xbrl/companyfacts/CIK{cik}.json'
    for code, stock_id in (('00388', 781), ('00005', 5)):
        params = dict(sortDir=0, sortByOptions='DateTime', category=0, market='SEHK',
                      stockId=stock_id, documentType=-1, fromDate=f'{through.year}0101',
                      toDate=through.strftime('%Y%m%d'), title='', searchType=0,
                      t1code=-2, t2Gcode=-2, t2code=-2, rowRange=1000, lang='E')
        yield 'HK', code, 'titles', HK + 'search/titleSearchServlet.do?' + urlencode(params)


def normalize(code, kind, body, through):
    if kind == 'titles':
        rows = json.loads(body['result'])
        items = [dict(release_hkt=r['DATE_TIME'], title=r['TITLE'], id=r['NEWS_ID'],
                      file_type=r['FILE_TYPE'], url=urljoin(HK, r['FILE_LINK']))
                 for r in rows if code in r['STOCK_CODE'].split('<br/>')]
        return dict(records=items, total=int(rows[0]['TOTAL_COUNT']) if rows else 0,
                    limit='标题索引，未提取报表金额或推断报告币种；最多1000项')
    if kind == 'submissions':
        recent = body['filings']['recent']
        records = []
        for i, form in enumerate(recent['form']):
            if form not in {'10-Q', '10-K', '10-Q/A', '10-K/A'} or recent['filingDate'][i] > through:
                continue
            accession = recent['accessionNumber'][i]
            base = 'https://www.sec.gov/Archives/edgar/data/'
            records.append(dict(form=form, accession=accession, filed=recent['filingDate'][i],
                                period=recent['reportDate'][i], accepted=recent['acceptanceDateTime'][i],
                                url=base + f"{int(body['cik'])}/{accession.replace('-', '')}/{recent['primaryDocument'][i]}"))
        return dict(records=records, cik=body['cik'], issuer=body['name'],
                    limit='近期 10-K/10-Q 含修订，不含历史分卷、外国发行人和非财务公告')
    rows = body['facts']['us-gaap']['NetIncomeLoss']['units']['USD']
    return dict(cik=body['cik'], field='us-gaap:NetIncomeLoss', unit='USD',
                records=[r for r in rows if r['filed'] <= through and r['form'] in ('10-K', '10-Q')],
                limit='原始 XBRL 事实含比较期和多版本，非去重时间序列')


def collect(root, through):
    from .data import atomic_json
    from .research_work import read, lock
    import time
    day = through.isoformat()
    directory = Path(root) / day
    receipts = []
    with lock(directory):
        for market, code, kind, url in requests(through):
            target = directory / market / code / (kind + '.json')
            if not target.exists():
                time.sleep(1)
                try:
                    with http.urlopen(http.Request(url, headers={'User-Agent': UA}), timeout=25) as response:
                        body = json.load(response)
                        http_status = response.status
                    atomic_json(target, dict(url=url, market=market, code=code, kind=kind,
                                             fetched_at=datetime.now(timezone.utc).isoformat(),
                                             status=http_status, body=body))
                except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                    receipts.append(dict(market=market, code=code, kind=kind, url=url,
                                         status='failed', error=str(exc)))
                    continue
            doc = read(target)
            receipts.append({**{k:v for k,v in doc.items() if k != 'body'}, 'source':str(target)})
        atomic_json(directory/'sources.json', receipts)
    return receipts


def process(source, through, out):
    from .data import atomic_json
    from .research_work import read
    out = Path(out)
    if out.exists():
        return read(out)
    doc = read(Path(source))
    rows = normalize(doc['code'], doc['kind'], doc['body'], through)
    result = {**{k:v for k,v in doc.items() if k != 'body'}, **rows, 'count':len(rows['records'])}
    if not result['count']:
        raise ValueError(f'no eligible disclosure: {source}')
    atomic_json(out, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--through', type=date.fromisoformat, required=True)
    parser.add_argument('--collect-only', action='store_true')
    args = parser.parse_args()
    sources = collect(args.out, args.through)
    failed = [r for r in sources if r['status'] == 'failed']
    print(json.dumps(dict(statuses=dict(Counter(s['status'] for s in sources)), failures=failed)))
    if not args.collect_only:
        for s in sources:
            if s['status'] == 'failed':
                continue
            source = Path(s['source'])
            result = process(source, args.through.isoformat(), source.with_suffix('.items.json'))
            print(s['market'],s['code'],s['kind'],result['count'])
    if failed:
        raise SystemExit(75)
