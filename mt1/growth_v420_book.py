"""由协调端将冻结分片输入映射为可编辑的单元格，不执行预测任务。"""

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter as col

from .growth_v420 import OUT, ROOT, facts, read


def book():
    b = Workbook()
    front = b.active
    front.title = "截面"
    front.append("公司 收盘 基准 压力 基准所需经营率 基准正算 压力正算".split())
    for c in facts:
        x = read(ROOT / f"growth-v420/eight/inputs/{c}.json")["facts"]
        s = b.create_sheet(x["name"])
        s.append(
            "Q3营收 成本率 费用率 存货 应收 应付 预付 税率 固定强度 股数 本币每上市币 权益桥 收盘 折现率 正常经营率".split()
        )
        s.append(
            [
                x["run"] / 4,
                x["cost_rate"],
                x["expense"],
                *x["balance"],
                x["tax"],
                x["kf"],
                x["shares"],
                x["fx"],
                x["bridge"],
                x["price"],
                0.1,
                x["normal"],
            ]
        )
        s.append([])
        for start, case in [(4, "基准"), (18, "压力")]:
            s.append(
                [
                    case,
                    *"量 售价 采购指数 延收天 新增再投 终值率 显性PV 终值PV 每股 要求经营率 正算".split(),
                ]
            )
            a = start + 1
            end = a + 10
            s.append(
                [
                    case,
                    *(
                        [1, 1, 1, 0, 0, "=O2"]
                        if start == 4
                        else [0.9, 0.97, 1.03, 15, 0.01, "=O2-0.01"]
                    ),
                    f"=SUM(X{a + 3}:X{end})",
                    f"=K{end}*4*G{a}*(1-H2)/N2/(1+N2)^2",
                    f"=(H{a}+I{a}+L2)/J2/K2",
                    f"=(M2*J2*K2-L2-H{a})*N2*(1+N2)^2/K{end}/4/(1-H2)",
                    f"=(H{a}+K{end}*4*K{a}*(1-H2)/N2/(1+N2)^2+L2)/J2/K2",
                ]
            )
            s.append(
                "期 量 价 买入量 采购价指 期初存货 期初量 购入 结转 期末存货 收入 费用 应收 应付 预付 收现 付现 经营 税 净固定投入 营运增量 现金 期末量 现值".split()
            )
            for t in range(9):
                i = a + 2 + t
                k = i - 1
                ar, ap, pre = (f"M{k}", f"N{k}", f"O{k}") if t else ("E2", "F2", "G2")
                s.append(
                    [
                        "26Q4" if not t else f"{27 + (t - 1) // 4}Q{(t - 1) % 4 + 1}",
                        f"=B{a}" if t else 1,
                        f"=C{a}" if t else 1,
                        f"=B{a}" if t > 1 else 1,
                        f"=D{a}" if t else 1,
                        f"=J{k}" if t else "=D2",
                        f"=W{k}" if t else "=D2/A2/B2",
                        f"=D{i}*E{i}*A2*B2",
                        f"=(F{i}+H{i})*B{i}/(G{i}+D{i})",
                        f"=F{i}+H{i}-I{i}",
                        f"=A2*B{i}*C{i}",
                        "=A2*C2",
                        f"=E2*K{i}/A2+K{i}*E{a}/91.25" if t else "=E2",
                        f"=F2*D{i}*E{i}",
                        f"=G2*B{i}*E{i}",
                        f"=K{i}+{ar}-M{i}",
                        f"=H{i}+{ap}-N{i}+O{i}-{pre}",
                        f"=K{i}-I{i}-L{i}",
                        f"=MAX(0,R{i})*H2",
                        f"=MAX(0,K{i}-K{k})*4*I2+F{a}*K{i}" if t else 0,
                        f"=J{i}-F{i}+M{i}-{ar}+{ap}-N{i}+O{i}-{pre}",
                        f"=R{i}-S{i}-U{i}-T{i}",
                        f"=G{i}+D{i}-B{i}",
                        f"=V{i}/(1+N2)^({t}/4)" if t else None,
                    ]
                )
            s.append([])
            s.append([])
        front.append(
            [
                s.title,
                *[
                    f"='{s.title}'!{addr}"
                    for addr in ("M2", "J5", "J19", "K5", "L5", "L19")
                ],
            ]
        )
        s.append(["报表币元；蓝字输入", "联想为美元", "26Q4不入PV"])
        s.append(
            [
                "产品",
                "原收入",
                "原成本或经营扣减",
                "收入比",
                "基准季收入",
                "压力季收入",
                "需求倍数",
                "份额倍数",
                "可交付上限倍数",
                "验收系数",
                "实际量倍数",
                "售价倍数",
                "成本权重",
                "成本等效量",
                "新购成本倍数",
                "加权新购",
            ]
        )
        j = s.max_row + 1
        for name, (sales, cost) in x["products"].items():
            i = s.max_row + 1
            s.append(
                [
                    name,
                    sales,
                    cost,
                    f"=B{i}/SUM(B{j}:B{j + len(x['products']) - 1})",
                    f"=D{i}*A2*K{i}*L{i}",
                    f"=D{i}*K22",
                    1,
                    1,
                    1,
                    1,
                    f"=MIN(G{i}*H{i},I{i})*J{i}",
                    1,
                    f"=C{i}/SUM(C{j}:C{j + len(x['products']) - 1})",
                    f"=M{i}*K{i}",
                    1,
                    f"=N{i}*O{i}",
                ]
            )
        last = s.max_row
        if c != "00992.HK":
            s["B5"] = f"=SUM(N{j}:N{last})"
            s["C5"] = f"=SUM(E{j}:E{last})/A2/B5"
            s["D5"] = f"=SUM(P{j}:P{last})/B5"
        else:
            s.append(["分部仅供归因", "请调集团B5:D5"])
        s.append(
            [
                "单批减值试验",
                "原账面",
                "跌价比例",
                "售价",
                "此前减值",
                "本期可收回",
                "转回",
                "出售结转",
                "两期合计利润",
                "售出收款",
            ]
        )
        k = s.max_row + 1
        s.append(
            [
                "不并入主表",
                "=D2",
                0.1,
                "=B" + str(k),
                f"=B{k}*C{k}",
                f"=D{k}",
                f"=MIN(E{k},MAX(0,F{k}-B{k}+E{k}))",
                f"=B{k}-E{k}+G{k}",
                f"=-E{k}+G{k}+D{k}-H{k}",
                f"=D{k}",
            ]
        )
    for s in b:
        s.freeze_panes = "B3"
        for i in range(1, s.max_column + 1):
            s.column_dimensions[col(i)].width = 19
        for row in s:
            for cell in row:
                if cell.value is None:
                    continue
                if cell.data_type == "s":
                    cell.fill = PatternFill("solid", fgColor="14465C")
                    cell.font = Font(color="FFFFFF", bold=True)
                else:
                    cell.number_format = "#,##0.0000;[Red](#,##0.0000);0"
                    if cell.data_type == "n":
                        cell.font = Font(color="1565C0")
    b.save(OUT / "经营桥.xlsx")


if __name__ == "__main__":
    book()
