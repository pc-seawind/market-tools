"""V2.8 只读切片：复用母版经营路径，分开风险坐标、实际取证和联合压力。"""

from statistics import median

if __package__:
    from .value_intrinsic import perpetuity
    from .value_outlook_model import discount
    from .value_panel_model import (
        bridge27,
        calculate as panel27,
        margins,
        schedule,
    )
else:
    panel27 = calculate  # noqa: F821 先载入 V2.7 切片


def weighted(rates, beta, debt, equity, kd, shield):
    if (
        equity <= 0
        or debt < 0
        or not 0 <= shield < 1
        or beta is None
        or (debt and (kd is None or kd < 0))
    ):
        raise ValueError("融资权重、税盾或风险输入不适用")
    weight = debt / (debt + equity)
    ke = rates["rf"] + beta * rates["erp"]
    borrowing = weight * kd * (1 - shield) if debt else 0
    return dict(
        beta=beta,
        ke=ke,
        debt=debt,
        equity=equity,
        debt_weight=weight,
        kd=kd,
        shield=shield,
        equity_leg=(1 - weight) * ke,
        debt_leg=borrowing,
        wacc=(1 - weight) * ke + borrowing,
    )


def relever(rows, target_de, tax):
    """权益β逐家去杠杆；不把行业权益中位再加一次杠杆。"""
    if not 0 <= tax < 1 or target_de < 0:
        raise ValueError("再杠杆条件不适用")
    if len(rows) < 3:
        return dict(n=len(rows), reason="同口径样本不足三家", beta=None)
    asset = median(p["asset"] for p in rows)
    return dict(
        n=len(rows),
        asset=asset,
        median_de=median(p["de"] for p in rows),
        target_de=target_de,
        beta=asset * (1 + (1 - tax) * target_de),
    )


def financing(x, a):
    d = a["interest_base"]
    e = x["equity"]
    mv = x["market_equity"]
    kd, t, beta = a["kd"], a["tax"], a["beta"]
    implied = x["interest"] * 4 / 3 / d if d else None
    rates = x["rates"]
    out = {}

    def put(name, b=beta, equity=e, cost=kd, shield=t):
        out[name] = (
            dict(reason="缺风险样本")
            if b is None
            else weighted(rates, b, d, equity, cost, shield)
        )

    put("原口径")
    put("仅市场权重", equity=mv)
    put("无盾", shield=0)
    put("仅AAA", cost=rates["aaa"])
    if implied is not None and implied >= 0:
        put("仅年化利息", cost=implied)
    put("单位β", 1)
    for n, window in x["windows"].items():
        put("个股" + n, window["beta"])
        put("同业" + n, window["median"])
    more = peer_cost(x, a)
    out.update(more["parameters"])
    return dict(parameters=out, adjusted=more["adjusted"], annual_interest=implied)


def peer_cost(x, a):
    # 同一批同行、同窗逐步替换。以市值代表普通股、账面代表有息债，两边一致。
    d, mv, t = a["interest_base"], x["market_equity"], a["tax"]
    peers = x["levered"]
    adjusted = relever(peers, d / mv, t)
    if not x["peer_planned"]:
        adjusted["reason"] = "本期未登记杠杆样本"
    if adjusted["beta"] is None:
        return dict(
            parameters={"再杠杆": dict(reason=adjusted["reason"])}, adjusted=adjusted
        )
    raw = median(p["beta"] for p in peers)
    out = {
        k: weighted(x["rates"], b, d, equity, a["kd"], t)
        for k, b, equity in [
            ("同批权益", raw, x["equity"]),
            ("同批市场", raw, mv),
            ("同行资产", adjusted["asset"], mv),
            ("再杠杆", adjusted["beta"], mv),
        ]
    }
    return dict(parameters=out, adjusted=adjusted)


