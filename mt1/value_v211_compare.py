"""按同一组合归因；净利润桥只是可证伪的变换，不进入DCF。"""

from statistics import median

if __package__:
    from .value_outlook_model import discount
    from .value_joint_model import weighted
    from .value_panel_model import margins

# 同公司阶段近邻参照，不把上市权益β当作资产β。万华无相同一体化产品组合。
NEAR = {
    "000680.SZ": ["000425.SZ", "000528.SZ", "000157.SZ", "600031.SH"],
    "000729.SZ": ["600600.SH", "600132.SH", "002461.SZ"],
    "600309.SH": [],
}


def calculate(job, flow, perpetuity):
    base, x = job["base"], job["x"]
    c = x["code"]
    w, g = base["wacc"], base["g"]
    steady = base["flows"][-1]["nopat"]
    # 固定显性期，比较g改变对终端及终端留存的影响；不把仅分母变化作为估值。
    tv = []
    for rate in (0, g, x["rates"]["long"]):
        if rate >= w:
            tv.append(dict(g=rate, reason="WACC≤g"))
            continue
        terminal = perpetuity(steady, w, rate, w)
        tv.append(
            dict(
                g=rate,
                retention=rate / w,
                increment=steady * (1 + rate) * rate / w,
                distributable=steady * (1 + rate) * (1 - rate / w),
                terminal=terminal,
                cancelled=steady * (1 + rate) / w,
                delta_per_share=(terminal - base["terminal"])
                / (1 + w) ** (base["flows"][-1]["days"] / 365)
                / x["shares"],
            )
        )
    peer = {}
    for n, p in x["windows"].items():
        group = {k: p["peers"].get(k) for k in NEAR[c]}
        sample = [t for t in group.values() if t is not None]
        if len(sample) < 3:
            peer[n] = dict(members=group, reason="同阶段可比权益样本不足")
            continue
        cost = weighted(
            x["rates"],
            median(sample),
            x["debt"],
            x["market_equity"],
            x["interest"] * 4 / 3 / x["debt"],
            x["tax"],
        )
        r = cost["wacc"]
        result = peer[n] = dict(members=group, cost=cost)
        if r <= g:
            result.update(reason="WACC≤g")
        else:
            d = discount(base["flows"], base["paths"][0], r, g, w, perpetuity)
            result.update(
                margins(x["price"], d["value"]), terminal_weight=d["terminal_weight"]
            )
    p = x["periods"]["20260930"]
    residual = (p["n_income_attr_p"] - x["ebit"] * (1 - x["tax"])) / x["sales"]
    comparison = []
    for y, t in enumerate(base["flows"][:3], 2026):
        s = x["seller"][str(y)]
        prior = x["sales"] if y == 2026 else 0
        prior_np = p["n_income_attr_p"] if y == 2026 else 0
        revenue = s["op_rt"]["median"] - prior
        income = s["np"]["median"] - prior_np
        estimate = t["nopat"] + t["sales"] * residual
        orgs = []
        for z in job["seller"][str(y)]["records"]:
            if z["conflict"] or z["op_rt"] is None or z["np"] is None:
                continue
            sales = z["op_rt"] - prior
            profits = z["np"] - prior_np
            orgs.append(
                dict(
                    org=z["org"],
                    sales=sales,
                    np=profits,
                    ratio=profits / sales if sales > 0 else None,
                    delta_sales=t["sales"] - sales,
                    delta_np=estimate - profits,
                    eps_annual=z["eps"],
                )
            )
        comparison.append(
            dict(
                year=y,
                basis="Q4" if y == 2026 else "FY",
                revenue=revenue,
                income=income,
                margin=income / revenue,
                implied_parent=estimate,
                implied_margin=estimate / t["sales"],
                implied_annual=estimate + prior_np,
                delta=estimate - income,
                ebit_margin=t["margin"],
                delta_wc=t["delta_wc"],
                capex=t["capex"],
                orgs=orgs,
            )
        )
    return dict(
        code=job["code"],
        issuer=c,
        near=peer,
        terminal=tv,
        residual=residual,
        comparison=comparison,
    )
