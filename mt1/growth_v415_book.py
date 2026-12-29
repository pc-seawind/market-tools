"""基于封版表格生成可离线编辑的工作簿。输出不重新调用模型、行情或账户。"""

import json
from math import ceil, log
from pathlib import Path
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.worksheet.datavalidation import DataValidation

from .growth_v49_book import (
    GUIDE,
    U,
    col,
    make,
    row,
    note,
    paint,
    validate,
    red,
    hyperlink,
    emit,
    tab,
)


DIR = Path(__file__).resolve().parents[1] / "docs/growth-v411"
AUX = "3D5478"
EXT = "945024"


def cut(name, **where):
    return [x for x in tab(name, DIR) if all(x[k] == v for k, v in where.items())]


def f(r, key, den=1):
    return float(r[key]) / den if r[key] else None


def formula_line(s, i, cells, known, **kwargs):
    values = []
    for j, cell in enumerate(cells, 1):
        if isinstance(cell, tuple):
            formula, cache = cell
            known[s.title, f"{col(j)}{i}"] = cache
            values.append("=" + formula)
        else:
            values.append(cell)
    row(s, i, values, **kwargs)


def build():
    b = Workbook()
    b.remove(b.active)
    b.properties.creator = "mt1 • 投资研究"
    b.properties.title = "增长值多少钱？｜八股 2027–2033 动态资本与现金"
    known = {}
    home = make(
        b,
        "八股总览",
        "01   增长、投入和现金   /   八股对照",
        "估计而非实绩。金额为亿元，联想为亿美元；每股为挂牌货币。与 2026-12-29 收盘对照，蓝色数字在「经营假设」调整。",
        [15, 12, 14, 14, 13, 13, 13, 14, 13, 12, 13, 13, 14, 15],
        [
            "公司",
            "比较价",
            "2027\n收入",
            "2028\n收入",
            "2028\n增长",
            "2028\n税后经营利润",
            "新增投入",
            "2028\n净现金",
            "Δ利润/Δ投入",
            "条件值/股",
            "相对价差",
            "终值占经营价值",
            "平衡所需终期经营利润率",
            "现金可承受\n额外回款天数",
        ],
    )
    prm = make(
        b,
        "经营假设",
        "02   情景调节   /   蓝字可改，默认值见「原始设定」",
        "D/E 列改 2028 年。A 股 E/H 是毛利率；港股用核心经营利润率。I 从 2028 年起比原路径延迟若干天；J 切换投入系数。",
        [15, 12, 11, 13, 13, 12, 12, 13, 12, 13, 13, 12, 13, 12],
        [
            "公司",
            "比较价",
            "折现率",
            "2028 增长",
            "2028 利润率",
            "增长留存 ρ",
            "利润偏差\n留存 α",
            "参照率 h",
            "延收天数",
            "资本口径\n0 最新 1 年度",
            "净资产调整",
            "股数（亿）",
            "每单位股价货币折财报币",
            "2028 起税率",
        ],
        AUX,
    )
    plan = make(
        b,
        "逐年现金",
        "03   六段扩张及终值   /   2027–2033",
        "折现列：2027 年末净现金；此后年初投入、年末回收。末年以后不再扩张，利润不为正则不计每股值。空白不代表零。",
        [15, 8, 12, 14, 12, 14, 14, 14, 13, 14, 12, 12, 12, 13, 13, 12, 12, 12, 14, 14],
        [
            "公司",
            "年份",
            "收入增长",
            "收入",
            "毛利率 / 港股经营利润率",
            "营业成本",
            "费用对应的\n历史最高收入",
            "经营利润",
            "税后经营利润",
            "产能对应的\n收入上限记录",
            "扩产净投",
            "客户占用\n含延收",
            "库存及供应链占用",
            "新增投入",
            "当年净现金",
            "Δ利润/Δ投入",
            "稳态每元收入需新增资本",
            "恒利润率\n资本回报",
            "年内现金\n折现值",
            "零增长终值\n折现值",
        ],
    )
    gate = make(
        b,
        "高速延续",
        "04   要再快跑几年？   /   固定 2028 利润率的独立实验",
        "n 为 2028 年之后再保持当年增速的年数。每行是独立情景；快跑结束后立即零增长。按每年增量资本和实际垫资时点折现。",
        [15, 9, 11, 12, 13, 13, 14, 14, 14, 13, 12, 12, 12],
        [
            "公司",
            "再跑\n年数",
            "最后一年",
            "年增速",
            "结束年收入",
            "新增投入",
            "税后经营利润",
            "当年净现金",
            "当期扩张\n贡献现值",
            "条件值/股",
            "比较价",
            "相对价差",
            "本年首次\n覆盖=1",
        ],
        EXT,
    )
    cycle = make(
        b,
        "存储回落",
        "05   同样回到历史毛利，降价和涨成本如何影响现金？",
        "假设 2027 后不增产，毛利直接回到「经营假设」H。固定销量下，涨成本不降收入；降价不改总成本。独立于渐变路径。",
        [14, 14, 11, 11, 13, 14, 13, 14, 12, 13, 12, 12, 12, 13],
        [
            "公司",
            "回到参照的\n路径",
            "2027 毛利",
            "参照毛利",
            "新收入",
            "税后经营利润",
            "利润保留",
            "新增投入\n负数=释放",
            "当年净现金",
            "立即回落\n每股",
            "比较价",
            "保持高位\n额外年数",
            "延后回落\n每股",
            "永久高位\n每股",
        ],
        EXT,
    )
    cap = make(
        b,
        "资本系数",
        "06   增长需要多少资本？   /   估算系数",
        "最近完整财年：A 股和小米截至 2025-12；联想截至 2026-03。新增资本仅用 R:T 三列；系数可为负，不限于自有资金。",
        [15, 14, 13, 13, 13, 13, 12, 15, 11, 11, 12] + [12] * 9,
        [
            "公司",
            "27 收入",
            "27 利润率",
            "27 经营利润",
            "27 税后",
            "27 净现金",
            "27 增长",
            "三季度运行\n收入年尺度",
            "变动费用率",
            "总费用率",
            "港股成本率",
            "9月 产能",
            "9月 客户",
            "9月 供应链",
            "年度 产能",
            "年度 客户",
            "年度 供应链",
            "选用 产能",
            "选用 客户",
            "选用 供应链",
        ],
        AUX,
    )
    org = make(
        b,
        "原始设定",
        "07   原始设定   /   A:N 复制数值可复原经营假设",
        "静态记录：股数按登记口径，不臆测新增融资或摊薄。净资产调整指可计现金等减债务、少数等，非全部净资产。",
        [prm.column_dimensions[col(z)].width for z in range(1, 15)],
        [c.value for c in prm[4]],
        AUX,
    )
    src = cut("path/inputs")
    ids = {x["ticker"]: row for row, x in enumerate(src, 5)}
    live = {x["ticker"]: x for x in cut("path/values", case="link", w="0.1")}
    annual = {(x["ticker"], int(x["year"])): x for x in cut("path/annual", case="link")}
    for x in src:
        t = x["ticker"]
        j = ids[t]
        name = x["name"]
        gross = x["kind"] == "gross"
        a = (j - 5) * 7 + 5
        e = a + 6
        z = live[t]
        y = annual[t, 2028]

        def P(letter, r=j):
            return f"'经营假设'!{letter}{r}"

        def K(letter, r=j):
            return f"'资本系数'!{letter}{r}"

        def Y(letter, r=a + 1):
            return f"'逐年现金'!{letter}{r}"

        inputs = [
            name,
            f(x, "price"),
            0.10,
            f(x, "base_g"),
            f(x, "base_m"),
            f(x, "rho"),
            f(x, "alpha"),
            f(x, "h"),
            0,
            0,
            f(x, "bridge", U),
            f(x, "shares", U),
            f(x, "fx"),
            f(x, "tax"),
        ]
        for sh in (prm, org):
            row(
                sh,
                j,
                inputs,
                pct=(3, 4, 5, 6, 7, 8, 14),
                nums=(2, 11, 12, 13),
                adjust=range(2, 15) if sh == prm else (),
            )
            sh[f"M{j}"].number_format = "0.000000"
        formula_line(
            cap,
            j,
            [
                name,
                f(x, "sales", U),
                f(x, "margin"),
                f(x, "core", U),
                f(x, "net", U),
                f(x, "cash", U),
                f(x, "g1"),
                f(x, "run", U),
                f(x, "variable") if gross else None,
                f(x, "ex") if gross else None,
                None if gross else f(x, "cost_rate"),
                *[f(x, k) for k in ("kf", "kd", "ki", "fy_kf", "fy_kd", "fy_ki")],
                *[
                    (f"IF({P('J')}=1,{b1}{j},{b0}{j})", f(x, k))
                    for b1, b0, k in zip("OPQ", "LMN", ("kf", "kd", "ki"), strict=True)
                ],
            ],
            known,
            nums=(2, 4, 5, 6, 8),
            pct=(3, 7, *range(9, 21)),
        )
        for r in range(a, e + 1):
            yr = 2027 + r - a
            d = annual[t, yr]
            m = r - 1

            def A(formula, field, data=d):
                return formula, f(data, field, U)

            def F(formula, field, data=d):
                return formula, f(data, field)

            cexpr = f"D{r}*(1-E{r})" if gross else f"D{r}*{K('K')}"
            if r == a:
                line = [
                    name,
                    yr,
                    F(K("G"), "g"),
                    A(K("B"), "s"),
                    F(K("C"), "m"),
                    A(cexpr, "cost"),
                    A(f"D{r}", "fee_peak"),
                    A(K("D"), "op"),
                    A(K("E"), "n"),
                    A(f"MAX({K('H')},D{r})", "peak"),
                    None,
                    None,
                    None,
                    A(f"I{r}-O{r}", "k"),
                    A(K("F"), "cash"),
                    None,
                    None,
                    None,
                    (f"O{r}/(1+{P('C')})", f(d, "cash", U) / 1.1),
                    None,
                ]
            else:
                gexpr = P("D") if r == a + 1 else f"(1+C{m})^{P('F')}-1"
                mexpr = P("E") if r == a + 1 else f"{P('H')}+{P('G')}*(E{m}-{P('H')})"
                op = (
                    f"D{r}-F{r}-D{r}*{K('I')}-G{r}*({K('J')}-{K('I')})"
                    if gross
                    else f"D{r}*E{r}"
                )
                rate = f"(E{r}-{K('J')})" if gross else f"E{r}"
                shift = f"D{r}" if r == a + 1 else f"(D{r}-D{m})"
                disc = (
                    f"I{r}/(1+{P('C')})^{yr - 2026}-N{r}/(1+{P('C')})^{yr - 2027}",
                    f(d, "n", U) / 1.1 ** (yr - 2026)
                    - f(d, "k", U) / 1.1 ** (yr - 2027),
                )
                line = [
                    name,
                    yr,
                    F(gexpr, "g"),
                    A(f"D{m}*(1+C{r})", "s"),
                    F(mexpr, "m"),
                    A(cexpr, "cost"),
                    A(f"MAX(D{r},G{m})", "fee_peak"),
                    A(op, "op"),
                    A(f"H{r}-MAX(0,H{r})*{P('N')}", "n"),
                    A(f"MAX(J{m},D{r})", "peak"),
                    A(f"(J{r}-J{m})*{K('R')}", "fixed"),
                    A(f"(D{r}-D{m})*{K('S')}+{shift}*{P('I')}/365", "customer"),
                    A(f"(F{r}-F{m})*{K('T')}", "stock"),
                    A(f"SUM(K{r}:M{r})", "k"),
                    A(f"I{r}-N{r}", "cash"),
                    F(f'IF(N{r}>0,(I{r}-I{m})/N{r},"")', "delta_roc"),
                    F(f"{K('R')}+{K('S')}+{K('T')}*F{r}/D{r}+{P('I')}/365", "unit_k"),
                    F(
                        f'IF(Q{r}>0,({rate}-MAX(0,{rate})*{P("N")})/Q{r},"")',
                        "unit_roc",
                    ),
                    disc,
                    (f'IF(I{r}>0,I{r}/{P("C")}/(1+{P("C")})^7,"")', f(z, "tv", U))
                    if r == e
                    else None,
                ]
            formula_line(
                plan,
                r,
                line,
                known,
                pct=(3, 5, 16, 17, 18),
                nums=(4, *range(6, 16), 19, 20),
            )
        pv = f"SUM({Y('S', a)}:S{e})"
        ev = f"({pv}+{Y('T', e)})"
        total = f"({P('L')}*{P('M')})"
        crit = f"(({P('B')}*{total}-{P('K')}-{pv})*{P('C')}*(1+{P('C')})^7)"
        formula_line(
            home,
            j,
            [
                name,
                (P("B"), f(x, "price")),
                (K("B"), f(x, "sales", U)),
                (Y("D"), f(y, "s", U)),
                (Y("C"), f(y, "g")),
                (Y("I"), f(y, "n", U)),
                (Y("N"), f(y, "k", U)),
                (Y("O"), f(y, "cash", U)),
                (f'IF(ISNUMBER({Y("P")}),{Y("P")},"")', f(y, "delta_roc")),
                (f'IF({Y("I", e)}>0,({ev}+{P("K")})/{total},"")', f(z, "value")),
                (f'IF(ISNUMBER(J{j}),J{j}/B{j}-1,"")', f(z, "space")),
                (
                    f'IF({Y("I", e)}>0,IF({ev}>0,{Y("T", e)}/{ev},""),"")',
                    f(z, "tv_ratio"),
                ),
                (
                    f"IF({crit}>0,{crit}/(1-{P('N')})/{Y('D', e)},{crit}/{Y('D', e)})",
                    f(z, "need_op_margin"),
                ),
                (f"H{j}/D{j}*365", f(y, "cash") / f(y, "s") * 365),
            ],
            known,
            pct=(5, 9, 11, 12, 13),
            nums=(2, 3, 4, 6, 7, 8, 10, 14),
        )
    red(home, "H5:H12")
    red(home, "K5:K12")
    red(plan, "O5:O60")
    note(
        home,
        14,
        "怎么用｜先改「经营假设」D/E 看 2028 收入和利润率，再试 I = 30 或 J = 1。总览与逐年现金一起刷新；详见「现金临界」和「超额回报」。",
    )
    note(
        home,
        15,
        "I 列为当年税后经营利润变化 ÷ 正新增投入，不是公司披露的 ROIC。若全程维持同样利润率，可看「逐年现金」R 列。",
    )
    note(
        home,
        16,
        "M 列只改 2034 年起的稳定经营利润率；大于 100% 说明既定收入下，仅改善利润率不够。N 列负值表示当年已有缺口。",
    )
    note(
        home,
        17,
        "终值占比超过 100% 表示前面净投入的现值高于当期回款。负现金不是等额融资需求，尚未动用存量现金等。",
    )
    for j, x in enumerate(src, 19):
        note(home, j, f"{x['name']}   /   {GUIDE[x['ticker']]}")
    for ran, lo, hi in [
        ("B5:B12", 0.0001, 100000),
        ("C5:C12", 0.0001, 1),
        ("D5:D12", -0.99, 10),
        ("E5:E12", -0.9, 0.99),
        ("F5:F12", 0, 1.2),
        ("G5:G12", 0, 1.2),
        ("H5:H12", -0.9, 0.99),
        ("I5:I12", -120, 365),
        ("L5:L12", 0.00001, 100000),
        ("M5:M12", 0.000001, 100),
        ("N5:N12", 0, 0.99),
    ]:
        validate(prm, ran, lo, hi)
    sw = DataValidation(type="list", formula1='"0,1"', showErrorMessage=True)
    prm.add_data_validation(sw)
    sw.add("J5:J12")
    note(
        prm,
        14,
        "ρ 作用于上一年 log(1+增长率)；α 作用于上一年相对 h 的偏差。大于等于 1 不代表收敛。2033 年后强制停止扩张。",
    )
    note(
        prm,
        15,
        "2027 年采用前版估计，不随本表变化。正经营利润计税；延收自 2028 年开始，只扣额外占用余额的变化。",
    )
    note(
        prm,
        16,
        "J = 1 只改增量固定资产、客户资金和存货供应链的比例，不改变当年运行收入。所有输入均用实际单位，例如 10% 输 0.10。",
    )
    note(
        prm,
        17,
        "恒速年限表以 2028 年收入为新的扩张基点。存储回落独立表仅使用比较价、折现率、参照率、股权调整、税率和资本口径，不使用延收。",
    )
    note(
        prm,
        18,
        "资产调整与股本原列为静态假设。不把账面现金全当成可分配，也不假设额外融资一定发生。",
    )
    note(
        cap,
        14,
        "资本口径｜最近 9 月的季度运行规模只用于计算比例和产能记录，不是下一年度收入预测。年度口径用上个完整财年。",
    )
    note(
        cap,
        15,
        "客户 = 应收及票据 − 合同负债；供应链 = 存货及预付 − 应付及票据。取已披露分项；港股按单列应收、存货、应付。",
    )
    note(
        cap,
        16,
        "产能系数以固定资产及在建等除以运行收入。供应链系数乘营业成本变化，不是乘收入。自动适用输入表选定的口径。",
    )
    duration_sheet(gate, known, src, annual)
    memory_sheet(cycle, known, src)
    static_sheets(b, src)
    return_sheet(b, known, src, annual)
    funding_sheet(b, known, src, annual)
    emit(b, known, DIR / "growth-8.xlsx")
    print(len(b.sheetnames), "sheets", len(known), "cached")


