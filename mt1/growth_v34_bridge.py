"""不重算经营路径：将统计均值反解为必要量、价和现金约束。"""

import csv
import sys
from statistics import mean, median
from pathlib import Path
from .research_work import read
from .growth_v31 import save
from .data import atomic_json


def table(path):
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def inverse(a, b, ya, yb, want):
    return a + (want - ya) * (b - a) / (yb - ya)


def reconcile(root):
    models = table(root / "forecasts.csv")
    cases = {(r["ticker"], r["case"]): r for r in table(root / "cases.csv")}
    inputs = read(root / "assumptions.json")
    rows = []
    for c, x in inputs.items():
        f = x["firm"]
        t = cases[c, "transmit"]

        def get(label, k):
            return float(cases[c, label][k])

        def pred(dim, k):
            return float(
                next(
                    r[k]
                    for r in models
                    if r["task"] == "FY"
                    and r["ticker"] == c
                    and r["year"] == "2026"
                    and int(r["dim"]) == dim
                )
            )

        sales = get("transmit", "sales")
        core = get("transmit", "core")
        old = get("transmit", "base_core")
        base = get("transmit", "base")
        s = x["tests"]["transmit"]
        stats = {}
        if c.endswith("HK"):
            threshold = inverse(
                s["price"] / 2, s["price"], get("half_price", "core"), core, old
            )
            stats["phone_pc_asp_to_hold_core"] = threshold
        else:
            expected = pred(10, "sales")
            gross = pred(10, "gross")
            if x["sector"] == "memory":
                variable = sum(f["expenses"][:2]) / f["sales"]
                fixed = sum(f["expenses"][2:]) * 4 / 3
                # 同一售价路径，量与收入线性；跨越条件供给时仅标缺口。
                req = inverse(0.15, 0.275, sales, get("scarcity", "sales"), expected)
                stats.update(required_volume=req, volume_cap_gap=req - 0.275)
            else:
                variable = f["variable"] / f["run"]
                fixed = f["fixed"]
                req = (expected / base - 1) * f["run"] / f["engine"]
                stats.update(
                    required_volume=req,
                    relative_share_if_fully_exposed=(1 + req) / (1 + s["market"]) - 1,
                )
            stats.update(
                own=pred(6, "expected"),
                augmented=pred(10, "expected"),
                expected_gross=gross,
                expected_core=gross - variable * expected - fixed,
                gross_rate_of_means=gross / expected,
                required_margin_to_hold_core=(old + fixed) / expected + variable,
                implied_gp_minus_scenario=gross - (sales - get("transmit", "cost")),
            )
        rows.append(
            dict(
                ticker=c,
                name=t["name"],
                unit=t["unit"],
                base=base,
                base_core=old,
                industry_growth=sales / base - 1,
                industry_sales=sales,
                industry_core=core,
                industry_cash=get("transmit", "cash"),
                stress_core=get("strain", "core"),
                stress_cash=get("strain", "cash"),
                **stats,
            )
        )
    fields = list(dict.fromkeys(k for r in rows for k in r))
    save(root / "bridge.csv", [{k: r.get(k) for k in fields} for r in rows])
    matched = table(root / "matched.csv")
    summary = {}
    for source in ("previous", "now"):
        e = [float(r[source]) - float(r["actual"]) for r in matched]
        summary[source] = dict(
            n=len(e),
            mae=mean(map(abs, e)),
            median_absolute=median(map(abs, e)),
            under=sum(x < 0 for x in e),
            bias=mean(e),
        )
    summary["closer"] = sum(
        abs(float(r["now"]) - float(r["actual"]))
        < abs(float(r["previous"]) - float(r["actual"]))
        for r in matched
    )
    atomic_json(root / "paired.json", summary)


if __name__ == "__main__":
    reconcile(Path(sys.argv[1]))
