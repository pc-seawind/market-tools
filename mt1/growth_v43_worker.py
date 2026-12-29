"""V4.3：把收入毛利双增与现金兑现拆开估计；以行业过往兑现检验毛利持续性。"""

from bisect import bisect_left, bisect_right
from math import exp


def dot43(x, y):
    return sum(a * b for a, b in zip(x, y, strict=True))


def logistic43(score):
    if score < 0:
        p = exp(score)
        return p / (1 + p)
    return 1 / (1 + exp(-score))


def solve43(h, b):
    # Hessian 加单位阵后正定。对称消元，不以迭代初值冒充收敛解。
    n = len(b)
    for j in range(n):
        for i in range(j + 1, n):
            a = h[i][j] / h[j][j]
            for k in range(j, n):
                h[i][k] -= a * h[j][k]
            b[i] -= a * b[j]
    for i in reversed(range(n)):
        b[i] = (b[i] - dot43(h[i][i + 1 :], b[i + 1 :])) / h[i][i]
    return b


def features43(a):
    z = a["z"]
    return [z[0], z[2], z[3], z[9], z[10] - z[11], z[11]]


def dual43(a):
    return a["u"] > 0 and exp(a["u"]) * a["gm1"] > a["gm"]


def history43(panel, t):
    cut = f"{t}1228"
    return [
        a
        for a in panel
        if not a["held"]
        and a["year"] < t
        and a["date"]
        and a["date"] <= cut
        and not (a["scope"] and a["scope"] <= cut)
    ]


def cash43(panel, forecast):
    t = forecast[0]["year"]
    pool = history43(panel, t)
    train = [a for a in pool if dual43(a)]

    def describe(a):
        rank = [
            (bisect_left(c, y) + bisect_right(c, y)) / len(c) - 1
            for c, y in zip(columns, features43(a), strict=True)
        ]
        return [1] + [int(a["group"] == g) for g in groups] + rank

    groups = sorted({a["group"] for a in pool})
    columns = [sorted(x) for x in zip(*(features43(a) for a in train), strict=True)]
    design = [describe(a) for a in train]
    y = [int(a["cashrate"] > 0) for a in train]
    n = len(design[0])
    b = [0.0] * n
    for _ in range(40):
        pred = [logistic43(dot43(x, b)) for x in design]
        grad = b.copy()
        h = [[float(i == j) for i in range(n)] for j in range(n)]
        for x, p, yi in zip(design, pred, y, strict=True):
            for i in range(n):
                grad[i] += x[i] * (p - yi)
                for j in range(n):
                    h[i][j] += p * (1 - p) * x[i] * x[j]
        step = solve43(h, grad)
        b = [x - y for x, y in zip(b, step, strict=True)]
        if max(map(abs, step)) < 1e-10:
            break
    else:
        raise ArithmeticError("现金模型未收敛")
    rows = []
    for r in forecast:
        a = next(a for a in panel if a["id"] == r["ticker"] and a["year"] == t)
        x = describe(a)
        q = logistic43(dot43(b, x))
        actual = int(dual43(a) and a["cashrate"] > 0) if a["date"] else None
        rows.append(
            dict(
                ticker=a["id"],
                group=a["group"],
                task=a["task"],
                year=t,
                train=len(pool),
                dual_train=len(train),
                issuers=len({v["id"] for v in train}),
                last_label=max(v["date"] for v in train),
                p_dual=r["joint"],
                p_cash_given_dual=q,
                p_all=q * r["joint"],
                sector=r["prior"],
                previous=r["both"],
                real=actual,
                real_seen=a["date"],
                feature_ranks="|".join(f"{v:.6f}" for v in x[-6:]),
            )
        )
    return rows, dict(
        year=t,
        task=panel[0]["task"],
        observations=len(y),
        n_true=sum(y),
        **dict(
            zip(
                [
                    "intercept",
                    *groups,
                    "growth",
                    "margin",
                    "dmargin",
                    "receipts",
                    "surplus",
                    "capex",
                ],
                b,
                strict=True,
            )
        ),
    )


def phase43(g, h, y):
    # 与本公司过去三年中位数比：保持或强化 / 部分回归 / 回到或穿过原中枢。
    if g == h:
        return None
    k = (y - h) / (g - h)
    return "extend" if k >= 1 else "partial" if k > 0 else "cross"


def slope43(train):
    variance = sum((a["gm"] - a["center"]) ** 2 for a in train)
    if variance == 0:
        return None
    return (
        sum((a["gm"] - a["center"]) * (a["target"] - a["center"]) for a in train)
        / variance
    )


