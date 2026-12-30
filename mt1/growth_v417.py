"""12 月 30 日横截面扩面研究。不连接推荐、持仓或派单。"""

import sys
import csv
import json
import gzip
from pathlib import Path
from collections import defaultdict, Counter
from statistics import median
from math import log
from .value_v216 import dispatch
from .growth_v48 import write48
from .data import atomic_json
from .research_work import read
from .value_note_source import now
from . import growth_v417_worker as w, growth_v412_worker as base

HERE = Path(__file__).resolve().parents[1]
D = Path.home() / "work/data/market-tools"
S = D / "value-v2/evidence/raw"
M = S / "2026-12-30"
DATE = "2026-12-30"
FY = ["2023-12-31", "2024-12-31", "2025-12-31"]
Q = "2026-09-30"
P = "2025-09-30"


def table417(r, kind, d):
    path = r / "statements"
    files = sorted(path.glob(f"{kind}-{d}-*.json.gz"))
    out = {}
    for f in files:
        with gzip.open(f) as stream:
            j = json.load(stream)["result"]
        if len(files) != j["pages"]:
            raise RuntimeError(f"{kind} {d} 未收齐")
        for x in j["data"]:
            if (
                x["CURRENCY"] == "CNY"
                and x["NOTICE_DATE"]
                and x["NOTICE_DATE"][:10] <= DATE
                and x["REPORT_DATE"][:10] == d
            ):
                out[x["SECUCODE"]] = x
    if not files:
        raise FileNotFoundError(kind + d)
    return out


def consensus(names):
    org = defaultdict(dict)
    for path in sorted(
        [
            *(D / "value-6578/v27/seller").glob("2026*-0.json"),
            *(S / "report_rc").glob("2026*-0.json"),
        ]
    ):
        for r in read(path)["rows"]:
            c = r["ts_code"]
            if (
                c not in names
                or r["quarter"] not in ("2026Q4", "2027Q4", "2028Q4")
                or not r["org_name"]
                or not r["op_rt"]
                or r["op_rt"] <= 0
            ):
                continue
            date = r["report_date"]
            if date > "20261230" or r["create_time"][:10] > DATE:
                continue
            if (
                names[c].replace(" ", "") not in r["report_title"].replace(" ", "")
                and c[:6] not in r["report_title"]
            ):
                continue
            org[c, r["org_name"], date, r["report_title"]][r["quarter"][:4]] = r
    out = defaultdict(dict)
    for (c, k, date, title), y in sorted(org.items()):
        if len(y) != 3:
            continue
        s = [y[str(yr)]["op_rt"] * 10000 for yr in (2026, 2027, 2028)]
        out[c][k] = dict(
            ticker=c,
            org=k,
            day=date,
            title=title,
            s26=s[0],
            s27=s[1],
            s28=s[2],
            g1=s[1] / s[0] - 1,
            g2=s[2] / s[1] - 1,
            np27=y["2027"]["np"],
            eps27=y["2027"]["eps"],
        )
    return out


