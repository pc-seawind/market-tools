"""V4.10：基数与增长分开。按同一个同行年度传导基数、增长及毛利误差。"""

from statistics import mean, median

if __name__ != "__main__":
    from .growth_v48_worker import reference48, op48, qt48, return48
    from .growth_v49_worker import bridge49, proposal49


def shock410(d, p):
    """原序列的Q4/Q3季节倍率和次年增长倍数误差，不能另抽一家凑毛利。"""
    growth = (1 + d["raw_growth"]) * (1 + p["actual_growth"]) / (
        1 + p["raw_growth"]
    ) - 1
    q = (
        (d["base"] - d["nine"])
        * (p["actual_base"] - p["nine"])
        / (p["base"] - p["nine"])
    )
    base = d["nine"] + q
    gm = proposal49(d)[1]
    mg = proposal49(p)[1]
    m = (
        gm + p["gm1"] - mg
        if (
            gm is not None
            and mg is not None
            and p["gross_at"]
            and p["gross_at"] <= str(d["origin"]) + "1228"
        )
        else None
    )
    return dict(
        peer=p["ticker"],
        vintage=p["origin"],
        s0=base,
        g=growth,
        s1=base * (1 + growth),
        margin=m,
        last=p["available"],
        gm_date=p["gross_at"] if m is not None else None,
    )


def distribution410(panel, d):
    return [shock410(d, p) for p in reference48(panel, d) if p["base"] > p["nine"]]


def loss410(obs, points):
    """等权有限经验分布 CRPS；固定点与同一量纲下绝对误差相同。"""
    v = sorted(points)
    n = len(v)
    return (
        mean(abs(obs - q) for q in v)
        - sum(q * (2 * i - n - 1) for i, q in enumerate(v, 1)) / n**2
    )


def evaluate410(d, items):
    gm = proposal49(d)[1]
    rev = d["base"] * (1 + d["raw_growth"])
    direct = rev * gm if gm is not None else None
    delta = d["gm"] + gm - d["pairgm0"] if gm is not None and d["covered"] else None
    actual = d["actual"]
    truth = d["gm1"] * actual if d["gm1"] is not None else None
    base = d["actual_base"]
    g = d["actual_growth"]
    # 这里是历史经营结果的诊断，不能将当年最终值当作输入。
    ys = [a["s1"] for a in items]
    gs = [a["g"] for a in items]
    gp = [a["s1"] * a["margin"] for a in items if a["margin"] is not None]
    return dict(
        ticker=d["ticker"],
        year=d["origin"],
        held=d["held"],
        covered=d["covered"],
        group=d["group"],
        reports=d["used"],
        pairs=d["cost_n"],
        donors=len({a["peer"] for a in items}),
        draws=len(items),
        gross_draws=len(gp),
        actual_base=base,
        actual=actual,
        g_actual=g,
        gross_actual=truth,
        v41=d["v41"],
        level=d["s1"],
        point=rev,
        gm9=d["gm"],
        gp41=d["v41"] * d["gm"],
        gp_level=d["paired1"] * gm if gm is not None and d["covered"] else None,
        gp_direct=direct,
        gp_movement=rev * delta if delta is not None else None,
        gp_unchanged=rev * d["gm"],
        gp_mean=mean(gp) if gp else None,
        g_point=d["raw_growth"],
        g_mean=mean(gs) if gs else None,
        sales_mean=mean(ys) if ys else None,
        sales_med=median(ys) if ys else None,
        g_p10=qt48(gs, 0.1) if gs else None,
        g_p90=qt48(gs, 0.9) if gs else None,
        g_crps=loss410(g, gs) if g is not None and gs else None,
        sales_crps=loss410(actual, ys) / actual if actual is not None and ys else None,
    )


def path410(x, d, p, method):
    base = op48(x, d, dict(s0=p["s0"], s1=p["s1"], g=p["g"]), "main")
    h = dict(ticker=x["ticker"], method=method, **p, reason=base["reason"])
    if h["reason"]:
        return h
    gm = h["margin"]
    if gm is None:
        return dict(h, reason="同口径毛利未取得")
    if gm > 1:
        return dict(h, reason="转移后成本为负")
    v = bridge49(x, base, gm, method)
    y = h["s1"]
    cash = v["flex_wc"] if v["flex_wc"] is not None else v["fixed_wc"]
    return dict(
        h,
        sales=y,
        gp=gm * y,
        core=v["core"],
        net=v["net"],
        cash=cash,
        fixed_wc=v["fixed_wc"],
        as_is_cash=v["old_cash"],
        as_is_margin=v["old_margin"],
        as_is_core=v["old_core"],
        core0=base["core0"],
        change_cash=cash - v["old_cash"],
        stress=cash - y * 30 / 365,
        units=base["units"],
        tons=base["tons"],
        days=365 * cash / y,
    )


