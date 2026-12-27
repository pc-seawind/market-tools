"""仅计算新路径。保存的旧现金流用于纯折现，回报变动另算再投资。"""

from statistics import median

if __package__:
    from .value_joint_model import weighted
    from .value_panel_model import schedule, bridge27, invert, margins
    from .value_intrinsic import perpetuity
    from .value_outlook_model import operating_path, discount


def alternative(x, a):
    d, e, t = a["interest_base"], x["market_equity"], a["tax"]
    rates = x["rates"]
    implied = x["interest"] * 4 / 3 / d if d else None

    def cost(b, kd=implied, shield=t, equity=e, curve=rates):
        if b is None:
            return dict(reason="窗口不足")
        return weighted(curve, b, d, equity, kd, shield)

    own = [p["beta"] for p in x["windows"].values()]
    industry = [p["median"] for p in x["windows"].values()]
    b = median(own)
    tests = {
        "个股三窗": cost(b),
        "同业三窗": cost(median(industry)),
        "仅市场权重": cost(a["beta"], a["kd"]),
        "仅换信用": cost(a["beta"], equity=x["equity"]),
        "三窗无盾": cost(b, shield=0),
        "三窗AAA": cost(b, rates["aaa"]),
        "市场组合": cost(1.0),
        "三十年国债": cost(b, curve=dict(rates, rf=rates["long"])),
        "剥离国家项": cost(b, curve=dict(rates, erp=rates["erp"] - rates["crp"])),
    }
    for k, window in x["windows"].items():
        tests["个股" + k] = cost(window["beta"])
        tests["同业" + k] = cost(window["median"])
    return tests


def normalize(x):
    # 不从净利润倒推目标利润率。仅替换毛利坐标，原费用率/结构倾斜保持不变。
    p = x["periods"]
    hist = []
    for y in ("2023", "2024", "2025"):
        fy, q = p[y + "1231"], p[y + "0930"]
        q4 = (
            fy["revenue"] * fy["grossprofit_margin"]
            - q["revenue"] * q["grossprofit_margin"]
        ) / (fy["revenue"] - q["revenue"])
        hist.append(dict(year=y, annual=fy["grossprofit_margin"] / 100, q4=q4 / 100))
    current = p["20260930"]["grossprofit_margin"] / 100
    return dict(
        sample=hist,
        current=current,
        q4=median(t["q4"] for t in hist) - current,
        annual=median(t["annual"] for t in hist) - current,
    )


def paths_after(job, b):
    # R2两支是同一时刻的存量；仅迁移该支已核的债、现差额。Q4经营变化另进elapsed。
    old = job["main"]["bridge"]
    for prior in job["paths"]:
        balance = b["balance"] + (prior["balance"] - old["balance"])
        debt = prior["debt"]
        free = balance - b["reserve"]
        yield dict(
            b,
            balance=balance,
            debt=debt,
            net_debt=debt - balance,
            elapsed=b["elapsed"] + (prior["balance"] - old["balance"]),
            assumed_paid=prior.get("assumed_paid"),
            surplus=max(0, free),
            funding=max(0, -free),
            adjustment=free + b["nonop"] - b["nci"] - debt,
        )


def rate_gap(w, g, r):
    if w <= g:
        return "WACC≤g"
    if r is None:
        return "缺增量回报"
    if r <= g:
        return "增量回报≤g，再投资不可持续"


