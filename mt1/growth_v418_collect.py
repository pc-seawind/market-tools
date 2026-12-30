"""六股公开补页，单写、无重试。"""

import time
from pathlib import Path
import requests
from .growth_v417_collect import url as statement_url, meta, cols
from .data import atomic_json
from .research_work import lock
from .value_note_source import now

ROOT = Path.home() / "work/data/market-tools/growth-v418"
CODES = "000807.SZ 000933.SZ 002379.SZ 601600.SH 603986.SH 001309.SZ".split()


def collect():
    names = ",".join(map(lambda c: chr(34) + c + chr(34), CODES))
    for table in cols:
        p = ROOT / (table + ".json")
        if p.exists():
            continue
        time.sleep(1.5)
        r = requests.get(
            statement_url,
            params=dict(
                reportName="RPT_F10_FINANCE_G" + table,
                columns=",".join((meta + cols[table]).split()),
                pageSize=500,
                pageNumber=1,
                source="WEB",
                client="WEB",
                filter=f"(SECUCODE in ({names}))(REPORT_DATE>='2013-03-31')(REPORT_DATE<='2026-09-30')",
                sortColumns="REPORT_DATE",
                sortTypes="1",
            ),
            timeout=16,
        )
        r.raise_for_status()
        j = r.json()
        if not j.get("result") or j["result"]["pages"] != 1:
            raise ValueError(str(j)[:200])
        atomic_json(p, dict(j, url=r.url, received=now()))
        print(table, j["result"]["count"])


def series():
    from .value_evidence import fetch

    for c in CODES:
        for k, fields in [
            ("monthly", "ts_code,trade_date,close,pct_chg"),
            ("adj_factor", "ts_code,trade_date,adj_factor"),
        ]:
            x = fetch(
                ROOT / (c + (".json" if k == "monthly" else ".adj.json")),
                k,
                ts_code=c,
                start_date="20130101",
                end_date="20261230",
                fields=fields,
            )
            if not x["rows"] or x["has_more"]:
                raise ValueError((c, k))
    for file, url in urls().items():
        p = ROOT / file
        if p.exists():
            continue
        time.sleep(1.5)
        r = requests.get(url, timeout=12)
        r.raise_for_status()
        if file.endswith(".new") and "var _data=([{" not in r.text:
            raise ValueError(file)
        if url.startswith("https://api.finmind") and not r.json()["data"]:
            raise ValueError(file)
        if "fred." in url and not r.text.startswith("observation_date"):
            raise ValueError(file)
        p.with_suffix(".part").write_bytes(r.content)
        p.with_suffix(".part").replace(p)


def urls():
    return {
        **{
            k + ".raw": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + k
            for k in ("PALUMUSDM", "PCOALAUUSDM", "PCU3344133344131")
        },
        **{
            k
            + ".new": "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_data=/InnerFuturesNewService.getDailyKLine?symbol="
            + k
            for k in ("AL0", "AO0")
        },
        **{
            k
            + ".raw": "https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockMonthRevenue&data_id="
            + k
            + "&start_date=2013-01-01"
            for k in ("2408", "8299", "2337")
        },
    }


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        collect()
        series()
