"""V4 只读报表：拆解新增收入，反求穿越周期需要的单位盈利。"""

import sys
from pathlib import Path
from statistics import median
from math import ceil, log1p
from .growth_v31 import save
from .growth_v34 import first
from .growth_v34_bridge import table
from .research_work import read
from .growth_v40_worker import inverse40


def sales_bridge(c, x, f, s):
    a = x["firm"]
    run = f["run"]
    base = f["base"]
    carry = run - base
    demand = share = supply = delivery = price = 0.0
    if x["sector"] == "memory":
        for r, _, kind in a["products"].values():
            if kind in ("mixed", "nand", "dram"):
                v = run * r / a["h1"][0]
                delivery += v * s["delivery"]
                p, q = s[kind]
                price += v * (1 + s["delivery"]) * (p + 3 * q) / 4
    elif c == "01810.HK":
        delivery = a["engine"] * (s["autos"] / 403900 - 1)
        demand = 182314528000 * s["market"]
        price = (182314528000 + demand) * s["price"]
    elif c == "00992.HK":
        delivery = min(8e10 * s["conversion"], a["engine"] * s["market"])
        idg = 4 * 17365018000 * 30237557 / 31786450
        demand = idg * s["pc"]
        price = (idg + demand) * s["price"]
    else:
        carry = 0
        engine = base * a["engine"] * s["exposure"] / run
        demand = engine * s["market"]
        share = (engine + demand) * s["share"]
        requested = engine + demand + share
        available = min(requested, engine * (1 + s["capacity"]))
        supply = available - requested
        delivery = available * (s["delivery"] - 1)
        price = available * s["delivery"] * s["price"]
    return dict(
        base=base,
        carry=carry,
        demand=demand,
        share=share,
        capacity=supply,
        delivery=delivery,
        price_effect=price,
        final=base + carry + demand + share + supply + delivery + price,
    )


def history(folder, inputs):
    years = []
    for c in inputs:
        if c.endswith("HK"):
            continue
        data = read(folder / (c + "-income.json"))
        for t in range(2023, 2026):
            d, y, cost = first(
                data["rows"], str(t) + "1231", "20261228", ["revenue", "oper_cost"]
            )
            years.append(
                dict(
                    ticker=c,
                    year=t,
                    announced=d,
                    seen=data["fetched_at"],
                    sales=y,
                    cost=cost,
                    gm=1 - cost / y,
                )
            )
    return years


def duration(n, bar, w):
    # 2028 起每年增长20%，增量资本回报30%。按利润口径的缺口求几何级数。
    if n <= 0:
        return None
    if bar <= n:
        return 0
    gap = (bar / n - 1) / (0.20 * (1 - w / 0.30))
    step = (0.20 - w) / (1 + w)
    return ceil(log1p(gap * step) / log1p(step))


def cycle(f, v, g):
    n = float(v["nopat"])
    sales = float(v["sales"])
    cash = float(v["cash"])
    w = float(v["wacc"])
    units = f["shares"] * f["fx"]
    bar = float(v["required"])
    pretax = bar / (1 - f["tax"]) if bar > 0 else bar

    def price(profit):
        if profit > 0:
            return (f["bridge"] + (cash + profit / w) / (1 + w)) / units

    normal = None
    if g is not None:
        core = sales * (g - f["variable"]) - f["fixed"]
        normal = core - max(core, 0) * f["tax"]
    flat = price(n)
    return dict(
        ticker=v["ticker"],
        name=v["name"],
        case=v["case"],
        wacc=w,
        price=f["price"],
        growth=sales / f["base"] - 1,
        core_growth=float(v["core"]) / f["core26"] - 1,
        sales=sales,
        nopat=n,
        cash=cash,
        need=bar,
        hold_fraction=bar / n if n > 0 else None,
        needed_gm=f["variable"] + (pretax + f["fixed"]) / sales,
        median_gm=g,
        normalized=normal,
        normalized_value=price(normal) if normal is not None else None,
        flat=flat,
        retain75=price(n * 0.75),
        retain50=price(n * 0.50),
        release_reserve=flat + f["reserve"] / units if flat is not None else None,
        extra_asset=flat + f["asset_alternative"] / units
        if flat is not None and f["asset_alternative"]
        else None,
        rate20=v["rate"],
        years20=duration(n, bar, w),
        cash_after_30=cash - sales * 30 / 365,
    )


