"""只读投影核算。两年投资后收入与毛利固定，2028→永续是同一平值年金。"""

from pathlib import Path
import sys
import csv
from math import isclose


def raw(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def audit(root):
    focus = {x["ticker"]: x for x in raw(root / "focus.csv")}
    results = []
    for v in raw(root / "owner.csv"):
        if not v["v"] or v["gm_case"] != "Q3" or v["case"] not in ("减半", "联压"):
            continue
        x = focus[v["ticker"]]
        s0, ex, shares, b, cash, debt, kf, kd, ki, cost, p = [
            float(x[t])
            for t in [
                "s0",
                "ex",
                "units",
                "bridge",
                "excess",
                "debt",
                "kf",
                "kd",
                "ki",
                "gm",
                "price",
            ]
        ]
        tax, m, w, d, g1, g2 = [
            float(v[t]) for t in ["tax", "gm", "w", "delay", "g1", "g2"]
        ]
        if v["share"]:
            b = cash - debt
        ratio = float(v["share"] or 1)

        def price(g, h, rate, extra=0):
            a, b2 = s0 * (1 + g), s0 * (1 + g) * (1 + h)
            n1 = (
                a * (rate - float(x["variable"]) - extra)
                - (ex - float(x["variable"])) * max(s0, a)
            ) * (1 - tax)
            n2 = (
                b2 * (rate - float(x["variable"]) - extra)
                - (ex - float(x["variable"])) * max(s0, a, b2)
            ) * (1 - tax)
            k = (
                kf * (max(s0, a, b2) - s0)
                + max(0, (a - s0) * kd + (a * (1 - rate) - s0 * (1 - cost)) * ki)
                + max(0, (b2 - a) * (kd + (1 - rate) * ki) + b2 * d / 365)
            )
            return ((n1 - k + n2 / w) / (1 + w) + b) * ratio / shares

        value = price(g1, g2, m)
        assert isclose(value, float(v["v"]), abs_tol=1e-7), (
            x["name"],
            v["case"],
            value,
            v["v"],
        )

        def critical(func, lo, hi):
            if func(lo) >= p:
                return lo
            if func(hi) < p:
                return None
            for _ in range(55):
                mid = (lo + hi) / 2
                if func(mid) >= p:
                    hi = mid
                else:
                    lo = mid
            return hi

        g = critical(lambda t: price(t, t, m), 0, 2)
        req = critical(lambda t: price(g1, g2, t), ex, 1)
        results.append(
            dict(
                ticker=v["ticker"],
                name=x["name"],
                case=v["case"],
                market=p,
                sales_growth=g,
                s28=s0 * (1 + g) ** 2 if g is not None else None,
                minimum_gm=req,
                check=value,
                v_extra1=price(g1, g2, m, 0.01),
                v_extra3=price(g1, g2, m, 0.03),
                v_2028_0=price(0, 0, m),
            )
        )
    return results


if __name__ == "__main__":
    rows = audit(Path(sys.argv[1]))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
