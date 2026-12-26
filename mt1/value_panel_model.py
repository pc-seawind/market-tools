"""V2.7 纯计算切片，与 V2.6 的经营路径/报表公式一同送至只读 CPU 槽。"""

from datetime import date

# 分片的 python -I -c 由协调端先装入母版函数，普通 import 则走包。
if __package__:
    from .value_intrinsic import flow, perpetuity
    from .value_outlook_model import (
        assumptions,
        calendar,
        discount,
        equity_bridge,
        flows,
        operating_path,
        relative,
        solve,
    )


def margins(price, value):
    if price <= 0:
        raise ValueError("需正收盘价")
    return dict(
        value=value,
        safety=1 - price / value if value is not None and value > 0 else None,
        upside=value / price - 1 if value is not None else None,
        covers=value >= price if value is not None else None,
    )


def commercial_paper(x, tax, settled):
    """英特集团 9/30 双券在其他流动负债。应计计息到12/25收盘；资金用途另缺。"""
    face = 300000000

    def accrued(start, end, coupon):
        return (
            face
            * coupon
            * (date.fromisoformat(end) - date.fromisoformat(start)).days
            / 365
        )

    first = 303523479.45 - face
    second = accrued("2026-09-22", "2026-12-26", 0.0139)
    third = accrued("2026-11-11", "2026-12-26", 0.0134)
    pre = accrued("2026-03-09", "2026-10-01", 0.0163) + accrued(
        "2026-09-22", "2026-10-01", 0.0139
    )
    # 其他贷款仍采用母版的季度近似，剔除两券的9M估计利息后再外推，不能叠加。
    quarter = first + second + third - pre
    interest = (x["interest"] - pre) / 3 * 86 / 92 + quarter
    cash = face - (face + first if settled else 0)
    liability = face * 2 + second + third + (0 if settled else face + first)
    return dict(
        assumed_settlement=settled,
        opening_principal=2 * face,
        opening_accrual=pre,
        due_interest=first,
        second=second,
        third=third,
        q4_coupon=quarter,
        net_financing_cash=cash,
        debt_change=liability,
        other_interest=(x["interest"] - pre) / 3 * 86 / 92,
        tax_shield=interest * tax,
        incremental_net_debt=liability - cash,
        proceeds=face,
        paid=face + first if settled else None,
    )


def bridge27(x, a, q4, settled=False):
    _, fraction = calendar(x["day"])
    b = equity_bridge(x, a, q4, fraction)
    if x["code"] == "000411.SZ":
        cp = commercial_paper(x, a["tax"], settled)
        elapsed = q4 * (1 - fraction) - cp["other_interest"] + cp["tax_shield"]
        b.update(
            paper=cp,
            debt=b["debt"] + cp["debt_change"],
            elapsed=elapsed,
            balance=b["cash"] + elapsed + cp["net_financing_cash"],
        )
        free = b["balance"] - b["reserve"]
        b.update(
            surplus=max(0, free),
            funding=max(0, -free),
            adjustment=free + b["nonop"] - b["nci"] - b["debt"],
        )
    b["net_debt"] = b["debt"] - b["balance"]
    return b


def capital_cost(x, beta, tax):
    # 同业已含杠杆的权益 beta 是条件坐标，不对它再加一次杠杆。债务用9月本金边界。
    debt = x["debt"] + (600000000 if x["code"] == "000411.SZ" else 0)
    weight = debt / (debt + x["equity"])
    ke = x["rates"]["rf"] + beta * x["rates"]["erp"]
    kd = max(x["rates"]["aaa"], x["interest"] * 4 / 3 / debt) if debt else None
    return dict(
        beta=beta,
        debt_weight=weight,
        interest_base=debt,
        ke=ke,
        kd=kd,
        wacc=ke * (1 - weight) + (kd or 0) * (1 - tax) * weight,
    )


def schedule(x, a, path, g, steady):
    # Q4–2029沿用原现金购建/周转约束。2030先让增量回报走到中点，2031才完全收敛。
    rows, _ = flows(x, a, path, g, steady, flow)
    start = a["roic_proxy"]
    for i, r in enumerate(rows):
        weight = r["transition"]
        rate = steady
        if weight and start > 0:
            rate = steady * weight + start * (1 - weight)
        fixed = r["reinvestment"] - weight * max(0, r["nopat"]) * g / steady
        if weight:
            old = r["capex"] + r["lease"]
            new = old + weight * max(0, r["nopat"]) * g * (1 / rate - 1 / steady)
            if new < 0 or old <= 0:
                raise ValueError("过渡期购建不可分配")
            r.update(
                flow(
                    r["ebit"],
                    r["tax"],
                    r["da"],
                    new * r["capex"] / old,
                    new * r["lease"] / old,
                    r["delta_wc"],
                )
            )
            r.update(future=r["fcff"], reinvestment=r["nopat"] - r["fcff"])
        r.update(
            fixed=fixed,
            target_return=rate if weight else None,
            variable=weight * g / rate,
            reinvest_rate=r["reinvestment"] / r["nopat"] if r["nopat"] > 0 else None,
        )
        if i and i < len(rows) - 1 and r["reinvestment"] > 0:
            r["implied_incremental"] = (rows[i + 1]["nopat"] - r["nopat"]) / r[
                "reinvestment"
            ]
    return rows


