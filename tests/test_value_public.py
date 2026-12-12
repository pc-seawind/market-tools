import json
from mt1.value_public import normalize


def test_sec_filters_filing_clock_and_units():
    recent = dict(form=['10-K', '10-Q'], filingDate=['2026-01-01','2026-12-02'],
                  reportDate=['2025-12-31','2026-09-30'], accessionNumber=['1-2','1-3'],
                  acceptanceDateTime=['a','b'], primaryDocument=['k.htm','q.htm'])
    body = dict(cik='000123', name='example', filings={'recent': recent})
    rows = normalize('A', 'submissions', body, '2026-02-01')['records']
    assert len(rows) == 1 and rows[0]['url'].endswith('/123/12/k.htm')
    usd = [dict(filed='2026-01-01', form='10-K', val=123)]
    facts = {'us-gaap': {'NetIncomeLoss': {'units': {'USD': usd, 'HKD': [{}]}}}}
    result = normalize('A','companyfacts',dict(cik='000123', facts=facts),'2026-02-01')
    assert result['unit'] == 'USD' and result['records'] == usd


def test_hk_limit_and_exact_code():
    common = dict(DATE_TIME='01/01/2026', TITLE='ANN', NEWS_ID='1', FILE_TYPE='PDF',
                  FILE_LINK='/file.pdf', TOTAL_COUNT='1001')
    rows = [dict(common, STOCK_CODE=code) for code in ('00005<br/>00388', '100005')]
    result = normalize('00005','titles',{'result':json.dumps(rows)},'2026-12-13')
    assert result['total'] == 1001 and len(result['records']) == 1
    assert result['records'][0]['url'] == 'https://www1.hkexnews.hk/file.pdf'
