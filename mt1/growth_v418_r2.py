"""R2 只读原始冻结页；禁止调用采集器。"""

from .growth_v418 import ROOT, read, dispatch, lock
from . import growth_v418_r2_worker as w


def prepare(c, job, tables, months):
    lookup = {}
    for k, records in tables.items():
        for v in records:
            if v["SECUCODE"] == c:
                dt = v["REPORT_DATE"]
                lookup[k, int(dt[:4]) * 4 + int(dt[5:7]) // 3 - 1] = v
    hist = []
    for original in job["hist"]:
        i = original["i"]
        clocks = []

        def amount(table, key):
            periods = [i, i - 1] if i % 4 and table != "BALANCE" else [i]
            total = 0
            for t in periods:
                v = lookup[table, t]
                clocks.extend([v["NOTICE_DATE"][:10], v["UPDATE_DATE"][:10]])
                total += v[key] if t == i else -v[key]
            return total

        sales = amount("INCOME", "OPERATE_INCOME")
        cost = amount("INCOME", "OPERATE_COST")
        fee = (
            amount("INCOME", "TOTAL_OPERATE_COST")
            - amount("INCOME", "FINANCE_EXPENSE")
            - cost
        )
        inv = amount("BALANCE", "INVENTORY")
        ar = amount("BALANCE", "ACCOUNTS_RECE")
        cfo = amount("CASHFLOW", "NETCASH_OPERATE")
        capex = amount("CASHFLOW", "CONSTRUCT_LONG_ASSET")
        receipts = amount("CASHFLOW", "SALES_SERVICES")
        hist.append(
            dict(
                i=i,
                q=w.q(i),
                visible=max(clocks),
                sales=sales,
                cost=cost,
                fee=fee,
                op=sales - cost - fee,
                inv=inv,
                ar=ar,
                cfo=cfo,
                capex=capex,
                cash=cfo - capex,
                receipts=receipts,
            )
        )
    al = {}
    if job["source"] == "AL0":
        al = dict(job["d"])
        al["8107"] = sum(months[f"2026-{j}"]["AL0"] for j in (10, 11, 12)) / 3
    return dict(
        hist=hist,
        a=job["a"],
        al=al,
        prices=job["prices"],
        short_exposure=job["p"]["al"] if c == "002379.SZ" else None,
    )


if __name__ == "__main__":
    with lock(ROOT / "r2-control", blocking=False):
        panel = read(ROOT / "panel.json")
        tables = {
            k: read(ROOT / (k + ".json"))["result"]["data"]
            for k in ["INCOME", "BALANCE", "CASHFLOW"]
        }
        jobs = (
            (c, prepare(c, j, tables, panel["months"]))
            for c, j in panel["jobs"].items()
        )
        dispatch(ROOT, "r2", w, jobs, version="growth.v4.18.r2")
