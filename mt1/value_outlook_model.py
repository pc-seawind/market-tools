"""V2.6 纯 CPU 情景计算。金额元，率小数，价格仅用于反解与对照。"""

from datetime import date
from math import isfinite
from statistics import median


def assumptions(x):
    p, r = x["profile"], x["rates"]
    tax = p.get("tax", x["tax"])
    if not 0 <= tax < 1 or x["shares"] <= 0 or x["equity"] <= 0:
        raise ValueError("经营税、股数或账面资本不适用")
    m = x["ebit"] / x["sales"]
    w = x["debt"] / (x["debt"] + x["equity"])
    kd = max(r["aaa"], x["interest"] * 4 / 3 / x["debt"]) if w else None
    ke = r["rf"] + r["erp"]
    wacc = ke * (1 - w) + (kd * (1 - tax) * w if w else 0)
    wc = x["gross_wc"] + x["project_h1"]
    fixed = x["productive"]
    roic = m * x["ttm"] * (1 - tax) / (fixed + x["rou"] + max(wc, 0))
    cycle = x["relative"]["adapter"] == "周期"
    # 周期样本不以景气一季的超额回报永续；另一个截面按现有产出效率不变。
    steady = wacc if cycle or roic <= r["long"] else roic
    h = x["history"]
    return dict(
        tax=tax,
        margin=m,
        kd=kd,
        ke=ke,
        debt_weight=w,
        wacc=wacc,
        wc=wc,
        wc_rate=wc / x["ttm"],
        asset_rate=fixed / x["ttm"],
        da_rate=h["da"] / x["h1_sales"],
        lease_rate=h["lease"] / x["h1_sales"],
        roic_proxy=roic,
        steady=steady,
        steady_rule="资本成本收敛" if steady == wacc else "维持存量效率",
        reserve=(x["sales"] - x["ebit"] - x["sales"] * h["da"] / x["h1_sales"]) / 9,
    )


def operating_path(x, a, side, g):
    """只用营业收入做卖方规模锚。利润和EPS独立对照，避免把投资收益算两遍。"""
    periods = x["periods"]

    def sales(key):
        return periods[key]["revenue"]

    recent = x["sales"] / sales("20250930") - 1
    trailing = [
        sales(str(y) + "1231") / sales(str(y - 1) + "1231") - 1 for y in (2024, 2025)
    ]
    history = [*trailing, recent]
    p = x["profile"]
    weight = p["sales"] / x["h1_sales"]
    tilt = (
        (1 + p["yoy_pct"] / 100) / (x["h1_sales"] / sales("20250630"))
        if "yoy_pct" in p
        else 1
    )
    gap = None
    if "cost" in p:
        group = periods["20260630"]["grossprofit_margin"] / 100
        gap = (1 - p["cost"] / p["sales"] - group) / (1 - weight)
    spread = max(
        abs(a["margin"] - x["history"]["ebit"] / x["h1_sales"]),
        abs(
            periods["20260930"]["grossprofit_margin"]
            - periods["20250930"]["grossprofit_margin"]
        )
        / 100,
    )
    rows = []
    for y in range(2026, 2032):
        if y <= 2028:
            s = x["seller"][str(y)]["op_rt"]
            if y == 2026:
                prior = sales("20251231") - sales("20250930")
                seasonal = x["sales"] + prior * (1 + recent)
                low, high = [
                    x["sales"] + prior * (1 + t) for t in (min(history), max(history))
                ]
            else:
                prior = rows[-1]["annual"]
                seasonal = prior * (1 + median(history))
                low, high = prior * (1 + min(history)), prior * (1 + max(history))
            if s["n"] >= 2:
                annual = [s["low"], s["median"], s["high"]][side + 1]
                basis = "多机构收入极值/中位"
            elif s["n"] == 1:
                annual = [min(low, s["median"]), s["median"], max(high, s["median"])][
                    side + 1
                ]
                basis = "单机构收入" if not side else "单机构与历史边界"
            else:
                annual = [low, seasonal, high][side + 1]
                basis = "同期季节桥" if y == 2026 else "历史增速条件"
            if y == 2028:
                end_growth = annual / prior - 1
        else:
            # 29/30/31 同步从最后一期增速逐步回到 g。
            annual = rows[-1]["annual"] * (
                1 + end_growth * (2031 - y) / 3 + g * (y - 2028) / 3
            )
            basis = "模型收敛，非卖方"
        volume = annual - x["sales"] if y == 2026 else annual
        if volume <= 0:
            raise ValueError("隐含单季或全年收入非正，需核对期间、单位和预测版本")
        odds = weight / (1 - weight) * tilt ** min(y - 2025, 3)
        mix = odds / (1 + odds)
        shift = (mix - weight) * gap if gap is not None else 0
        margin = a["margin"] + shift + side * spread
        rows.append(
            dict(
                year=y,
                basis=basis,
                annual=annual,
                sales=volume,
                core_sales=volume * mix,
                other_sales=volume * (1 - mix),
                core_weight=mix,
                margin=margin,
                mix_effect=shift,
            )
        )
    return dict(
        rows=rows,
        historical_growth=history,
        share0=weight,
        tilt=tilt,
        segment_margin_gap=gap,
        margin_stress=spread,
    )