def duration_sheet(s, known, src, annual):
    for start, t in ((5, "688256.SH"), (17, "688195.SH")):
        j = next(i for i, x in enumerate(src, 5) if x["ticker"] == t)
        x = src[j - 5]
        r = 6 + 7 * (j - 5)
        p = "'经营假设'!"
        y = "'逐年现金'!"
        a = annual[t, 2028]
        w = f"{p}C{j}"
        denom = f"({p}L{j}*{p}M{j})"
        price = f(x, "price")
        entry = f(a, "s", U)
        n = f(a, "n", U)
        growth = f(a, "g")
        unit = f(a, "unit_k")
        first = f(a, "k", U)
        value0 = (f(x, "cash", U) - first + n / 0.10) / 1.10 + f(x, "bridge", U)
        base = f(x, "units", U)
        crossed = False
        for z in range(11):
            i = start + z
            m = i - 1
            sale = entry * (1 + growth) ** z
            amt = first if z == 0 else unit * entry * growth * (1 + growth) ** (z - 1)
            net = n * sale / entry
            step = (
                0
                if not z
                else entry
                * growth
                * (1 + growth) ** (z - 1)
                * (n / entry / 0.10 - unit)
                / 1.10 ** (z + 1)
            )
            res = value0 / base if z == 0 else known[s.title, f"J{m}"] + step / base
            first_above = res >= price and not crossed
            crossed = crossed or first_above
            cond = f"AND({y}D{r}>={y}J{r - 1},{y}I{r}>0,D{i}>=0)"
            pv0 = f"(({y}O{r - 1}-F{i}+G{i}/{w})/(1+{w})+{p}K{j})/{denom}"
            now = pv0 if z == 0 else f'IF(ISNUMBER(J{m}),J{m}+I{i}/{denom},"")'
            formula_line(
                s,
                i,
                [
                    x["name"],
                    z,
                    2028 + z,
                    (f"{y}C{r}" if z == 0 else f"D{start}", growth),
                    (f"{y}D{r}" if z == 0 else f"E{m}*(1+D{i})", sale),
                    (f"{y}N{r}" if z == 0 else f"(E{i}-E{m})*{y}Q{r}", amt),
                    (f"E{i}*{y}I{r}/{y}D{r}", net),
                    (f"G{i}-F{i}", net - amt),
                    (f"((G{i}-G{m})/{w}-F{i})/(1+{w})^{z + 1}", step) if z else None,
                    (f'IF({cond},{now},"")', res),
                    (f"{p}B{j}", price),
                    (f'IF(ISNUMBER(J{i}),J{i}/K{i}-1,"")', res / price - 1),
                    (
                        f"IF(ISNUMBER(J{i}),IF(AND(J{i}>=K{i},"
                        + ("1=1" if z == 0 else f"MAX(J{start}:J{m})<K{i}")
                        + '),1,0),"")',
                        int(first_above),
                    ),
                ],
                known,
                nums=(5, 6, 7, 8, 9, 10, 11),
                pct=(4, 12),
            )
    s.conditional_formatting.add(
        "M5:M27", CellIsRule(operator="equal", formula=["1"], fill=paint("B7E4D5"))
    )
    red(s, "H5:H27")
    note(
        s,
        29,
        "若 2028 年收入尚未超过原有产能记录、利润非正或增速为负，则 J 列不使用这项扩张公式。本表显示最多十年，没有绿色标记不能推断永远无解。",
    )
    note(
        s,
        30,
        "第 0 年：2027 净现金减下一年投入，再加 2028 税后经营利润 ÷ 折现率，一并折回一年，再调整净资产。",
    )
    note(
        s,
        31,
        "后续增量：新增税后经营利润 ÷ 折现率，减当期投入，再折至今天。D 列跟随 2028 增速。没有继续假设利润率提升。",
    )


