"""R2 协调端收割：仅合并冻结结果、制表。"""

import csv
import json
from pathlib import Path
from statistics import mean
from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from .growth_v418_collect import CODES, ROOT
from .research_work import read, lock

OUT = Path("docs/growth-v418/r2")
METRICS = ("op", "cash", "inv", "sales", "cost", "ar", "receipts", "capex")


def score(rows):
    for h in range(1, 9):
        for metric in METRICS:
            group = [r for r in rows if r["h"] == h and r["metric"] == metric]
            v = dict(h=h, metric=metric, n=len(group))
            for k in ["model", "season", "old", "short", "flat"]:
                if group:
                    v[k + "_mae"] = mean(abs(r[k] - r["actual"]) for r in group) / 1e8
                    v[k + "_hit"] = sum(
                        (r[k] - r["last"]) * (r["actual"] - r["last"]) > 0
                        for r in group
                    )
            if group:
                v["qoq_hit"] = sum(
                    (r["model"] - r["pred_previous"]) * (r["actual"] - r["previous"])
                    > 0
                    for r in group
                )
            yield v


def signals(rows):
    for h in range(1, 9):
        for metric in ("op", "cash", "inv"):
            group = [r for r in rows if r["h"] == h and r["metric"] == metric]
            for k in ["turn", "stock_turn", "driver_yoy", "shadow"]:
                g = [
                    r
                    for r in group
                    if r.get(k) is not None and (k == "shadow" or r[k] != 0)
                ]
                v = dict(h=h, metric=metric, signal=k, n=len(g))
                if g:
                    v["base_mae"] = mean(abs(r["model"] - r["actual"]) for r in g) / 1e8
                    if k == "shadow":
                        v["shadow_mae"] = mean(abs(r[k] - r["actual"]) for r in g) / 1e8
                    else:
                        sign = 1 if k == "driver_yoy" else -1
                        v["hit"] = sum(
                            sign * r[k] * (r["actual"] - r["previous"]) > 0 for r in g
                        )
                        v["up"] = sum(r["actual"] > r["previous"] for r in g)
                        v["always_majority"] = max(v["up"], len(g) - v["up"])
                yield v


def sheet(ws, x, r):
    a = x["a"]
    t = x["hist"][-1]
    p = r["params"]
    ws.append(
        "锚收入 锚成本 锚库存 锚应收 年量增log 售价敏感 采购敏感 覆盖季 应收率 费用率 购建率 收款差率 其他差率".split()
    )
    ws.append(
        [t[k] for k in ["sales", "cost", "inv", "ar"]]
        + [
            p[k]
            for k in "annual beta gamma cover ar_rate fee cap receipt other".split()
        ]
    )
    ws.append(
        "税率 TTM收入 固定率 正常毛利 正常费率 存货系数 余现 债 归属 股数".split()
    )
    ws.append([a[k] for k in "tax s0 kf h ex ki excess debt share units".split()])
    for case, scenario in r["paths"].items():
        ws.append(
            [case]
            + "驱动log 采购压力 延收天 量 收入 期初量 新购量 新购金额 期初库存 结转成本 库存 期初应收 应收 收款 费用 经营利润 购建 CFO 净现金".split()
        )
        first = ws.max_row + 1
        for i, v in enumerate(scenario["path"]):
            n = first + i
            ws.append(
                [
                    v["q"],
                    v["driver_log"],
                    0.1 * min(1, i / 2) if case == "stress" else 0,
                    30 if case == "stress" and i >= 5 else 0,
                    f"=EXP($E$2*{i + 1}/4)",
                    f"=$A$2*EXP($F$2*B{n})*E{n}",
                    f"=G{n - 1}+H{n - 1}-E{n - 1}" if i else "=$C$2/$B$2",
                    f"=MAX(0,E{n}*(1+$H$2)-G{n})",
                    f"=H{n}*$B$2*EXP($G$2*B{n})*(1+C{n})",
                    f"=L{n - 1}" if i else "=$C$2",
                    f"=(J{n}+I{n})/(G{n}+H{n})*E{n}",
                    f"=J{n}+I{n}-K{n}",
                    f"=N{n - 1}" if i else "=$D$2",
                    f"=F{n}*($I$2+D{n}/91.25)",
                    f"=F{n}*(1+$L$2)+M{n}-N{n}",
                    f"=F{n}*$J$2",
                    f"=F{n}-K{n}-P{n}",
                    f"=F{n}*$K$2",
                    f"=O{n}-I{n}-P{n}+F{n}*$M$2",
                    f"=S{n}-R{n}",
                ]
            )
        for val in scenario["values"]:
            ws.append(
                [val["branch"]]
                + "收入 毛利率 税前经营 税后经营 新固定 净占款 投入 现值 折现率".split()
            )
            start = ws.max_row + 1
            for i in range(7):
                n = start + i
                j = first + 1 + 4 * i
                weight = {"fade": min(1, (i - 1) / 3), "jump": 1, "hold": 0}[
                    val["branch"]
                ]
                prev = "$B$4" if i == 0 else f"MAX($B$4,B{start})"
                ws.append(
                    [
                        2027 + i,
                        f"=SUM(F{j}:F{j + 3})" if i < 2 else f"=B{n - 1}",
                        f"=1-SUM(K{j}:K{j + 3})/B{n}"
                        if i < 2
                        else f"=C{start + 1}+($D$4-C{start + 1})*{weight}",
                        f"=SUM(Q{j}:Q{j + 3})" if i < 2 else f"=B{n}*(C{n}-$E$4)",
                        f"=D{n}-MAX(0,D{n})*$A$4",
                        f"=$C$4*MAX(0,B{n}-{prev})" if i < 2 else 0,
                        f"=L{j + 3}-J{j}+N{j + 3}-M{j}"
                        if i < 2
                        else f"=$F$4*B{n}*(C{n - 1}-C{n})",
                        f"=F{n}+MAX(0,G{n})",
                        f"=E{n}/(1+J{start})^{i + 1}-H{n}/(1+J{start})^{max(i, 1)}",
                        val["rate"] if not i else None,
                    ]
                )
            ws.append(
                [
                    "每股",
                    f'=IF(E{n}<=0,"无正终值",(SUM(I{start}:I{n})+E{n}/J{start}/(1+J{start})^7+$G$4-$H$4)*$I$4/$J$4)',
                    "冻结",
                    val["v"],
                ]
            )
        chart = LineChart()
        chart.title = case + " 经营利润 / 净现金（元）"
        for col in [17, 20]:
            chart.add_data(
                Reference(ws, min_col=col, min_row=first - 1, max_row=first + 8),
                titles_from_data=True,
            )
        chart.set_categories(Reference(ws, min_col=1, min_row=first, max_row=first + 8))
        ws.add_chart(chart, "L" + str(first + 10))