def calendar(day):
    cutoff = date.fromisoformat(day)
    year = cutoff.year
    days = [(date(y, 12, 31) - cutoff).days for y in range(year, year + 6)]
    quarter = (date(year, 12, 31) - date(year, 9, 30)).days
    if not 0 <= days[0] < quarter:
        raise ValueError("仅支持四季度价格日")
    return days, days[0] / quarter


def equity_bridge(x, a, q4, fraction):
    # 9月前的分红/购建/融资已经在期末现金和债务中；不能再加一遍历史FCFF。
    p = x["profile"]
    paid = sum(p.get("payments", []))
    elapsed = (q4 - x["interest"] / 3 * (1 - a["tax"])) * (1 - fraction)
    balance = x["cash"] + elapsed - paid
    free = balance - a["reserve"]
    # 已付换仓不是费用。新增非经营权利只按成本入一次，不进入经营现金及留存。
    acquired = p.get("asset_swap", 0)
    adjustment = free + x["nonop"] + acquired - x["debt"] - x["nci"]
    return dict(
        cash=x["cash"],
        excluded=x["money"] - x["cash"],
        paid=paid,
        elapsed=elapsed,
        balance=balance,
        reserve=a["reserve"],
        surplus=max(0, free),
        funding=max(0, -free),
        nonop=x["nonop"] + acquired,
        opening_nonop=x["nonop"],
        acquired=acquired,
        nci=x["nci"],
        debt=x["debt"],
        adjustment=adjustment,
        shares=x["shares"],
    )


def flows(x, a, path, g, roic, flow):
    days, fraction = calendar(x["day"])
    rows = []
    for i, op in enumerate(path["rows"]):
        sales = op["sales"]
        da = sales * a["da_rate"]
        lease = sales * a["lease_rate"]
        ebit = sales * op["margin"]
        tax = a["tax"] if ebit > 0 else 0
        if i == 0:
            # 季度购建强度，年末WC按滚动销售额变化。缺9M工程应付，基档沿六月余额。
            cap = (
                (x["capex"] - x["history"]["capex"])
                / (x["sales"] - x["h1_sales"])
                * sales
            )
            delta = op["annual"] * a["wc_rate"] - a["wc"]
        else:
            growth = sales - rows[-1]["annual"]
            delta = growth * a["wc_rate"]
            cap = max(0, da - lease) + max(0, growth) * a["asset_rate"]
        weight = max(0, (i - 3) / 2)
        # 30/31 年只逐步替换一次净再投资；维持原有购建与租赁相对比例。
        if weight:
            gross = cap + lease
            target = da + max(ebit, 0) * (1 - tax) * g / roic - delta
            amount = (1 - weight) * gross + weight * target
            if amount < 0 or gross <= 0:
                raise ValueError("过渡期再投资不可按正购建分摊")
            cap, lease = amount * cap / gross, amount * lease / gross
        f = flow(ebit, tax, da, cap, lease, delta)
        rows.append(
            dict(
                op,
                **f,
                days=days[i],
                transition=weight,
                reinvestment=f["nopat"] - f["fcff"],
                future=f["fcff"] * (fraction if not i else 1),
            )
        )
    return rows, equity_bridge(x, a, rows[0]["fcff"], fraction)


