"""跨公司同行斜率与年报、卖方两年滚动检验，金额为元，误差按实际收入标准化。"""

from statistics import mean, median
from math import log, exp


def slope411(rows, x, y):
    d = sum(r[x] ** 2 for r in rows)
    if d > 0:
        return sum(r[x] * r[y] for r in rows) / d


def fit411(data, cut):
    known = [v for v in data if v["at"] <= cut]
    return dict(
        last=max((v["at"] for v in known), default=None),
        cut=cut,
        size=len(known),
        issuers=len({v["ticker"] for v in known}),
        growth=slope411(known, "x", "y"),
        margin=slope411(known, "dev", "ret"),
    )


def test411(case, training):
    r = case["anchor"][-1]
    h = median(q["m"] for q in case["anchor"][:-1])
    fit = fit411(training, case["cut"])
    if fit["growth"] is None or fit["margin"] is None:
        return
    g = log(r["s"] / case["anchor"][-2]["s"])
    for method in ("fit", "flat", "carry", "normal", "fit_g", "fit_m"):
        sales = r["s"]
        last = sales
        rate = g
        peak = sales
        m = r["m"]
        total = 0
        actual = 0
        lag_m = m
        for j, o in enumerate(case["future"], 1):
            if method in ("fit", "fit_g"):
                rate *= fit["growth"]
            elif method != "carry":
                rate = 0
            sales *= exp(rate)
            if method in ("fit", "fit_m"):
                m = h + (m - h) * fit["margin"]
            elif method == "normal":
                m = h
            ebit = sales * (m - r["ex"])
            after = ebit - max(ebit, 0) * 0.20
            result = dict(
                ticker=r["ticker"],
                held=r["held"],
                group=r["group"],
                year=r["year"],
                steps=j,
                method=method,
                origin=r["at"],
                actual=o["at"],
                **fit,
                s0=r["s"],
                s1=o["s"],
                m1=o["m"],
                sales=sales,
                gm=m,
                s_err=sales / o["s"] - 1,
                m_err=m - o["m"],
                gp_err=sales * m / o["s"] - o["m"],
                core=ebit,
            )
            if "operating" in o:
                result["op_err"] = (ebit - o["operating"]) / o["s"]
            if "pfa" in r:
                fixed = r["pfa"] * max(0, sales - peak) / r["s"]
                recv = r["recv"] * (sales - last) / r["s"]
                stk = r["stock"] * (sales * (1 - m) - last * (1 - lag_m)) / r["c"]
                k = fixed + recv + stk
                total += after - k
                result.update(
                    fixed=fixed,
                    customer=recv,
                    stock=stk,
                    ic=k,
                    net=after,
                    cash=after - k,
                    cumulative=total,
                )
                if "cash" in o:
                    result.update(
                        cf=o["cash"],
                        cash_err=(after - k - o["cash"]) / o["s"],
                        cash_no_k=(after - o["cash"]) / o["s"],
                    )
                    if "cash" in r:
                        result["cash_lag"] = (r["cash"] - o["cash"]) / o["s"]
                    if actual is not None:
                        actual += o["cash"]
                        result.update(
                            realized=actual,
                            cum_err=(total - actual)
                            / sum(f["s"] for f in case["future"][:j]),
                        )
                else:
                    actual = None
            last = sales
            lag_m = m
            peak = max(peak, sales)
            yield result


def predict411(r, j, forecasts):
    p = r[f"p{j}"]
    m = r[f"m{j}"]
    past = [
        v
        for v in forecasts
        if not v["held"]
        and v["ticker"] != r["ticker"]
        and v.get(f"last{j}")
        and v[f"last{j}"] <= r["cut"]
        and v["origin"] < r["origin"]
    ]
    s = r.get(f"actual{j}")
    gm = r.get(f"gm{j}")
    cf = r.get(f"cf{j}")
    common = dict(
        ticker=r["ticker"],
        held=r["held"],
        group=r["group"],
        year=r["origin"],
        steps=j,
        ids=r["ids"],
        cut=r["cut"],
        n=r["n"],
        actual=s,
        truth_gm=gm,
        cf=cf,
        known=r["known"],
        last=r.get(f"last{j}"),
        donors=len(past),
        firms=len({a["ticker"] for a in past}),
        trained=max((a[f"last{j}"] for a in past), default=None),
    )

    def result(name, a, b, gp=None, cash=None):
        z = dict(
            common,
            method=name,
            sales=a,
            margin=b,
            gp=gp if gp is not None else a * b,
            cash=cash,
        )
        if s is not None:
            z.update(s_err=a / s - 1, m_err=b - gm, gp_err=z["gp"] / s - gm)
            if cash is not None and cf is not None:
                z["cf_err"] = cash / s - cf
        return z

    yield result("ratio", p, m, cash=r.get(f"fc_{j}"))
    yield result("quoted", r[f"r{j}"], m)
    yield result("base", r["base"], r["gm9"])
    if j == 2:
        yield result("flat2", r["p1"], r["m1"])
        yield result("again", r["p1"] * (1 + r["g1"]), r["m1"])
    if past:
        values = [
            (
                p * a[f"actual{j}"] / a[f"p{j}"],
                m + a[f"gm{j}"] - a[f"m{j}"],
                a.get(f"cf{j}"),
            )
            for a in past
        ]
        cash = [a * d for a, b, d in values if d is not None]
        yield result(
            "analog",
            mean(a for a, b, d in values),
            mean(b for a, b, d in values),
            mean(a * b for a, b, d in values),
            mean(cash) if cash else None,
        )
        yield result(
            "median",
            median(a for a, b, d in values),
            median(b for a, b, d in values),
            median(a * b for a, b, d in values),
        )
        peers = sorted({a["ticker"] for a in past})
        all_means = []
        for name in peers:
            group = [
                v for v, q in zip(values, past, strict=True) if q["ticker"] == name
            ]
            all_means.append(
                (
                    mean(a for a, b, d in group),
                    mean(b for a, b, d in group),
                    mean(a * b for a, b, d in group),
                )
            )
        yield result("balanced", *(mean(g[i] for g in all_means) for i in range(3)))


def calculate(x, flow=None, perpetuity=None):
    c = x["code"]
    labels = x["training"]
    out = [d for target in x["samples"] for d in test411(target, labels)]
    multi = [
        d
        for r in x["forecasts"]
        if r["ticker"] == c
        for j in (1, 2)
        for d in predict411(r, j, x["forecasts"])
    ]
    return dict(
        code=c,
        back=out,
        multi=multi,
        fit=dict(ticker=c, group=x["group"], **fit411(labels, "20261228")),
    )