def export():
    OUT.mkdir(exist_ok=True, parents=True)
    book = Workbook()
    book.remove(book.active)
    receipt = {}
    tables = {
        k: [] for k in "期限 信号 逐笔 起点 截面 实绩 路径 情景 跨年 原尾段".split()
    }
    for c in CODES:

        def add(name, items):
            tables[name].extend(dict(code=c, **v) for v in items)

        x = read(ROOT / "r2/inputs" / (c + ".json"))["facts"]
        r, d = [
            read(ROOT / stage / "results" / (c + ".json"))
            for stage in ["r2", "r2-check"]
        ]
        receipt[c] = [
            {
                k: v[k]
                for k in ("host", "version", "computed_at", "received_at", "seconds")
            }
            for v in (r, d)
        ]
        shadow = {(v["origin"], v["target"]): v for v in d["shadow"]}
        for v in r["tests"]:
            v["shadow"] = shadow.get((v["origin"], v["target"]), {}).get(v["metric"])
        add("期限", score(r["tests"]))
        add("信号", signals(r["tests"]))
        add("逐笔", r["tests"])
        add("起点", r["states"])
        add(
            "截面",
            [
                dict(
                    **r["params"],
                    **r["state"],
                    step_log=d["step"],
                    step_v=d["step_value"],
                )
            ],
        )
        add("实绩", x["hist"])
        add("路径", [dict(case="step", **v) for v in d["path"]])
        for case, v in r["paths"].items():
            add("路径", [dict(case=case, **row) for row in v["path"]])
            add("原尾段", [dict(case=case, **d["tails"][case])])
            for val in v["values"]:
                add(
                    "情景",
                    [
                        dict(
                            case=case,
                            **{k: val[k] for k in ("branch", "rate", "pv", "tv", "v")},
                        )
                    ],
                )
                add(
                    "跨年",
                    [
                        dict(case=case, branch=val["branch"], year=2027 + i, **u)
                        for i, u in enumerate(val["rows"])
                    ],
                )
        sheet(book.create_sheet(x["a"]["name"]), x, r)
    for stage in ["r2", "r2-check"]:
        for key in ["hosts", "runs"]:
            receipt[stage + "_" + key] = [
                read(f) for f in sorted((ROOT / stage / key).glob("*.json"))
            ]
    (OUT / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False))
    for name, rows in tables.items():
        keys = list(dict.fromkeys(k for v in rows for k in v))
        ws = book.create_sheet(name, 0 if name == "情景" else len(book.worksheets))
        ws.append(keys)
        for v in rows:
            for k, val in v.items():
                if isinstance(val, list):
                    v[k] = json.dumps(val)
            ws.append([v.get(k) for k in keys])
        ws.auto_filter.ref = ws.dimensions
        with (OUT / (name + ".csv")).open("w", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, keys, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    font = Font(color="FFFFFF", bold=True)
    fill = PatternFill("solid", fgColor="175464")
    for ws in book:
        ws.freeze_panes = "B2"
        for i in range(1, ws.max_column + 1):
            ws.column_dimensions[get_column_letter(i)].width = 19
        for row in ws:
            if row[0].row == 1 or row[0].value in (
                "税率",
                "base",
                "stress",
                "jump",
                "hold",
                "fade",
                "每股",
            ):
                for cell in row:
                    cell.font = font
                    cell.fill = fill
            for cell in row:
                if cell.data_type == "f" or isinstance(cell.value, float):
                    cell.number_format = "#,##0.0000"
    book.save(OUT / "forecast-r2.xlsx")


if __name__ == "__main__":
    with lock(ROOT / "r2-control", blocking=False):
        export()