def memory_sheet(s, known, src):
    samples = cut("path/cycle", keep="0", w="0.1")
    for i, x in enumerate(samples, 5):
        j = next(z for z, r in enumerate(src, 5) if r["ticker"] == x["ticker"])
        p = "'经营假设'!"
        k = "'资本系数'!"
        w = f"{p}C{j}"
        amount = f"{k}B{j}"
        units = f"({p}L{j}*{p}M{j})"
        cost = x["shock"] == "cost"
        op = f"(E{i}*(D{i}-{k}I{j})-({k}J{j}-{k}I{j})*MAX(E{i},{amount}))"
        capital = f"{k}R{j}*MAX(0,E{i}-MAX({amount},{k}H{j}))+{k}S{j}*(E{i}-{amount})+{k}T{j}*(E{i}*(1-D{i})-{amount}*(1-C{i}))"
        diff = f"(({k}E{j}-F{i})/{w}+H{i})/{units}"
        hold = int(x["required"])
        selected = f(x, "high") - (f(x, "high") - f(x, "value")) / 1.1**hold
        formula_line(
            s,
            i,
            [
                src[j - 5]["name"],
                "成本升" if cost else "售价降",
                (f"{k}C{j}", f(x, "peak")),
                (f"{p}H{j}", f(x, "normal")),
                (amount if cost else f"{amount}*(1-C{i})/(1-D{i})", f(x, "s2", U)),
                (f"{op}-MAX(0,{op})*{p}N{j}", f(x, "net_after", U)),
                (f"F{i}/{k}E{j}", f(x, "retention")),
                (capital, f(x, "delta_k", U)),
                (f"F{i}-H{i}", f(x, "cash_reset", U)),
                (f'IF(F{i}>0,N{i}-{diff}/(1+{w}),"")', f(x, "value")),
                (f"{p}B{j}", f(src[j - 5], "price")),
                hold,
                (f'IF(F{i}>0,N{i}-{diff}/(1+{w})^(1+L{i}),"")', selected),
                (f"(({k}F{j}+{k}E{j}/{w})/(1+{w})+{p}K{j})/{units}", f(x, "high")),
            ],
            known,
            pct=(3, 4, 7),
            nums=(5, 6, 8, 9, 10, 11, 13, 14),
            adjust=(12,),
        )
    v = DataValidation(
        type="whole",
        operator="between",
        formula1=0,
        formula2=100,
        showErrorMessage=True,
    )
    s.add_data_validation(v)
    v.add("L5:L8")
    note(
        s,
        10,
        "蓝字：2027 年后，经营利润先保持多少整年，才在下一年回落？默认填原始价格、10% 折现率、9 月投入系数下首次覆盖所需的年数；改参数后可手调。",
    )
    note(
        s,
        11,
        "J 是 2028 就回落的每股条件值；M 是按 L 延后；N 是从不回落。回落前每年不再扩张、投入不增；回落时按客户与存货、应付的变化一次结转。",
    )
    note(
        s,
        12,
        "不是行业实际售价预测。售价和成本共同变化、销量变化及存货跌价，会与这里两条隔离情景不同。",
    )
    red(s, "H5:I8")


