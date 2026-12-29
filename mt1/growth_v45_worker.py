"""V4.5：港股分部→经营利润→现金→分母，金额换回人民币元或美元。"""


def mi45(d, f, s):
    sales = [v * 4000 for v in d["sales"]]
    costs = [v * 4000 for v in d["cost"]]
    volume = 1 + s["market"]
    sales[0] *= volume * (1 + s["price"])
    costs[0] *= volume * (1 + s["inflation"])
    base = sales[-1]
    sales[-1] += d["automotive"] * 4000 * (s["autos"] / (4 * d["autos"]) - 1)
    ratio = sales[-1] / base
    costs[-1] *= ratio
    if s["old_mix"]:
        costs[-1] = sales[-1] * d["cost25"][-1] / d["sales25"][-1]
    gross = [a - b for a, b in zip(sales, costs, strict=True)]
    # 分部费用只披露约数；以Q3实际总额为约束。组内其他三块保持Q3水平。
    innovation = 4000 * d["new_opex"]
    legacy = (
        4000 * sum(d["opex"])
        - innovation
        + (sales[0] - d["sales"][0] * 4000) * f["variable"]
    )
    if s["cost_rule"] == "sales":
        innovation += (sales[-1] - base) * f["variable"]
    elif s["cost_rule"] == "proportional":
        innovation *= ratio
    elif s["cost_rule"] != "fixed":
        raise ValueError(s["cost_rule"])
    info = dict(
        driver=s["autos"],
        quantity=d["phones"] * 4 * volume,
        legacy=sum(gross[:-1]) - legacy,
        new_engine=gross[-1] - innovation,
        engine_sales=sales[-1],
        engine_margin=gross[-1] / sales[-1],
        engine_break=innovation / sales[-1],
        device_margin=gross[0] / sales[0],
        device_sales=sales[0],
        cost_rule=s["cost_rule"],
        device_price=s["price"],
        device_cost=s["inflation"],
    )
    return (sales, gross, [-legacy, -innovation], sum(costs), info)


def ln45(d, f, s):
    # 分部利润已含直接分摊的金融支出。仅加回净融资成本，保留经常性的保理费。
    gross = 4000 * sum(d["sales"][:3])
    net = sum(d["sales"]) * 4000
    sales = [v * 4000 for v in d["sales"]]
    op = [v * 4000 for v in d["op"]]
    idg, isg = sales[:2]
    add = min(1000 * d["pool"] * s["conversion"], isg * net / gross * s["market"])
    sales[0] *= (1 + s["pc"]) * (1 + s["price"])
    sales[1] += add * gross / net
    oldcost = idg - op[0]
    exposed = idg * f["cost_rate"]
    # 单独把货品成本代理和非货品经营成本拆开，后者随量；不把营业利润率当毛利率。
    op[0] = sales[0] - (1 + s["pc"]) * (oldcost + exposed * s["inflation"])
    mode = s["cost_rule"]
    if mode == "sep":
        m = op[1] / isg
    elif mode == "jun":
        m = (d["op_h1"][1] - d["op"][1]) / (d["sales_h1"][1] - d["sales"][1])
    elif mode == "last":
        m = d["op25"][1] / d["sales25"][1]
    elif mode == "input":
        m = s["isg_margin"]
    else:
        raise ValueError(mode)
    op[1] = m * sales[1]
    ratio = sum(sales[:3]) / gross
    sales[3] *= ratio
    op[3] *= ratio
    hq = -(d["hq"] + d["depr_hq"]) * 4000
    financing = (
        d["fincost"]
        - d["factoring"]
        - d["fininc"]
        + d["hq_finincome"]
        + d["assoc"]
        - d["hq_assoc"]
    ) * 4000
    # 不把分部利润率冲击再次叠加在营运资本。营业成本仅用来外推存货应付净额。
    cost = f["cost_rate"] * (
        net + add + idg * net / gross * ((1 + s["pc"]) * (1 + s["inflation"]) - 1)
    )
    device = op[0] / sales[0]
    info = dict(
        driver=add,
        quantity=None,
        legacy=sum(op) - op[1] + hq + financing,
        new_engine=op[1],
        engine_sales=sales[1],
        engine_margin=m,
        engine_break=None,
        device_margin=device,
        device_sales=sales[0],
        cost_rule=mode,
        device_price=s["price"],
        device_cost=s["inflation"],
    )
    return (sales, op, [hq, financing], cost, info)