def invert(x, a, rows, b, w, g, roc):
    """正利润率区间的解析解；以逐年现金流重新折现，含过渡期投入可行域。"""
    if not (w > g >= 0 and roc > g):
        return dict(status="不适用")
    factors = [(1 + w) ** (-r["days"] / 365) for r in rows]
    intercept = b["adjustment"] + rows[0]["future"] * factors[0]
    slope = 0
    for r, f in zip(rows[1:], factors[1:]):
        intercept -= f * r["fixed"]
        profit = r["sales"] * (1 - a["tax"])
        slope += f * profit * (1 - r["variable"])
    slope += factors[-1] * perpetuity(profit, w, g, roc)
    intercept /= b["shares"]
    slope /= b["shares"]
    ans = solve(x["price"], intercept, slope)
    ans.update(intercept=intercept, slope=slope)
    if "margin" in ans:
        trial = [rows[0]]
        for r in rows[1:]:
            nopat = ans["margin"] * r["sales"] * (1 - a["tax"])
            spend = r["fixed"] + nopat * r["variable"]
            if spend + r["da"] - r["delta_wc"] < -1e-5:
                return dict(status="无解", outside=ans["margin"], reason="隐含购建为负")
            trial.append(dict(r, nopat=nopat, future=nopat - spend))
        check = discount(trial, b, w, g, roc, perpetuity)["value"]
        ans.update(check=check, residual=check - x["price"])
    return ans


def grid27(x, a, side):
    risk = x["risk_sample"]
    for label, beta in [
        ("同业", risk["peer_beta"]),
        ("个股120", risk["beta"]),
        ("个股60", risk["short"]),
        ("市场单位", 1),
    ]:
        w = None if beta is None else capital_cost(x, beta, a["tax"])["wacc"]
        for g in (0, x["rates"]["rf"], x["rates"]["long"]):
            for basis, roc in [
                ("资本成本", w),
                ("存量效率", a["roic_proxy"]),
                ("同行FY25", risk["peer_roic"]),
            ]:
                cell = dict(
                    discount=label, beta=beta, wacc=w, g=g, return_basis=basis, roic=roc
                )
                if beta is None:
                    yield dict(cell, reason=f"{label}风险样本不足", covers=None)
                    continue
                if not w > g >= 0 or roc is None or roc <= g:
                    reason = (
                        "同行不足三家" if roc is None else "WACC或增量回报不支持增长"
                    )
                    yield dict(cell, reason=reason, covers=None)
                    continue
                path = operating_path(x, a, side, g)
                try:
                    rows = schedule(x, a, path, g, roc)
                except ValueError as err:
                    yield dict(cell, reason=str(err), covers=None)
                    continue
                if rows[-1]["nopat"] <= 0:
                    yield dict(cell, reason="稳态利润非正", covers=None)
                    continue
                b = bridge27(x, a, rows[0]["fcff"])
                d = discount(rows, b, w, g, roc, perpetuity)
                yield dict(
                    cell,
                    **margins(x["price"], d["value"]),
                    terminal_weight=d["terminal_weight"],
                )


