"""只读已分片结果。审计残差影响、反解交付条件并制作条件权重表。"""

import sys
from pathlib import Path
from math import exp
from statistics import mean, median
from .growth_v34 import DOC
from .growth_v31 import save
from .growth_v34_bridge import table
from .research_work import read

# 跨并购两端没有同口径的前期9M与H1。仅做不传递这两条误差的事后诊断。
SCOPE = {("000032.SZ", "2020"): "1213027903", ("300223.SZ", "2019"): "1210760768"}
RPO = {"603986.SH": 316000000, "001309.SZ": 0}


def audit(r, errors):
    rows = [
        e
        for e in errors
        if e["group"] == r["group"]
        and e["task"] == r["task"]
        and e["dims"] == r["dims"]
        and e["date"] <= r["year"] + "1228"
        and e["year"] < r["year"]
    ]
    weights = [exp(float(a["du"])) for a in rows]
    n = len(weights)
    # 对数中心固定，仅改变经验分布；不改近邻或原始预测。
    peak = max(range(n), key=weights.__getitem__)
    scale = (1 + float(r["growth"])) / mean(weights)
    excluded = [SCOPE.get((e["id"], e["year"])) for e in rows]
    clean = [v for v, x in zip(weights, excluded) if not x]
    return dict(
        ticker=r["ticker"],
        year=r["year"],
        task=r["task"],
        n=n,
        raw=float(r["growth"]),
        peak=rows[peak]["id"],
        origin=rows[peak]["year"],
        share=weights[peak] / sum(weights),
        without_peak=scale * (sum(weights) - weights[peak]) / (n - 1) - 1
        if n > 1
        else None,
        scope_docs=";".join(x for x in excluded if x),
        without_two=scale * mean(clean) - 1 if clean else None,
        actual=float(r["actual"]) if r["actual"] else None,
    )


def quarterly(q4, goal):
    # 连续四次等比例增长，相对四季度起点。不是同比。
    if min(q4, goal) <= 0:
        raise ValueError("需要正基数与收入")
    lo, hi = 0, 1 + goal / q4
    for _ in range(80):
        m = (lo + hi) / 2
        if q4 * sum(m**k for k in range(1, 5)) < goal:
            lo = m
        else:
            hi = m
    return hi - 1


def hurdles(base, paths):
    targets = read(DOC / "growth-v31/analysts.json") + [
        dict(
            ticker="688195.SH", broker="激励目标情景", report="20261226", r27=1800000000
        )
    ]
    targets.extend(
        dict(
            ticker=c, broker="条件路径，不是外部目标", report="", r27=float(p["sales"])
        )
        for c, p in paths.items()
        if c in RPO
    )
    for a in targets:
        c = a["ticker"]
        x = base[c]
        f = x["firm"]
        p = paths[c]
        goal = a["r27"]
        rpo = RPO.get(c)
        row = dict(
            ticker=c,
            name=f["name"],
            source=a["broker"],
            date=a["report"],
            target=goal,
            rpo27=rpo,
            covered=rpo / goal if rpo is not None else None,
            rest=goal - rpo if rpo is not None else None,
            required_volume=None,
            delivery_or_share=None,
            additional_tons=None,
            qoq=None,
        )
        if x["sector"] != "memory":
            multiple = 1 + (goal / float(p["base26"]) - 1) * f["run"] / f["engine"]
            row["required_volume"] = multiple
            row["qoq"] = quarterly(f["q4"], goal)
            if x["sector"] == "board":
                row["additional_tons"] = 195000 * (multiple - 1)
            else:
                row["delivery_or_share"] = multiple / (
                    1 + x["tests"]["transmit"]["market"]
                )
        yield row


