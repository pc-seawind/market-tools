"""R2 增量工作表，原工作簿不改。"""

from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill

from .growth_v420_r2 import OUT, ROOT, R, facts, read


def book():
    wb = load_workbook(OUT.parent / "经营桥.xlsx")
    for c in reversed(list(facts)):
        x = read(R / f"business/inputs/{c}.json")["facts"]
        w = wb.create_sheet(c + " R2", 0)
        w.append(
            "年化 成本率 费率 税率 固投率 正常经营率 股数 报表币每报价币 权益桥 收盘 库存 应收 应付 预付 重点采购倍数".split()
        )
        w.append(
            [
                x[k]
                for k in "run cost_rate expense tax kf normal shares fx bridge price".split()
            ]
            + x["balance"]
            + [1]
        )
        w.append(
            [
                "订单桥独立实验：黄色可调。单季冲击不可加。将某季起天数改0模拟解除。金额为报表币元。"
            ]
        )
        w.append(
            "期间 验收 净额 单季15不可加 延收天 额外应收 增量 持续净额 勾稽差".split()
        )
        for i, a in enumerate(
            read(ROOT / f"growth-v420/orders/results/{c}.json")["rows"], 5
        ):
            prev = f"F{i - 1}" if i > 5 else "0"
            w.append(
                [
                    a["period"],
                    a["sales"],
                    a["net"],
                    f"=C{i}-B{i}*15/91.25",
                    15 if i > 5 else 0,
                    f"=B{i}*E{i}/91.25",
                    f"=F{i}-{prev}",
                    f"=C{i}-G{i}",
                ]
            )
        for i, j in [(14, 6), (15, 10)]:
            w.append(
                [
                    i + 13,
                    None,
                    f"=SUM(C{j}:C{j + 3})",
                    None,
                    None,
                    f"=F{j + 3}",
                    f"=F{i}-F{j - 1}",
                    f"=SUM(H{j}:H{j + 3})",
                    f"=H{i}-C{i}+G{i}",
                ]
            )
        w.append(
            [
                "业务桥独立实验：量为基季组合倍数，采购冲击只作用重点组，默认为1；旧线与平量是冻结参照。"
            ]
        )
        w.append("产品 基季收入 基季成本 27量 28量 重点组".split())
        for p, v in x["parts"].items():
            w.append([p, v["sales"], v["cost"], v["27"], v["28"], int(v["exposed"])])
        m = len(x["parts"])
        start = 19 + m
        w.append("产品 季 量 收入 期初额 期初量 购量 采购额 结转 期末额 期末量".split())
        quarters = [f"{27 + t // 4}Q{t % 4 + 1}" for t in range(8)]
        for j, p in enumerate(x["parts"], 18):
            for t, q in enumerate(quarters):
                i = w.max_row + 1
                w.append(
                    [
                        p,
                        q,
                        f"={'D' if t < 4 else 'E'}{j}",
                        f"=C{i}*B{j}",
                        f"=J{i - 1}" if t else f"=K2*C{j}/(A2*B2/4)",
                        f"=K{i - 1}" if t else "=K2/(A2*B2/4)",
                        f"=MAX(0,C{i}*(1+K2/(A2*B2/4))-F{i})",
                        f"=G{i}*C{j}*IF(F{j},O2,1)",
                        f"=IF(C{i}=0,0,C{i}*(E{i}+H{i})/(F{i}+G{i}))",
                        f"=E{i}+H{i}-I{i}",
                        f"=F{i}+G{i}-C{i}",
                    ]
                )
        h = w.max_row + 1
        w.append(
            "期间 营收 结转 采购 存货 应收 应付 预付 营运资金 经营利润 新增固投 现金 折现".split()
        )
        w.append(
            [
                "26Q4",
                "=A2/4",
                None,
                None,
                "=K2",
                "=L2",
                "=M2",
                "=N2",
                f"=E{h + 1}+F{h + 1}-G{h + 1}+H{h + 1}",
            ]
        )
        for t, q in enumerate(quarters, 1):
            i = w.max_row + 1
            w.append(
                [
                    q,
                    *[
                        "="
                        + "+".join(f"{col}{start + 8 * j + t - 1}" for j in range(m))
                        for col in "DIHJ"
                    ],
                    f"=L2*B{i}/B{h + 1}",
                    f"=M2*D{i}/(A2*B2/4)",
                    f"=N2*D{i}/(A2*B2/4)",
                    f"=E{i}+F{i}-G{i}+H{i}",
                    f"=B{i}-C{i}-B{i}*C2",
                    f"=MAX(0,B{i}-B{i - 1})*4*E2",
                    f"=J{i}-MAX(0,J{i})*D2-K{i}-I{i}+I{i - 1}",
                    f"=L{i}/1.1^({t}/4)",
                ]
            )
        w.append(
            "显性PV 终值PV 每股 稳态年销门槛 要求经营率 正算 资本强度 含投入斜率 含投入门槛 旧线每股 平量每股 差旧线 差平量 重点季量门槛 季均验收门槛".split()
        )
        n = i + 2
        old = read(R / f"business/results/{c}.json")["paths"]["旧线"]
        flat = read(ROOT / f"growth-v420/eight/results/{c}.json")["paths"]["基准"]
        w.append(
            [
                f"=SUM(M{h + 2}:M{i})",
                f"=4*B{i}*F2*(1-D2)/0.121",
                f"=(A{n}+B{n}+I2)/(G2*H2)",
                f"=(J2*G2*H2-I2-A{n})*0.121/(F2*(1-D2))",
                f"=D{n}*F2/(4*B{i})",
                f"=(A{n}+D{n}*F2*(1-D2)/0.121+I2)/(G2*H2)",
                f"=E2+I{i}/(4*B{i})",
                f"=F2*(1-D2)/0.1-G{n}",
                f'=IF(C{n}>=J2,"已覆盖",IF(H{n}<=0,"无正解",4*B{i}+(J2-C{n})*G2*H2*1.21/H{n}))',
                old["value"],
                flat["value"],
                f"=C{n}-J{n}",
                f"=C{n}-K{n}",
                f"=1+(D{n}-A2)/(4*("
                + "+".join(f"B{j}*F{j}" for j in range(18, 18 + m))
                + "))",
                f"=D{n}/4",
            ]
        )
        w.freeze_panes = "B3"
        for col in "ABCDEFGHIJKLMNO":
            w.column_dimensions[col].width = 20
        for row in w:
            for a in row:
                if a.row in (1, 4, 17, start - 1, h, n - 1):
                    a.fill = PatternFill("solid", fgColor="14566A")
                    a.font = Font(color="FFFFFF", bold=True)
                elif (
                    a.coordinate == "O2"
                    or a.column == 5
                    and 5 <= a.row <= 13
                    or a.column in (4, 5)
                    and 18 <= a.row < 18 + m
                ):
                    a.fill = PatternFill("solid", fgColor="FFE69C")
                if a.data_type == "f":
                    a.number_format = "#,##0.0000"
    wb.active = 0
    wb.save(OUT / "经营桥R2.xlsx")


if __name__ == "__main__":
    book()
