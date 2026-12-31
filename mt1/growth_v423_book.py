"""基于422已发布年度的增量工作簿；不再运行421或422。"""

import re
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Font, PatternFill
from .growth_v423_panel import snapshot
from .growth_v423_sources import DOC, DATA, table, save
from .growth_v423_worker import signals

# 项目、量纲、名义上限(万)、年单价(万报表币)、项目毛利率、年研发/满额、扩产/满额、营运/外收、替代销售率
PROJECT = {
    "寒武纪": ("独立运维许可", "万卡年", 100, 0.2, 0.70, 0.12, 0.12, 0.12, 0),
    "腾景科技": ("外销光引擎", "万只", 100, 0.08, 0.28, 0.06, 0.40, 0.25, 0.10),
    "小米集团": ("车家联合订阅", "万户年", 500, 0.05, 0.65, 0.10, 0.10, 0.10, 0.15),
    "工业富联": ("外部液冷维保", "万柜年", 5, 5, 0.30, 0.06, 0.20, 0.20, 0.15),
    "兆易创新": ("第三方控制器IP", "万份", 1000, 0.001, 0.70, 0.12, 0.10, 0.15, 0.10),
    "德明利": ("外售主控", "万颗", 500, 0.005, 0.30, 0.09, 0.20, 0.30, 0.25),
    "德福科技": ("独立高频箔新客户", "万吨", 1, 10, 0.15, 0.04, 0.50, 0.25, 0.20),
    "联想集团": ("异构集群托管", "万节点年", 10, 0.5, 0.35, 0.08, 0.30, 0.20, 0.20),
}
OLD = "年 量 SAM 可交 均价 折扣 流失 单耗因子 核心毛利 扩产 良损 收入 成本 费用 研发 销售 经营 NOPAT 净投 现金 现金余额 目标份额 费用率".split()


def inputs(x, f, a, b, term):
    name = x["name"]
    p, u, q, price, gm, rd, build, wc, lost = PROJECT[name]
    duration = (
        3
        if b["lev"] >= 0.6 or b["s"] / a["s"] < 1.15
        else (5 if name in ("兆易创新", "德明利", "德福科技") else 7)
    )
    return [
        ("优势开关", 1),
        ("项目开关", 1),
        ("延期年", 0),
        ("退出开关", 0),
        ("技术保价", f["tech"]),
        ("留存", f["sticky"]),
        ("规模", f["scale"]),
        ("供应", f["supply"]),
        ("优势归零年序", duration),
        ("最大缓释比例", 0.5),
        ("长端WACC", 0.10),
        ("稳态g", 0.02),
        ("原稳态ROIC", term),
        ("税率", x["tax"]),
        ("汇率", x["fx"]),
        ("股数", x["shares"]),
        ("权益桥", x["bridge"]),
        ("八季PV", x["explicit"]),
        ("28余额", x["cash28"]),
        ("28缺口", x["gap28"]),
        ("冻结价", x["price"]),
        ("营运率", x["wc"]),
        ("28收入", x["base"]),
        ("28常态率", x["normal"]),
        ("项目", p),
        ("量纲", u),
        ("付费前名义量", q),
        ("万报表币/单位", price),
        ("毛利率", gm),
        ("年度固定研发率", rd),
        ("建设率", build),
        ("占款率", wc),
        ("蚕食率", lost),
        ("内部比例", 0.1),
        ("外部存量占比", 0.2),
        ("获客服务率", 0.06),
        ("失败退出率", 0.05),
        ("计划规模(亿)", q * price),
        ("原缺口422", None),
        ("项目稳态回报", "=B12"),
        ("旧线被替代毛利率", b["gm"]),
        ("延付天", 15),
        ("项目发股折价率", 0.2),
    ]