def test_cell(
    job, w, g, r, side=0, shift=None, loss=0, days=0, fixed=False, full=False
):
    x, a = job["x"], job["a"]
    point = dict(wacc=w, g=g, roic=r, spread=w - g)

    def invalid(reason):
        return dict(point, reason=reason, **margins(x["price"], None))

    gap = rate_gap(w, g, r)
    if gap:
        return invalid(gap)
    if fixed:
        rows, paths = job["main"]["flows"], job["paths"]
    else:
        path = operating_path(x, a, side, g)
        for row in path["rows"]:
            adj = shift["q4" if row["year"] == 2026 else "annual"] if shift else 0
            row.update(adjustment=adj, margin=row["margin"] + adj - loss)
        try:
            rows = schedule(x, a, path, g, r)
        except ValueError as exc:
            return invalid(str(exc))
        b = bridge27(x, a, rows[0]["fcff"])
        extra = days * x["ttm"] / 365
        b.update(balance=b["balance"] - extra, extra_wc=extra)
        paths = list(paths_after(job, b))
    last = rows[-1]["nopat"]
    if last <= 0:
        return invalid("稳态利润非正")
    b = paths[0]
    d = discount(rows, b, w, g, r, perpetuity)
    point.update(
        **margins(x["price"], d["value"]),
        weight=d["terminal_weight"],
        retained=d["retained"],
        terminal_pv=d["terminal_pv"],
        ev=d["ev"],
        explicit=d["explicit"],
        equity=d["equity"],
        terminal=d["terminal"],
    )
    if w == r:
        point["cancellation_residual"] = d["terminal"] - last * (1 + g) / w
    if d["value"] <= 0:
        point["nonpositive"] = "权益非正，不定义安全边际"
    if full:
        point.update(
            flows=rows, paths=paths, pv=d["pv"], reverse=invert(x, a, rows, b, w, g, r)
        )
    return point


def calculate(job, flow, perpetuity):
    x, a = job["x"], job["a"]
    costs = alternative(x, a)
    g = x["rates"]["rf"]
    old = job["old"]
    for k, c in costs.items():
        if "wacc" not in c:
            continue
        w = c["wacc"]
        c["pure"] = test_cell(job, w, g, a["steady"], fixed=True)
        c["linked"] = test_cell(job, w, g, w)
    w = costs["个股三窗"]["wacc"]
    change = normalize(x)

    def run(loss=0, days=0, extra=0):
        return test_cell(
            job, w + extra, g, w, shift=change, loss=loss, days=days, full=True
        )

    spec = job["main"]["path"]["margin_stress"]
    tests = {
        "基档": run(),
        "折现": run(extra=0.01),
        "利润率": run(0.01),
        "占款": run(days=30),
        "联合": run(0.01, 30, 0.01),
        "专项": run(spec),
        "专项联合": run(spec, 30, 0.01),
    }
    base = tests["基档"]
    for key, z in tests.items():
        before = job["old_tests"].get(key)
        if before and before["value"] is not None and z["value"] is not None:
            z.update(previous=before["value"], delta=z["value"] - before["value"])
    if base["value"] is not None:
        for b in base["paths"]:
            tag = {True: "已付", False: "未付", None: ""}[b["assumed_paid"]]
            tests["余现不认" + tag] = margins(
                x["price"], base["value"] - b["surplus"] / b["shares"]
            )
        tests["工程另付"] = margins(
            x["price"], base["value"] - job["project"] / x["shares"]
        )
        tests["非经营不认"] = margins(
            x["price"], base["value"] - b["nonop"] / x["shares"]
        )
    grid = []
    for side in (-1, 0, 1):
        for key in ("个股三窗", "同业三窗", "市场组合", "个股180"):
            rate = costs[key]["wacc"]
            for growth in (0, g, x["rates"]["long"]):
                for label, roc in (
                    ("联动", rate),
                    ("存量", a["roic_proxy"]),
                    ("同行FY25", x["risk_sample"]["peer_roic"]),
                ):
                    cell = test_cell(job, rate, growth, roc, side=side, shift=change)
                    grid.append(dict(cell, side=side, cost=key, rule=label))
    pure = costs["个股三窗"]["pure"]["value"]
    linked = costs["个股三窗"]["linked"]["value"]
    effects = dict(
        old=old,
        pure=pure - old,
        linked=linked - pure,
        operations=base["value"] - linked,
        new_facts=0,
        new=base["value"],
    )
    sides = {
        label: test_cell(job, w, g, w, side=side, shift=change, full=True)
        for label, side in (("熊", -1), ("牛", 1))
    }
    sides["基"] = base
    return dict(
        code=job["code"],
        issuer=x["code"],
        costs=costs,
        shift=change,
        effects=effects,
        specific=spec,
        tests=tests,
        grid=grid,
        sides=sides,
        relative=job["relative"],
    )