def export(root):
    inputs = read(root / "inputs.json")
    legacy = read(root.parent / "growth-v34/assumptions.json")
    drivers = read(root.parent / "growth-v37/drivers.json")
    years = table(root / "history.csv")
    parts = []
    cases = []
    for c, z in inputs.items():
        f = z["f"]
        for k, s in drivers[c].items():
            parts.append(
                dict(
                    ticker=c, name=f["name"], case=k, **sales_bridge(c, legacy[c], f, s)
                )
            )
        gm = [float(a["gm"]) for a in years if a["ticker"] == c]
        for v in table(root / "values.csv"):
            if v["ticker"] == c and float(v["roic"]) == 0.20:
                cases.append(cycle(f, v, median(gm) if gm else None))
    save(root / "changes.csv", parts)
    save(root / "durability.csv", cases)
    x = inputs["01810.HK"]["f"]
    hk = []
    for label, shares in [
        ("Q3基本加权", x["shares"]),
        ("12/28总股本近似", 25741870000),
        ("Q3稀释加权", read(root / "bridge.json")["01810.HK"]["alt_shares"]),
    ]:
        need = shares * x["price"] * x["fx"] - x["bridge"]
        for case in cases:
            if case["ticker"] == "01810.HK" and case["wacc"] == 0.10:
                hk.append(
                    dict(
                        label=label,
                        shares=shares,
                        case=case["case"],
                        required=(need * 1.1 - case["cash"]) * 0.10,
                        rate=inverse40(case["cash"], case["nopat"], 0.10, 0.2, need),
                    )
                )
    save(root / "mi.csv", hk)
    book(root, inputs, parts, cases)


