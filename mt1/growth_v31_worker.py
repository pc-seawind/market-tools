"""独立分片：产品量价情景与历史相似状态分布。金额单位由输入指定。"""

from bisect import bisect_left, bisect_right
from math import ceil, sqrt
from statistics import mean, median


def distribution(train, targets):
    # 训练集内部的分位距离，既不让极端增速支配距离，也不截断极端结果。
    columns = [sorted(col) for col in zip(*(r["features"] for r in train))]

    def ranks(row):
        return [
            (bisect_left(c, x) + bisect_right(c, x)) / (2 * len(c))
            for c, x in zip(columns, row["features"])
        ]

    samples = [ranks(r) for r in train]
    n = ceil(sqrt(len(train)))
    result = []
    for row in targets:
        pos = ranks(row)
        distances = sorted(
            (sum((a - b) ** 2 for a, b in zip(pos, other)), i)
            for i, other in enumerate(samples)
        )
        # 边界同距全保留
        group = [train[i] for d, i in distances if d <= distances[n - 1][0]]
        paths = []
        for peer in group:
            g, dm, dc = peer["outcome"]
            paths.append(
                [
                    peer["ticker"],
                    peer["year"],
                    g,
                    (1 + g) * (row["features"][4] + dm),
                    (1 + g) * (row["features"][5] + dc),
                ]
            )
        growth = sorted(p[2] for p in paths)
        k = len(paths)
        out = dict(
            ticker=row["ticker"],
            year=row["year"],
            train=len(train),
            neighbors=k,
            companies=len(set(p[0] for p in paths)),
            past=row["features"][0],
            pred=mean(growth),
            p10=growth[ceil(0.1 * k) - 1],
            p50=median(growth),
            p90=growth[ceil(0.9 * k) - 1],
            p_up=sum(g > 0 for g in growth) / k,
            profit=mean(p[3] for p in paths),
            cash=mean(p[4] for p in paths),
            positive_joint=sum(
                g > 0 and profit > row["features"][4] and cash > 0
                for _, _, g, profit, cash in paths
            )
            / k,
            outside=[
                j
                for j, (c, x) in enumerate(zip(columns, row["features"]))
                if x < c[0] or x > c[-1]
            ],
            distance=sqrt(distances[n - 1][0]),
        )
        if row["year"] == 2026:
            out["peers"] = paths
        result.append(out)
    return result


def operating(
    f,
    demand=0,
    capacity=0,
    asp=0,
    unit_cost=0,
    delay=0,
    inventory_days=0,
    fixed_growth=0,
):
    # 统一将驱动单位定义为最终交付，而非订单、设计产能或渠道出货。
    sold = min(demand, capacity)
    if min(sold, asp, unit_cost) <= -1:
        raise ValueError("量价条件越界")
    qty = f["engine"] * sold
    price = (f["engine"] + qty) * asp
    cost = f["engine_cost"] * ((1 + sold) * (1 + unit_cost) - 1)
    sales = f["run"] + qty + price
    cogs = f["cost"] + cost
    # 变动费用随销售额，固定费用按情景独立调整。
    gross = sales - cogs
    variable = f["variable"] * sales / f["run"]
    fixed = f["fixed"] * (1 + fixed_growth)
    core = gross - variable - fixed
    s0 = f["nine"] + f["q4"]
    op0 = f["nine_core"] + f["q4_core"]
    receivable = f["ar"] * (sales / f["run"] - 1) + delay * sales / 365
    stocks = (f["stock"] - f["ap"]) * (
        cogs / f["cost"] - 1
    ) + inventory_days * cogs / 365
    net_invest = sales * (f["capex_rate"] - f["da_rate"])
    # 只对正利润缴税，亏损不确认税收收益
    after = core - max(0, core) * f["tax"]
    cash = after - net_invest - receivable - stocks
    return dict(
        sales26=s0,
        core26=op0,
        base_effect=f["run"] - s0,
        quantity=qty,
        price=price,
        increment_cost=cost,
        sales=sales,
        growth=sales / s0 - 1,
        gross=gross,
        core=core,
        core_growth=core / op0 - 1 if op0 > 0 else None,
        core_vs_run=core - (f["run"] - f["cost"] - f["variable"] - f["fixed"]),
        after_tax=after,
        net_invest=net_invest,
        delta_ar=receivable,
        delta_stock_ap=stocks,
        cash=cash,
        extra_days_to_zero=365 * cash / sales,
    )


def calculate(x, flow, perpetuity):
    if "train" in x:
        return dict(code=x["code"], predictions=distribution(x["train"], x["targets"]))
    f = x["firm"]
    out = []
    for name, assumptions in x["tests"].items():
        out.append(dict(case=name, **operating(f, **assumptions)))
    return dict(code=x["code"], cases=out)