def raw417(r, early):
    years = [str(y) + "-12-31" for y in range(early, 2026)]
    inc = {d: table417(r, "INCOME", d) for d in [*years, Q, P]}
    cf = {d: table417(r, "CASHFLOW", d) for d in [*FY, P, Q]}
    bs = table417(r, "BALANCE", Q)
    quotes = {i["ts_code"]: i for i in read(M / "market.json")["rows"]}
    ind = {
        i["ts_code"]: i
        for p in M.glob("sw-*.json")
        for i in read(p)["rows"]
        if not i["out_date"]
    }
    names = {c: ind[c]["name"] for c in ind}
    old = {
        r["code"]
        for r in csv.DictReader(
            (HERE / "docs/value-v216/cohort.csv").open(encoding="utf-8-sig")
        )
    }
    seller = consensus(names)
    hist = defaultdict(dict)
    samples = defaultdict(list)
    for c, a in ind.items():
        for y, d in enumerate(years, early):
            x = inc[d].get(c)
            if (
                x
                and x["ORG_TYPE"] == "通用"
                and x["OPERATE_INCOME"]
                and x["OPERATE_INCOME"] > 0
                and x["OPERATE_COST"] is not None
            ):
                hist[c][y] = (
                    x["OPERATE_INCOME"],
                    1 - x["OPERATE_COST"] / x["OPERATE_INCOME"],
                )
        z = hist[c]
        for y in range(early + 3, 2025):
            if not all(t in z for t in range(y - 3, y + 2)):
                continue
            h = median(z[k][1] for k in range(y - 3, y))
            samples[a["l2_name"]].append(
                (
                    c,
                    log(z[y][0] / z[y - 1][0]),
                    log(z[y + 1][0] / z[y][0]),
                    z[y][1] - h,
                    z[y + 1][1] - h,
                )
            )
    firms = []
    universe = []
    pairs = []
    for c, m in sorted(quotes.items()):
        a = ind.get(c, {})
        group = a.get("l2_name")
        row = dict(
            ticker=c,
            name=names.get(c, ""),
            sector=a.get("l1_name"),
            industry=group,
            sub=a.get("l3_name"),
            old=c in old,
            price=m["close"],
            pe=m["pe_ttm"],
            pb=m["pb"],
            yield_pct=m["dv_ttm"],
            units=m["total_share"] * 10000,
            cap=m["total_mv"] * 10000,
            reason="",
        )
        universe.append(row)
        if not group or c not in inc[Q] or c not in bs:
            row["reason"] = "缺行业或三季表"
            continue
        if (
            a["l1_name"] in ("银行", "非银金融", "房地产")
            or inc[Q][c]["ORG_TYPE"] != "通用"
        ):
            row["reason"] = "另需行业模型"
            continue
        if not all(c in inc[d] and c in cf[d] for d in [*FY, P, Q]) or any(
            t not in hist[c] for t in (2023, 2024, 2025)
        ):
            row["reason"] = "缺三年完整历史或同期"
            continue

        def series(src, field):
            return [src[d][c][field] for d in [*FY, Q, P]]

        def ttm(src, f):
            a, b, e = series(src, f)[-3:]
            return a + b - e if None not in (a, b, e) else None

        s = ttm(inc, "OPERATE_INCOME")
        cost = ttm(inc, "OPERATE_COST")
        if (
            not s
            or s <= 0
            or not cost
            or cost <= 0
            or not inc[Q][c]["OPERATE_INCOME"]
            or not inc[P][c]["OPERATE_INCOME"]
            or inc[P][c]["OPERATE_INCOME"] <= 0
            or inc[Q][c]["OPERATE_INCOME"] <= 0
        ):
            row["reason"] = "收入成本或同比基数不适用"
            continue
        charges = [
            "OPERATE_TAX_ADD",
            "SALE_EXPENSE",
            "MANAGE_EXPENSE",
            "RESEARCH_EXPENSE",
        ]
        fee = [ttm(inc, f) for f in charges]
        if fee[2] is None or any(
            v is None and any(x is not None for x in series(inc, k)[-3:])
            for k, v in zip(charges, fee)
        ):
            row["reason"] = "费用不连续"
            continue
        absent = [k for k, v in zip(charges, fee) if v is None]
        ex = sum(t for t in fee if t is not None) / s
        gm = 1 - cost / s
        taxs = [
            t / p
            for t, p in zip(
                series(inc, "INCOME_TAX")[:4], series(inc, "TOTAL_PROFIT")[:4]
            )
            if None not in (t, p) and p > 0 and 0 <= t < p
        ]
        if not taxs:
            row["reason"] = "缺适用税率"
            continue
        tax = median(taxs)
        b = bs[c]

        def amount(fields):
            return sum(b[k] for k in fields.split() if b[k] is not None)

        debt_f = "SHORT_LOAN LONG_LOAN NONCURRENT_LIAB_1YEAR BOND_PAYABLE SHORT_BOND_PAYABLE LEASE_LIAB LONG_PAYABLE"
        debt = amount(debt_f)
        cce = cf[Q][c]["END_CCE"]
        mn = b["MINORITY_EQUITY"]
        if cce is None or b["MONETARYFUNDS"] is None or b["TOTAL_LIABILITIES"] is None:
            row["reason"] = "缺现金或负债"
            continue
        if mn is None:
            if (
                b["TOTAL_PARENT_EQUITY"] is None
                or abs(
                    b["TOTAL_PARENT_EQUITY"]
                    + b["TOTAL_LIABILITIES"]
                    - b["TOTAL_ASSETS"]
                )
                > 0.01
            ):
                row["reason"] = "少数未闭合"
                continue
            mn = b["TOTAL_ASSETS"] - b["TOTAL_LIABILITIES"] - b["TOTAL_PARENT_EQUITY"]
        excess = max(0, min(cce, b["MONETARYFUNDS"]) - (cost + s * ex) / 4)
        bridge = excess - debt - mn
        kf = amount("FIXED_ASSET CIP") / s
        kd = (
            amount("ACCOUNTS_RECE NOTE_RECE CONTRACT_ASSET FINANCE_RECE")
            - amount("CONTRACT_LIAB")
        ) / s
        ki = (
            amount("INVENTORY PREPAYMENT") - amount("ACCOUNTS_PAYABLE NOTE_PAYABLE")
        ) / cost
        g = inc[Q][c]["OPERATE_INCOME"] / inc[P][c]["OPERATE_INCOME"] - 1
        flow = series(cf, "NETCASH_OPERATE")
        spend = series(cf, "CONSTRUCT_LONG_ASSET")
        if None in flow + spend:
            row["reason"] = "缺经营现金或购建"
            continue
        op = ttm(cf, "NETCASH_OPERATE")
        inv = ttm(cf, "CONSTRUCT_LONG_ASSET")
        fc = [v - k for v, k in zip(flow, spend)]
        peer = [a for a in samples[group] if a[0] != c]
        rho = w.slope417([(a[1], a[2]) for a in peer])
        alpha = w.slope417([(a[3], a[4]) for a in peer])
        if rho is None or alpha is None:
            row["reason"] = "缺行业连续样本"
            continue
        reports = list(seller[c].values())
        pairs.extend(reports)
        row.update(
            date=inc[Q][c]["NOTICE_DATE"][:10],
            s0=s,
            s9=inc[Q][c]["OPERATE_INCOME"],
            s25=hist[c][2025][0],
            growth=g,
            gm=gm,
            h=median(hist[c][i][1] for i in (2023, 2024, 2025)),
            ex=ex,
            variable=(fee[1] or 0) / s,
            tax=tax,
            n0=base.earnings412(s * (gm - ex), tax),
            mci=mn,
            debt=debt,
            cce=cce,
            excess=excess,
            bridge=bridge,
            kf=kf,
            kd=kd,
            ki=ki,
            cf23=fc[0],
            cf24=fc[1],
            cf25=fc[2],
            cfo=op,
            capex=inv,
            fcttm=op - inv,
            adj9=inc[Q][c]["DEDUCT_PARENT_NETPROFIT"],
            adj=ttm(inc, "DEDUCT_PARENT_NETPROFIT"),
            rho=rho,
            alpha=alpha,
            fit=len(peer),
            absent=";".join(absent),
            sparse=";".join(
                k
                for k in (
                    debt_f
                    + " FIXED_ASSET CIP ACCOUNTS_RECE NOTE_RECE CONTRACT_ASSET FINANCE_RECE CONTRACT_LIAB INVENTORY PREPAYMENT ACCOUNTS_PAYABLE NOTE_PAYABLE"
                ).split()
                if b[k] is None
            ),
        )
        firms.append(dict(row, pairs=[(i["g1"], i["g2"]) for i in reports]))
    return universe, firms, pairs