def persist43(panel):
    out = []
    for r in panel:
        if not r["held"] or r["year"] < 2020:
            continue
        sample = history43(panel, r["year"])
        if not sample:
            continue
        coef = slope43(sample)
        ids = sorted({a["id"] for a in sample})
        jack = [slope43([a for a in sample if a["id"] != c]) for c in ids]
        jack = [v for v in jack if v is not None]
        center = r["center"]
        d = r["gm"] - center
        peers = [a for a in sample if d * (a["gm"] - a["center"]) > 0]
        phases = [phase43(a["gm"], a["center"], a["target"]) for a in peers]
        deltas = [a["gm"] - a["center"] for a in sample]
        lo, hi = min(deltas), max(deltas)
        out.append(
            dict(
                ticker=r["id"],
                year=r["year"],
                horizon=r["horizon"],
                group=r["group"],
                period=r["year"] + r["horizon"],
                gm=r["gm"],
                center=center,
                d=d,
                n=len(sample),
                issuers=len(ids),
                last_date=max(v["date"] for v in sample),
                min_d=lo,
                max_d=hi,
                extrapolated=not lo <= d <= hi,
                alpha=coef,
                alpha_drop_min=min(jack, default=None),
                alpha_drop_max=max(jack, default=None),
                fitted=center + coef * d if coef is not None else None,
                similar=len(peers),
                similar_ids=len({a["id"] for a in peers}),
                extend=phases.count("extend"),
                partial=phases.count("partial"),
                cross=phases.count("cross"),
                actual=r["target"],
                observed=r["date"],
            )
        )
    return out


def cash_bridge43(f, revenue, gm):
    core = revenue * (gm - f["variable"]) - f["fixed"]
    return core - max(0, core) * f["tax"]


def price43(f, scenario, margins, mode, w):
    # 2027沿用原经营现金。2028/29/30起平稳，不把库存账面折价误作现金流入。
    sales = scenario["sales"]
    base_gm = (scenario["core"] + f["fixed"]) / sales + f["variable"]
    cost = sales * (1 - base_gm)
    prev_s, prev_c = sales, cost
    present = scenario["cash"] / (1 + w)
    rows = []
    for i, g in enumerate(margins, 2):
        if g >= 1:
            raise ValueError("毛利外推超过收入")
        s = sales if mode == "cost" else cost / (1 - g)
        c = s * (1 - g)
        after = cash_bridge43(f, s, g)
        wc = f["recv"] * (s - prev_s) / f["run"] + f["netstock"] * (c - prev_c) / (
            f["run"] * f["cost_rate"]
        )
        cf = after - wc
        present += cf / (1 + w) ** i
        rows.append(
            dict(
                year=2026 + i,
                gm=g,
                sales=s,
                cost=c,
                nopat=after,
                working_capital=wc,
                cash=cf,
            )
        )
        prev_s, prev_c = s, c
    if after <= 0:
        return None, rows
    terminal = after / w / (1 + w) ** i
    return (f["bridge"] + present + terminal) / (f["shares"] * f["fx"]), rows


def hurdle43(f, p, margins, mode, w):
    # 只替换末年及永久毛利率。经营利润转正前不给永续值。
    def enough(g):
        v, _ = price43(f, p, [*margins[:-1], g], mode, w)
        return v is not None and v >= f["price"]

    if not enough(0.999999):
        return None
    a, b = 0.0, 0.999999
    for _ in range(64):
        m = (a + b) / 2
        if enough(m):
            b = m
        else:
            a = m
    return b


def cycle43(x):
    f, p = x["f"], x["p"]
    centers = x["margins"]
    conditions = [
        ("normal", [centers["center"]] * 3),
        ("peer", [centers["y2"], centers["y3"], centers["center"]]),
        (
            "one_year",
            [
                (p["core"] + f["fixed"]) / p["sales"] + f["variable"],
                centers["center"],
                centers["center"],
            ],
        ),
    ]
    out = []
    flows = []
    for name, levels in conditions:
        for mode in ("price", "cost"):
            for w in (0.08, 0.10, 0.12):
                v, lines = price43(f, p, levels, mode, w)
                required = hurdle43(f, p, levels, mode, w)
                out.append(
                    dict(
                        ticker=x["ticker"],
                        case=name,
                        move=mode,
                        w=w,
                        price=f["price"],
                        value=v,
                        required_gm=required,
                        normal_gm=centers["center"],
                        required_asset=(f["price"] - v) * f["shares"] * f["fx"]
                        if v is not None
                        else None,
                        cover=v >= f["price"] if v is not None else None,
                    )
                )
                if w == 0.10:
                    flows.extend(
                        dict(ticker=x["ticker"], case=name, move=mode, **row)
                        for row in lines
                    )
    return out, flows


def calculate(x, flow=None, perpetuity=None):
    kind = x["kind"]
    out = {"code": x["code"]}
    if kind == "cash":
        out["cash"], out["fit"] = cash43(x["panel"], x["predictions"])
    elif kind == "phase":
        out["persistence"] = persist43(x["panel"])
    elif kind == "cycle":
        out["prices"], out["flows"] = cycle43(x)
    else:
        raise KeyError(kind)
    return out
