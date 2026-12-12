"""Separate, bounded disclosure probes. No conversion to A-share metrics or tickers."""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
import json
import os
import re
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo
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
        if (directory / 'sources.json').exists():
            return read(directory / 'sources.json')
        identity = os.environ.get('SEC_USER_AGENT', '').strip()
        declared = identity.isascii() and identity.isprintable() and re.fullmatch(
            r'.+ [^@\s]+@[^@\s]+[.][^@\s]+', identity)
        for market, code, kind, url in requests(through):
            target = directory / market / code / (kind + '.json')
            if not target.exists():
                req = http.Request(url)
                if market == 'US' and not declared:
                    receipts.append(dict(market=market, code=code, kind=kind, url=url,
                                         status='failed', error='需由所有者指定含真实联系邮箱的 SEC_USER_AGENT'))
                    continue
                # Never forward an owner's contact to a redirect target or a report.
                req.add_unredirected_header('User-Agent', identity if market == 'US' else UA)
                time.sleep(1)
                try:
                    with http.urlopen(req, timeout=25) as response:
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


# These two audited layouts are not a generic parser for arbitrary issuers.
APPLE_PDF = 'https://www.apple.com/newsroom/pdfs/fy2025-q4/FY25_Q4_Consolidated_Financial_Statements.pdf'


def _annual_column(page, label, columns):
    # Both PDFs put the current full year immediately before prior year.
    # Only the HK report has a separate numeric Note column.
    prefix = r'(?:\d+\s+)?' if columns == 2 else r'(?:\(1\)\s+)?'
    amounts = r'\s+'.join([r'\$?\s*([\d,]+)'] * columns)
    matches = re.findall(r'^\s*' + re.escape(label) + r'\s+' + prefix + amounts + r'\s*$',
                         page, re.MULTILINE)
    values = {int(row[-2].replace(',', '')) for row in matches}
    if len(values) != 1:
        raise ValueError(f'报表行缺失或冲突：{label}')
    return values.pop()


def hk_statement(pages, source):
    income, cash = pages[142], pages[146]
    if ('For the year ended 31 December 2025' not in income or
            'For the year ended 31 December 2025' not in cash or 'in HKD unless' not in pages[2]):
        raise ValueError('不是指定的港交所 2025 年报布局')
    entry = source['entry']
    released = datetime.strptime(entry['release_hkt'], '%d/%m/%Y %H:%M').replace(tzinfo=ZoneInfo('Asia/Hong_Kong'))
    facts = {label: _annual_column(income, label, 2)
             for label in ('Revenue', 'Revenue and other income', 'Profit before taxation', 'Profit for the year')}
    label = 'Net cash inflow from operating activities'
    facts[label] = _annual_column(cash, label, 2)
    return dict(market='HK', code='00388', issuer='Hong Kong Exchanges and Clearing Limited',
                period_end='2025-12-31', period='FY2025', currency='HKD', unit='million',
                disclosed_at=released.isoformat(timespec='minutes'), clock='HKEXnews 年报发布，非业绩首发',
                financials=facts, pdf_pages={'income': 143, 'cash_flows': 147}, source=source)


def us_statement(pages, source, edgar):
    income, cash = pages[0], pages[2]
    if ('Twelve Months Ended' not in income or 'September 27,' not in cash or
            '2025' not in cash or 'In millions' not in income):
        raise ValueError('不是指定的 Apple FY2025 布局')
    facts = {label: _annual_column(income, label, 4)
             for label in ('Total net sales', 'Operating income', 'Net income')}
    label = 'Cash generated by operating activities'
    facts[label] = _annual_column(cash, label, 2)
    # Compare distinct public documents. Differences are findings, not corrections.
    comparable = (edgar['report']['period_of_report'] == '2025-09-27' and
                  edgar['cik'] == '0000320193' and edgar['currency'] == 'USD' and edgar['unit'] == 'million')
    original = {r['field']: r['value'] for r in edgar['facts']}
    comparison = {key: (value == original[key] if comparable and key in original else None)
                  for key, value in facts.items()}

    def accepted(form):
        at = datetime.fromisoformat(edgar[form]['accepted_et'])
        return at.replace(tzinfo=ZoneInfo('America/New_York')).isoformat()

    return dict(market='US', code='AAPL', issuer='Apple Inc.', period_end='2025-09-27',
                period='FY2025', currency='USD', unit='million', earnings_8k_accepted_at=accepted('earnings'),
                annual_10k_accepted_at=accepted('report'), clock='EDGAR Accepted 美东时间，非精确公开传播时间',
                financials=facts, pdf_pages={'income': 1, 'cash_flows': 3}, source=source,
                basis='发行人未经审计业绩 PDF 与 SEC 10-K 年表原文独立取值', sec=edgar, matches_10k=comparison)


def _pdf(directory, receipt, name, url, **metadata):
    from .data import atomic_json
    from .research_work import read
    path = directory / receipt
    if path.exists():
        return read(path)
    pdf = directory / name
    with http.urlopen(http.Request(url, headers={'User-Agent': UA}), timeout=35) as res:
        data = res.read(50 * 1024 * 1024)
        if not data.startswith(b'%PDF') or len(data) == 50 * 1024 * 1024:
            raise ValueError('未取得完整 PDF，限 50 MiB 以内')
        doc = dict(source=str(pdf), url=url, status=res.status, fetched_at=datetime.now(timezone.utc).isoformat(), **metadata)
    pdf.write_bytes(data)
    atomic_json(path, doc)
    return doc


def _pages(directory, source):
    text = directory / 'report.txt'
    if not text.exists():
        result = subprocess.run(['pdftotext', '-layout', source['source'], '-'], stdout=subprocess.PIPE,
                                check=True, timeout=45)
        text.write_bytes(result.stdout)
    return text.read_text().split('\f')


def statements(root, hk_titles):
    """Local indexed SEC field extract + two issuer PDFs; never calls data.sec.gov."""
    from .data import atomic_json
    from .research_work import read, lock
    for market, code in [('HK', '00388'), ('US', 'AAPL')]:
        directory = root / market / code
        path = directory / 'statement.json'
        with lock(directory):
            if path.exists():
                row = read(path)
            else:
                if market == 'HK':
                    entries = [r for r in read(hk_titles)['records'] if r['id'] == '12052683']
                    if not entries:
                        raise ValueError('归档索引中没有 00388 的 2025 年报 12052683')
                    entry, = entries
                    if not entry['url'].startswith(HK + 'listedco/'):
                        raise ValueError('非 HKEXnews 披露链接')
                    source = _pdf(directory, 'source.json', '12052683.pdf', entry['url'],
                                  entry=entry, index=str(hk_titles))
                    row = hk_statement(_pages(directory, source), source)
                else:
                    edgar = read(directory / 'edgar.json')
                    source = _pdf(directory, 'issuer.json', 'apple.pdf', APPLE_PDF)
                    row = us_statement(_pages(directory, source), source, edgar)
                row['extracted_at'] = datetime.now(timezone.utc).isoformat()
                atomic_json(path, row)
        yield row


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--through', type=date.fromisoformat)
    mode.add_argument('--statements', type=Path, metavar='HK_TITLES', help='年度财报试点，只读 SEC 字段摘录与原索引')
    parser.add_argument('--collect-only', action='store_true')
    args = parser.parse_args()
    if args.statements:
        for item in statements(args.out, args.statements):
            print(json.dumps(item, ensure_ascii=False))
        raise SystemExit(0)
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