def static_sheets(b, src):
    names = {r["ticker"]: r["name"] for r in src}
    a = make(
        b,
        "历史误差",
        "08   参考分布   /   两个年度联合误差移植 · 静态",
        "一行代表一只股票。将同一同行同一年对两年估计的误差同时移入，保持顺序和相关性。不用各项均值拼接现金流；不视作概率。",
        [16, 11, 11, 14, 14, 14, 14, 14, 14, 15, 15, 13],
        [
            "公司",
            "同行数",
            "样本行数",
            "28 增长均值",
            "28 增长中位",
            "28 收入均值",
            "28 税后均值",
            "28 净现金均值",
            "28 净现金中位",
            "28 净现金正\n行数",
            "27–28 合计净现金均值",
            "估值可算\n行数",
        ],
        AUX,
    )
    stats = {(x["ticker"], x["field"]): x for x in cut("duration/means")}
    for i, t in enumerate(list(names)[:6], 5):
        u = stats[t, "c2"]
        row(
            a,
            i,
            [
                names[t],
                int(u["firms"]),
                int(u["used"]),
                f(stats[t, "g2"], "mean"),
                f(stats[t, "g2"], "median"),
                f(stats[t, "s2"], "mean", U),
                f(stats[t, "n2"], "mean", U),
                f(u, "mean", U),
                f(u, "median", U),
                int(u["positive"]),
                f(stats[t, "c12"], "mean", U),
                int(stats[t, "value"]["used"]),
            ],
            pct=(4, 5),
            nums=(6, 7, 8, 9, 11),
        )
    red(a, "H5:I10")
    note(
        a,
        12,
        "同行并非随机抽样。德明利只能配到 4 行；港股没有同口径两年报告误差，另做本公司滚动历史对照，不移植 A 股同行。",
    )
    note(
        a,
        13,
        "现金统计保留亏损和负现金。最后一列只说明能算出正稳态利润的分母，不用筛选后的估值均值给公司定价。",
    )
    a = make(
        b,
        "业绩要求",
        "09   价格要求的持续性   /   原始设定 · 静态",
        "10% 折现。上表测试增长平滑放缓：2028 年后保持该年利润率，放缓十年后收入持平。下表测试存储毛利溢价逐年减半所需时间。",
        [17, 16, 16, 16, 17, 17, 17, 18],
        [
            "公司",
            "28 年增长",
            "同行 ρ",
            "所需 ρ",
            "同行半衰期\n年",
            "所需半衰期\n年",
            "所需 29 年增长",
            "届时 2038 收入",
        ],
        EXT,
    )
    for i, t in enumerate(("688256.SH", "688195.SH"), 5):
        (x,) = cut("duration/fade", ticker=t, w="0.1", years="10")
        (b0,) = cut("path/inputs", ticker=t)
        row(
            a,
            i,
            [
                names[t],
                f(b0, "base_g"),
                f(x, "reference"),
                f(x, "alpha"),
                f(x, "ref_half"),
                f(x, "half"),
                f(x, "g29"),
                f(x, "end", U),
            ],
            pct=(2, 3, 4, 7),
            nums=(5, 6, 8),
        )
    note(
        a,
        8,
        "半衰期是 log(1+增速) 降为一半所需时间。它不是「高速延续」的固定增速年数。两种模型问的是不同问题。",
    )
    row(
        a,
        10,
        [
            "公司",
            "模式",
            "参照毛利",
            "同行 α",
            "所需 α",
            "同行半衰期",
            "所需半衰期",
            "按同行系数每股",
        ],
    )
    for i, x in enumerate(cut("duration/memory", w="0.1"), 11):
        row(
            a,
            i,
            [
                names[x["ticker"]],
                "成本升" if x["mode"] == "cost" else "售价降",
                f(x, "normal"),
                f(x, "reference"),
                f(x, "alpha"),
                f(x, "ref_half"),
                f(x, "half"),
                f(x, "ref_value"),
            ],
            pct=(3, 4, 5),
            nums=(6, 7, 8),
        )
    note(
        a,
        16,
        "存储：毛利率与历史中位数之差按 α 逐年递减；销量不变。若 α = 0.5，一年后仅保留一半溢价。",
    )
    a = make(
        b,
        "报告依据",
        "10   预测来源   /   点击蓝色机构名查看原件",
        "原报告单位统一为亿。A 股取相邻两年，港股两列为机构财年。对照现金 = 经营现金流 − 资本开支。数据不随假设变化。",
        [15, 18, 15, 12, 13, 13, 13, 13, 13, 13, 13, 25],
        [
            "公司",
            "机构 / 原文",
            "发布日期",
            "列末年份",
            "前列收入",
            "末列收入",
            "前列成本",
            "末列成本",
            "前列现金",
            "末列现金",
            "前列存货",
            "收入位置",
        ],
        AUX,
    )
    docs = {r["key"]: r for r in cut("facts/reports")}
    hk = json.loads((DIR.parent / "growth-v43/notes-hk.json").read_text())
    i = 5
    for r in src:
        t = r["ticker"]
        if t in hk:
            ref = hk[t]
            row(
                a,
                i,
                [
                    names[t],
                    ref["broker"],
                    ref["date"],
                    2028 if t == "01810.HK" else 2029,
                    ref["next"] / 100,
                    ref["later"] / 100,
                    None,
                    None,
                    None,
                    None,
                    None,
                    "p1 Net turnover",
                ],
                nums=(5, 6),
            )
            hyperlink(a[f"B{i}"], ref["url"])
            i += 1
            continue
        if not r["ids"]:
            row(a, i, [names[t], "无配对报告"])
            i += 1
            continue
        for key in r["ids"].split(";"):
            ref = docs[key]
            row(
                a,
                i,
                [
                    names[t],
                    ref["broker"],
                    ref["date"],
                    2028,
                    *[
                        f(ref, k, U)
                        for k in ("s1", "s2", "c1", "c2", "cash1", "cash2", "stock1")
                    ],
                    ref["sales_ref"],
                ],
                nums=range(5, 12),
            )
            hyperlink(a[f"B{i}"], ref["url"])
            i += 1
    note(
        a,
        i + 1,
        "A 股 2028 年收入 = 2027 模型收入 × 同公司两份配对报告末列收入之和 / 前列之和。德明利用行业年度模型。两年营业收入不等于当年净回款。",
    )
    note(
        a,
        i + 2,
        "联想财年截止次年 3 月，用历史一季度比例换算为自然年。港股未在此表合并机构预测的毛利与资本开支。",
    )