def scenario(
    x,
    a,
    path,
    *,
    loss=0,
    days=0,
    extra=0,
    wacc=None,
    steady=None,
    inventory=0,
    nonop=False,
):
    """冲击仅进入一次。时点0按TTM额外占款，之后维持该名义余额，不在TV释放。"""
    price = x["price"]
    g = x["rates"]["rf"]
    w = (a["wacc"] if wacc is None else wacc) + extra
    roc = a["steady"] if steady is None else steady

    def invalid(reason):
        return dict(**margins(price, None), reason=reason, wacc=w, roic=roc, g=g)

    if not (w > g >= 0 and roc > g):
        return invalid("折现率或增量回报不高于永续增速")
    ops = dict(rows=[dict(r, margin=r["margin"] - loss) for r in path["rows"]])
    try:
        rows = schedule(x, a, ops, g, roc)
    except ValueError as err:
        return invalid(str(err))
    if rows[-1]["nopat"] <= 0:
        return dict(invalid("稳态利润非正"), flows=rows)
    b = bridge27(x, a, rows[0]["fcff"])
    ar = x["ttm"] * days / 365
    stock = (
        x["ttm"]
        * (1 - x["periods"]["20260930"]["grossprofit_margin"] / 100)
        * inventory
        / 365
    )
    reduction = b["nonop"] if nonop else 0
    b.update(
        ar_step=ar, stock_step=stock, nonop_loss=reduction, pre_shock=b["adjustment"]
    )
    b["balance"] -= ar + stock
    b["surplus"] = max(0, b["balance"] - b["reserve"])
    b["funding"] = max(0, b["reserve"] - b["balance"])
    b["net_debt"] = b["debt"] - b["balance"]
    b["nonop"] -= reduction
    b["adjustment"] -= ar + stock + reduction
    d = discount(rows, b, w, g, roc, perpetuity)
    wc = a["wc"]
    for r, pv in zip(rows, d["pv"], strict=True):
        wc += r["delta_wc"]
        r.update(pv=pv, extra_wc=ar + stock, wc_close=wc + ar + stock)
    return dict(
        **margins(price, d["value"]),
        dcf=d,
        flows=rows,
        bridge=b,
        loss=loss,
        threshold_days=days + (d["value"] - price) * b["shares"] * 365 / x["ttm"],
    )


def weakest(price, series):
    if not series or any(z["value"] is None for z in series.values()):
        return dict(**margins(price, None), reason="必需格缺失")
    name = min(series, key=lambda k: series[k]["value"])
    return dict(**margins(price, series[name]["value"]), driver=name)


def joint(x, a, base):
    price = x["price"]
    path = base["path"]
    stress = base["stress"]
    operating = {k: stress[k] for k in ("利润率-1pp", "回款延长10天", "回款延长30天")}
    singles = dict(operating, 折现=stress["折现+1pp"])
    common = dict(loss=0.01, days=30, extra=0.01)
    j = scenario(x, a, path, **common)
    conditions = dict(
        基档=base["comparison"],
        原经营=weakest(price, operating),
        单压=weakest(price, singles),
        联合=j,
        回报联动=scenario(x, a, path, **common, steady=a["wacc"] + 0.01),
    )
    # 专项与共同压力同层比较；同源损失替换而不是叠加。
    code = x["code"]
    if code == "000411.SZ":
        name, kwargs = "库存多10天", dict(inventory=10)
    elif code == "688612.SH":
        name, kwargs = (
            "车载降价5%等额侵蚀EBIT",
            dict(loss=0.05 * 2320031300 / x["h1_sales"]),
        )
    elif code == "000419.SZ":
        name, kwargs = "非经营资产不变现", dict(nonop=True)
    else:
        name, kwargs = "自身历史率差替代", dict(loss=path["margin_stress"])
    conditions["专项"] = (
        stress[name] if name in stress else scenario(x, a, path, **kwargs)
    )
    conditions["专项联合"] = scenario(x, a, path, **(common | kwargs))
    conditions["全压下沿"] = weakest(
        price, {k: conditions[k] for k in ("单压", "联合", "专项", "专项联合")}
    )
    return dict(specific=name, tests=conditions)


def calculate(x, flow, perpetuity):
    # 原结果直接取用，只有增量公司运行原三法。
    result = x["saved"] if "saved" in x else panel27(x, flow, perpetuity)
    a = result["assumptions"]
    main = result["cases"]["基"]
    cost = financing(x, a)
    output = dict(code=x["code"], cost=cost)
    if "saved" not in x:
        output["extension"] = result
    if "dcf" not in main:
        return dict(output, reason=main["reason"])
    output.update(joint(x, a, main))
    return reprice(x, a, main, cost, output, perpetuity)


def reprice(x, a, main, cost, output, perpetuity):
    # WACC单独替换，及稳态回报同步替换；前者仅折现，不改已经算过的现金流。
    for k, col in cost["parameters"].items():
        if "wacc" not in col:
            continue
        w = col["wacc"]
        g = x["rates"]["rf"]
        if w <= g:
            col["reason"] = "WACC不高于g"
            continue
        if w == a["wacc"]:
            col.update(fixed=main["dcf"]["value"], linked=main["dcf"]["value"])
            continue
        d = discount(main["flows"], main["bridge"], w, g, a["steady"], perpetuity)
        linked = scenario(x, a, main["path"], wacc=w, steady=w)
        col.update(
            fixed=d["value"],
            linked=linked["value"],
            fixed_terminal=d["terminal_weight"],
            linked_reason=linked.get("reason"),
        )
        if k == "再杠杆":
            output["peer_joint"] = scenario(
                x, a, main["path"], loss=0.01, days=30, extra=0.01, wacc=w, steady=w
            )
    return output