def export(root):
    errors = table(root / "errors.csv")
    checks = [
        audit(a, errors)
        for a in table(root / "forecasts.csv")
        if a["dims"] == "9" and a["mode"] == "paired"
    ]
    save(root / "tail.csv", checks)
    results = []
    for task in ("FY", "9M"):
        group = [a for a in checks if a["actual"] is not None and a["task"] == task]
        for key in ("raw", "without_two"):
            gap = [abs(a[key] - a["actual"]) for a in group]
            results.append(
                dict(
                    task=task, method=key, n=len(gap), median=median(gap), mae=mean(gap)
                )
            )
    save(root / "tail_metrics.csv", results)
    base = read(DOC / "growth-v34/assumptions.json")
    paths = table(root / "paths.csv")
    main = {
        r["ticker"]: r
        for r in paths
        if r["case"] == ("hold" if r["ticker"] == "603986.SH" else "reprice")
    }
    goals = list(hurdles(base, main))
    save(root / "orders.csv", goals)
    book(root, main, paths, checks, goals)


def book(root, main, paths, checks, goals):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, headers, rows, percent=(), editable=()):
        sh = wb.create_sheet(name)
        sh.append(headers)
        for row in rows:
            sh.append(row)
        sh.freeze_panes = "B2"
        sh.auto_filter.ref = sh.dimensions
        sh.sheet_view.showGridLines = False
        for j, title in enumerate(headers, 1):
            sh.column_dimensions[get_column_letter(j)].width = max(
                len(title) * 2 + 3, 17
            )
        for i, row in enumerate(sh, 1):
            for j, c in enumerate(row, 1):
                header = i == 1
                edit = j in editable and not header
                shade = (
                    "15495A"
                    if header
                    else "D9F4FB"
                    if edit
                    else "EDF5F3"
                    if i % 2 == 0
                    else "FFFFFF"
                )
                c.fill = PatternFill("solid", fgColor=shade)
                c.font = Font(
                    name="Microsoft YaHei",
                    size=10,
                    color="FFFFFF" if header else "0867B2" if edit else "143748",
                    bold=header,
                )
                if not header and c.data_type in ("n", "f"):
                    c.number_format = (
                        "0.00%;[Red](0.00%);0.00%"
                        if j in percent
                        else "#,##0.00;[Red](#,##0.00);0.00"
                    )
                c.alignment = Alignment(vertical="center")
            sh.row_dimensions[i].height = 24
        return sh

    def amt(a, col):
        return float(a[col]) / 1e8 if a[col] else None

    def scenario(r):
        return [
            r["name"],
            r["unit"],
            r["case"],
            amt(r, "base26"),
            amt(r, "sales"),
            float(r["sales_growth"]),
            amt(r, "core26"),
            amt(r, "core"),
            float(r["core_growth"]),
            amt(r, "cash"),
        ]

    headers = [
        "公司",
        "币种（亿）",
        "路径",
        "26E收入",
        "27收入",
        "收入变化",
        "26E核心经利",
        "27核心经利",
        "经利变化",
        "现金代理",
    ]
    sheet("八股条件", headers, [scenario(r) for r in main.values()], (6, 9))
    sheet(
        "路径",
        headers + ["历史扰动后收入均值", "历史扰动后经利均值", "双增频率"],
        [
            scenario(r)
            + [
                amt(r, "sales_mean"),
                amt(r, "core_mean"),
                float(r["joint_up"]) if r["joint_up"] else None,
            ]
            for r in paths
        ],
        (6, 9, 13),
    )
    kinds = ["reprice", "weak", "hold", "squeeze"]
    weights = []
    for i, (ticker, row) in enumerate(main.items(), 2):
        positions = [j for j, p in enumerate(paths, 2) if p["ticker"] == ticker]
        if [paths[j - 2]["case"] for j in positions] != kinds:
            raise ValueError(ticker)

        def weighted(col):
            return (
                f"=IF(AND(COUNT(B{i}:E{i})=4,MIN(B{i}:E{i})>=0,ABS(F{i}-1)<0.00000001),"
                + "+".join(f"{w}{i}*'路径'!{col}{j}" for w, j in zip("BCDE", positions))
                + ',"")'
            )

        weights.append(
            [
                row["name"],
                None,
                None,
                None,
                None,
                f"=SUM(B{i}:E{i})",
                weighted("E"),
                weighted("H"),
                weighted("J"),
                f"=IF(ISNUMBER(H{i}),H{i}/'八股条件'!G{i}-1,\"\")",
            ]
        )
    sh = sheet(
        "自定概率",
        [
            "公司",
            *kinds,
            "合计需100%",
            "期望收入（亿）",
            "期望经利（亿）",
            "期望现金（亿）",
            "期望经利变化",
        ],
        weights,
        (2, 3, 4, 5, 6, 10),
        (2, 3, 4, 5),
    )
    rule = DataValidation(
        type="decimal",
        operator="between",
        formula1="0",
        formula2="1",
        showErrorMessage=True,
    )
    sh.add_data_validation(rule)
    rule.add("B2:E9")
    orders = []
    for r in goals:
        orders.append(
            [
                r["name"],
                r["source"],
                r["target"] / 1e8,
                r["rpo27"] / 1e8 if r["rpo27"] is not None else None,
                r["covered"],
                r["required_volume"],
                r["delivery_or_share"],
                r["additional_tons"],
                r["qoq"],
            ]
        )
    sheet(
        "倒推交付",
        [
            "公司",
            "来源",
            "收入目标（亿元）",
            "中报排至27年（亿）",
            "排期覆盖",
            "驱动量倍数",
            "交付率×份额倍数",
            "等效新增吨",
            "季度等比环增",
        ],
        orders,
        (5, 7, 9),
    )
    sheet(
        "样本影响",
        [
            "公司",
            "收入均值增速",
            "贡献最大样本",
            "预测原年",
            "收入水平贡献",
            "单条不传递",
            "两次并表不传递",
        ],
        [
            [
                main[a["ticker"]]["name"],
                a["raw"],
                a["peak"],
                a["origin"],
                a["share"],
                a["without_peak"],
                a["without_two"],
            ]
            for a in checks
            if a["year"] == "2026" and a["task"] == "FY"
        ],
        (2, 5, 6, 7),
    )
    sheet(
        "同样本回测",
        [
            "代码",
            "原年",
            "口径",
            "实际变化",
            "V3.6",
            "V3.9",
            "旧双增概率",
            "新双增概率",
            "双增实际",
        ],
        [
            [
                a["ticker"],
                a["origin"],
                a["task"],
                *[float(v) for v in list(a.values())[3:]],
            ]
            for a in table(root / "matched.csv")
        ],
        (4, 5, 6, 7, 8),
    )
    s = sheet(
        "读表",
        ["项目", "2026-12-29｜V3.7–3.9 独立研究"],
        [
            [
                "条件",
                "非点预测。首表兆易为 hold，其余 reprice。完整假设、口径与出处见同目录 README.md。",
            ],
            [
                "单位",
                "金额为亿元，联想为亿美元。2026E 不是实绩。核心经利非归母，现金为简化代理。",
            ],
            [
                "概率",
                "四种路径为测试点，非互斥完备事件。若自行构造离散分布，填全蓝格且各行合计100%才计算。",
            ],
            [
                "边界",
                "自定概率只对四条原始路径加权，不再叠加历史扰动；不提供主观默认概率。",
            ],
            [
                "样本",
                "联合频率来自行业相对扰动；样本影响来自统计模型。两者不是一组概率，不能相乘。",
            ],
            [
                "订单",
                "排期来自中报剩余履约义务。零为明确零，空为未用；订单、目标、商机和产业容量不可累加。",
            ],
            [
                "回测",
                "FY 与 9M 不合并。双增指收入与毛利额，非核心经利。年度基数为前三季加第三季。",
            ],
        ],
    )
    s.column_dimensions["B"].width = 115
    wb.save(root / "growth-8.xlsx")


if __name__ == "__main__":
    export(Path(sys.argv[1]))