def return_sheet(b, known, src, annual):
    s = make(
        b,
        "超额回报",
        "11   如果增量资本不再永久赚超额回报",
        "与「高速延续」同一收入路径。存量业务按 2028 年保持不变；新扩张各批次在蓝字年数后仍赚资本成本，但不再有超额。",
        [14, 10, 14, 13, 13, 13, 13, 13, 12, 12, 12, 13, 12],
        [
            "公司",
            "再增长\n年数",
            "2029 起投入\n总现值（亿）",
            "原假设\n增量回报",
            "覆盖所需\n永久增量回报",
            "无扩张\n每股",
            "永久优势\n每股",
            "各批超额\n至少几年",
            "试算超额\n年数",
            "限期优势\n每股",
            "比较价",
            "试算余缺\n每股",
            "折现率",
        ],
        EXT,
    )
    gate = "'高速延续'!"
    p = "'经营假设'!"
    for start, first, t in [(5, 5, "688256.SH"), (16, 17, "688195.SH")]:
        j = next(j for j, x in enumerate(src, 5) if x["ticker"] == t)
        x = src[j - 5]
        ref = annual[t, 2028]
        r = 6 + (j - 5) * 7
        level = f(ref, "unit_roc")
        size = f(x, "units", U)
        price = f(x, "price")
        val0 = known["高速延续", f"J{first}"]
        pv = 0
        for z in range(1, 11):
            i = start + z - 1
            now = first + z
            pv += known["高速延续", f"F{now}"] / 1.1 ** (1 + z)
            stop = known["高速延续", f"J{now}"]
            need = 0.1 * (1 + (price - val0) * size / pv)
            years = (
                ceil(log((stop - val0) / (stop - price)) / log(1.10))
                if stop > price
                else None
            )
            horizon = years if years else 10
            year_limit = f'IF(ISNUMBER(G{i}),IF(K{i}<=F{i},0,IF(G{i}>K{i},ROUNDUP(LN((G{i}-F{i})/(G{i}-K{i}))/LN(1+M{i}),0),"")),"")'
            formula_line(
                s,
                i,
                [
                    x["name"],
                    z,
                    (
                        f"{gate}F{now}/(1+M{i})^{1 + z}"
                        + (f"+C{i - 1}" if z > 1 else ""),
                        pv,
                    ),
                    (f"IF(ISNUMBER('逐年现金'!R{r}),'逐年现金'!R{r},\"\")", level),
                    (
                        f'IF(AND(C{i}>0,ISNUMBER(F{i})),M{i}*(1+(K{i}-F{i})*{p}L{j}*{p}M{j}/C{i}),"")',
                        need,
                    ),
                    (f'IF(ISNUMBER({gate}J{first}),{gate}J{first},"")', val0),
                    (f'IF(ISNUMBER({gate}J{now}),{gate}J{now},"")', stop),
                    (year_limit, years),
                    horizon,
                    (
                        f'IF(ISNUMBER(G{i}),F{i}+(G{i}-F{i})*(1-(1+M{i})^(-I{i})),"")',
                        val0 + (stop - val0) * (1 - 1.10 ** (-horizon)),
                    ),
                    (f"{p}B{j}", price),
                    (
                        f'IF(ISNUMBER(J{i}),J{i}-K{i},"")',
                        val0 + (stop - val0) * (1 - 1.10 ** (-horizon)) - price,
                    ),
                    (f"{p}C{j}", 0.1),
                ],
                known,
                nums=(3, 6, 7, 10, 11, 12),
                pct=(4, 5, 13),
                adjust=(9,),
            )
    for cell in ("I5:I14", "I16:I25"):
        v = DataValidation(
            type="whole",
            operator="between",
            formula1=0,
            formula2=1000,
            showErrorMessage=True,
        )
        s.add_data_validation(v)
        v.add(cell)
    red(s, "L5:L25")
    note(
        s,
        27,
        "D、E：先假定新增回报能长期维持。若 E 大于 D，即使永久不衰减也不够；若 E 小于 D，仍要看这种回报能赚几年。",
    )
    note(
        s,
        28,
        "H：把每批新增资本在头 L 年赚的超额折现，L 取刚好覆盖比较价的整年。H 为空表示无有限解或不适用；0 表示无扩张也足够。",
    )
    note(
        s,
        29,
        "I：可自选优势期测试。默认用首次计算的 H；若当时无有限解，示例用 10 年。改动经营假设后 H 会跟着变，I 保留用户选择。",
    )
    note(
        s,
        30,
        "B 是收入高速增长年数；H 和 I 是每一批新增投入保持超额回报的年数。两者不能相加。不是公司披露的投入资本回报率。",
    )


