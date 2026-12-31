"""协调端限速补缺。原始页只写独立目录，版本化表另供离线复算。"""

import csv
from pathlib import Path
from .research_work import lock, read
from .value_evidence import fetch
from .data import atomic_json

DOC = Path("docs/growth-v423")
DATA = Path.home() / "work/data/market-tools/growth-v423"
SRC = DATA / "source"
CODES = ["850814", "850833", "850822", "850703", "850952"]
FIELDS = dict(
    income="revenue,operate_profit,oper_cost,rd_exp,sell_exp,admin_exp",
    balancesheet="total_assets,money_cap,acct_payable,total_hldr_eqy_inc_min_int",
    cashflow="n_cashflow_act,c_pay_acq_const_fiolta",
)
OLD = DOC.parent / "growth-v411/facts"


def table(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def save(name, rows):
    rows = list(rows)
    with (DOC / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)


def calendar(y):
    return str(y + 1) + "0630"


def member(r, cut):
    return (
        r["list_date"]
        and r["list_date"] <= cut
        and r["in_date"] <= cut
        and (not r["out_date"] or cut < r["out_date"])
        and (not r["delist_date"] or cut < r["delist_date"])
    )


def frame():
    basic = {}
    for id in ["49826eb8b84d85d4a94c11b9fa01dced", "e7b8becd94a24e816e6d21be4e79cc53"]:
        file = (
            Path.home() / ".homespace/cache/market-tools/stock_basic" / (id + ".json")
        )
        doc = read(file)
        for i, line in enumerate(doc["data"]["items"], 1):
            r = dict(zip(doc["data"]["fields"], line))
            basic[r["ts_code"]] = dict(
                name=r["name"],
                list_date=r["list_date"],
                delist_date=r.get("delist_date"),
                basic=doc["request_id"],
                basic_row=i,
            )
    rows = []
    for g in CODES:
        fetch(
            SRC / ("out.json" if g == CODES[0] else g + ".json"),
            "index_member_all",
            is_new="N",
            l3_code=g + ".SI",
            fields="ts_code,l3_code,l3_name,in_date,out_date",
        )
    raw = DATA.parent / "value-v2/evidence/raw/2026-12-29"
    for p in [
        *sorted(raw.glob("sw-*.json")),
        SRC / "out.json",
        *[SRC / (g + ".json") for g in CODES[1:]],
    ]:
        doc = read(p)
        for i, r in enumerate(doc["rows"], 1):
            if r["l3_code"][:6] not in CODES:
                continue
            c = r["ts_code"]
            rows.append(
                dict(
                    ts_code=c,
                    group=r["l3_name"],
                    industry=r["l3_code"],
                    in_date=r["in_date"],
                    out_date=r["out_date"],
                    seen=doc["fetched_at"],
                    request=doc["request_id"],
                    row=i,
                    **basic.get(c, dict(list_date=None, delist_date=None)),
                )
            )
    return rows


def select(rows):
    for y in range(2017, 2025):
        cut = calendar(y)
        for group in CODES:
            active = sorted(
                [r for r in rows if r["industry"][:6] == group and member(r, cut)],
                key=lambda r: (r["in_date"], r["ts_code"]),
            )
            for i, r in enumerate(active, 1):
                if i <= 6 or r["delist_date"]:
                    yield dict(
                        code=r["ts_code"],
                        year=y,
                        cut=cut,
                        group=r["group"],
                        rank=i,
                        layer="主" if i <= 6 else "退市压力",
                        list_date=r["list_date"],
                        delist=r["delist_date"],
                    )


def collect():
    rows = frame()
    save("行业区间", rows)
    old = {r["ticker"] for r in table(OLD / "registry.csv")}
    selected = sorted({r["code"] for r in select(rows)})
    current = [
        c for c in read(DOC.parent / "growth-v421/输入.json") if not c.endswith(".HK")
    ]
    plan = dict(
        primary_and_stress=selected,
        legacy=sorted(old),
        revisions=sorted(set(selected + current)),
    )
    atomic_json(DATA / "plan.json", plan)
    print(plan, flush=True)
    for typ, codes in [("1", sorted(set(selected) - old)), ("4", plan["revisions"])]:
        for c in codes:
            for api, fields in FIELDS.items():
                path = SRC / (c + "-" + api + ("" if typ == "1" else "-4") + ".json")
                d = fetch(
                    path,
                    api,
                    ts_code=c,
                    report_type=typ,
                    start_date="20160101",
                    end_date="20261229",
                    fields="ts_code,end_date,report_type,ann_date,f_ann_date," + fields,
                )
                print(path.name, len(d["rows"]), d["has_more"], flush=True)


if __name__ == "__main__":
    with lock(DATA, blocking=False):
        collect()
