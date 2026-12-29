"""由已发布结果生成研究表，不调用行情或估值。"""

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Alignment, Font, PatternFill
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .research_work import read


def build(dest):
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, columns, widths, percent=(), editable=()):
        ws = wb.create_sheet(name)
        ws.append(columns.split("|"))
        ws.freeze_panes = "C2"
        ws.sheet_view.showGridLines = False
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

        def add(values):
            ws.append(values)
            for i, cell in enumerate(ws[ws.max_row], 1):
                cell.fill = PatternFill(
                    "solid",
                    fgColor="FFF0BB"
                    if i in editable
                    else ("EAF4F4" if ws.max_row % 2 == 0 else "F7FAFC"),
                )
                cell.font = Font(
                    name="Microsoft YaHei",
                    size=10,
                    color="036496" if i in editable else "113744",
                )
                cell.number_format = (
                    "0.0%;[Red](0.0%);0.0%"
                    if i in percent
                    else "#,##0.00;[Red](#,##0.00);0.00"
                )
            ws.row_dimensions[ws.max_row].height = 23

        return add

    inputs = read(dest / "assumptions.json")
    data = table(dest / "bridge.csv")
    add = sheet(
        "经营情景非预测",
        "公司|亿元币种|26E营收|26E核心经利|27情景增速|27营收|27核心经利|现金代理¹|压力经利|压力现金¹|模型均值增速|均值对应经利",
        [16, 14] + [17] * 10,
        [5, 11],
    )
    for r in data:
        add(
            [r["name"], r["unit"]]
            + [float(r[k]) / 1e8 if r[k] else None for k in ["base", "base_core"]]
            + [float(r["industry_growth"])]
            + [
                float(r[k]) / 1e8
                for k in [
                    "industry_sales",
                    "industry_core",
                    "industry_cash",
                    "stress_core",
                    "stress_cash",
                ]
            ]
            + [
                float(r["augmented"]) if r["augmented"] else None,
                float(r["expected_core"]) / 1e8 if r["expected_core"] else None,
            ]
        )
    add = sheet(
        "量价互动",
        "公司|26E收入亿|驱动占比|行业增速|暴露比例|相对份额变动|供给增速|交付率|售价变动|单位成本变动|管研增速|27交付变化|27集团增长|27收入亿|27成本亿|27核心经利亿|Q3成本率|驱动成本占比|变动费率|管研年额亿",
        [15] * 20,
        [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 17, 18, 19],
        range(4, 12),
    )
    for c, x in inputs.items():
        if x["sector"] not in ("server", "board", "optics"):
            continue
        i = wb.worksheets[-1].max_row + 1
        f = x["firm"]
        s = x["tests"]["transmit"]
        add(
            [f["name"], (f["nine"] + f["q4"]) / 1e8, f["engine"] / f["run"]]
            + [
                s[k]
                for k in [
                    "market",
                    "exposure",
                    "share",
                    "capacity",
                    "delivery",
                    "price",
                    "inflation",
                    "opex",
                ]
            ]
            + [
                f"=MIN((1+D{i})*(1+F{i}),1+G{i})*H{i}-1",
                f"=C{i}*E{i}*((1+L{i})*(1+I{i})-1)",
                f"=B{i}*(1+M{i})",
                f"=B{i}*Q{i}*(1+R{i}*E{i}*((1+L{i})*(1+J{i})-1))",
                f"=N{i}-O{i}-S{i}*N{i}-T{i}*(1+K{i})",
                f["cost"] / f["run"],
                f["engine_cost"] / f["cost"],
                f["variable"] / f["run"],
                f["fixed"] / 1e8,
            ]
        )
    add = sheet(
        "48条压力与对照",
        "公司|币种|实验|收入增速|收入亿|成本亿|核心经利亿|占用变化亿|现金代理亿¹",
        [16] * 9,
        [4],
    )
    labels = dict(
        carry="延续",
        transmit="产业传导",
        strain="压力",
        volume="量增价平",
        mild="小幅降价",
        scarcity="供给约束",
        share10="份额增10%",
        cap10="产能增10%",
        full="全暴露",
        half_price="传价减半",
        autos50="50万辆",
        autos70="70万辆",
        pipeline5="转化5%",
        pipeline15="转化15%",
    )
    for r in table(dest / "cases.csv"):
        add(
            [r["name"], r["unit"], labels[r["case"]], float(r["growth"])]
            + [float(r[k]) / 1e8 for k in ("sales", "cost", "core", "wc", "cash")]
        )
    add = sheet(
        "6股年度分布实验",
        "公司|特征|训练数|残差对|收入增速均值|P10|P90|收入增长频率|收入毛利同增²|收入均值亿|毛利均值亿",
        [17] * 11,
        [5, 6, 7, 8, 9],
    )
    for r in table(dest / "forecasts.csv"):
        if r["year"] == "2026" and r["task"] == "FY":
            add(
                [
                    inputs[r["ticker"]]["firm"]["name"],
                    "含行业" if r["dim"] == "10" else "仅自身",
                    r["train"],
                    r["calibration"],
                ]
                + [float(r[k]) for k in ("expected", "p10", "p90", "p_up", "p_joint")]
                + [float(r[k]) / 1e8 for k in ("sales", "gross")]
            )
    add = sheet(
        "卖方收入反推",
        "公司|机构|报告日|27收入亿|卖方同比|驱动业务需增|外部量增|对应暴露率|全暴露需份额变化",
        [17] * 8 + [24],
        [5, 6, 7, 8, 9],
    )
    for r in table(dest / "required.csv"):
        add(
            [
                inputs[r["ticker"]]["firm"]["name"],
                r["broker"],
                r["report"],
                float(r["sales"]) / 1e8,
            ]
            + [
                float(r[k])
                for k in (
                    "growth",
                    "required_engine",
                    "market",
                    "required_exposure",
                    "share_full",
                )
            ]
        )
    add = sheet(
        "12次同口径回测",
        "公司|截点年|下年9M实际|旧预测|含行业模型|旧绝对误差|新绝对误差",
        [17] * 7,
        range(3, 8),
    )
    for r in table(dest / "matched.csv"):
        actual, old, new = [float(r[k]) for k in ("actual", "previous", "now")]
        add(
            [
                inputs[r["ticker"]]["firm"]["name"],
                r["origin"],
                actual,
                old,
                new,
                abs(actual - old),
                abs(actual - new),
            ]
        )
    add = sheet("阅读说明", "项目|2026-12-29 独立研究 · 不用于正式排序", [19, 122])
    for k, v in [
        (
            "单位",
            "自然年；金额除联想为亿美元外均为亿元人民币。情景表与模型均值分开，均不是收益率。",
        ),
        (
            "① 现金",
            "存储两家按月滚动库存及现金，其他为经营现金代理。负值可能来自扩张和回款，不等于净亏损。",
        ),
        (
            "② 双增",
            "收入超过26E，毛利超过26E收入×9M毛利率。历史配对残差的频率，不是实测订单兑现率。",
        ),
        (
            "量价互动",
            "只改黄色格。暴露率及交付率输入 0%–100%，份额变化是相对增速。其余页为本次冻结结果，不跟随变化。",
        ),
        (
            "基数",
            "存储与港股由Q3速度推演；四家AI链公司用26E全年收入对齐行业年度量增。分析见同目录 README.md。",
        ),
        (
            "局限",
            "行业模型在年度检验没有优于仅自身。两家港股不套A股分布。预测均值不用于定价。",
        ),
    ]:
        add([k, v])
    for ws in wb:
        ws.row_dimensions[1].height = 30
        for cell in ws[1]:
            cell.fill = PatternFill("solid", fgColor="114755")
            cell.font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal="center", vertical="center")
        if ws.title != "量价互动":
            ws.auto_filter.ref = ws.dimensions
    wb.save(dest / "growth-8.xlsx")


if __name__ == "__main__":
    build(DOC / "growth-v34")