def funding_sheet(b, known, src, annual):
    s = make(
        b,
        "现金临界",
        "12   收入多快、毛利多高，才能让经营利润支付当年新增投入？",
        "改「经营假设」D/E/I/J 看两类阈值。G 列固定利润率求可自给的增速；J 列固定收入求最低利润率。两者独立。",
        [15, 12, 12, 12, 12, 12, 15, 14, 12, 15, 13, 12, 12, 14, 13],
        [
            "公司",
            "扩产起点\n收入",
            "起点下\n当年净现金",
            "超起点每元\n净占用",
            "28 增长",
            "28 净现金",
            "可自给的\n最高增速",
            "28 毛利率或\n核心经营率",
            "盈亏平衡\n利润率¹",
            "现金持平所需\n最低利润率",
            "利润率余量",
            "净现金\n/ 收入",
            "再延收 30 天\n净现金",
            "28 净现金\n/ 增量投入²",
            "只改投入需\n减少（亿）",
        ],
        EXT,
    )
    rows = {r["ticker"]: r for r in cut("joint/funding")}
    for i, x in enumerate(src, 5):
        c = x["ticker"]
        a = annual[c, 2028]
        z = rows[c]
        k = f(a, "k", U)
        gross = x["kind"] == "gross"
        n = 6 + 7 * (i - 5)
        y = "'逐年现金'!"
        cap = "'资本系数'!"
        p = "'经营假设'!"
        tax = f"{p}N{i}"
        var = f"{cap}T{i}" if gross else "0"
        cost = f"{y}F{n}/{y}D{n}"
        prev = f"{y}D{n - 1}"
        unit = f"{y}Q{n}"
        stex = f"{cap}J{i}" if gross else "0"
        nowex = f"(H{i}-{y}H{n}/{y}D{n})"
        h = f(z, "high_water", U)
        sales = f(a, "s", U)
        cash = f(a, "cash", U)
        drag = f(z, "drag")
        old = f(x, "ex")
        required = f(z, "cash_gm") if gross else k / sales / (1 - f(x, "tax"))
        peak_cash = cash + (sales - h) * drag
        crit = f"(I{i}+({y}N{n}/{y}D{n}+{var}*(H{i}-I{i}))/(1-{tax}+{var}))"
        formula_line(
            s,
            i,
            [
                x["name"],
                (f"{y}J{n - 1}", h),
                (
                    f"B{i}*({unit}-D{i}-{p}I{i}/365)-{cap}S{i}*(B{i}-{prev})-{cap}T{i}*(B{i}*{cost}-{y}F{n - 1})",
                    peak_cash,
                ),
                (f"{unit}-(H{i}-{stex}-MAX(0,H{i}-{stex})*{tax})", drag),
                (f"{y}C{n}", f(a, "g")),
                (f"{y}O{n}", cash),
                (
                    f'IF(AND(C{i}>=0,D{i}>0),(B{i}+C{i}/D{i})/{prev}-1,"")',
                    f(z, "max_g"),
                ),
                (f"{y}E{n}", f(a, "m")),
                (nowex, old),
                (
                    f'IF(1-{tax}+{var}>0,IF(AND({crit}>=I{i},{crit}<=1),{crit},""),"")',
                    required,
                ),
                (f'IF(ISNUMBER(J{i}),H{i}-J{i},"")', f(a, "m") - required),
                (f"F{i}/{y}D{n}", cash / sales),
                (f"F{i}-{y}D{n}*30/365", cash - sales * 30 / 365),
                (f'IF({y}N{n}>0,F{i}/{y}N{n},"")', cash / k),
                (f"MAX(0,-F{i})", max(0, -cash)),
            ],
            known,
            pct=(4, 5, 7, 8, 9, 10, 11, 12, 14),
            nums=(2, 3, 6, 13, 15),
        )
    for area in ("F5:F12", "K5:N12"):
        red(s, area)
    note(
        s,
        14,
        "B 是前期最高收入和季度运行规模的较高者。假设收入在这个起点再增长，D 是每多卖一元需要的新增投入减去相应税后利润。",
    )
    note(
        s,
        15,
        "G：当起点现金为负或 D≤0 时留空。G 是维持当年净现金非负的转折点，不是订单上限，也没用公司存量现金垫付。",
    )
    note(
        s,
        16,
        "¹ I 是让核心经营利润等于零的毛利率，港股此列为零。J 计入正利润的税及随成本变动的库存占用，只列非亏损区内的有效解。",
    )
    note(
        s,
        17,
        "² N 为负时，绝对值表示若收入利润不变，至少要少占用多少比例的新增资本才可打平；O 是该差额金额。M 只算 2028 再多压 30 天。",
    )
    note(
        s,
        18,
        "只看当年收支平衡，不保证年内无需垫款。A 股和小米为人民币亿元，联想为亿美元。",
    )


if __name__ == "__main__":
    build()