def break410(f, plan, median_gm, tax):
    m = plan["margin"]
    s = plan["sales"]
    op_expense = m * s - plan["core"]

    # 27现金已经扣除投入，28起无增长时净再投资为0。单独换成本，不隐含期末存货释放。
    def after(a):
        return a - tax * max(a, 0)

    grid = []
    for w in (0.08, 0.10, 0.12):
        eq = f["price"] * f["shares"] - f["bridge"]
        n = ((1 + w) * eq - plan["cash"]) * w
        req = n / (1 - tax) if n > 0 else n
        gm = (req + op_expense) / s
        for tag, level in (("held", m), ("history", median_gm)):
            if level is None:
                continue
            steady = after(level * s - op_expense)
            val = (f["bridge"] + (plan["cash"] + steady / w) / (1 + w)) / f["shares"]
            grid.append(
                dict(
                    ticker=plan["ticker"],
                    w=w,
                    case=tag,
                    sales=s,
                    cash=plan["cash"],
                    costs=op_expense,
                    price=f["price"],
                    margin=level,
                    required_margin=gm,
                    spread=level - gm,
                    net=steady,
                    required_net=n,
                    per_share=val,
                    covered=val >= f["price"],
                )
            )
    return grid


def calculate(x, flow=None, perpetuity=None):
    cases = []
    paths = []
    totals = []
    hurdle = []
    norm = []
    drivers = []
    for d in x["points"]:
        samples = distribution410(x["panel"], d)
        cases.append(evaluate410(d, samples))
        if d["origin"] != 2026:
            continue
        s = d["base"] * (1 + d["raw_growth"])
        # 无配对报告的德明利用已算存货成本，不把9M毛利冒充卖方。
        if d["covered"]:
            gm = d["pairgm1"]
        else:
            gm = x["inventory_gm"]
        point = dict(
            peer=None,
            vintage=None,
            s0=d["base"],
            g=d["raw_growth"],
            s1=s,
            margin=gm,
            last=None,
            gm_date=None,
        )
        plan = path410(x, d, point, "rebased")
        paths.append(plan)
        parts = []
        for z in samples:
            part = path410(x, d, z, "replay")
            paths.append(part)
            if not part["reason"]:
                parts.append(part)
        for mode, data in (("rebased", [plan]), ("replay", parts)):
            if not data or data[0]["reason"]:
                continue
            f = x["f"]
            totals.append(
                dict(
                    ticker=x["ticker"],
                    method=mode,
                    count=len(data),
                    total=1 if mode == "rebased" else len(samples),
                    **{
                        k: mean(a[k] for a in data)
                        for k in (
                            "s0",
                            "g",
                            "sales",
                            "gp",
                            "core",
                            "net",
                            "cash",
                            "stress",
                            "core0",
                            "as_is_cash",
                            "as_is_core",
                        )
                    },
                    covariance=mean(a["sales"] for a in data)
                    - mean(a["s0"] for a in data) * (1 + mean(a["g"] for a in data)),
                    positive=sum(a["cash"] > 0 for a in data),
                    core_yoy=mean(a["core"] / a["core0"] - 1 for a in data)
                    if min(a["core0"] for a in data) > 0
                    else None,
                )
            )
            one = totals[-1]
            for w in (0.08, 0.10, 0.12):
                for r in (0.15, 0.20, 0.30):
                    v = return48(
                        f,
                        w,
                        r,
                        one["core"],
                        one["net"],
                        one["cash"],
                        f["shares"],
                        f["bridge"],
                        f["fx"],
                    )
                    hurdle.append(
                        dict(ticker=x["ticker"], mode=mode, sales=one["sales"], **v)
                    )
        if not plan["reason"]:
            med = (
                median(a["margin"] for a in x["hist_m"])
                if len(x["hist_m"]) == 3
                else None
            )
            norm += break410(x["f"], plan, med, x["f"]["tax"])
            drivers += x["hist_m"]
    return dict(
        code=x["code"],
        oos=cases,
        paths=paths,
        estimates=totals,
        requirements=hurdle,
        steady=norm,
        medians=drivers,
    )
