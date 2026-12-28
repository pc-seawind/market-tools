"""开发验算：只读底稿，独立复核量价、采购结存、税后现金、反解与期望边界。"""

import json
import sys
from pathlib import Path
from math import isclose
from mt1.growth_v30 import INPUT, read, threshold, expected


def eq(a, b):
    assert isclose(a, b, rel_tol=1e-10, abs_tol=1e-4), (a, b)


def verify(root):
    plan = read(root / "plan.json")
    count = cases = 0
    thresholds = {}
    for t, d in read(INPUT).items():
        paths = plan["paths"][t]
        sales = d["sales"] - d["h1"][0]
        exposed = (
            sum(
                r
                for r, c, k in d["products"].values()
                if k in ("mixed", "dram", "nand")
            )
            / d["h1"][0]
        )
        for code in set(paths.values()):
            x = read(root / "paths/results" / (code + ".json"))
            assert x["ticker"] == t
            cases += 1
            q = x["periods"][0]
            if x["scenario"]["q4"] == 1:
                eq(q["revenue"], sales)
                eq(q["cost"], d["cost"] - d["h1"][1])
                eq(q["delta_wc"], 0)
            if code == paths["stress"]:
                eq(
                    x["periods"][1]["revenue"],
                    sales * ((1 - exposed) * 4 + exposed * 1.10 * (0.975 + 0.8 * 3)),
                )
            inv = d["stock"]
            for p in x["periods"]:
                eq(inv + p["purchases"], p["inventory"] + p["cost"] + p["loss"])
                for k in ("revenue", "cost", "inventory"):
                    eq(p[k], sum(segment[k] for segment in p["parts"].values()))
                inv = p["inventory"]
                eq(p["ebit"], p["revenue"] - p["opex"] - p["cost"] - p["loss"])
                tax = max(p["ebit"], 0) * d["tax"] / d["pbt"]
                eq(p["fcff"], p["ebit"] - tax - p["delta_wc"] + p["da"] - p["capex"])
            shares = d["shares_sep"] + sum(d["share_changes"].values())
            for v in x["values"]:
                w = v["wacc"]
                factor = (1 + w) ** (3 / 365)
                e = q["fcff"] * 3 / 92 + sum(
                    r["fcff"] / (1 + w) ** i for i, r in enumerate(x["periods"][1:], 1)
                )
                eq(v["explicit"], e / factor)
                for mode, asset in [
                    ("book", sum(d["asset_proxy"].values())),
                    ("core", 0),
                ]:
                    b = v["bridge"] + asset
                    f = e / factor + b
                    mult = 1 / (factor * (1 + w) ** 5 * w)
                    eq((f + mult * v[mode]["need"]) / shares, d["price"])
                    if p["nopat"] > 0:
                        eq((f + mult * p["nopat"]) / shares, v[mode]["per_share"])
                    else:
                        assert v[mode]["per_share"] is None
                    count += 1
        pair = {
            k: read(root / "paths/results" / (paths[k] + ".json"))
            for k in ["flat", "stress"]
        }
        cut = threshold(
            pair["stress"]["periods"][1]["ebit"],
            pair["flat"]["periods"][1]["ebit"],
            pair["flat"]["ebit26"],
        )
        thresholds[t] = cut
        if cut is not None:
            eq(expected(pair, {"stress": 1 - cut, "flat": cut})["ebit_growth"], 0.0)
    return dict(paths=cases, reverse_tests=count, flat_weight_to_hold_ebit=thresholds)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), indent=2))