def discount(rows, b, wacc, g, roic, perpetuity):
    tv = perpetuity(rows[-1]["nopat"], wacc, g, roic)
    factors = [(1 + wacc) ** (-r["days"] / 365) for r in rows]
    pv = [r["future"] * f for r, f in zip(rows, factors)]
    terminal = tv * factors[-1]
    ev = sum(pv) + terminal
    equity = ev + b["adjustment"]
    return dict(
        wacc=wacc,
        g=g,
        roic=roic,
        retained=g / roic,
        pv=pv,
        explicit=sum(pv),
        terminal=tv,
        terminal_pv=terminal,
        ev=ev,
        terminal_weight=terminal / ev if ev else None,
        equity=equity,
        value=equity / b["shares"],
    )


def solve(price, intercept, slope):
    """仿射模型在 (0,1] 上的完整解集，不把端点夹逼或不收敛当作解。"""
    if not all(map(isfinite, (price, intercept, slope))):
        raise ValueError("非有限反解输入")
    if slope == 0:
        return dict(status="多解" if price == intercept else "无解")
    m = (price - intercept) / slope
    if not 0 < m <= 1:
        return dict(status="无解", outside=m)
    return dict(status="唯一", margin=m)


def reverse(x, a, rows, b, perpetuity):
    """27年起统一正EBIT率。30/31年稳态替换部分随NOPAT变，不冻结终值现金流。"""
    w, g, roic = a["wacc"], x["rates"]["rf"], a["steady"]

    def price(m):
        payments = [rows[0]["future"]]
        for r in rows[1:]:
            nopat = m * r["sales"] * (1 - a["tax"])
            fixed = r["reinvestment"] - r["transition"] * max(r["nopat"], 0) * g / roic
            payments.append(nopat * (1 - r["transition"] * g / roic) - fixed)
        tv = perpetuity(nopat, w, g, roic)
        payments[-1] += tv
        return (
            b["adjustment"]
            + sum(p / (1 + w) ** (r["days"] / 365) for p, r in zip(payments, rows))
        ) / b["shares"]

    one, half = price(1), price(0.5)
    slope = 2 * (one - half)
    ans = solve(x["price"], one - slope, slope)
    if "margin" in ans:
        check = price(ans["margin"])
        ans.update(check=check, residual=check - x["price"])
    return dict(ans, slope=slope, intercept=one - slope)


def relative(x):
    r = x["relative"]
    ttm = r["windows"][0]["parent"]
    valid = r["relative"] is not None
    profit = r["normal_parent"] if valid else ttm
    out = dict(
        basis="V2.1正常化归母" if valid else "仅滚动归母条件，不补V2.1区间",
        gaps=r["gaps"],
        profit=profit,
        eps=profit / x["shares"] if profit is not None else None,
    )
    if profit and profit > 0:
        for k, minimum in [("peer", 3), ("history", 250)]:
            anchor = r[k]
            if anchor["n"] >= minimum and anchor["median"] and anchor["median"] > 0:
                out[k] = dict(
                    n=anchor["n"],
                    pe=anchor["median"],
                    value=anchor["median"] * out["eps"],
                )
    if "peer" in out and "history" in out:
        out["difference"] = out["peer"]["value"] - out["history"]["value"]
    return out