# 所有货币量均为亿报表币。新增的临时优势至35年归零，不修改422永续回报。
FORM = {
    "剩余": "IF(OR(B10<2,7<B10),NA(),B2*B11*MAX(0,1-(A@-2029)/(B10-1))*(1-B3*MIN(1,B4/4+B5)))",
    "挽回量": "MAX(0,MIN(D@-B@,剩余*B7*G@*H@*V@))",
    "份额": "(B@+挽回量)/(C@+剩余*B7*G@*H@)",
    "净价": "E@*(1+剩余*B6*F@/(1-F@))",
    "原线增收": "(B@+挽回量)*净价-B@*E@",
    "少损": "剩余*B8*K@",
    "原线增本": "挽回量*(E@-I@/B@)-少损",
    "节费": "剩余*B8*P@",
    "原线增费": "原线增收*W@-节费",
    "优势增利": "原线增收-原线增本-原线增费",
    "优势占款": "原线增收*(B23+15/365)-剩余*B9*B43*M@/365",
    "延收反转": "B47*L@*15/365",
    "扩产反转": "B48*J@/11",
    "优势净投": "优势占款-前占款-延收反转+前延收-扩产反转",
    "优势税后": "Q@+优势增利-MAX(0,Q@+优势增利)*B15-R@",
    "优势现金": "优势税后-优势净投",
    "渗透": "B3*(1-B5)*MIN(1,MAX(0,(A@-2029-B4)/4))",
    "名义额": "渗透*B28*B29",
    "内部": "名义额*B35",
    "存量": "(名义额-内部)*B36",
    "净付费量": "渗透*B28*(1-B35)*(1-B36)",
    "外收": "净付费量*B29",
    "替代额": "外收*B34",
    "项目毛利": "外收*B30-替代额*B42",
    "研发投入": "B3*B31*B39*IF(A@<2031,1,1-B5)",
    "获客": "外收*B37",
    "退出费": "IF(A@<2031,0,IF(A@<2032,B3*B5*B38*B39,0))",
    "项目经营": "项目毛利-研发投入-获客-退出费",
    "建设": "IF(A@<2030,B3*B32*B39,0)",
    "项目占款": "外收*B33",
    "项目净投": "建设+项目占款-前项款",
    "合并收入": "L@+原线增收+外收-替代额",
    "合并增长": "合并收入/前营收-1",
    "合并经营": "Q@+优势增利+项目经营",
    "合并税": "MAX(0,合并经营)*B15",
    "税后": "合并经营-合并税",
    "项目现金": "税后-优势税后-R@-项目净投",
    "项目累计": "前累计+项目现金",
    "合并净投": "S@+优势净投+项目净投",
    "增量超额": 'IF(合并净投<=0,"—",(税后-前税后)/合并净投-B12)',
    "合并现金": "T@+优势现金+项目现金",
    "余额": "U@+累计优势现金+项目累计",
    "现金PV": "合并现金/(1+B12)^(A@-2026)",
    "累计优势现金": "前优利+优势现金",
    "核心单位成本": "(B@*E@-I@+原线增本)/(B@+挽回量)",
    "合并费用": "N@+原线增费+研发投入+获客+退出费",
    "增量周转": 'IF(合并净投<=0,"—",(合并收入-前营收)/合并净投)',
    "资本费用后增利": "税后-前税后-B12*合并净投",
    "核心单位成本变化": "核心单位成本-E@+I@/B@",
    "优势年序内回报差": 'IF(S@<=0,"—",优势税后/S@)',
    "保价回收": "B@*(净价-E@)",
    "挽回收入": "挽回量*净价",
}


