"""开发期独立交付复核：不用经济利润模型，直接折算利润与增量资本的跨期差。"""

import csv
import json
from math import isclose
from pathlib import Path

BASE = Path(__file__).resolve().parents[1] / "docs/growth-v411"


def read416(file):
    with (BASE / (file + ".csv")).open(encoding="utf-8-sig") as fp:
        return list(csv.DictReader(fp))


def main():
    def compare(a, b):
        assert isclose(a, float(b), abs_tol=1e-9, rel_tol=1e-10), (a, b)

    tests = read416("rent/tests")
    annual = {
        r["ticker"]: r
        for r in read416("path/annual")
        if r["case"] == "link" and r["year"] == "2028"
    }
    plans = {r["ticker"]: r for r in read416("path/inputs")}
    h = 0
    for r in tests:
        if not r["n"] or not r["coef"]:
            continue
        assert r["last"] <= r["cut"] < r["closed"] and r["opened"] <= r["cut"]
        train = [
            a
            for a in tests
            if a["group"] == r["group"]
            and a["company"] != r["company"]
            and a["held"] == "False"
            and a["closed"] <= r["cut"]
            and a["length"] == "1"
        ]
        assert len(train) == int(r["n"])
        compare(
            sum(float(a["origin_e"]) * float(a["future_e"]) for a in train)
            / sum(float(a["origin_e"]) ** 2 for a in train),
            r["coef"],
        )
        h += 1
    total, root, product = 0, 0, 0
    biggest = 0
    for s in read416("rent/stress"):
        if not s["years"]:
            continue
        t = s["ticker"]
        z = plans[t]
        y = annual[t]
        w = float(s["w"])
        k = float(y["unit_k"])
        price = float(z["price"])
        size = float(z["units"])
        v = 1 + w
        end = int(s["years"])
        # 逐期归入折现后的经营利润，扣除先投入的扩张资本，不计算经济利润现值。
        initial = (
            float(z["bridge"])
            + (float(z["cash"]) - float(y["k"])) / v
            + float(y["n"]) / v**2
        )

        def trial(prop):
            amt = initial
            sale = float(y["s"])
            roc = float(y["unit_roc"])
            spd = float(s["speed"])
            inc = float(y["g"])
            for j in range(1, 600):
                change = sale * ((1 + inc) ** (spd**j) - 1) if j <= end else 0
                sale += change
                roc = w + (roc - w) * prop
                amt += sale * roc * k / v ** (j + 2) - change * k / v ** (j + 1)
            return amt / size

        compare(trial(1), s["full"])
        compare(trial(0), s["zero"])
        total += 1
        if s["check"]:
            x = trial(float(s["required"]))
            compare(x, price)
            biggest = max(biggest, abs(x - price))
            root += 1
        if s["life_exact"]:

            def project(L):
                old = float(y["s"])
                capital = []
                for j in range(1, end + 1):
                    new = old * ((1 + float(y["g"])) ** (float(s["speed"]) ** j))
                    capital.append(k * (new - old))
                    old = new
                val = initial
                for j in range(1, 601):
                    n = float(y["n"]) + sum(
                        cap * (float(y["unit_roc"]) if j - pos <= L else w)
                        for pos, cap in enumerate(capital[:j])
                    )
                    val += n / v ** (j + 2) - (
                        capital[j - 1] / v ** (j + 1) if j <= end else 0
                    )
                return val / size

            life = int(s["life"])
            compare(project(life - 1), s["prior_life_price"])
            compare(project(life), s["life_price"])
            assert float(s["prior_life_price"]) < price <= float(s["life_price"])
            product += 1
    print(
        json.dumps(
            dict(
                rent_transfers=h,
                paths=total,
                roots=root,
                finite_lives=product,
                worst_per_share=biggest,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