def stresses(x, a, path, rows, b, d):
    """单项敏感性，不把冲击相加。回款压力按额外永久占款处理。"""
    g = x["rates"]["rf"]
    w = a["wacc"]
    out = {}

    def add(label, v):
        out[label] = margins(x["price"], v)

    for sign in (-1, 1):
        rate = w + sign * 0.01
        if rate > g:
            add(f"折现{sign:+}pp", discount(rows, b, rate, g, w, perpetuity)["value"])
        shock = dict(
            rows=[dict(r, margin=r["margin"] + sign * 0.01) for r in path["rows"]]
        )
        alt = schedule(x, a, shock, g, w)
        val = None
        if alt[-1]["nopat"] > 0:
            val = discount(alt, bridge27(x, a, alt[0]["fcff"]), w, g, w, perpetuity)[
                "value"
            ]
        add(f"利润率{sign:+}pp", val)
    for days in (10, 30):
        add(f"回款延长{days}天", d["value"] - x["ttm"] * days / 365 / b["shares"])
    add("非经营资产不变现", d["value"] - b["nonop"] / b["shares"])
    p = x["profile"]
    if "treasury" in p:
        add("扣库存股", d["equity"] / (b["shares"] - p["treasury"]))
    if p.get("options"):
        add(
            "全行权",
            (d["equity"] + p["options"] * p["strike"]) / (b["shares"] + p["options"]),
        )
    if x["code"] == "688612.SH":
        qty = 549400
        add(
            "第二类回购股全部归属",
            (d["equity"] + qty * 19.45) / (b["shares"] - p["treasury"] + qty),
        )
        # H1主业分项占合并销售比，销量与成本不变的单项价格冲击。
        delta = 0.05 * 2320031300 / x["h1_sales"]
        loss = dict(rows=[dict(r, margin=r["margin"] - delta) for r in path["rows"]])
        alt = schedule(x, a, loss, g, w)
        add(
            "车载降价5%等额侵蚀EBIT",
            discount(alt, bridge27(x, a, alt[0]["fcff"]), w, g, w, perpetuity)["value"],
        )
    if x["code"] == "000411.SZ":
        add("拟注销实施", (d["equity"] - 44604) / (b["shares"] - 10800))
        add(
            "库存多10天",
            d["value"]
            - x["ttm"]
            * (1 - x["periods"]["20260930"]["grossprofit_margin"] / 100)
            * 10
            / 365
            / b["shares"],
        )
    if x["code"] == "605056.SH":
        add("12/28注销实施", (d["equity"] - 1253040) / (b["shares"] - 181600))
    if x["code"] == "001216.SZ":
        add("认缴全付且损失", d["value"] - 50000000 / b["shares"])
    if x["code"] == "300832.SZ":
        add("不扣分派权利对照", d["value"] + 937885436.40 / b["shares"])
    return out


def calculate(x, flow, perpetuity):
    a = assumptions(x)
    risk = x["risk_sample"]
    beta = risk["peer_beta"]
    a.update(capital_cost(x, 1 if beta is None else beta, a["tax"]))
    a.update(
        steady=a["wacc"],
        steady_rule="增量回报向资本成本收敛",
        discount_basis="同业权益β中位"
        if beta is not None
        else "同业风险样本不足，仅β=1条件",
    )
    w, g = a["wacc"], x["rates"]["rf"]
    rel = relative(x)
    cases = {}
    for side, label in enumerate(("熊", "基", "牛"), -1):
        if x["profile"].get("inapplicable"):
            cases[label] = dict(
                reason=x["profile"]["inapplicable"],
                grid=[],
                reverse=dict(status="不适用"),
            )
            continue
        path = operating_path(x, a, side, g)
        case = cases[label] = dict(path=path, grid=list(grid27(x, a, side)))
        if beta is None:
            case["condition"] = a["discount_basis"]
        if not w > g >= 0:
            case.update(reason="WACC不支持永续", reverse=dict(status="不适用"))
            continue
        # 与 grid27 相同：购建分摊不可行时只失效本档，不把其他档和相对锚一同丢弃。
        try:
            rows = schedule(x, a, path, g, w)
        except ValueError as err:
            case.update(reason=str(err), reverse=dict(status="不适用"))
            continue
        b = bridge27(x, a, rows[0]["fcff"])
        case.update(flows=rows, bridge=b, reverse=invert(x, a, rows, b, w, g, w))
        if "paper" in b:
            alt = bridge27(x, a, rows[0]["fcff"], True)
            case.update(
                if_settled=alt, settled_reverse=invert(x, a, rows, alt, w, g, w)
            )
        if rows[-1]["nopat"] <= 0:
            case.update(reason="稳态利润非正，不作增长永续")
            continue
        d = discount(rows, b, w, g, w, perpetuity)
        case.update(
            dcf=d,
            comparison=margins(x["price"], d["value"]),
            stress=stresses(x, a, path, rows, b, d),
        )
        if "paper" in b:
            case["settled_dcf"] = discount(rows, alt, w, g, w, perpetuity)
        if x.get("baseline") and label in x["baseline"]:
            # 固定顺序替换，余项交互归后一步；母版原值不重算。
            old = x["baseline"][label]
            ow, orr = old["wacc"], old["roic"]
            staged, _ = flows(x, a, path, g, orr, flow)
            legacy = equity_bridge(x, a, staged[0]["fcff"], calendar(x["day"])[1])
            steps = {
                "V2.6.1": old["value"],
                "预测": discount(staged, legacy, ow, g, orr, perpetuity)["value"],
                "权益桥": discount(staged, b, ow, g, orr, perpetuity)["value"],
                "资本成本": discount(staged, b, w, g, orr, perpetuity)["value"],
                "回报收敛": d["value"],
            }
            case["waterfall"] = steps
            case["delta"] = {
                k: v - prev
                for (k, v), prev in zip(list(steps.items())[1:], steps.values())
            }
    return dict(code=x["code"], assumptions=a, relative=rel, cases=cases)
