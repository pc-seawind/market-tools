"""同窗归因：先按财报选择对照，再读资本窗。模型现金流只引用。"""


def operating(periods):
    history = []
    for year in range(2021, 2027):
        for end in ["0930", "1231"] if year >= 2025 else ["1231"]:
            if year == 2026 and end == "1231":
                continue
            day = str(year) + end
            x = periods.get(day, {})
            item = dict(day=day, **x)
            if x.get("revenue"):
                for field in ("n_cashflow_act", "profit_dedt", "capex", "inventories"):
                    if x.get(field) is not None:
                        item[field + "_sales"] = x[field] / x["revenue"]
                if x.get("n_income") and x.get("n_cashflow_act") is not None:
                    item["cash_conversion"] = x["n_cashflow_act"] / x["n_income"]
            history.append(item)
    return history


def pool(rows, n):
    h = [r for r in rows if r["day"].endswith("1231")][-n:]
    if len(h) != n or any(
        not r.get("revenue") or r.get("grossprofit_margin") is None for r in h
    ):
        return None
    return (
        sum(r["grossprofit_margin"] * r["revenue"] for r in h)
        / sum(r["revenue"] for r in h)
        / 100
    )


def pivot(old, last, shift, shares, price):
    """仅2031及以后，末年可变再投资与稳态留存一并移动。返回增量，不再贴现成功路径。"""
    w, g, r = old["wacc"], old["g"], old["roic"]
    if not (w > g >= 0 and r > g):
        return dict(status="折现率或再投资不适用")
    n = old["last"]
    slope = last["sales"] * (1 - last["tax"])
    if not slope or n <= 0:
        return dict(status="稳态非正")
    a = (1 - g / r) * (1 + w) ** (-last["days"] / 365)
    b = a * (1 + g) / (w - g)
    dv = slope * (a + b) / shares
    critical = (price - old["value"]) / dv
    m = n / slope
    result = dict(
        wacc=w,
        g=g,
        spread=w - g,
        roic=r,
        retain=g / r,
        margin=m,
        change=shift,
        required_change=critical,
        required_margin=m + critical,
        per_unit=dv,
        base=old["value"],
    )
    if 0 < m + critical <= 1:
        result.update(check=old["value"] + dv * critical, reverse="唯一")
    else:
        result.update(reverse="无解")
    if not 0 < m + shift <= 1:
        return dict(result, status="冲击后利润率不适用")
    tv = old["terminal_pv"] + b * slope * shift
    ev = old["ev"] + dv * shift * shares
    value = old["value"] + dv * shift
    return dict(
        result,
        status="非正" if value <= 0 else "有值",
        value=value,
        ev=ev,
        terminal_pv=tv,
        tv_share=tv / ev if ev else None,
        explicit_change=a * slope * shift,
        retention_change=g / r * slope * shift,
        covers=value >= price,
        headroom=(value - price) * shares,
        flip=(value >= price) != (old["value"] >= price),
    )


def effect(ref, dst, shares):
    # 逐项替换；先换贴现率，后换过渡期资本再投，再换终值留存。
    r, z = ref["base"], dst["base"]
    a, b = ref["capital"], dst["capital"]
    w = z["wacc"]
    g = r["g"]
    if w <= g:
        return dict(reason="交叉折现率不适用")
    factors = [(1 + w) ** (-q["days"] / 365) for q in r["flows"]]
    discounted = sum(q["future"] * f for q, f in zip(r["flows"], factors))
    tail = r["last"] * (1 + g) * (1 - g / r["roic"]) / (w - g) * factors[-1]
    pure = (discounted + tail - r["ev"]) / shares
    interim = (z["explicit"] - discounted) / shares
    renewal = (z["terminal_pv"] - tail) / shares
    bridge = (z["equity"] - z["ev"] - r["equity"] + r["ev"]) / shares
    weight = a["debt_weight"]
    beta = (b["ke"] - a["ke"]) * (1 - weight)
    debt = weight * ((b["kd"] or 0) - (a["kd"] or 0)) * (1 - a["shield"])
    shield = weight * (b["kd"] or 0) * (a["shield"] - b["shield"])
    leverage = (b["debt_weight"] - weight) * (
        (b["kd"] or 0) * (1 - b["shield"]) - b["ke"]
    )
    return dict(
        reference=ref["slot"],
        base_delta=z["value"] - r["value"],
        beta_effect=beta,
        debt_effect=debt,
        shield_effect=shield,
        structure_effect=leverage,
        rate_residual=w - r["wacc"] - beta - debt - shield - leverage,
        pure=pure,
        transition=interim,
        renewal=renewal,
        bridge_delta=bridge,
        residual=z["value"] - r["value"] - pure - interim - renewal - bridge,
    )


def calculate(job, flow, perpetuity):
    history = operating(job["periods"])
    short, long = pool(history, 3), pool(history, 5)
    shifts = {}
    if job["evidence"]:
        if short is not None and long is not None and job["comparable"]:
            shifts["五年相对三年"] = long - short
        if (job["comparable"] or job["code"] == "000737.SZ") and all(
            job["periods"][k].get("grossprofit_margin") is not None
            for k in ("20250930", "20260930")
        ):
            shifts["九月同比回摆"] = (
                job["periods"]["20250930"]["grossprofit_margin"]
                - job["periods"]["20260930"]["grossprofit_margin"]
            ) / 100
    slots, paths = [], []
    valid = [
        x
        for x in job["cases"]
        if x.get("base", {}).get("flows") and x["status"] != "上市不足"
    ]
    for item in job["cases"]:
        row = dict(item["row"], pool3=short, pool5=long)
        slots.append(row)
        if not item.get("base", {}).get("flows") or item["status"] == "上市不足":
            continue
        ref = valid[0]
        n = job["shares"]
        z = item["base"]
        row.update(
            transition_rates=[q["target_return"] for q in z["flows"]],
            **effect(ref, item, n),
        )
        for key, old in item["tests"].items():
            if old.get("value") is None:
                row[key + "_missing"] = old.get("reason")
                continue
            row[key] = old["value"]
            before = ref["tests"].get(key, {})
            if before.get("value") is not None:
                row[key + "_interaction"] = (
                    old["value"] - before["value"] - row["base_delta"]
                )
            if key not in ("基档", "联合", "回报联动", "专项", "专项联合"):
                continue
            for name, shift in shifts.items():
                if not shift:
                    continue
                metrics = pivot(old, z["flows"][-1], shift, n, job["price"])
                paths.append(
                    dict(
                        slot=item["slot"],
                        stress=key,
                        scenario=name,
                        price=job["price"],
                        **metrics,
                    )
                )
    return dict(code=job["code"], slots=slots, paths=paths, history=history)