def book(root, inputs, parts, cases):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter as col
    from openpyxl.worksheet.datavalidation import DataValidation

    w = Workbook()
    w.remove(w.active)

    def sheet(name, heading, cols, rows, perc=(), edit=()):
        t = w.create_sheet(name)
        t.sheet_view.showGridLines = False
        t.append([heading])
        t.merge_cells(start_row=1, end_row=1, start_column=1, end_column=len(cols))
        t.append(cols)
        for row in rows:
            t.append(row)
        for i, line in enumerate(t.rows, 1):
            for j, cell in enumerate(line, 1):
                changed = j in edit and i > 2
                cell.fill = PatternFill(
                    "solid",
                    fgColor="12304C"
                    if i == 1
                    else "166A6C"
                    if i == 2
                    else "DEEEFF"
                    if changed
                    else "EFF5FA"
                    if i % 2
                    else "FFFFFF",
                )
                cell.font = Font(
                    name="Microsoft YaHei",
                    size=11 if i == 1 else 10,
                    bold=i <= 2,
                    color="FFFFFF" if i <= 2 else "0060BC" if changed else "153A54",
                )
                cell.alignment = Alignment(vertical="center")
                if i > 2 and j > 1:
                    cell.number_format = (
                        "0.00%;[Red](0.00%);0.00%"
                        if j in perc
                        else "#,##0.00;[Red](#,##0.00);0.00"
                    )
            t.row_dimensions[i].height = 28 if i <= 2 else 21
        for j, h in enumerate(cols, 1):
            t.column_dimensions[col(j)].width = max(
                17 if j <= 2 else 14, 2 * len(h) + 4
            )
        t.freeze_panes = "C3"
        t.auto_filter.ref = f"A2:{col(len(cols))}{t.max_row}"
        return t

    def amount(v):
        return v / 1e8 if v is not None else None

    base = [p for p in cases if p["wacc"] == 0.1]

    def picked(p):
        return p["case"] == ("hold" if p["ticker"] == "603986.SH" else "reprice")

    named = [p for p in base if picked(p)]
    fy = [
        a
        for a in table(root / "forecasts.csv")
        if a["method"] == "scope12" and a["year"] == "2026" and a["task"] == "FY"
    ]

    def firm(c):
        return inputs[c]["f"]

    def row(p):
        return [
            p["name"],
            p["case"],
            p["price"],
            p["growth"],
            p["core_growth"],
            amount(p["nopat"]),
            amount(p["cash"]),
            amount(p["need"]),
            p["hold_fraction"],
            p["needed_gm"],
            p["median_gm"],
            float(p["rate20"]),
            p["flat"],
            p["retain75"],
            p["normalized_value"],
            p["years20"],
        ]

    cols = "公司 路径 12/29价 27收入增速 核心经利增速 27税后经营利润 27现金代理 平稳所需利润 需维持比例 所需毛利率 23–25中位 四年所需增速 维持每股 维持75% 历史毛利每股 20%增长所需年数".split()
    sheet(
        "八股条件",
        "经营假设，不是目标价｜金额亿元，联想亿美元；每股按交易货币。折现10%；四年反推按增量回报20%，末列年数按30%。",
        cols,
        [row(p) for p in named],
        (4, 5, 9, 10, 11, 12),
    )
    sheet(
        "同行分布",
        "2027 同行参照｜最后三列只描述同行原始结果，不是个股经利或股价概率",
        "公司 同行公司年 近邻权重 收入增速均值 同行收入毛利双增 同行净现金为正 前两者同时".split(),
        [
            [firm(a["ticker"])["name"], int(a["n"])]
            + [float(a[k]) for k in ("lam", "sales", "joint", "cash_pos", "both")]
            for a in fy
        ],
        range(3, 8),
    )
    sheet(
        "全部路径",
        "stat 为同业映射的路径期望，其余为经营假设。蓝色输入可在下一页单独修改。",
        cols,
        [row(p) for p in base],
        (4, 5, 9, 10, 11, 12),
    )
    formulas = []
    for i, p in enumerate(base, 3):
        f = firm(p["ticker"])
        formulas.append(
            [
                p["name"],
                p["case"],
                p["price"],
                amount(f["shares"]),
                f["fx"],
                amount(f["bridge"]),
                amount(p["cash"]),
                amount(p["nopat"]),
                0.10,
                1,
                f'=IF(AND(I{i}>0,H{i}*J{i}>0),(F{i}+(G{i}+H{i}*J{i}/I{i})/(1+I{i}))/(D{i}*E{i}),"")',
                f'=IF(AND(ISNUMBER(K{i}),K{i}>0),1-C{i}/K{i},"")',
                f'=IF(I{i}>0,((C{i}*D{i}*E{i}-F{i})*(1+I{i})-G{i})*I{i},"")',
                f'=IF(AND(ISNUMBER(M{i}),H{i}>0),M{i}/H{i},"")',
            ]
        )
    t = sheet(
        "反推试算",
        "蓝格可改｜税后利润维持比例指 2028 年起每年相对 2027 年。折现率需大于零。金额以亿计；汇率为每交易币对应模型币。",
        "公司 路径 原价 亿股 汇率 净调整额 27现金 27税后利润 折现率 维持比例 每股条件值 安全边际 所需税后利润 需维持比例".split(),
        formulas,
        (9, 10, 12, 14),
        range(3, 11),
    )
    dv = DataValidation(
        type="decimal", operator="greaterThan", formula1="0", showErrorMessage=True
    )
    t.add_data_validation(dv)
    for j in "CDEI":
        dv.add(f"{j}3:{j}{t.max_row}")
    sheet(
        "收入来源",
        "2026E 到 2027 的收入增量（亿）｜存储的量在交付栏；港股的汽车和订单转化在交付栏；零为该路径未设变动。",
        "公司 路径 26E基数 速度结转 市场量 份额 产能约束 交付或转化 提价降价 27E合计".split(),
        [
            [p["name"], p["case"]] + [amount(v) for v in list(p.values())[3:]]
            for p in parts
        ],
    )
    sheet(
        "收现核对",
        "实际已报告期间｜收现含预收、税及前期回款；现金结余仅指经营净流减购建支出，不等于 FCFF。",
        "公司 期间 收入 销售收现 收现比 经营净流 购建支出 现金结余".split(),
        [
            [firm(p["ticker"])["name"], p["period"]]
            + [
                float(p[k]) / (1 if k == "ratio" else 1e8) if p[k] else None
                for k in ("sales", "received", "ratio", "cfo", "capex", "balance")
            ]
            for p in table(root / "receipts.csv")
        ],
        (5,),
    )
    sheet(
        "留出检验",
        "相同公司年；增速误差按百分比显示（差为百分点），Brier 越小越好。",
        "预测期 方法 样本 增速中位绝对误差 平均绝对误差 双增Brier 三项Brier 行业三项Brier".split(),
        [
            [a["task"], a["method"], a["n"]]
            + [
                float(a[k]) if a[k] else None
                for k in ("median", "mae", "brier_joint", "brier_both", "prior_both")
            ]
            for a in table(root / "scores.csv")
        ],
        (4, 5),
    )
    w.save(root / "growth-8.xlsx")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if len(sys.argv) > 2:
        save(
            root / "history.csv", history(Path(sys.argv[2]), read(root / "inputs.json"))
        )
    export(root)
