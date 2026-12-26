"""开发阶段独立 Decimal 手算。传 study 目录，不调用 mt1 的计算或回放接口。"""

from datetime import date
from decimal import Decimal as D
import json
from pathlib import Path
from statistics import median
import sys


def read(p):
    return json.loads(p.read_text(), parse_float=D)


def beta(rows):
    i = sum(x for _, x, y in rows) / len(rows)
    j = sum(y for _, x, y in rows) / len(rows)
    return sum((x - i) * (y - j) for _, x, y in rows) / sum(
        (x - i) ** 2 for _, x, y in rows
    )


def hand(root, code, market):
    data = read(root / "inputs" / (code + ".json"))
    x = data["facts"]
    intel = code == "000411.SZ"
    n = data["share_source"]["raw"]["total_share"] * 10000
    assert n == x["shares"] == (564849146 if intel else 1506445074)
    betas = [beta(market[c]) for c in x["windows"]["120"]["peers"]]
    g = D(".015497")
    ke = g + D(".0514") * median(betas)
    d = x["debt"] + (600000000 if intel else 0)
    k = max(D(".019553"), x["interest"] * 4 / 3 / d)
    t = x["tax"]
    w = (ke * x["equity"] + k * (1 - t) * d) / (x["equity"] + d)
    y = x["sales"]
    h = x["h1_sales"]
    wc = x["gross_wc"] + x["project_h1"]
    da = x["history"]["da"] / h
    lease = x["history"]["lease"] / h
    reserve = (y - x["ebit"] - da * y) / 9
    m = x["ebit"] / y
    r = m * (1 - t) * x["ttm"] / (x["productive"] + x["rou"] + max(0, wc))
    p = x["periods"]
    if intel:
        prior = p["20250930"]["revenue"]
        growth = median(
            [
                p["20251231"]["revenue"] / p["20241231"]["revenue"],
                p["20241231"]["revenue"] / p["20231231"]["revenue"],
                y / prior,
            ]
        )
        sales = [p["20251231"]["revenue"] * y / prior * growth**i for i in range(3)]
        segment, cost, ratio = map(D, ["2009284376.22", "1815060677.19", "1.1687"])
    else:
        sales = [
            median(
                row["versions"][0]["raw"]["op_rt"] * 10000
                for row in data["reports"][yr]["records"]
                if row["op_rt"] is not None
            )
            for yr in ("2026", "2027", "2028")
        ]
        segment, cost, ratio = map(D, ["9078099306.94", "1867096382.76", ".7164"])
    growth = sales[-1] / sales[-2] - 1
    for i in (1, 2, 3):
        sales.append(sales[-1] * (1 + ((3 - i) * growth + i * g) / 3))
    tilt = ratio * p["20250630"]["revenue"] / h
    gap = (1 - cost / segment - p["20260630"]["grossprofit_margin"] / 100) / (
        1 - segment / h
    )
    mix = [1 / (1 + (h / segment - 1) / tilt ** min(i, 3)) for i in range(1, 7)]

    def value(stress):
        disc = w + D(".01") * stress
        b = D(86) / 92
        extra = stress * x["ttm"] * 30 / 365
        rows = []
        for i, total in enumerate(sales):
            volume = total if i else total - y
            nopat = (
                volume
                * (m + (mix[i] - segment / h) * gap - D(".01") * stress)
                * (1 - t)
            )
            delta = total - (sales[i - 1] if i else x["ttm"])
            turn = wc * delta / x["ttm"]
            cap = (
                x["productive"] * max(delta, 0) / x["ttm"] + volume * max(lease - da, 0)
                if i
                else volume
                * ((x["capex"] - x["history"]["capex"]) / (y - h) + lease - da)
            )
            invest = turn + cap
            if i == 4:
                invest = invest / 2 + nopat * g / (w + r)
            if i == 5:
                invest = nopat * g / w
            days = (date(2026 + i, 12, 31) - date(2026, 12, 25)).days
            fcff = nopat - invest
            factor = (1 + disc) ** (-D(days) / 365)
            rows.append(
                dict(
                    sales=volume,
                    nopat=nopat,
                    wc=turn,
                    investment=invest,
                    fcff=fcff,
                    days=days,
                    pv=fcff * (1 if i else 1 - b) * factor,
                )
            )
        bridge = (
            x["cash"]
            + rows[0]["fcff"] * b
            + x["nonop"]
            - x["nci"]
            - d
            - reserve
            - extra
        )
        if intel:
            pre = D(300000000) * (206 * D(".0163") + 9 * D(".0139")) / 365
            coupons = (
                D("3523479.45")
                + D(300000000) * (95 * D(".0139") + 45 * D(".0134")) / 365
            )
            other = (x["interest"] - pre) * b / 3
            bridge += t * (coupons - pre + other) - coupons - other
        else:
            bridge -= x["interest"] * (1 - t) * b / 3
        explicit = sum(row["pv"] for row in rows)
        terminal = nopat * (1 + g) * (1 - g / w) / (disc - g)
        return dict(
            wacc=disc,
            days30=extra,
            flows=rows,
            bridge=bridge,
            terminal=terminal,
            terminal_pv=terminal * factor,
            explicit=explicit,
            value=(explicit + terminal * factor + bridge) / n,
        )

    old = value(0)
    joint = value(1)
    result = read(root / "results" / (code + ".json"))
    actual = result["tests"]["联合"]
    check = x["saved"]["cases"]["基"]["dcf"]
    assert abs(w - check["wacc"]) < D("1e-14")
    assert abs(old["value"] - check["value"]) < D("1e-10")
    for manual, auto in zip(joint["flows"], actual["flows"], strict=True):
        for field in ("fcff", "nopat", "pv"):
            assert abs(manual[field] - auto[field]) < D(".001")
    for key in ("terminal", "terminal_pv", "explicit"):
        assert abs(joint[key] - actual["dcf"][key]) < D(".001")
    assert abs(joint["bridge"] - actual["bridge"]["adjustment"]) < D(".001")
    err = joint["value"] - actual["value"]
    assert abs(err) < D("1e-10")
    return dict(
        beta=median(betas),
        count=len(betas),
        ke=ke,
        debt=d,
        kd=k,
        tax=t,
        wacc=w,
        shares=n,
        old=old,
        joint=joint,
        change=joint["value"] - old["value"],
        error=err,
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    samples = read(Path(read(root / "manifest.json")["risk"]))["samples"]
    print(
        json.dumps(
            {c: hand(root, c, samples) for c in ("002304.SZ", "000411.SZ")}, default=str
        )
    )
