"""428 专用：金额先按登记的十进制值汇总，增长线不用开立方后的浮点数判定。"""

from fractions import Fraction


def exact(value):
    return Fraction(str(value))


def four_years(years):
    # years 按财年从桥年起，列为收入、营业利润、CFO减购建。
    if any(s <= 0 for s, _, _ in years):
        return dict(status="收入路径非正")
    bridge = years[0][0]
    sales, profit, _ = years[-1]
    cash = sum(net for _, _, net in years[1:])
    # 1.15 = 23/20。g3 仅展示，不参与双线判定。
    gap = sales * 20**3 - bridge * 23**3
    return dict(
        status="有效",
        bridge=float(bridge),
        sales=float(sales),
        profit=float(profit),
        cash3=float(cash),
        g3=0.15 if gap == 0 else float(sales / bridge) ** (1 / 3) - 1,
        decision=int(gap >= 0 and cash > 0),
    )


def path_result(path):
    if len(path) != 16 or any(x is None or None in x for x in path):
        return dict(status="缺路径")
    return four_years(
        [
            tuple(sum(map(exact, col)) for col in zip(*path[i : i + 4], strict=True))
            for i in range(0, 16, 4)
        ]
    )


def reported_result(rows, basis):
    # A 股年末累计；小米逐季；联想收入/营业利润逐季、现金取每财年末累计。
    step = 1 if basis == "YTD" else 4
    years = []
    for i in range(0, 4 * step, step):
        year = rows[i : i + step]
        cash_rows = year if basis == "Q" else year[-1:]
        years.append(
            (
                sum(exact(x["s"]) for x in year),
                sum(exact(x["op"]) for x in year),
                sum(exact(x["cfo"]) - exact(x["buy"]) for x in cash_rows),
            )
        )
    return four_years(years)
