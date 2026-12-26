"""独立复算两例并验收整批工件。只读取 V2.7 落盘结果；不导入生产代码，不触发采集。

python3 tests/test_value_panel_hand.py ~/work/data/market-tools/value-6578/v27
"""

from collections import Counter
from datetime import date, datetime
from decimal import Decimal as D
import json
from pathlib import Path
from statistics import median
import sys


def read(path):
    return json.loads(path.read_text(), parse_float=D)


def check(a, b):
    assert abs(a - b) < D("1e-8") * max(1, abs(b)), (a, b)


def beta(rows):
    m = [row[1] for row in rows]
    r = [row[2] for row in rows]
    n = len(rows)
    return (n * sum(x * y for x, y in zip(m, r)) - sum(m) * sum(r)) / (
        n * sum(x * x for x in m) - sum(m) ** 2
    )


def hand(code, inp, market, output):
    x = inp["facts"]
    med = code == "000411.SZ"
    n = inp["share_source"]["raw"]["total_share"] * 10000
    assert n == x["shares"] == (564849146 if med else 419117951)
    sample = [
        beta(market[p["code"]])
        for p in inp["risk_sample"]["peers"]
        if len(market.get(p["code"], [])) == 120
    ]
    assert len(sample) == (23 if med else 35)
    g = D(".015497")
    ke = g + median(sample) * D(".0514")
    debt = x["debt"] + (600000000 if med else 0)
    kd = max(D(".019553"), x["interest"] * 4 / (3 * debt))
    t = x["tax"]
    w = (x["equity"] * ke + debt * kd * (1 - t)) / (x["equity"] + debt)
    y = x["sales"]
    h = x["h1_sales"]
    m = x["ebit"] / y
    da = x["history"]["da"] / h
    lease = x["history"]["lease"] / h
    reserve = (y - x["ebit"] - y * da) / 9
    wc = x["gross_wc"] + x["project_h1"]
    r0 = m * x["ttm"] * (1 - t) / (x["productive"] + x["rou"] + max(0, wc))
    p = x["periods"]
    if med:
        prev = p["20250930"]["revenue"]
        last = p["20251231"]["revenue"]
        u = median(
            [
                last / p["20241231"]["revenue"],
                p["20241231"]["revenue"] / p["20231231"]["revenue"],
                y / prev,
            ]
        )
        sales = [y * last / prev * u**i for i in range(3)]
        retail = D("2009284376.22")
        share = retail / h
        tilt = D("1.1687") * p["20250630"]["revenue"] / h
        gap = (
            1 - D("1815060677.19") / retail - p["20260630"]["grossprofit_margin"] / 100
        ) / (1 - share)
        odds = [retail / (h - retail) * tilt ** min(3, i) for i in range(1, 7)]
        rates = [m + (q / (q + 1) - share) * gap for q in odds]
    else:
        sales = [
            D(10000)
            * median(
                [
                    v["versions"][0]["raw"]["op_rt"]
                    for v in inp["reports"][year]["records"]
                ]
            )
            for year in ("2026", "2027", "2028")
        ]
        assert sales == [6329000000, 7350000000, 8310500000]
        rates = [m] * 6
    growth = sales[2] / sales[1] - 1
    for j in range(1, 4):
        sales.append(sales[-1] * (1 + (growth * (3 - j) + g * j) / 3))
    periods = [sales[0] - y] + sales[1:]
    days = [(date(yr, 12, 31) - date(2026, 12, 25)).days for yr in range(2026, 2032)]

    def pv(margins, discount=w):
        income = [s * margin * (1 - t) for s, margin in zip(periods, margins)]
        spend = periods[0] * (
            (x["capex"] - x["history"]["capex"]) / (y - h) + lease - da
        ) + wc * (sales[0] / x["ttm"] - 1)
        cash = [income[0] - spend]
        for j in range(1, 6):
            change = sales[j] - sales[j - 1]
            physical = (wc * change + x["productive"] * max(change, 0)) / x["ttm"]
            if j <= 3:
                invest = physical
            elif j == 4:
                invest = physical / 2 + income[j] * g / (w + r0)
            else:
                invest = income[j] * g / w
            cash.append(income[j] - invest)
        stub = D(86) / 92
        if med:
            pre = D(300000000) * (206 * D(".0163") + 9 * D(".0139")) / 365
            coupons = (
                D("3523479.45")
                + D(300000000) * (95 * D(".0139") + 45 * D(".0134")) / 365
            )
            loan = (x["interest"] - pre) * stub / 3
            change = cash[0] * stub - loan + (loan + coupons - pre) * t - coupons
        else:
            change = (cash[0] - x["interest"] * (1 - t) / 3) * stub - D("17071712.8")
        bridge = x["cash"] + change + x["nonop"] - reserve - debt - x["nci"]
        factors = [(1 + discount) ** (-D(d) / 365) for d in days]
        explicit = cash[0] * (1 - stub) * factors[0] + sum(
            f * cf for f, cf in zip(factors[1:], cash[1:])
        )
        tv = income[-1] * (1 + g) * (1 - g / w) * factors[-1] / (discount - g)
        return dict(
            value=(explicit + tv + bridge) / n,
            explicit=explicit,
            terminal_pv=tv,
            bridge=bridge,
            cash=cash,
        )

    base = pv(rates)

    def constant(rate):
        return pv([rates[0]] + [rate] * 5)["value"]

    slope = (constant(D(".10")) - constant(D(".05"))) * 20
    implied = D(".05") + (x["price"] - constant(D(".05"))) / slope
    check(constant(implied), x["price"])
    case = output["cases"]["基"]
    check(implied, case["reverse"]["margin"])
    check(base["bridge"], case["bridge"]["adjustment"])
    check(w, case["dcf"]["wacc"])
    for k in ("value", "explicit", "terminal_pv"):
        check(base[k], case["dcf"][k])
    for cf, row in zip(base["cash"], case["flows"]):
        check(cf, row["fcff"])
    stress = {
        "折现+1pp": pv(rates, w + D(".01"))["value"],
        "利润率-1pp": pv([a - D(".01") for a in rates])["value"],
        "回款延长30天": base["value"] - x["ttm"] * 30 / (365 * n),
    }
    if not med:
        stress["车载降价5%等额侵蚀EBIT"] = pv([a - 116001565 / h for a in rates])[
            "value"
        ]
    for label, value in stress.items():
        check(value, case["stress"][label]["value"])
    relative = x["relative"]
    for key in ("peer", "history"):
        check(
            relative["normal_parent"] * relative[key]["median"] / n,
            output["relative"][key]["value"],
        )
    return dict(
        n=n,
        beta=median(sample),
        wacc=w,
        tax=t,
        sales=sales,
        rates=rates,
        **base,
        implied=implied,
        forward=constant(implied),
        stress=stress,
        safety=1 - x["price"] / base["value"],
        upside=base["value"] / x["price"] - 1,
        absolute_error=abs(base["value"] - case["dcf"]["value"]),
    )


