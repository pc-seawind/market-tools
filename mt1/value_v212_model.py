"""V2.12 分机切片。以经营现金流和权益桥为输入；不从价格拟合风险或增长。"""

from statistics import median

if __package__:
    from .value_outlook_model import (
        operating_path,
        assumptions,
        discount,
        relative,
        sensitivities,
    )
    from .value_intrinsic import perpetuity
    from .value_panel_model import schedule, bridge27, invert, margins
    from .value_joint_model import weighted, relever, weakest
    from .value_v211_model import rate_gap


def costs(x, d, a, risk):
    e, t, curve = x["market_equity"], a["tax"], x["rates"]
    b = risk["full"]["beta"]
    kd = x["interest"] * 4 / 3 / d if d else None

    def at(beta, credit=kd, tax=t):
        if beta is None:
            return dict(reason="同窗或可比样本不足")
        return weighted(curve, beta, d, e, credit, tax)

    row = {
        "全窗": at(b),
        "稳健": at(risk["sen"]),
        "周频": at(risk["weekly"].get("beta")),
        "行动日外": at(risk["event_free"].get("beta")),
        "行业": at(risk["industry"].get("median")),
        "收缩": at(risk["industry"].get("pooled")),
        "HC下": at(risk["full"]["interval"][0]),
        "HC上": at(risk["full"]["interval"][1]),
        "无盾": at(b, tax=0),
        "仅AAA": at(b, curve["aaa"]),
    }
    if risk["stage"]:
        peers = [n for n in risk["stage"].values() if n is not None]
        row["同阶段"] = at(median(peers) if len(peers) >= 3 else None)
    for label, items in risk["assets"].items():
        adjusted = relever(items, d / e, t)
        row["再杠杆·" + label] = dict(at(adjusted["beta"]), calculation=adjusted)
    for k, p in risk["windows"].items():
        if p["n"] != risk["full"]["n"]:
            row[k] = at(p.get("beta"))
    return row


def terminal_parts(n, w, g, r):
    # 同一末期 N。分母放大与再投资抵消分列，均为末期元。
    gap = rate_gap(w, g, r)
    if gap:
        return dict(reason=gap)
    zero = n / w
    first = zero * g
    spread = n * (1 + g) * g / (w * (w - g))
    reinvest = -n * (1 + g) * g / (r * (w - g))
    return dict(
        flat=zero,
        first_growth=first,
        spread=spread,
        retention=reinvest,
        excess=spread * (1 - w / r),
        sum=zero + first + spread * (1 - w / r),
    )


def delayed(n, w, g, start, years):
    # 只改变终值内的新增资本效率。年数取显性整年数，非拟合半衰期。
    gap = rate_gap(w, g, start)
    if gap:
        return dict(reason=gap)
    stream = []
    for j in range(years):
        r = start + (w - start) * j / years
        n *= 1 + g
        stream.append(
            dict(
                year=j + 1,
                nopat=n,
                roic=r,
                retained=g / r,
                pv=n * (1 - g / r) / (1 + w) ** (j + 1),
            )
        )
    tail = n * (1 + g) / w / (1 + w) ** years
    return dict(stream=stream, tail=tail, terminal=tail + sum(z["pv"] for z in stream))


def current_path(rows, g):
    # 不从旧的 profile 重新生成被 R2 改过的利润。仅 g 变化时重接29-31收入。
    ops = [
        {k: r[k] for k in ("year", "sales", "annual", "margin", "core_weight", "basis")}
        for r in rows
    ]
    growth = ops[2]["annual"] / ops[1]["annual"] - 1
    for i, r in enumerate(ops):
        if i > 2:
            r["sales"] = r["annual"] = ops[i - 1]["annual"] * (
                1 + growth * (5 - i) / 3 + g * (i - 2) / 3
            )
        r["core_sales"] = r["sales"] * r["core_weight"]
        r["other_sales"] = r["sales"] - r["core_sales"]
    return ops


def roll(b, delta, ar, stock, nonop):
    bal = b["balance"] + delta - ar - stock
    free = bal - b["reserve"]
    return dict(
        b,
        balance=bal,
        net_debt=b["debt"] - bal,
        elapsed=b["elapsed"] + delta,
        ar_step=ar,
        stock_step=stock,
        surplus=max(0, free),
        funding=max(0, -free),
        nonop=b["nonop"] - nonop,
        adjustment=free + b["nonop"] - nonop - b["debt"] - b["nci"],
    )