def claims45(t, d, f):
    bridge = f["bridge"]
    if t == "01810.HK":
        term = 1000 * (d["deposit_short"] + d["deposit_long"])
        report = 1000 * (d["management"] - d["cash"] - d["restricted"])
        rows = [
            ("cash", 0, d["recent"], 0),
            ("term", term, d["recent"], 0),
            ("reported", report, d["recent"], 0),
            ("reported_diluted", report, d["diluted"], 0),
            ("with_investments", report + 1000 * sum(d["outside"]), d["recent"], 0),
        ]
    else:
        p = f["shares"]
        div = -1000 * d["dividend"]
        issue = d["warrants"] * d["warrant_price"] * f["fx"]
        q = p + d["warrants"]
        amt = issue + 1000 * d["conv28_book"]
        full = q + d["conv28"]
        rows = [
            ("book", div - 1000 * d["warrant_fv"], p, 0),
            ("issue", div + issue, q, d["warrant_price"]),
            ("issue28", div + amt, full, max(d["warrant_price"], d["conv28_price"])),
            (
                "issue28_33",
                div + amt + 1000 * d["conv33_book"],
                full + d["conv33"],
                d["conv33_price"],
            ),
        ]
    return [(name, bridge + inc, shares, floor) for name, inc, shares, floor in rows]


def burden45(line, f, bridge, shares, w):
    quote = f["price"]
    price_in_unit = quote * shares * f["fx"]
    target = w * (price_in_unit - bridge + line["tie"] / (1 + w))
    # 2027 C=N－新增占用，2028起利润N持平，维持资本开支=折摊。
    # 反求同一 N，使 N/w−tie/(1+w)+bridge=股权市值。
    required = target / (1 - f["tax"]) if target > 0 else target
    delta = required - line["core"]
    value = (line["net"] / w - line["tie"] / (1 + w) + bridge) / (shares * f["fx"])
    return dict(
        w=w,
        price=quote,
        shares=shares,
        bridge=bridge,
        value=value,
        gap=price_in_unit - (value * shares * f["fx"]),
        cover=value >= quote,
        margin=1 - quote / value if value > 0 else None,
        space=value / quote - 1,
        required_core=required,
        required_increment=delta,
        driver_threshold=line["engine_margin"] + delta / line["engine_sales"],
        device_threshold=line["device_margin"] + delta / line["device_sales"],
        extra_days=365 * (value - quote) * shares * f["fx"] * (1 + w) / line["sales"],
        replacement=(price_in_unit - bridge) * (1 + w) * w - line["cash"] * w,
    )


def calculate(x, flow=None, perpetuity=None):
    t = x["ticker"]
    f, d, s = x["f"], x["source"], x["spec"]
    names = dict(ticker=t, case=x["scenario"])
    mi = t == "01810.HK"
    sales, parts, adjust, cost, info = (mi45 if mi else ln45)(d, f, s)
    rev = sum(sales)
    core = sum(parts) + sum(adjust)
    net = core - max(core, 0) * f["tax"]
    wc = f["recv"] * (rev / f["run"] - 1) + f["netstock"] * (
        cost / (f["run"] * f["cost_rate"]) - 1
    )
    invest = rev * (f["capex_rate"] - x["depr_rate"])
    tie = wc + invest
    cash = net - tie
    line = dict(
        **names,
        **info,
        sales=rev,
        growth=rev / f["base"] - 1,
        core=core,
        change_from_v42=core - x["old_core"],
        net=net,
        wc=wc,
        investment=invest,
        tie=tie,
        cash=cash,
        delay30=cash - rev * 30 / 365,
    )
    adjust_names = (
        ["手机AIoT费用", "汽车等费用"] if mi else ["总部分摊及折摊", "净融资与联营还原"]
    )
    rows = [
        dict(**names, part=k, sales=r, profit=v)
        for k, r, v in zip(
            d["segments"] + adjust_names,
            sales + [None, None],
            parts + adjust,
            strict=True,
        )
    ]
    values = []
    for kind, b, sh, floor in claims45(t, d, f):
        for w in [0.08, 0.10, 0.12]:
            row = burden45(line, f, b, sh, w)
            values.append(
                dict(
                    **names,
                    claim=kind,
                    **row,
                    strike=floor if floor else None,
                    in_money=row["value"] >= floor if floor else None,
                )
            )
    return dict(code=x["code"], hk=[line], groups=rows, hkvalue=values)
