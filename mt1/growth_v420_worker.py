"""独立条件实验。金额均为报表币元。"""


def settle(opening, units, sold, bought, price):
    balance = opening + bought * price
    cost = balance * sold / (units + bought)
    return cost, balance - cost, units + bought - sold


def invert(price, units, bridge, explicit, revenue, tax, w):
    if w <= 0:
        raise ValueError("零增长要求正折现率")
    return (price * units - bridge - explicit) * w * (1 + w) ** 2 / revenue / (1 - tax)


def scenario(x, case):
    stress = case == "压力"
    delay = 15 if stress or case == "延收" else 0
    buy = 1.03 if stress or case == "采购" else 1
    price = 0.97 if stress or case == "降价" else 1
    scale = 0.9 if stress else (1.1 if case == "增量" else 1)
    s = x["run"] / 4
    c = x["cost_rate"] * s
    fee = s * x["expense"]
    inv, ar, ap, pre = x["balance"]
    cover = inv / c
    u = cover
    prev = s
    rows = []
    for t in range(9):
        q = 1 if not t else scale
        # 已排产一季，随后按当季需求调整；不假定能撤回订单
        purchased = 1 if t <= 1 else scale
        p = price if t else 1
        b = buy if t else 1
        sales = s * q * p
        cost, end, left = settle(inv, u, q, purchased, c * b)
        rec = x["balance"][1] * sales / s + sales * delay / 91.25 * (t > 0)
        pay = x["balance"][2] * purchased * b
        advance = pre if not t else x["balance"][3] * scale * buy
        receipt = sales + ar - rec
        supplier = c * purchased * b + ap - pay + advance - pre
        op = sales - cost - fee
        tax = max(op, 0) * x["tax"]
        wc = end - inv + rec - ar + advance - pre - pay + ap
        fixed = max(0, sales - prev) * 4 * x["kf"] + (
            0.01 * sales if t and case in ("压力", "再投") else 0
        )
        free = op - tax - wc - fixed
        rows.append(
            dict(
                q="26Q4" if not t else f"{27 + (t - 1) // 4}Q{1 + (t - 1) % 4}",
                volume=q,
                price=p,
                buy=b,
                bought=purchased,
                opening=inv,
                units=u,
                sales=sales,
                cost=cost,
                ending=end,
                receivable=rec,
                payable=pay,
                prepaid=advance,
                receipt=receipt,
                purchase=c * purchased * b,
                paid=supplier,
                fee=fee,
                op=op,
                tax=tax,
                wc=wc,
                fixed=fixed,
                free=free,
            )
        )
        inv, u, ar, ap, pre, prev = end, left, rec, pay, advance, sales
    w = 0.12 if case == "折现" else 0.10
    explicit = sum(r["free"] / (1 + w) ** (i / 4) for i, r in enumerate(rows[1:], 1))
    revenue = 4 * sales
    norm = x["normal"] - (0.01 if stress or case == "终值" else 0)
    tv = revenue * norm * (1 - x["tax"]) / w / (1 + w) ** 2
    units = x["shares"] * x["fx"] * (1.05 if case == "汇率" else 1)
    need = invert(x["price"], units, x["bridge"], explicit, revenue, x["tax"], w)
    check = (
        explicit + revenue * need * (1 - x["tax"]) / w / (1 + w) ** 2 + x["bridge"]
    ) / units
    return rows, dict(
        explicit=explicit,
        tv=tv,
        normal=norm,
        need=need,
        required_gross=need + x["expense"],
        check=check,
        value=(explicit + tv + x["bridge"]) / units,
        days=ar / sales * 91.25,
    )


def replay(x):
    out = []
    for r in x["tests"]:
        history = {
            a["q"]: a
            for a in x["hist"]
            if a["visible"] <= r["cut"] and a["q"] < r["origin"]
        }
        a = history[r["anchor"]]
        prev = next((p for p in history.values() if p["i"] == a["i"] - 1), None)
        if prev is None:
            continue
        # 采购占款惯性替代：只投射上一期净占用，不把它叠加到旧预测
        delta = a["inv"] + a["ar"] - prev["inv"] - prev["ar"]
        new = a["op"] - a["capex"] - delta
        out.append(dict(**r, delta=delta, new=new))
    return out


def breakdown(x, paths):
    # H1分部权重分别桥接到Q3合并收入和结转成本；联想只有经营分部贡献。
    products = x["products"]
    revenue = sum(v[0] for v in products.values())
    cost = sum(v[1] for v in products.values())
    for case in ("基准", "压力", "增量"):
        for r in paths[case]["rows"]:
            for name, (a, b) in products.items():
                sales = r["sales"] * a / revenue
                amount = r["cost"] * b / cost
                fee = r["fee"] * a / revenue
                if x["code"] == "00992.HK":
                    amount = b * r["volume"]
                    fee = None
                yield dict(
                    case=case,
                    q=r["q"],
                    product=name,
                    anchor_s=a,
                    anchor_c=b,
                    vol=r["volume"],
                    price=sales / r["volume"],
                    unit_cost=amount / r["volume"],
                    sales=sales,
                    cost=amount,
                    contribution=sales - amount,
                    allocated_fee=fee,
                )


def calculate(x, flow=None, perpetuity=None):
    paths = {}
    for case in "基准 压力 增量 延收 再投 采购 降价 汇率 终值 折现".split():
        rows, v = scenario(x, case)
        paths[case] = dict(rows=rows, **v)
    return dict(
        code=x["code"],
        paths=paths,
        products=list(breakdown(x, paths)),
        replay=replay(x),
    )
