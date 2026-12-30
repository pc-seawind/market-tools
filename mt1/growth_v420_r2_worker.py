"""分产品等效量，净对外收入；不把内部抵销当存货。"""


def trajectory(x, branch):
    s = x["run"] / 4
    inv, ar, ap, pre = x["balance"]
    prev = s
    basecost = x["cost_rate"] * s
    buckets = {
        p: (inv * v["cost"] / basecost, inv / basecost) for p, v in x["parts"].items()
    }
    rows = []
    detail = []
    for t in range(1, 9):
        period = f"{27 + (t - 1) // 4}Q{1 + (t - 1) % 4}"
        year = "27" if t <= 4 else "28"
        sales = cost = stock = purchase = 0
        for p, v in x["parts"].items():
            q = (
                v[year]
                if branch != "旧线"
                else x["sales" if t <= 4 else "base_s"] / x["run"]
            )
            opening, units = buckets[p]
            # 建立可覆盖本季运行速度的存货；维持原始周转，收缩时不负采购
            bought = max(0, q * (1 + x["balance"][0] / basecost) - units)
            amount = (
                bought
                * v["cost"]
                * (1.03 if branch == "采购加3" and v["exposed"] else 1)
            )
            avg = (opening + amount) / (units + bought)
            used = q * avg
            end = opening + amount - used
            buckets[p] = (end, units + bought - q)
            revenue = q * v["sales"]
            sales += revenue
            cost += used
            stock += end
            purchase += amount
            detail.append(
                dict(
                    period=period,
                    part=p,
                    quantity=q,
                    price=v["sales"],
                    revenue=revenue,
                    opening=opening,
                    open_qty=units,
                    bought=bought,
                    purchase=amount,
                    unit_cost=avg,
                    cost=used,
                    ending=end,
                    ar=x["balance"][1] * revenue / s,
                    pre=x["balance"][3] * amount / basecost,
                    ap=x["balance"][2] * amount / basecost,
                )
            )
        recv = x["balance"][1] * sales / s
        due = x["balance"][2] * purchase / basecost
        adv = x["balance"][3] * purchase / basecost
        receipts = sales + ar - recv
        paid = purchase + ap - due + adv - pre
        fixed = max(sales - prev, 0) * 4 * x["kf"]
        fee = sales * x["expense"]
        op = sales - cost - fee
        tax = max(0, op) * x["tax"]
        free = receipts - paid - fee - tax - fixed
        rows.append(
            dict(
                period=period,
                sales=sales,
                cost=cost,
                purchase=purchase,
                stock=stock,
                ar=recv,
                ap=due,
                pre=adv,
                receipts=receipts,
                paid=paid,
                fee=fee,
                op=op,
                tax=tax,
                fixed=fixed,
                free=free,
            )
        )
        inv, ar, ap, pre, prev = stock, recv, due, adv, sales
    pv = sum(r["free"] / 1.1 ** (t / 4) for t, r in enumerate(rows, 1))
    norm = x["normal"] * (1 - x["tax"])
    tv = 4 * sales * norm / 0.121
    denom = x["shares"] * x["fx"]
    needed = (x["price"] * denom - x["bridge"] - pv) * 0.121 / norm
    # 固定显性路径，额外稳态销售按28末净营运资金和固定资本强度追加一次投入
    capital = x["kf"] + (stock + recv + adv - due) / (4 * sales)
    gap = x["price"] * denom - pv - tv - x["bridge"]
    slope = norm / 0.1 - capital
    funded = 4 * sales + gap * 1.21 / slope if gap > 0 and slope > 0 else None
    return dict(
        rows=rows,
        detail=detail,
        explicit=pv,
        tv=tv,
        value=(pv + tv + x["bridge"]) / denom,
        need_sales=needed,
        need_margin=needed * x["normal"] / (4 * sales),
        funded=funded,
        capital=capital,
        slope=slope,
        check=(pv + needed * norm / 0.121 + x["bridge"]) / denom,
    )


def calculate(x, flow=None, perpetuity=None):
    return dict(
        code=x["code"], paths={k: trajectory(x, k) for k in ("业务", "旧线", "采购加3")}
    )