def sensitivities(x, b, mid):
    p = x["profile"]
    eq = mid["equity"]
    n = b["shares"]
    out = dict(
        no_nonop=(eq - b["nonop"]) / n,
        zero_spare_cash=(eq - b["surplus"]) / n,
        zero_reserve=(eq + b["reserve"]) / n,
        book_nci_delta=b["nci"] / n,
    )
    if x["diluted"] > 0 and x["basic"] > 0:
        out["eps_ratio_shares"] = n * x["basic"] / x["diluted"]
        out["eps_ratio_value"] = eq / out["eps_ratio_shares"]
    if p.get("options"):
        out["exercise"] = (eq + p["strike"] * p["options"]) / (n + p["options"])
    if "treasury" in p:
        out["ex_treasury"] = eq / (n - p["treasury"])
    y = x["periods"]["20260930"]
    if y["n_income"] > 0:
        out["nci_by_profit"] = (
            (eq + b["nci"]) * y["n_income_attr_p"] / y["n_income"] / n
        )
    return out


def action_cases(x, a, rows, b, perpetuity):
    """独立条件，不改直接股数、收入或其余稳态参数。流量调整先折成价格日现值。"""
    p = x["profile"]
    out = []

    def record(kind, delta, shares, **details):
        alt = dict(b, adjustment=b["adjustment"] + delta, shares=shares)
        rev = reverse(x, a, rows, alt, perpetuity)
        item = dict(kind=kind, delta=delta, shares=shares, reverse=rev, **details)
        if rows[-1]["nopat"] > 0:
            item["value"] = discount(
                rows, alt, a["wacc"], x["rates"]["rf"], a["steady"], perpetuity
            )["value"]
        out.append(item)

    n = b["shares"]
    if p.get("treasury"):
        record("扣库存股", 0, n - p["treasury"])
    cost = b["acquired"]
    if cost:
        # 按现金支付或先赎回等额存量金融资产支付。两边同时平移，不产生新增EV。
        for redeemed in (0, cost):
            free = b["balance"] + redeemed - b["reserve"]
            for fraction in (0, 0.5, 1):
                record(
                    "换仓",
                    cost * (fraction - 1),
                    n,
                    redeemed=redeemed,
                    recovery=fraction,
                    reserve=b["reserve"],
                    surplus=max(0, free),
                    funding=max(0, -free),
                    nonop=b["opening_nonop"] - redeemed + cost * fraction,
                )
    if "offer" in p:
        plan = p["offer"]
        days = (date.fromisoformat(plan["date"]) - date.fromisoformat(x["day"])).days
        w = a["wacc"]
        proceeds = plan["gross"] / (1 + w) ** (days / 365)
        # 24个月按27/28年末各一半，允许先行自筹；只与现有扩张性购建配对，不抵维持性投入。
        matched = [max(0, r["capex"] - max(0, r["da"] - r["lease"])) for r in rows[1:3]]
        for title, budget, overlaps in [
            ("项目拟募·最大重合", sum(v[2] for v in plan["projects"]), True),
            ("项目拟募·全增量", sum(v[2] for v in plan["projects"]), False),
            ("项目总额·全增量", sum(v[1] for v in plan["projects"]), False),
        ]:
            offsets = [min(v, budget / 2) if overlaps else 0 for v in matched]
            extra = [budget / 2 - v for v in offsets]
            pv = sum(v / (1 + w) ** (r["days"] / 365) for v, r in zip(extra, rows[1:3]))
            for issue in (plan["shares"], plan["shares"] // 2):
                record(
                    "定增",
                    proceeds - pv,
                    n + issue,
                    basis=title,
                    new_shares=issue,
                    issue_price=plan["gross"] / issue,
                    days=days,
                    proceeds_pv=proceeds,
                    budget=budget,
                    expansion=matched,
                    overlap=offsets,
                    extra=extra,
                    extra_pv=pv,
                )
    return out


def calculate(x, flow, perpetuity):
    a = assumptions(x)
    r = x["rates"]
    cases = {}
    for side, label in enumerate(("熊", "基", "牛"), -1):
        path = operating_path(x, a, side, r["rf"])
        rows, b = flows(x, a, path, r["rf"], a["steady"], flow)
        case = cases[label] = dict(path=path, flows=rows, bridge=b, grid=[], gaps=[])
        case["reverse"] = reverse(x, a, rows, b, perpetuity)
        case["action_cases"] = action_cases(x, a, rows, b, perpetuity)
        if rows[-1]["nopat"] <= 0:
            case["gaps"].append(
                "稳态经营利润非正，不适用正增长永续；先核验可持续毛利和费用率"
            )
            continue
        mid = discount(rows, b, a["wacc"], r["rf"], a["steady"], perpetuity)
        case.update(dcf=mid, alternatives=sensitivities(x, b, mid))
        # 未知工程应付、现有资产回购和项目周期分别施压，不相加。
        for key, stress in [
            ("all_payables_operating", dict(x, project_h1=0)),
            (
                "q4_capex_at_9m_rate",
                dict(
                    x,
                    capex=x["history"]["capex"]
                    + x["capex"] * (x["sales"] - x["h1_sales"]) / x["sales"],
                ),
            ),
        ]:
            alt = assumptions(stress)
            payments, claims = flows(stress, alt, path, r["rf"], a["steady"], flow)
            case["alternatives"][key] = discount(
                payments, claims, a["wacc"], r["rf"], a["steady"], perpetuity
            )["value"]
        for g in (0, r["rf"], r["long"]):
            trial = operating_path(x, a, side, g)
            for roic in dict.fromkeys((a["wacc"], a["roic_proxy"])):
                if roic <= g:
                    case["gaps"].append(f"增量回报{roic:.4%}不支持增长{g:.4%}")
                    continue
                schedule, bridge = flows(x, a, trial, g, roic, flow)
                for step in (-1, 0, 1):
                    rate = a["wacc"] + step * r["crp"] * (1 - a["debt_weight"])
                    cell = discount(schedule, bridge, rate, g, roic, perpetuity)
                    case["grid"].append(cell)
        prices = [c["value"] for c in case["grid"]]
        case["range"] = [min(prices), max(prices)]
    rel = relative(x)
    main = cases["基"]
    evidence = min(len(s["full"]) for y, s in x["seller"].items() if y != "2029")
    category = (
        "多机构三字段"
        if evidence >= 2
        else "单机构三字段"
        if evidence
        else "部分字段"
        if any(s["op_rt"]["n"] or s["np"]["n"] for s in x["seller"].values())
        else "仅EPS"
        if any(s["eps"]["n"] for s in x["seller"].values())
        else "无卖方"
    )
    widths = [
        s[k]["spread"]
        for s in x["seller"].values()
        for k in ("op_rt", "np", "eps")
        if s[k]["spread"] is not None
    ]
    reasons = []
    if not main.get("dcf"):
        reasons.append("基档终值不适用")
    else:
        d = main["dcf"]
        if d["ev"] <= 0 or d["terminal_pv"] > d["explicit"]:
            reasons.append("终值主导")
        if main["range"][0] <= x["price"] <= main["range"][1]:
            reasons.append("折现/稳态敏感区间跨现价")
        if d["equity"] <= 0:
            reasons.append("条件权益非正")
        if "peer" in rel:
            rel.update(peer_minus_dcf=rel["peer"]["value"] - d["value"])
    if widths and max(widths) > 0.5:
        reasons.append("年度字段极差超过中位一半")
    if rel["gaps"]:
        reasons.append("V2.1原窗口不适用")
    if evidence < 2:
        reasons.append("缺多机构独立收入锚")
    tier = (
        "待补证"
        if "dcf" not in main
        else "探索"
        if evidence == 0
        else "敏感条件"
        if reasons
        else "多源对照"
    )
    return dict(
        code=x["code"],
        assumptions=a,
        relative=rel,
        cases=cases,
        coverage=category,
        confidence=dict(
            tier=tier, reasons=reasons, peak_spread=max(widths) if widths else None
        ),
    )