def cell(
    job,
    w,
    g,
    r,
    side="基",
    *,
    fixed=False,
    loss=0,
    days=0,
    inventory=0,
    no_assets=False,
    normalize_margin=False,
    full=False,
):
    x, a = job["x"], job["a"]
    result = dict(wacc=w, g=g, roic=r, spread=w - g)

    def invalid(reason):
        return dict(result, reason=reason, **margins(x["price"], None))

    reason = rate_gap(w, g, r)
    if reason:
        return invalid(reason)
    prior = job.get("old")
    if fixed:
        rows = prior["flows"]["基"]
        paths = prior["paths"]
    else:
        if prior:
            ops = current_path(prior["flows"][side], g)
        else:
            ops = operating_path(x, a, {"熊": -1, "基": 0, "牛": 1}[side], g)["rows"]
        for op in ops:
            if normalize_margin:
                op["margin"] += job["shift"]["q4" if op["year"] == 2026 else "annual"]
            op["margin"] -= loss
        try:
            rows = schedule(x, a, dict(rows=ops), g, r)
        except ValueError as exc:
            return invalid(str(exc))
        if prior:
            delta = (rows[0]["fcff"] - prior["flows"]["基"][0]["fcff"]) * 86 / 92
            opening = prior["paths"]
        else:
            delta = 0
            opening = [bridge27(x, a, rows[0]["fcff"])]
        paths = [
            roll(
                b,
                delta,
                x["ttm"] * days / 365,
                x["ttm"]
                * (1 - x["periods"]["20260930"]["grossprofit_margin"] / 100)
                * inventory
                / 365,
                b["nonop"] if no_assets else 0,
            )
            for b in opening
        ]
    n = rows[-1]["nopat"]
    if n <= 0:
        return invalid("稳态利润非正")
    b = paths[0]
    d = discount(rows, b, w, g, r, perpetuity)
    result.update(
        d, **{k: v for k, v in margins(x["price"], d["value"]).items() if k != "value"}
    )
    result.update(
        parts=terminal_parts(n, w, g, r),
        last=n,
        loss=loss,
        days=days,
        inventory=inventory,
    )
    if full:
        result.update(flows=rows, paths=paths, reverse=invert(x, a, rows, b, w, g, r))
        result["payments"] = [
            dict(
                paid=p.get(
                    "assumed_paid", p.get("paper", {}).get("assumed_settlement")
                ),
                surplus=p["surplus"],
                balance=p["balance"],
                debt=p["debt"],
                shares=p["shares"],
                adjustment=p["adjustment"],
                **margins(
                    x["price"], (d["ev"] + p["adjustment"] - p["surplus"]) / p["shares"]
                ),
            )
            for p in paths
        ]
    else:
        result.pop("pv")
    return result


def pressure(job, w, base):
    x = job["x"]
    price = x["price"]
    g = x["rates"]["rf"]

    def run(extra=0, link=False, **kw):
        return cell(job, w + extra, g, w + extra if link else w, full=True, **kw)

    spec = dict(loss=job["stress"])
    if x["code"] == "000411.SZ":
        spec = dict(inventory=10)
    if x["code"] == "688612.SH":
        spec = dict(loss=0.05 * 2320031300 / x["h1_sales"])
    if x["code"] == "000419.SZ":
        spec = dict(no_assets=True)
    common = dict(loss=0.01, days=30, extra=0.01)
    s = dict(
        基档=base,
        折现=run(extra=0.01),
        利润率=run(loss=0.01),
        占款=run(days=30),
        回款10天=run(days=10),
        联合=run(**common),
        回报联动=run(**common, link=True),
        专项=run(**spec),
        专项联合=run(**(common | spec)),
    )
    s["单压"] = weakest(
        price, {k: s[k] for k in ("折现", "利润率", "占款", "回款10天")}
    )
    s["全压下沿"] = weakest(
        price, {k: s[k] for k in ("单压", "联合", "专项", "专项联合")}
    )
    if "paths" in base:
        for p in base["payments"]:
            tag = {True: "已付", False: "未付", None: ""}[p["paid"]]
            s["余现不认" + tag] = p
        b = base["paths"][0]
        s["非经营不认"] = margins(price, base["value"] - b["nonop"] / b["shares"])
        s["工程另付"] = margins(price, base["value"] - job["project"] / b["shares"])
    return s


def delta(x, y):
    return x - y if x is not None and y is not None else None


def coordinates(label, rate, x, a):
    """先定计划坐标。缺折现率、缺同行回报都不能删去规则。"""
    broad = label in (
        "全窗",
        "行业",
        "收缩",
        "稳健",
        "周频",
        "同阶段",
    ) or label.startswith("再杠杆")
    g = x["rates"]["rf"]
    if not broad:
        yield "基", g, "联动", rate
        return
    for side in ("熊", "基", "牛"):
        for growth in (0, g, x["rates"]["long"]):
            yield side, growth, "联动", rate
            yield side, growth, "存量", a["roic_proxy"]
            yield side, growth, "同行FY25", x["risk_sample"]["peer_roic"]


def no_wacc(label, curve, risk, side, growth, rule, roc):
    sample = curve.get("calculation")
    if label in ("行业", "收缩"):
        sample = risk["industry"]
    return dict(
        cost=label,
        side=side,
        g=growth,
        rule=rule,
        roic=roc,
        wacc=None,
        value=None,
        covers=None,
        safety=None,
        upside=None,
        computed=False,
        state="no_wacc",
        reason="无WACC未能计算",
        cause=curve["reason"],
        sample_n=sample["n"] if sample else None,
        detail=sample["reason"] if sample else curve["reason"],
    )