def make(s, x, annual, term, a, b, flags):
    params = inputs(x, flags, a, b, float(term["ROIC"]))
    s.append(["V4.23 / " + x["name"], "输入或链接"])
    for i, (name, v) in enumerate(params, 2):
        s.cell(i, 1, name)
        s.cell(i, 2, float(term["缺口"]) if i == 40 else v)
    names = OLD + list(FORM)
    cols = {k: get_column_letter(j) for j, k in enumerate(names, 1)}
    for j, name in enumerate(names, 1):
        s.cell(49, j, name)
    prev = {
        "前占款": ("优势占款", "0"),
        "前项款": ("项目占款", "0"),
        "前营收": ("合并收入", "B24"),
        "前累计": ("项目累计", "0"),
        "前税后": ("税后", "(B24*B25-MAX(0,B24*B25)*B15)"),
        "前优利": ("累计优势现金", "0"),
        "前延收": ("延收反转", "0"),
    }
    pattern = re.compile("|".join(sorted([*FORM, *prev], key=len, reverse=True)))
    for i, row in enumerate(annual, 50):
        for j, k in enumerate(OLD, 1):
            s.cell(i, j, float(row[k]))

        def repl(m):
            k = m[0]
            if k in prev:
                key, val = prev[k]
                return cols[key] + str(i - 1) if i > 50 else val
            return cols[k] + str(i)

        for k, form in FORM.items():
            s[cols[k] + str(i)] = "=" + pattern.sub(repl, form).replace("@", str(i))
    c = cols
    results = [
        ("原线稳态现金", "IF(OR(B12<=B13,B14<=0,B14<B13),NA(),R56*(1-B13/B14))"),
        ("项目稳态税后", c["税后"] + "56-R56"),
        ("项目稳态现金", "IF(OR(B41<=0,B41<B13),NA(),IF(E3<0,E3,E3*(1-B13/B41)))"),
        ("终值PV", "(E2/(B12-B13)+IF(E3<0,E4/B12,E4/(B12-B13)))/(1+B12)^9"),
        ("总价值", "B18+B19+SUM(" + c["现金PV"] + "50:" + c["现金PV"] + "56)+E5"),
        ("原股本每股", "E6/B17/B16"),
        ("总资金缺口", "MAX(B21,-MIN(" + c["余额"] + "50:" + c["余额"] + "56))"),
        ("新增融资", "MAX(0,E8-B40)"),
        ("增发亿股", "E9/(B22*(1-B44)*B16)"),
        ("新增融资后每股", "(E6+E9)/(B17+E10)/B16"),
        ("全部缺口融资每股", "(E6+E8)/(B17+E8/(B22*(1-B44)*B16))/B16"),
        ("稳态现金", "E2+E4"),
        ("35净付费量", c["净付费量"] + "56"),
        ("35外收", c["外收"] + "56"),
        ("35项目毛利", c["项目毛利"] + "56"),
        ("稳态再投", c["税后"] + "56-E13"),
        ("35集团率", c["合并经营"] + "56/" + c["合并收入"] + "56"),
    ]
    for j, (label, expr) in enumerate(results, 2):
        s.cell(j, 4, label)
        s.cell(j, 5, "=" + expr)
    # 三个联合状态共用技术、成本及产能输入，只固定延期/退出条件。
    for shift, col, delay, fail, label in [
        (10, "G", 0, 0, "按期"),
        (20, "I", 2, 0, "延期"),
        (30, "K", 0, 1, "失败"),
    ]:

        def translate(expr):
            def cell(m):
                key, num = m[1], int(m[2])
                if num >= 50:
                    return key + str(num + shift)
                if key == "B" and num in (4, 5):
                    return str(delay if num == 4 else fail)
                return (col if key == "E" else key) + str(num)

            return re.sub(r"([A-Z]+)([0-9]+)", cell, expr)

        s[col + "1"] = label
        s.cell(49 + shift, 1, label)
        for j, (title, expr) in enumerate(results, 2):
            s[col + str(j)] = translate("=" + expr)
        for i in range(50, 57):
            for key, letter in cols.items():
                at = letter + str(i)
                s[letter + str(i + shift)] = (
                    "=" + at if key in OLD else translate(s[at].value)
                )
    s["A47"] = "去延收诊断"
    s["A48"] = "去扩产溢价诊断"
    s["B47"] = 0
    s["B48"] = 0
    s["A45"] = "条件：按期概率"
    s["A46"] = "条件：余下中延期占比"
    s["D20"] = "非按期每股"
    s["E20"] = "=IF(ISBLANK(B46),NA(),IF(OR(B46<0,1<B46),NA(),I11*B46+K11*(1-B46)))"
    s["D21"] = "条件加权每股"
    s["E21"] = "=IF(ISBLANK(B45),NA(),IF(OR(B45<0,1<B45),NA(),G11*B45+E20*(1-B45)))"
    s["D22"] = "等价按期概率"
    s["E22"] = (
        '=IF(OR(B22<MIN(G11,E20),MAX(G11,E20)<B22),NA(),IF(MAX(G11,E20)<=MIN(G11,E20),"任意",(B22-E20)/(G11-E20)))'
    )
    s["D23"] = "原股本上界"
    s["E23"] = "=MAX(G7,I7,K7)"
    s["D24"] = "新增融资上界"
    s["E24"] = "=MAX(G11,I11,K11)"
    s["D25"] = "价格"
    s["E25"] = "=B22"
    s["D27"] = "蓝字：输入；金额亿报表币，股数亿，股价上市币。"
    s["D28"] = "行50自定义；60按期、70延期、80退出，E列对应自定义。"
    s["D29"] = "概率留空不赋权；仅在B45:B46手动输入条件概率，NA表示缺参、非法或不可达。"
    s["D30"] = "B10取2至7；B2与B3分别关闭优势、项目。B4/B5只控制自定义。"
    s.freeze_panes = "B2"
    s.column_dimensions["A"].width = 27
    for col in cols.values():
        if col != "A":
            s.column_dimensions[col].width = 19
    for row in s:
        for a in row:
            if a.value is None:
                continue
            title = a.row in (1, 49)
            a.font = Font(
                name="微软雅黑",
                size=10,
                bold=title,
                color="FFFFFF"
                if title
                else "1267AC"
                if a.data_type == "n"
                else "153C39",
            )
            if title:
                a.fill = PatternFill("solid", fgColor="17585A")
            if a.row >= 50 and a.column > 1:
                a.number_format = "#,##0.000000"
    return cols


def build(xs):
    wb = Workbook()
    wb.remove(wb.active)
    old = DOC.parent / "growth-v422"
    annual = table(old / "年度.csv")
    terms = table(old / "稳态.csv")
    raw = table(DOC / "版本原值.csv")
    proxies = []
    for code, x in xs.items():
        a, b = [
            snapshot(
                [i for i in raw if i["code"] == code and i["year"] == str(y)],
                "20261229",
                True,
            )[0]
            for y in [2024, 2025]
        ]
        flags = signals(a, b)

        def pick(rows):
            return [r for r in rows if r["路径"] == "演进" and r["公司"] == x["name"]]

        s = wb.create_sheet(x["name"])
        cols = make(s, x, pick(annual), pick(terms)[0], a, b, flags)
        proxies.append(
            dict(
                code=code,
                name=x["name"],
                **{"prev_" + k: v for k, v in a.items()},
                **b,
                **flags,
                duration=s["B10"].value,
            )
        )
    save("优势代理", proxies)
    wb.save(DATA / "可调423.xlsx")
    copy = load_workbook(DATA / "可调423.xlsx")
    for c, x in xs.items():
        yield (
            c,
            dict(
                cols=cols,
                cells={
                    a.coordinate: a.value
                    for row in copy[x["name"]]
                    for a in row
                    if a.value is not None
                },
            ),
        )