def main(r, early):
    dest = r / "batch"
    dest.mkdir(exist_ok=True)
    if not (r / "prepared.json").exists():
        universe, firms, pairs = raw417(r, early)
        atomic_json(
            r / "prepared.json",
            dict(early=early, at=now(), universe=universe, firms=firms, pairs=pairs),
        )
    snap = read(r / "prepared.json")
    firms = snap["firms"]
    jobs = [
        (f"pack{n // 40:03d}", dict(firms=firms[n : n + 40]))
        for n in range(0, len(firms), 40)
    ]
    res = dispatch(r, "batch", base, jobs, layers=(w,), version="growth.v4.17.0")
    out = {x["ticker"]: x for v in res.values() for x in v["out"]}
    with gzip.open(r / "paths.csv.gz", "wt", encoding="utf-8-sig") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            "ticker case year sales gm nopat fixed customer stock k cash".split()
        )
        for c, x in out.items():
            for i, z in enumerate(x.pop("annual", [])):
                writer.writerow([c, ["central", "slow"][i // 7], 2027 + i % 7, *z])
    allrows = [{**x, **out.get(x["ticker"], {})} for x in snap["universe"]]
    write48(r / "screen.csv", allrows)
    write48(r / "pairs.csv", snap["pairs"])
    counts = dict(
        day=DATE,
        start=snap["early"],
        market=len(allrows),
        modeled=len(firms),
        value=sum(i.get("v10") is not None for i in allrows),
        holdout=sum(x["old"] for x in allrows),
        oldmodeled=sum(x["old"] for x in firms),
        brokered=sum(bool(x["pairs"]) for x in firms),
        brokerpairs=len(snap["pairs"]),
        reasons=Counter(x["reason"] for x in allrows),
        hosts=Counter(y["host"] for y in res.values() for _ in y["out"]),
    )
    atomic_json(r / "stats.json", counts)
    print(counts)


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
