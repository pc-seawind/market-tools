"""V4.6–4.7：成对报告，按当时已公布的其他公司年拟合，不以本公司兑现拟本公司。"""

if __name__ != "__main__":
    from .growth_v37_worker import storage
    from .growth_v44_worker import scale44
    from .growth_v43_cross import compare43


def combine46(train):
    den = 0.0
    numerator = 0.0
    for a in train:
        change = (a["broker"] - a["v41"]) / a["base"]
        numerator += change * (a["actual"] - a["v41"]) / a["base"]
        den += change**2
    return min(1, max(0, numerator / den)) if den else None


def fit46(rows, r):
    permitted = [
        a
        for a in rows
        if a["ticker"] != r["ticker"]
        and a["origin"] < r["origin"]
        and a["actual_at"]
        and a["actual_at"] <= str(r["origin"]) + "1228"
        and a["broker"] is not None
    ]
    group = sorted({a["ticker"] for a in permitted})
    yrs = sorted({a["origin"] for a in permitted})
    alpha = combine46(permitted)
    sensitivity = [
        w
        for w in [
            combine46([a for a in permitted if a[k] != key])
            for k, g in [("origin", yrs), ("ticker", group)]
            for key in g
        ]
        if w is not None
    ]
    F = r["broker"]
    h = r["v41"]
    combo = (1 - alpha) * h + alpha * F if F is not None and alpha is not None else None
    return dict(
        train=len(permitted),
        firms=len(group),
        last=max((a["actual_at"] for a in permitted), default=None),
        alpha=alpha,
        min_alpha=min(sensitivity, default=None),
        max_alpha=max(sensitivity, default=None),
        blend=combo,
        low_level=min(h + a * (F - h) for a in sensitivity)
        if F is not None and sensitivity
        else None,
        high_level=max(h + a * (F - h) for a in sensitivity)
        if F is not None and sensitivity
        else None,
    )


def memory46(x, level, driver):
    d = x["details"]
    annual = (d["sales"] - d["h1"][0]) * 4
    residual = exposure = 0.0
    for revenue, _, kind in d["products"].values():
        amount = annual * revenue / d["h1"][0]
        if kind in ("nand", "dram", "mixed"):
            p0, p1 = driver[kind]
            exposure += amount * (1 + 0.25 * p0 + 0.75 * p1)
        else:
            residual += amount
    mult = (level - residual) / exposure
    if mult <= 0:
        raise ValueError("目标金额不覆盖固定项")
    path = storage(d, dict(driver, delivery=mult - 1))
    return dict(
        units=mult,
        sales=path["sales"],
        core=path["core"],
        cash=path["cash"],
        wc=path["wc"],
        cost=path["cost"],
        tons=None,
    )


def operating46(x, level, mode):
    if "storage" in x:
        return memory46(x, level, x["storage"][mode])
    d = x["details"]
    a = x["assets"]
    p = dict(q4=d["q4"], sales=[level], price_factor=1.0)
    if "quarter_tons" in a:
        fee = 5000 if mode == "premium" else 0
        metal = 10000 if mode == "metal" else 0
        price = d["engine"] / (4 * a["quarter_tons"]) + fee + metal
        quantity = (level - d["run"] + d["engine"]) / price
        p.update(tons=[quantity], fee=fee, metal=metal)
    elif mode == "discount":
        p["price_factor"] = 0.97
    if mode == "main" and str(level) in x["cached"]:
        line = x["cached"][str(level)]
    else:
        line = scale44(x, p, "scale")[0]
    return dict(
        units=line["vol"],
        sales=line["sales"],
        core=line["core"],
        cash=line["cash"],
        wc=line["delta_wc"],
        cost=line["cost"],
        tons=line["tons"],
    )


def forecast46(x, r, fit):
    if r["origin"] != 2026:
        return []
    t = x["ticker"]
    f = x["f"]
    w = fit["alpha"] if r["firms_now"] else 0
    modes = (
        list(x["storage"])
        if "storage" in x
        else (
            ["main", "metal", "premium"] if t == "301511.SZ" else ["main", "discount"]
        )
    )
    out = []
    points = [("history", r["v41"], 1 - w)] + [
        (row["key"], row["next"], w / r["firms_now"]) for row in x["brokers"]
    ]
    for mode in modes:
        paths = []
        for name, level, weight in points:
            p = operating46(x, level, mode)
            paths.append(
                dict(ticker=t, scenario=mode, branch=name, coefficient=weight, **p)
            )
        result = {
            k: sum(a[k] * a["coefficient"] for a in paths)
            if paths[0][k] is not None
            else None
            for k in ("units", "sales", "core", "cash", "wc", "cost", "tons")
        }
        paths.append(
            dict(ticker=t, scenario=mode, branch="combined", coefficient=1.0, **result)
        )
        for a in paths:
            a.update(
                growth=a["sales"] / f["base"] - 1,
                core_growth=a["core"] / f["core26"] - 1,
                extra_days=365 * a["cash"] / a["sales"],
                delay30=a["cash"] - 30 * a["sales"] / 365,
                gross=1 - a["cost"] / a["sales"],
            )
        out += paths
    return out


def calculate(x, flow=None, perpetuity=None):
    if x["kind"] == "recover":
        c = x["row"]
        g = compare43(x["train"], x["point"], x["forecast"], x["past"])["new_growth"]
        return dict(code=x["code"], v43=c["base"] * (1 + g) if g is not None else None)
    r = x["row"]
    fit = fit46(x["allrows"], r)
    return dict(
        code=x["code"], prediction=dict(**r, **fit), paths=forecast46(x, r, fit)
    )
