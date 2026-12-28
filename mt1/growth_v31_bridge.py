"""在已登记路径上反解量价门槛；不调用估值器。"""

import csv
import gzip
import sys
from pathlib import Path
from .growth_v31 import DOC, save
from .research_work import read


def hurdles(f, asp, fixed_growth):
    keep = 1 - f["variable"] / f["run"]
    current = f["run"] - f["cost"] - f["variable"] - f["fixed"]
    difference = f["nine_core"] + f["q4_core"] - current + fixed_growth * f["fixed"]
    contribution = f["engine"] * keep - f["engine_cost"]
    slope = contribution + asp * f["engine"] * keep
    return dict(
        asp_at_growth10=(difference - 0.1 * contribution) / (1.1 * f["engine"] * keep),
        growth_at_asp=(difference - asp * f["engine"] * keep) / slope
        if slope > 0
        else None,
        volume_slope=slope,
    )


def implied(target, run, engine, asp):
    return (target - run + engine) / (engine * (1 + asp)) - 1


def aggregate(root):
    inputs = read(DOC / "inputs.json")
    references = read(DOC / "analysts.json")
    cases = list(csv.DictReader((root / "scenarios.csv").open(encoding="utf-8-sig")))
    with gzip.open(DOC.parent / "growth-v30/scenarios.csv.gz", "rt") as stream:
        prior = [r for r in csv.DictReader(stream) if r["wacc"] == "0.1"]
    table = []
    for c, x in inputs.items():
        f = x["firm"]
        case = next(r for r in cases if r["ticker"] == c and r["case"] == "ramp")
        table.append(
            dict(
                ticker=c,
                **hurdles(f, -0.03, 0.1),
                max_capex=f["capex_rate"] + float(case["cash"]) / float(case["sales"]),
                delay_to_zero=case["extra_days_to_zero"],
            )
        )
    save(root / "breaks.csv", table)
    rev = []
    for row in references:
        c = row["ticker"]
        if c in inputs:
            f = inputs[c]["firm"]
            run, engine = f["run"], f["engine"]
        else:
            f = read(DOC.parent / "growth-v30/inputs.json")[c]
            run = 4 * (f["sales"] - f["h1"][0])
            engine = (
                run
                * sum(
                    r
                    for r, _, kind in f["products"].values()
                    if kind in ("nand", "dram", "mixed")
                )
                / f["h1"][0]
            )
        rev.append(
            dict(
                **row,
                broker_growth=row["r27"] / row["r26"] - 1,
                qty_at_flat=implied(row["r27"], run, engine, 0),
                qty_at_cut3=implied(row["r27"], run, engine, -0.03),
                qty_at_cut20=implied(row["r27"], run, engine, -0.20)
                if c not in inputs
                else None,
            )
        )
    save(root / "analyst-bridge.csv", rev)
    out = []
    for r in prior:
        if r["case"] in ["flat", "stress", "down40", "up20"]:
            out.append(
                dict(
                    ticker=r["ticker"],
                    case=r["case"],
                    sales26=r["sales26"],
                    core26=r["ebit26"],
                    sales=r["sales27"],
                    core=r["ebit27"],
                    cash=r["fcff27"],
                )
            )
    for r in cases:
        out.append({k: r[k] for k in out[0]})
    save(root / "portfolio.csv", out)


if __name__ == "__main__":
    aggregate(Path(sys.argv[1]))