def audit(root):
    study = root / "study"
    pub = read(study / "published.json")
    cohort = read(study / "cohort.json")
    formal = read(study / "formal.json")
    seq = read(study / "comparison.json")
    obs = read(study / "observation.json")
    assert len(cohort) == len(set(seq["order"])) == len(seq["order"]) == 450
    assert formal["order"] == [r["code"] for r in cohort]
    assert set(formal["order"]) == set(seq["order"])
    assert Counter(route for x in cohort for route in x["routes"]) == formal["routes"]
    assert len(seq["control"]) == len(seq["research"]) == formal["budget"] == 10
    assert (
        obs["comparison"] == seq
        and obs["anchor_date"] is None
        and not pub["external_delivery"]
    )
    assert not seq["actual_new"] and seq["actual"] == formal["actual"]
    assert len(pub["previous"]) == 9
    assert sum(x["historical"] and x["bridge"] for x in cohort) == 20
    assert (
        set(pub["codes"])
        == {
            x["code"]
            for x in cohort
            if x["historical"]
            and x["bridge"]
            and not x["conditional_only"]
            and x["group"] == "new"
        }
        == set(pub["items"])
    )
    assert len(pub["codes"]) == 16
    grids = Counter()
    residual = []
    market = read(root / "risk.json")["samples"]
    hands = {}
    for code, item in pub["items"].items():
        i = read(study / "inputs" / (code + ".json"))
        x = i["facts"]
        assert item["version"] == pub["version"] == x["model_version"]
        assert (
            datetime.fromisoformat(pub["evidence_at"])
            <= datetime.fromisoformat(item["computed_at"])
            <= datetime.fromisoformat(obs["registered_at"])
            <= datetime.fromisoformat(pub["published_at"])
        )
        if code in pub["previous"]:
            prior = read(root / "prior" / "results" / (code + ".json"))
            assert x["baseline"] == {
                side: c["dcf"] for side, c in prior["cases"].items() if "dcf" in c
            }
        if code in ("688612.SH", "000411.SZ"):
            hands[code] = hand(code, i, market, item)
        for s in item["cases"].values():
            for cell in s["grid"]:
                grids[cell.get("reason", "valid")] += 1
                if "value" in cell:
                    assert cell["wacc"] > cell["g"] >= 0 and cell["roic"] > cell["g"]
                    assert cell["covers"] == (cell["value"] >= x["price"])
            if s["reverse"]["status"] == "唯一":
                residual.append(abs(s["reverse"]["check"] - x["price"]))
            if "dcf" not in s:
                assert s["reason"]
                continue
            d = s["dcf"]
            v = d["value"]
            check(v / x["price"] - 1, s["comparison"]["upside"])
            if v > 0:
                check(1 - x["price"] / v, s["comparison"]["safety"])
            else:
                assert s["comparison"]["safety"] is None
            if "waterfall" in s:
                check(v, s["waterfall"]["V2.6.1"] + sum(s["delta"].values()))
    assert max(residual) < D("1e-8")
    before, after = [
        read(root / "replay" / f"company-packs{tag}.json") for tag in ("-frozen", "")
    ]
    assert {a["code"] for a in after if a.get("outlook_research")} == set(pub["codes"])
    for a, b in zip(before, after, strict=True):
        assert not a.get("outlook_research")
        for key in (
            "code",
            "valuation_model",
            "prior_valuation",
            "risk",
            "routes",
            "selection",
        ):
            assert a[key] == b[key]
    return dict(
        hands=hands,
        grid=grids,
        packs=len(after),
        unique=len(residual),
        max_error=max(residual),
    )


if __name__ == "__main__":
    print(
        json.dumps(audit(Path(sys.argv[1])), indent=2, ensure_ascii=False, default=str)
    )