def calculate(job, flow, perpetuity):
    x, risk = job["x"], job["risk"]
    old = job.get("old")
    g = x["rates"]["rf"]
    if not old:
        a = assumptions(x)
        job.update(
            a=a,
            stress=operating_path(x, a, 0, g)["margin_stress"],
            project=x["project_h1"],
        )
    a = job["a"]
    curves = costs(x, job["debt"], a, risk)
    if not old:
        curves["平均债"] = weighted(
            x["rates"],
            risk["full"]["beta"],
            x["debt"],
            x["market_equity"],
            x["interest"] * 8 / 3 / (job["opening_debt"] + x["debt"]),
            a["tax"],
        )
    w = curves["全窗"]["wacc"]
    base = cell(job, w, g, w, full=True)
    tests = pressure(job, w, base)
    sides = {
        "基": base,
        "熊": cell(job, w, g, w, "熊", full=True),
        "牛": cell(job, w, g, w, "牛", full=True),
    }
    grid, uncomputed = [], []
    for label, curve in curves.items():
        rate = curve.get("wacc")
        if old and rate is not None:
            curve["pure"] = cell(job, rate, g, old["roic"], fixed=True)
        for side, growth, rule, roc in coordinates(label, rate, x, a):
            if rate is None:
                uncomputed.append(no_wacc(label, curve, risk, side, growth, rule, roc))
                continue
            primary = rule == "联动" and growth == g and side == "基"
            if primary and label == "全窗":
                z = {
                    k: v
                    for k, v in base.items()
                    if k not in ("flows", "paths", "pv", "payments")
                }
            else:
                z = cell(job, rate, growth, roc, side)
            if primary:
                curve["linked"] = z
            grid.append(dict(z, cost=label, side=side, rule=rule))
    effects = {}
    if old:
        pure = curves["全窗"]["pure"]["value"]
        effects.update(
            previous=old["value"],
            pure=delta(pure, old["value"]),
            reinvestment=delta(base["value"], pure),
            operations=0,
            new_evidence=0,
            current=base["value"],
        )
    if "flows" in base:
        n = base["last"]
        lag = delayed(n, w, g, a["roic_proxy"], len(base["flows"]) - 1)
        if "terminal" in lag:
            lag["delta"] = (
                (lag["terminal"] - base["terminal"])
                / (1 + w) ** (base["flows"][-1]["days"] / 365)
                / x["shares"]
            )
        effects["delayed"] = lag
        effects["cash"] = sensitivities(x, base["paths"][0], base)
        effects["terminal_only"] = [
            dict(g=rate, **terminal_parts(n, w, rate, w))
            for rate in (0, g, x["rates"]["long"])
        ]
        effects["evidence_delta"] = (
            -sum(x["profile"].get("payments", [])) / x["shares"] if not old else 0
        )
        if not old:
            b = job["bridge"]
            effects.update(project_shift=b["project_scaled"] - b["project_proxy"])
            if effects["project_shift"]:
                wc = a["wc"] + effects["project_shift"]
                shifted = cell(
                    dict(job, a=dict(a, wc=wc, wc_rate=wc / x["ttm"])), w, g, w
                )
                effects.update(scaled_project=shifted)
            if job["provision"]:
                p = job["provision"]
                capital = weighted(
                    x["rates"],
                    risk["full"]["beta"],
                    x["debt"] - p,
                    x["market_equity"],
                    x["interest"] * 4 / 3 / (x["debt"] - p),
                    a["tax"],
                )
                rw = capital["wacc"]
                effects["provision_as_operating"] = dict(
                    capital=capital,
                    case=cell(dict(job, x=dict(x, debt=x["debt"] - p)), rw, g, rw),
                )
        if not old and x["code"] == "002531.SZ":
            # 九月信用减值收益转回不作永续应得；同一笔只从利润表剔一次。
            loss = 141279759.42 / x["sales"]
            effects["without_reversal"] = cell(job, w, g, w, loss=loss, full=True)
        if "shift" in job:
            scenario = cell(job, w, g, w, normalize_margin=True, full=True)
            effects.update(
                margin_control=scenario,
                margin_delta=delta(scenario["value"], base["value"]),
            )
    for k, t in tests.items():
        if old and k in old["tests"]:
            prior = old["tests"][k]
            t.update(
                previous=prior,
                delta=delta(t["value"], prior),
                flipped=(t["covers"] != (prior >= x["price"]))
                if prior is not None and t["covers"] is not None
                else None,
            )
    return dict(
        code=job["code"],
        issuer=x["code"],
        price=x["price"],
        costs=curves,
        effects=effects,
        operations={
            k: a[k]
            for k in (
                "tax",
                "margin",
                "wc",
                "wc_rate",
                "asset_rate",
                "da_rate",
                "lease_rate",
                "roic_proxy",
                "reserve",
            )
        },
        specific=job["stress"],
        tests=tests,
        grid=grid,
        uncomputed=uncomputed,
        sides=sides,
        relative=old["relative"] if old else relative(x),
    )
