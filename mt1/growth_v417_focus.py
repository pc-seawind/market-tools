"""对候选的平价复核。保留全池、证据和未覆盖原因，表格只作研究对照。"""

import csv
import gzip
import sys
from statistics import median
from collections import defaultdict, Counter
from pathlib import Path
from .growth_v417 import D, table417, Q, read, write48, dispatch, base
from . import growth_v417_reverse as backward


def run(r, tickers):
    sample = read(r / "prepared.json")
    rows = list(csv.DictReader((r / "screen.csv").open(encoding="utf-8-sig")))
    vals = {v["ticker"]: v for v in rows}
    panel = {x["ticker"]: x for x in sample["firms"]}
    pe = defaultdict(list)
    for v in rows:
        if v["pe"] and float(v["pe"]) > 0:
            pe[v["sub"]].append((v["ticker"], float(v["pe"])))
    old = read(
        D / "value-v2/forward/user-reset-20260911T120928Z/2026-12-30/evidence.json"
    )
    half = table417(r, "INCOME", "2026-06-30")
    three = table417(r, "INCOME", Q)
    flows = table417(r, "CASHFLOW", Q)
    detail = []
    jobs = []
    for c in tickers:
        x = panel[c]
        raw = vals[c]
        x["margins"] = [30, 35, 40, 45] if x["industry"] == "通信设备" else []
        x.update(g27=float(raw["g27"]), g28=float(raw["g28"]))
        jobs.append((c, dict(focus=[x])))
        p = r / "history" / (c + ".json")
        if p.exists():
            ratios = [
                y["pe_ttm"] for y in read(p)["rows"] if y["pe_ttm"] and y["pe_ttm"] > 0
            ]
            hist = median(ratios) if ratios else None
            n = len(ratios)
        elif c in old and old[c].get("history", {}).get("3y"):
            p0 = old[c]["history"]["3y"]["pe_ttm"]
            hist = p0["median"]
            n = p0["n"]
        else:
            hist = None
            n = 0
        med = [v for code, v in pe[x["sub"]] if code != c]
        q = three[c]["OPERATE_INCOME"] - half[c]["OPERATE_INCOME"]
        cost = three[c]["OPERATE_COST"] - half[c]["OPERATE_COST"]
        f = flows[c]
        orgs = [z for z in sample["pairs"] if z["ticker"] == c]
        sources = (
            {f"brok{j}": median(y[f"s{j}"] for y in orgs) for j in [26, 27, 28]}
            if orgs
            else {}
        )
        detail.append(
            dict(
                **raw,
                hist=hist,
                h_n=n,
                comp_pe=median(med) if med else None,
                comp_n=len(med),
                q3=q,
                q3_gm=1 - cost / q,
                cfo9=f["NETCASH_OPERATE"],
                capex9=f["CONSTRUCT_LONG_ASSET"],
                **sources,
            )
        )
    res = dispatch(
        r, "reverse", base, jobs, layers=(backward,), version="growth.v4.17.0"
    )
    write48(r / "reverse.csv", [x for c in tickers for x in res[c]["out"]])
    write48(r / "focus.csv", detail)
    print(Counter(v["host"] for v in res.values()))
    with gzip.open(r / "paths.csv.gz", "rt", encoding="utf-8-sig") as f:
        paths = [x for x in csv.DictReader(f) if x["ticker"] in tickers]
    write48(r / "detail.csv", paths)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2:])
