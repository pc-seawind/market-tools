"""公开合并报表按报告期取页；单端写，逐页记录可见时间。"""

import json
import time
import sys
import gzip
from datetime import datetime
from pathlib import Path
import requests

url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
meta = "SECUCODE SECURITY_CODE SECURITY_NAME_ABBR ORG_TYPE REPORT_DATE NOTICE_DATE UPDATE_DATE CURRENCY "
cols = {
    "INCOME": "TOTAL_OPERATE_INCOME OPERATE_INCOME OPERATE_COST TOTAL_OPERATE_COST RESEARCH_EXPENSE OPERATE_TAX_ADD SALE_EXPENSE MANAGE_EXPENSE FINANCE_EXPENSE OPERATE_PROFIT TOTAL_PROFIT INCOME_TAX PARENT_NETPROFIT NETPROFIT DEDUCT_PARENT_NETPROFIT BASIC_EPS DILUTED_EPS ASSET_IMPAIRMENT_INCOME CREDIT_IMPAIRMENT_INCOME",
    "CASHFLOW": "NETCASH_OPERATE CONSTRUCT_LONG_ASSET END_CCE FA_IR_DEPR IA_AMORTIZE USERIGHT_ASSET_AMORTIZE SALES_SERVICES",
    "BALANCE": "TOTAL_ASSETS TOTAL_LIABILITIES MONETARYFUNDS FIXED_ASSET CIP ACCOUNTS_PAYABLE NOTE_PAYABLE NOTE_RECE ACCOUNTS_RECE CONTRACT_LIAB CONTRACT_ASSET FINANCE_RECE PREPAYMENT INVENTORY SHORT_LOAN LONG_LOAN NONCURRENT_LIAB_1YEAR BOND_PAYABLE SHORT_BOND_PAYABLE LEASE_LIAB LONG_PAYABLE MINORITY_EQUITY SHARE_CAPITAL TOTAL_PARENT_EQUITY TRADE_FINASSET USERIGHT_ASSET OTHER_CURRENT_LIAB",
}
dates = [
    "2026-09-30",
    "2025-12-31",
    "2025-09-30",
    "2024-12-31",
    "2023-12-31",
    "2026-06-30",
    "2022-12-31",
    "2021-12-31",
    "2020-12-31",
]


def main(root):
    root.mkdir(exist_ok=True)
    with requests.Session() as s:
        for d in dates:
            for table in cols:
                if (table == "BALANCE" and d not in dates[:2]) or (
                    table == "CASHFLOW" and d not in dates[:5]
                ):
                    continue
                i = 1
                while True:
                    p = root / f"{table}-{d}-{i:02d}.json.gz"
                    if p.exists():
                        with gzip.open(p) as f:
                            j = json.load(f)
                    else:
                        params = dict(
                            reportName="RPT_F10_FINANCE_G" + table,
                            columns=",".join((meta + cols[table]).split()),
                            pageSize=3000,
                            pageNumber=i,
                            source="WEB",
                            client="WEB",
                            filter=f"(REPORT_DATE='{d}')",
                            sortColumns="SECUCODE",
                            sortTypes="1",
                        )
                        time.sleep(1.2)
                        r = s.get(url, params=params, timeout=(6, 28))
                        r.raise_for_status()
                        j = r.json()
                        if not j.get("result"):
                            raise ValueError(str(j)[:250])
                        j.update(
                            url=r.url, received=datetime.now().astimezone().isoformat()
                        )
                        with gzip.open(p.with_suffix(".part"), "wt") as f:
                            json.dump(j, f, ensure_ascii=False)
                        p.with_suffix(".part").rename(p)
                        print(
                            j["received"],
                            p.name,
                            j["result"]["count"],
                            j["result"]["pages"],
                            len(j["result"]["data"]),
                            flush=True,
                        )
                    if i >= j["result"]["pages"]:
                        break
                    i += 1


if __name__ == "__main__":
    main(Path(sys.argv[1]) / "statements")
