from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def book(path, inputs):
    wb = Workbook()
    wb.remove(wb.active)
    for x in inputs.values():
        s = wb.create_sheet(x["name"])
        s.append(
            [
                "正推 · 蓝字可调",
                "亿 / 万",
                "B26 留空正推，填2030核心销量则绕过上限检验回代",
            ]
        )
        keys = "base q asp usage density access share30 share35 ramp late erosion scale fade normal beta tax kf wc explicit bridge shares fx return35 price".split()
        for key in keys:
            s.append([key, x[key]])
        for label, val in zip(
            [
                "反解量",
                "WACC",
                "g",
                "基年",
                "基量",
                "30量",
                "35量",
                "延收天",
                "费用率（可调）",
                "28累计现金",
                "已需融资",
            ],
            [None, 0.1, 0.02, *x["market"], 0, x["expense"], x["cash28"], x["gap28"]],
        ):
            s.append([label, val])
        s["C34"] = "冻结费用率 →"
        s["D34"] = x["expense"]
        s["E34"] = "B34 增加 0.01 即费用率上升1个百分点；D34固定，规模摊薄仅计一次"
        s.append(
            [
                "终值PV",
                "=IF(OR(B27<=B28,B24<=0,B24<B28),NA(),P46*(1-B28/B24)/(B27-B28)/(1+B27)^9)",
            ]
        )
        s.append(
            ["每股", "=(B20+SUM(V40:V46)+B37+B21)/B22/B23", "对冻结价", "=B38-B25"]
        )
        s.append(
            "年 周期 下游 SAM 份额 产能 计划量 实际量 单价 主收入 余部 收入 不变价 经营率 EBIT NOPAT WC 扩张 折旧 资本开支 FCFF PV 费用 累计 峰缺 超限 税额".split()
        )
        for i in range(40, 47):
            t = i - 39
            prev = "B2*B19" if t == 1 else f"Q{i - 1}"
            high = f"MAX(B2,M40:M{i - 1})" if t > 1 else "B2"
            other = (
                "+".join(f"B{j}*(1+C{j})^{t}" for j in range(49, 49 + len(x["rest"])))
                or "0"
            )
            priced = (
                "+".join(
                    f"B{j}*(1+C{j})^{t}*(1+D{j}*(B{i}-1))"
                    for j in range(49, 49 + len(x["rest"]))
                )
                or "0"
            )
            s.append(
                [
                    2028 + t,
                    x["cycle"][t - 1],
                    f"=IF(A{i}<=2030,B30+(B31-B30)*(A{i}-B29)/(2030-B29),B31+(B32-B31)*(A{i}-2030)/5)",
                    f"=C{i}*B5*(1+B6)^(A{i}-B29)*B7",
                    f"=B8+(B9-B8)*MAX(0,{t}-2)/5",
                    f"=B3*(1+B10)^MIN(2,{t})*(1+B11)^MAX(0,{t}-2)",
                    "=MIN(D40,F40,(B3+D41*E40)/2)"
                    if t == 1
                    else f"=MIN(D{i},F{i},D{i}*E{i})",
                    f"=IF(ISBLANK(B26),G{i},"
                    + ("(B3+B26)/2)" if t == 1 else f"B26*G{i}/G41)"),
                    f"=B4*(1+B12)^{t}*B{i}",
                    f"=H{i}*I{i}",
                    "=" + priced,
                    f"=J{i}+K{i}",
                    f"=H{i}*B4+{other}",
                    f"=B15+B13*MIN({t}/2,1)-B14*MAX({t}-2,0)/5+B16*(B{i}-1)-(B34-D34)",
                    f"=L{i}*N{i}",
                    f"=O{i}-AA{i}",
                    f"=L{i}*(B19+B33/365)",
                    f"=MAX(0,M{i}-{high})*B18",
                    f"={high}*B18/10",
                    f"=S{i}+R{i}",
                    f"=P{i}-Q{i}+{prev}-T{i}+S{i}",
                    f"=U{i}/(1+B27)^{t + 2}",
                    f"=L{i}*(B34-B13*MIN({t}/2,1))",
                    f"=B35+SUM(U40:U{i})",
                    f"=MAX(B36,-MIN(X40:X{i}))",
                    f"=MAX(0,H{i}-MIN(D{i},F{i}))",
                    f"=MAX(0,O{i})*B17",
                ]
            )
        s.append([])
        s.append(["余部(净额)", "28基数", "量增", "随周期"])
        for k, v in x["rest"].items():
            s.append([k, v, x["legacy"].get(k, 0.02), int(k in x["linked"])])
        s.freeze_panes = "B2"
        for j in range(1, 28):
            s.column_dimensions[get_column_letter(j)].width = 23 if j == 1 else 16
        for row in s:
            for cell in row:
                if cell.row in (1, 39, 48) and cell.value is not None:
                    cell.fill = PatternFill("solid", fgColor="174460")
                    cell.font = Font(color="FFFFFF", bold=True)
                elif cell.coordinate == "D34" or (cell.column == 1 and cell.row >= 40):
                    cell.font = Font(color="555555")
                elif cell.data_type == "n" and cell.value is not None:
                    cell.font = Font(color="006ADD")
                if cell.row != 39 and cell.column != 1:
                    cell.number_format = "#,##0.000000"
    wb.save(path)
