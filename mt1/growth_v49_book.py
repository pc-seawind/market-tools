"""八股研究 V4.3–4.10：打包数值口径与来源，不对外复制 PDF、网页正文或凭据。"""

import csv
import gzip
import json
import re
import shutil
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as col
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import CellIsRule

HERE = Path(__file__).resolve().parents[1] / "docs"
PATH = HERE / "growth-v43"
DIRS = (
    "run",
    "check",
    "ramp",
    "divisions",
    "forecast",
    "hknew",
    "distribution",
    "rebase",
)
U = 10**8
NAVY = "102B42"
TEAL = "08645D"
WHITE = "FFFFFF"
INK = "132E45"
BLUE = "0057CC"
PALE = "E8F4FD"
PCT = "0.00%;[Red](0.00%);0.00%"
AMT = "#,##0.00;[Red](#,##0.00);0.00"
CASES = {"01810.HK": "issuer_dec_same", "00992.HK": "issuer_sep_sep"}
GUIDE = {
    "603986.SH": "存储售价回落后，成本与高毛利能否同步调整？",
    "001309.SZ": "库存周转和跌价；年末样本未取到两年预测。",
    "688195.SH": "验收增速与固定资产、存货增长谁更快？",
    "301511.SZ": "区分铜价传递和加工费；核吨利及在制品。",
    "601138.SH": "增长需垫资；盯应收、合同负债和采购账期。",
    "688256.SH": "核验收和回款。股权激励目标不是已签订单。",
    "01810.HK": "汽车及创新分部能否抵消费用与手机毛利压力？",
    "00992.HK": "ISG利润率和资金占用；留意权证与转股时点。",
}
LABELS = {
    "issuer_dec_same": "原 9 月季毛利率",
    "issuer_dec_old_margin": "上年同期分部毛利率",
    "issuer_dec_pass": "设备提价情景",
    "issuer_sep_sep": "12月同9月 · ISG同9月",
    "issuer_sep_jun": "12月同9月 · ISG同6月",
    "issuer_sep_isg8": "12月同9月 · ISG 8%",
    "issuer_sep_pass": "12月同9月 · PC提价",
    "issuer_jun_sep": "12月同6月 · ISG同9月",
    "issuer_jun_jun": "12月同6月 · ISG同6月",
    "issuer_jun_isg8": "12月同6月 · ISG 8%",
    "issuer_jun_pass": "12月同6月 · PC提价",
}


def tab(k, parent=PATH):
    with (parent / (k + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def index(k, **where):
    return {a["ticker"]: a for a in tab(k) if all(a[t] == v for t, v in where.items())}


def data(row, k, n=1):
    return float(row[k]) / n if row[k] else None


def jsonfile(path):
    return json.loads(path.read_text())


def bundle(root):
    for d in DIRS:
        src = root / d
        node = PATH / d
        node.mkdir(exist_ok=True)
        for p in src.glob("*.csv"):
            (node / p.name).write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
        for name in (
            "published",
            "registration",
            "spec",
            "prior",
            "history",
            "drivers",
        ):
            p = src / (name + ".json")
            if p.exists():
                shutil.copyfile(p, node / p.name)
    for place in ("public", "evidence"):
        folder = PATH / place
        folder.mkdir(exist_ok=True)
        for key in ["registered", "closed", "oversize", "gross-plan"]:
            p = root / place / (key + ".json")
            if p.exists():
                shutil.copyfile(p, folder / p.name)
        requests = [
            json.loads(s)
            for s in (root / place / "requests.jsonl").read_text().splitlines()
        ]
        fields = ["key", "at", "started", "ok", "rc", "status", "url"]
        with (folder / "requests.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as fp:
            w = csv.DictWriter(fp, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            for x in requests:
                w.writerow({k: x[k] for k in fields})
    # 只带可离线回放的数字输入；不复制券商目录、研报文件和券商账户信息。
    for folder, files, name in [
        ("run", [root / "run/inputs.json"], "panel"),
        (
            "distribution",
            sorted((root / "distribution/peers/inputs").glob("*.json")),
            "payload",
        ),
    ]:
        payload = {f.stem: jsonfile(f) for f in files}
        packed = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
        (PATH / folder / (name + ".json.gz")).write_bytes(
            gzip.compress(packed, mtime=0)
        )


def paint(c):
    return PatternFill("solid", fgColor=c)


def line(s, r, txt, bg=TEAL, size=11):
    s.merge_cells(
        start_row=r,
        start_column=1,
        end_row=r,
        end_column=min(9, s.max_column if s.max_column > 1 else 9),
    )
    c = s.cell(r, 1, txt)
    c.fill = paint(bg)
    c.font = Font(name="微软雅黑", size=size, bold=True, color=WHITE)
    c.alignment = Alignment(vertical="center", indent=1)
    s.row_dimensions[r].height = 29 if size > 13 else 23


def make(b, name, title, subtitle, widths, fields, color=TEAL):
    s = b.create_sheet(name)
    s.sheet_view.showGridLines = False
    s.sheet_view.zoomScale = 85
    s.sheet_properties.pageSetUpPr.fitToPage = True
    s.sheet_properties.tabColor = color
    s.freeze_panes = "B5"
    s.print_title_rows = "1:4"
    s.page_setup.orientation = "landscape"
    s.page_setup.fitToWidth = 1
    s.page_setup.fitToHeight = 0
    assert len(widths) == len(fields)
    for j, (width, key) in enumerate(zip(widths, fields, strict=True), 1):
        s.column_dimensions[col(j)].width = width
        c = s.cell(4, j, key)
        c.fill = paint(color)
        c.font = Font(name="微软雅黑", bold=True, color=WHITE, size=10)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    s.row_dimensions[4].height = 35
    s.row_dimensions[3].height = 6
    line(s, 1, title, NAVY, 15)
    line(s, 2, subtitle, "3C5667", 10)
    return s


def row(s, i, values, pct=(), nums=(), adjust=(), ht=26):
    s.row_dimensions[i].height = ht
    for k, v in enumerate(values, 1):
        c = s.cell(i, k, v)
        c.font = Font(
            name="微软雅黑",
            size=10,
            color=BLUE if k in adjust else TEAL if k == 1 else INK,
            bold=k == 1 or k in adjust,
        )
        c.fill = paint(PALE if k in adjust else ("EEF5F4" if i % 2 else WHITE))
        if k in pct:
            c.number_format = PCT
        if k in nums:
            c.number_format = AMT
        c.alignment = Alignment(
            vertical="center",
            horizontal="right"
            if k in pct or k in nums
            else "left"
            if k == 1
            else "center",
            wrap_text=True,
        )


def note(s, k, text):
    s.merge_cells(
        start_row=k, start_column=1, end_row=k, end_column=min(s.max_column, 9)
    )
    c = s.cell(k, 1, text)
    c.font = Font(name="微软雅黑", size=10, color=NAVY)
    c.fill = paint("F1F5F9")
    c.alignment = Alignment(vertical="center", indent=1, wrap_text=True)
    s.row_dimensions[k].height = 31


def validate(s, ran, minv, maxv):
    v = DataValidation(
        type="decimal",
        operator="between",
        formula1=str(minv),
        formula2=str(maxv),
        showErrorMessage=True,
    )
    v.errorTitle = "请检查输入单位"
    v.error = f"请在 {minv} 和 {maxv} 之间输入数值。"
    s.add_data_validation(v)
    v.add(ran)


def red(s, r):
    s.conditional_formatting.add(
        r, CellIsRule(operator="lessThan", formula=["0"], fill=paint("FCE9DF"))
    )


def hyperlink(c, url):
    c.hyperlink = url
    c.font = Font(name="微软雅黑", color=BLUE, underline="single", size=10)


def emit(b, known, out):
    # openpyxl 不计算公式。数值由同一数据底稿独立提供，Excel 修改后自动刷新。
    b.calculation.fullCalcOnLoad = True
    stream = BytesIO()
    b.save(stream)
    with ZipFile(stream) as z, ZipFile(out, "w", compression=ZIP_DEFLATED) as dst:
        for entry in z.infolist():
            content = z.read(entry)
            m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", entry.filename)
            if m:
                name = b.sheetnames[int(m[1]) - 1]

                def sub(g, name=name):
                    v = known[name, g[2]]
                    return g[1] + ("%.15g" % v if v is not None else "") + g[3]

                content = re.sub(
                    r'(<c r="([A-Z]+[0-9]+)"[^>]*><f>[^<]+</f><v>)()(?=</v>)',
                    sub,
                    content.decode(),
                ).encode()
            dst.writestr(entry, content)


def solve_book(i, pv, helper, fx, rate, price, exchange, sh, br, n, cash):
    # 单调正根，二分过程仅在 Excel 内。不依赖宏、外部链接或循环引用。
    k = 2 + (i - 5) * 43
    helper[f"A{k - 1}"] = str(i)
    for j, (key, value) in enumerate(
        zip("BCDEFGHI", [price, exchange, sh, br, n, cash, 0.10, 0.20])
    ):
        fx(helper, col(j + 1) + str(k - 1), f"'回报门槛'!{key}{i}", value)
    a, b, c, d, e, f, w, r = [f"{col(j + 1)}{k - 1}" for j in range(8)]
    fx(
        helper,
        f"I{k - 1}",
        f"({a}*{b}*{c}-{d})*(1+{w})-{f}",
        (price * exchange * sh - br) * 1.1 - cash,
    )
    need = (price * exchange * sh - br) * 1.1 - cash
    lower = 0
    upper = 64
    for z in range(k, k + 41):
        if z == k:
            helper[f"A{z}"] = 0
            helper[f"B{z}"] = 64
        else:
            fx(helper, f"A{z}", f"IF(D{z - 1}<0,C{z - 1},A{z - 1})", lower)
            fx(helper, f"B{z}", f"IF(D{z - 1}>=0,C{z - 1},B{z - 1})", upper)
        mid = (upper + lower) / 2
        v = n / 0.1 + n * mid * 5 * sum(((1 + mid) / 1.1) ** j for j in range(5)) - need
        fx(helper, f"C{z}", f"(A{z}+B{z})/2", mid)
        fac = "+".join(f"((1+C{z})/(1+{w}))^{j}" for j in range(5))
        fx(helper, f"D{z}", f"{e}/{w}+{e}*C{z}*(1/{w}-1/{r})*({fac})-I{k - 1}", v)
        if v >= 0:
            upper = mid
        else:
            lower = mid
    fx(
        pv,
        f"P{i}",
        f"""IF(F{i}<=0,"",IF(F{i}/H{i}>='反解过程'!I{k - 1},0,IF(OR(I{i}<=H{i},'反解过程'!B{k + 40}=64),"",'反解过程'!C{k + 40})))""",
        rate,
    )


def durability(b, base, fx, points):
    s = make(
        b,
        "毛利底线",
        "如果 2028 年起收入不再增长，需要保住多少毛利？",
        "按 2027 年试算的费用、销售及现金。假设 2028 起零净再投资；毛利变化是单位成本变化，不是销量变化。",
        [16, 15, 13, 14, 15, 14, 16, 15, 16, 14, 15, 15, 14],
        [
            "公司",
            "27年收入",
            "资本成本",
            "27年现金",
            "非成本费用¹",
            "持续净利要求²",
            "持续核心要求",
            "所需毛利率",
            "27年试算毛利率",
            "试算减所需",
            "23–25中位",
            "中位对应每股",
            "比较价",
        ],
    )
    old = index("rebase/steady", case="history", w="0.1")
    for i, (t, v) in enumerate(((c, r) for c, r in base.items() if c in points), 5):
        p = points[t]
        z = old[t]
        g = data(p, "margin")
        target = data(z, "required_margin")
        row(
            s,
            i,
            [
                v["name"],
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                data(z, "margin"),
                None,
                data(v, "price"),
            ],
            pct=[3, 8, 9, 10, 11],
            nums=[2, 4, 5, 6, 7, 12, 13],
        )
        tax = f"'回款实验'!F{i}"
        eq = f"'回报门槛'!D{i}"
        bridge = f"'回报门槛'!E{i}"
        net = data(z, "required_net", U)
        for k, formula, value in [
            ("B", f"'增长输入'!D{i}", data(z, "sales", U)),
            ("C", f"'回报门槛'!H{i}", 0.1),
            ("D", f"'回款实验'!K{i}", data(z, "cash", U)),
            (
                "E",
                f"'增长输入'!G{i}*B{i}+'增长输入'!H{i}*'增长输入'!I{i}",
                data(z, "costs", U),
            ),
            ("F", f"C{i}*((M{i}*{eq}-{bridge})*(1+C{i})-D{i})", net),
            (
                "G",
                f"IF(F{i}>0,F{i}/(1-{tax}),F{i})",
                net / (1 - data(v, "tax")) if net > 0 else net,
            ),
            ("H", f"(G{i}+E{i})/B{i}", target),
            ("I", f"'增长输入'!E{i}+'回款实验'!G{i}", g),
            ("J", f"I{i}-H{i}", g - target),
            (
                "L",
                f"({bridge}+(D{i}+((K{i}*B{i}-E{i})-MAX(0,K{i}*B{i}-E{i})*{tax})/C{i})/(1+C{i}))/{eq}",
                data(z, "per_share"),
            ),
        ]:
            fx(s, k + str(i), formula, value)
    red(s, "J5:J10")
    note(
        s,
        12,
        "¹ 非成本费用为收入扣销售成本、再扣核心利润后的余额。² 为 2028 年起每年的税后经营利润需求，不是归母净利。",
    )
    note(
        s,
        13,
        "所需毛利率大于 100% 代表这组静态规模不成立；负现值只是负经营利润持续的机械结果。未另加可出售投资或资产回收。",
    )
    t = make(
        b,
        "增长分歧",
        "增长的锚  /  交付、收入基数与同比不能互换",
        "原始快照。销售金额为亿元。同行误差复演保持同一公司年内的关联；比例仅描述这组样本，不能作为未来概率。",
        [15, 14, 14, 14, 14, 14, 14, 14, 14, 14, 14, 14, 14, 14, 14, 16],
        [
            "公司",
            "V4.1 增长",
            "输入增长",
            "报告次年收入",
            "重置后收入",
            "同行公司年",
            "增长均值",
            "P10",
            "P90",
            "收入均值",
            "现金均值",
            "现金为正次数",
            "量价法核心",
            "量价法 C",
            "替换毛利核心",
            "替换后 C",
        ],
    )
    stats = index("rebase/oos", year="2026")
    mean_case = index("rebase/estimates", method="replay")
    for i, (c, p) in enumerate(((c, points[c]) for c in base if c in points), 5):
        d = stats[c]
        a = mean_case[c]
        row(
            t,
            i,
            [
                base[c]["name"],
                data(d, "v41") / data(p, "s0") - 1,
                data(p, "g"),
                data(d, "level", U) if int(d["reports"]) else None,
                data(p, "sales", U),
                int(d["draws"]),
                data(d, "g_mean"),
                data(d, "g_p10"),
                data(d, "g_p90"),
                data(d, "sales_mean", U),
                data(a, "cash", U),
                int(a["positive"]),
                data(p, "as_is_core", U),
                data(p, "as_is_cash", U),
                data(p, "core", U),
                data(p, "cash", U),
            ],
            pct=[2, 3, 7, 8, 9],
            nums=[4, 5, 10, 11, 13, 14, 15, 16],
        )
    note(
        t,
        12,
        "德明利未命中报告；首页采用库存逐月滚动，同行复演改用前三季度毛利为起点。仅 4 个公司年，不能将均值视为可靠估计。",
    )
    note(
        t,
        13,
        "P10–P90 是相邻秩。历史 73 个同行公司年实际增速落入该带的比例仅 50.7%，该带不能称为 80% 置信区间。",
    )
    note(
        t,
        14,
        "同行收入均值包含基数与增长的交互；不等于把基数均值乘增长均值。M–P 按重置后的同一收入对照，不是同行均值。",
    )


def book():
    b = Workbook()
    b.remove(b.active)
    base = {v["ticker"]: v for v in tab("growth-v40/bridges", HERE)}
    table = index("distribution/calibration", origin="2026")
    cap = index("distribution/price_bridge", mode="raw", w="0.1", roic="0.2")
    cap.update(index("rebase/requirements", mode="rebased", w="0.1", roic="0.2"))
    points = index("rebase/paths", method="rebased")
    with gzip.open(PATH / "distribution/payload.json.gz") as gz:
        facts = json.load(gz)
    margin = index("distribution/margin_bridge", mechanism="raw")
    matched = index("distribution/gross", origin="2026")
    hk = {v["case"]: v for v in tab("hknew/hk")}
    known = {}

    def fx(s, coord, formula, value):
        known[s.title, coord] = value
        s[coord].value = "=" + formula

    main = make(
        b,
        "八股总览",
        "增长能留下多少钱？  /  八只持股   2027E",
        "12/29 收盘作比较，经营用自然年。金额单位：亿元，联想为亿美元。蓝字可在后 3 页改；静态证据页不随试算变。",
        [15, 14, 14, 14, 14, 15, 13, 14, 15, 44],
        [
            "公司",
            "26年收入桥",
            "27年收入",
            "预计增速",
            "核心经营利润",
            "经营现金代理 C",
            "追加30天后 C",
            "12/29股价",
            "后五年所需增速¹",
            "最需要核实的经营事实",
        ],
    )
    inp = make(
        b,
        "增长输入",
        "可调  /  从当年基数到明年收入、利润和现金",
        "金额单位：亿元，联想为亿美元。E：A 股填毛利率，港股直接填核心经营利润率。数据为蓝字的列可直接编辑。",
        [16, 15, 13, 14, 14, 16, 14, 14, 15, 15, 12, 15, 14, 13, 14, 14],
        [
            "公司",
            "26年收入桥",
            "27年增速",
            "27年收入",
            "毛利率 / 港股核心率",
            "Q3收入×4¹",
            "变动费用率",
            "固定费用",
            "扩产倍率",
            "核心利润",
            "经营税率",
            "经营税后",
            "净投入",
            "额外占款",
            "现金 C",
            "核心同比²",
        ],
    )
    op = make(
        b,
        "回款实验",
        "01    调整毛利与回款，观察现金是否先转负",
        "蓝字可改。固定收入、费用、扩产及原周转。毛利变化按期间成本付现，延收天数单独占用资金。",
        [16, 14, 15, 14, 14, 15, 14, 16, 15, 14, 14, 15, 15],
        [
            "公司",
            "收入",
            "基准核心",
            "基准经营税后",
            "基准 C",
            "经营税率",
            "毛利变动\n如 -2%",
            "额外延收\n天",
            "新核心",
            "新税后",
            "新 C",
            "再慢30天 C",
            "新增可延天数",
        ],
    )
    pv = make(
        b,
        "回报门槛",
        "02    反推利润要增长多少，才能解释价格？",
        "蓝字可改。2027 经营结果来自上一页。默认试算增长设 10%；P 列随经营、W 和 R 反解，不依赖 J 列试算值。",
        [16, 13, 14, 13, 13, 13, 14, 14, 14, 14, 14, 14, 14, 16, 14, 15],
        [
            "公司",
            "比较价",
            "财务币/报价币",
            "股本 亿股",
            "净桥额",
            "经营税后 N",
            "2027 C",
            "资本成本",
            "增量回报",
            "尝试增长",
            "新增再投资率",
            "27末经营现值",
            "试算每股",
            "相对价格空间",
            "安全边际",
            "所需增速¹",
        ],
    )
    helper = b.create_sheet("反解过程")
    helper.sheet_state = "hidden"
    footprint = make(
        b,
        "资金参数",
        "底稿  /  不同业务的增量占款",
        "A 股非存储：按销售、成本和扩产各自计量。存储与港股另用原月度或分部测算，修改增长时需在增长输入 N 列另填占用差额。",
        [16, 16, 16, 16, 16, 16, 17, 18, 21],
        [
            "公司",
            "净应收",
            "净采购占用",
            "固定资产及在建",
            "年化成本参考",
            "原情景净投入",
            "26核心基准",
            "计算方式",
            "口径",
        ],
    )
    for i, (c, f) in enumerate(base.items(), 5):
        p = cap[c]
        name = f["name"]
        rev, core, n, cash, price, rate = (
            data(p, k, U if k in ["sales", "core", "net", "cash"] else 1)
            for k in ["sales", "core", "net", "cash", "price", "required_g"]
        )
        if c in CASES:
            r = hk[CASES[c]]
            origin = rev / (1 + data(r, "growth"))
        else:
            origin = data(table[c], "base", U)
        row(
            main,
            i,
            [name, None, None, None, None, None, None, price, None, GUIDE[c]],
            [4, 9],
            [2, 3, 5, 6, 7, 8],
            ht=41,
        )
        fx(main, "B" + str(i), f"'增长输入'!B{i}", origin)
        fx(main, "C" + str(i), f"'增长输入'!D{i}", rev)
        fx(main, "D" + str(i), f"'增长输入'!C{i}", rev / origin - 1)
        fx(
            main,
            "I" + str(i),
            f"""IF(ISNUMBER('回报门槛'!P{i}),'回报门槛'!P{i},"")""",
            rate,
        )
        for k, j, v in [
            ("E", "I", core),
            ("F", "K", cash),
            ("G", "L", cash - rev * 30 / 365),
        ]:
            fx(main, k + str(i), f"'回款实验'!{j}{i}", v)
        tax = data(f, "tax")
        u = facts[c]["facts"]
        hkfirm = c in CASES
        capex = not hkfirm and "storage" not in u
        ar = good = fixed = cost = None
        reference = data(f, "run", U) if not hkfirm else None
        var = 0 if hkfirm else data(f, "variable")
        base_exp = 0 if hkfirm else data(f, "fixed", U)
        baseline = data(f, "core26", U) if not hkfirm else None
        gm = core / rev if hkfirm else data(points[c], "margin")
        if capex:
            d = u["details"]
            a = u["assets"]
            ar = (
                d["ar"]
                - a["advance"]
                + (a["recv_bills"] if a["recv_bills"] is not None else 0)
            ) / U
            good = (
                d["stock"]
                - d["ap"]
                + a["prepaid"]
                - (a["pay_bills"] if a["pay_bills"] is not None else 0)
            ) / U
            fixed = (a["ppe"] + a["cip"]) / U
            cost = d["cost"] / U
        row(
            footprint,
            i,
            [
                name,
                ar,
                good,
                fixed,
                cost,
                n - cash,
                baseline,
                "随量变化" if capex else "固定原测算",
                "经营三类" if capex else "分部" if hkfirm else "月度库存",
            ],
            nums=range(2, 8),
        )
        row(
            inp,
            i,
            [
                name,
                origin,
                rev / origin - 1,
                None,
                gm,
                reference,
                var,
                base_exp,
                1 if not capex else None,
                None,
                tax,
                None,
                None,
                0,
                None,
                None,
            ],
            pct=[3, 5, 7, 11, 16],
            nums=[2, 4, 6, 8, 9, 10, 12, 13, 14, 15],
            adjust=[2, 3, 5, 14],
        )
        fx(inp, f"D{i}", f"B{i}*(1+C{i})", rev)
        if capex:
            fx(inp, f"I{i}", f"MAX(1,D{i}/F{i})", max(1, rev / reference))
        fx(inp, f"J{i}", f"D{i}*(E{i}-G{i})-H{i}*I{i}", core)
        fx(inp, f"L{i}", f"J{i}-MAX(J{i},0)*K{i}", n)
        invformula = (
            f"'资金参数'!B{i}*(D{i}/F{i}-1)+'资金参数'!C{i}*(D{i}*(1-E{i})/'资金参数'!E{i}-1)+'资金参数'!D{i}*(I{i}-1)"
            if capex
            else f"'资金参数'!F{i}"
        )
        fx(inp, f"M{i}", invformula, n - cash)
        fx(inp, f"O{i}", f"L{i}-M{i}-N{i}", cash)
        if baseline is not None:
            fx(inp, f"P{i}", f"J{i}/'资金参数'!G{i}-1", core / baseline - 1)
        row(
            op,
            i,
            [name, None, None, None, None, tax, 0, 0, None, None, None, None, None],
            [6, 7],
            [2, 3, 4, 5, 8, 9, 10, 11, 12, 13],
            [7, 8],
        )
        for letter, formula, value in [
            ("B", f"'增长输入'!D{i}", rev),
            ("C", f"'增长输入'!J{i}", core),
            ("D", f"'增长输入'!L{i}", n),
            ("E", f"'增长输入'!O{i}", cash),
            ("I", f"C{i}+B{i}*G{i}", core),
            ("J", f"I{i}-MAX(I{i},0)*F{i}", n),
            ("K", f"E{i}+J{i}-D{i}-B{i}*H{i}/365", cash),
            ("L", f"K{i}-B{i}*30/365", cash - rev * 30 / 365),
            ("M", f"K{i}/B{i}*365", cash / rev * 365),
        ]:
            fx(op, letter + str(i), formula, value)
        sh = data(p, "shares", U)
        br = data(p, "bridge", U)
        exchange = data(p, "fx")
        row(
            pv,
            i,
            [
                name,
                price,
                exchange,
                sh,
                br,
                None,
                None,
                0.1,
                0.2,
                0.1,
                None,
                None,
                None,
                None,
                None,
                rate,
            ],
            [8, 9, 10, 11, 14, 15, 16],
            [2, 4, 5, 6, 7, 12, 13],
            [8, 9, 10],
        )
        pv[f"C{i}"].number_format = "0.00000"
        ev = 12.5 * n
        val = (br + (cash + ev) / 1.1) / (sh * exchange)
        factor = "+".join(f"((1+J{i})/(1+H{i}))^{k}" for k in range(5))
        for letter, formula, value in [
            ("F", f"'回款实验'!J{i}", n),
            ("G", f"'回款实验'!K{i}", cash),
            ("K", f"J{i}/I{i}", 0.5),
            (
                "L",
                f'IF(F{i}>0,F{i}/H{i}+F{i}*J{i}*(1/H{i}-1/I{i})*({factor}),"")',
                ev if n > 0 else None,
            ),
            (
                "M",
                f'IF(ISNUMBER(L{i}),(E{i}+(G{i}+L{i})/(1+H{i}))/(D{i}*C{i}),"")',
                val if n > 0 else None,
            ),
            (
                "N",
                f'IF(ISNUMBER(M{i}),M{i}/B{i}-1,"")',
                val / price - 1 if n > 0 else None,
            ),
            (
                "O",
                f'IF(AND(ISNUMBER(M{i}),M{i}>0),1-B{i}/M{i},"")',
                1 - price / val if n > 0 and val > 0 else None,
            ),
        ]:
            fx(pv, letter + str(i), formula, value)
        solve_book(i, pv, helper, fx, rate, price, exchange, sh, br, n, cash)
    note(
        inp,
        14,
        "¹ Q3×4 仅为年化周转和产能起点，并非次年预测。B 是 2026 年估计，C 是相对增长，D=B×(1+C)。E 和 N 可分别改盈利率与附加资金占用。",
    )
    note(
        inp,
        15,
        "² A 股比较口径：2026 前三季实绩加一个第三季的经营利润，改 B 时不重写该历史比较基准。两家港股分部口径不同，留空。",
    )
    note(
        inp,
        16,
        "非存储 A 股采购占用、扩产和固定费随规模变化。存储及港股重算收入和利润但保持原投入金额，可在 N 补差额，避免臆造库存周转。",
    )
    note(
        inp,
        17,
        "此页仅算一次经营变化；回款实验中再加的毛利变化不调整库存。改变一个假设只填一处，避免重复。",
    )
    validate(inp, "B5:B12", 0.000001, 1000000000)
    validate(inp, "C5:C12", -0.999999, 1000)
    validate(inp, "E5:E12", -5, 1)
    for s, neg in [(main, "F5:G12"), (op, "K5:M12"), (pv, "N5:O12")]:
        red(s, neg)
    validate(op, "G5:G12", -1, 1)
    validate(op, "H5:H12", -365, 365)
    validate(pv, "H5:I12", 0.001, 1)
    validate(pv, "J5:J12", 0, 5)
    for i, t in enumerate(
        [
            "¹ 2027 年税后经营利润起，2028–32 连增五年，默认增量回报 20%、资本成本 10%，2033 起不增长。0% 表示持平已覆盖，空白表示无适用解。",
            "A 股：今年前三季加一个三季度，乘以两家研报跨年增长倍率，毛利率按同报告成本。德明利用同行法增长和月度存货成本。",
            "港股按大华继显收入拆分：小米以汽车及创新分部 9 月季毛利率，联想按 3 月财年换算、ISG 取 9 月季。收入增速相对内部 2026 桥。",
            "C＝税后核心利润扣新增资本与周转占用。存储沿用月度资金占用；不等于财报自由现金流。单票结果只用于识别依赖条件。",
            "其他页：年末基数看同行历史兑现；经营对照看单位经济；港股分部看利润率；回测和来源可定位到公司年及披露日期。",
        ],
        14,
    ):
        note(main, i, t)
    note(
        op,
        14,
        "输入 1% 表示毛利率提升 1 个百分点。负的可延天数是要提前收款的等值缺口；并非可以再延收的额度。",
    )
    note(
        op,
        15,
        "不对亏损确认即时税收收益；脚本中的量价联动另算。这里设延收增量在本年付现，不假设 2028 年自动全部释放。",
    )
    note(
        pv,
        14,
        "27 末经营价值＝N/W + N×g×(1/W−1/R)×Σ[(1+g)/(1+W)]^j，j=0…4。首笔投入在 2027 年末，第一次新增利润在 2028 年。",
    )
    note(
        pv,
        15,
        "W=资本成本，R=增量资本回报，g=试算增长。若 R=W，新投项目的增长不创造额外价值；若 g>R，新增投入超过当期 N。",
    )
    note(
        pv,
        16,
        "¹ P 列反解会联动。无正起始利润、R≤W 且需增长或试算上限 6400% 仍不够则留空。手填 J=P 的正根可核对；试算价不是目标价。",
    )
    note(
        pv,
        17,
        "小米仅加现金资源中尚未计入部分，联想按权证及 2028 转股条件，均非可立即回收金额；达不到行权条件时改看港股分部表。",
    )
    durability(b, base, fx, points)
    comparison(b, base, table, margin, matched)
    hongkong(b, base, hk)
    history(b, base, fx)
    links(b, base)
    b.active = 0
    emit(b, known, PATH / "growth-8.xlsx")


def comparison(b, base, table, margin, matched):
    a = make(
        b,
        "年末基数",
        "03    原报告基数与同行误差  /  非首页的重置基数",
        "只对 A 股同行按历史公司年等权。大于零比例及分位是样本频率，不是独立概率。空白代表空样本。",
        [15, 14, 14, 14, 13, 14, 14, 14, 14, 13, 14, 14, 13, 13, 13, 14, 14, 14],
        [
            "公司",
            "前三季",
            "26年桥¹",
            "隐含四季度",
            "27年输入",
            "输入同比",
            "同行数",
            "公司年",
            "Q4校正均值",
            "26E均值",
            "27E均值",
            "平均同比",
            "均值之比−1",
            "同比 P10",
            "同比中位",
            "同比 P90",
            "样本正增长",
            "去一最低 27E",
        ],
    )
    u = make(
        b,
        "经营对照",
        "04    研报原收入条件  /  量价与毛利是否相容？",
        "口径一：沿经营单价与成本反推交付。口径二：同收入改按研报毛利，固定量和资本；无配对研报则以 9 月累计毛利作压力。",
        [15, 14, 14, 14, 14, 14, 13, 13, 14, 14, 14, 14, 14, 14, 14, 14],
        [
            "公司",
            "同收入",
            "毛利率①",
            "核心①",
            "现金①",
            "毛利率②",
            "差额 ②−①",
            "核心②",
            "现金②\n周转不动",
            "现金②\n周转联动",
            "研报配对数",
            "误差样本数",
            "校正均值收入",
            "均值毛利率",
            "平均毛利额",
            "毛利协同项",
        ],
    )
    for i, c in enumerate((v for v in base if v in table), 5):
        name = base[c]["name"]
        r = table[c]
        row(
            a,
            i,
            [
                name,
                data(r, "nine", U),
                data(r, "s0", U),
                (data(r, "s0") - data(r, "nine")) / U,
                data(r, "s1", U),
                data(r, "raw_growth"),
                int(r["donors"]),
                int(r["matched"]),
                data(r, "q4_mean", U),
                data(r, "base_mean", U),
                data(r, "next_mean", U),
                data(r, "growth_mean"),
                data(r, "ratio_growth"),
                data(r, "growth_low"),
                data(r, "growth_mid"),
                data(r, "growth_high"),
                data(r, "positive_growth"),
                data(r, "min_next", U),
            ],
            [6, 12, 13, 14, 15, 16, 17],
            [2, 3, 4, 5, 9, 10, 11, 18],
        )
        d = margin[c]
        m = matched[c]
        row(
            u,
            i,
            [
                name,
                data(d, "sales", U),
                data(d, "old_margin"),
                data(d, "old_core", U),
                data(d, "old_cash", U),
                data(d, "margin"),
                data(d, "margin") - data(d, "old_margin"),
                data(d, "core", U),
                data(d, "fixed_wc", U),
                data(d, "flex_wc", U),
                int(m["cost_n"]),
                int(m["matched"]),
                data(m, "expected", U),
                data(m, "gross"),
                data(m, "calibrated", U),
                data(m, "cross_term", U),
            ],
            [3, 6, 7, 14],
            [2, 4, 5, 8, 9, 13, 15, 16, 10],
        )
    note(
        a,
        12,
        "¹ 研报两年平均金额（不是同比平均）；德明利按前三季加第三季。以同行次年实际/预测与当年四季度实际/预测成对修正。",
    )
    note(
        a,
        13,
        "“去一最低”分别去掉一家或一个历史年份，观察均值稳定性。它不是最悲观情景。校正能否提升预测力，见“滚动检验”。",
    )
    note(
        u,
        12,
        "存储周转由月度售价、数量和成本决定；直接改毛利不代表已知库存与留存现金，故两家不另填周转联动值。",
    )
    note(
        u,
        13,
        "协同项＝路径平均毛利额−平均收入×平均毛利率。若毛利和收入同时偏离，拆开预测后相乘会遗漏这一项。",
    )
    note(
        u,
        14,
        "研报只取收入及营业成本；核心、现金、资金占用与成本传导均为独立测算，不是分析师公布的盈利预测。",
    )
    red(u, "G5:G10")
    red(u, "I5:J10")


def hongkong(b, base, hk):
    h = make(
        b,
        "港股分部",
        "05    给定同样的收入，反推业务量与分部利润率",
        "小米 2027 自然年；联想按 3 月年结换算。现金与核心单位分别为人民币亿元、亿美元。零增长每股用港元。",
        [14, 23, 13, 13, 14, 14, 15, 13, 13, 13, 13, 13, 14, 14, 14],
        [
            "公司",
            "假设",
            "2027收入",
            "收入增长¹",
            "交付 万辆",
            "机会池转化",
            "设备提价",
            "分部利润率²",
            "核心",
            "现金 C",
            "延收30天 C",
            "零增长每股",
            "比较价",
            "覆盖所需利润率²",
            "额外天数",
        ],
    )
    q = {
        e["case"]: e
        for e in tab("hknew/hkvalue")
        if e["w"] == "0.1" and e["claim"] in ("reported", "issue28")
    }
    a = {e["case"]: e for e in tab("hknew/anchors")}
    for i, (key, r) in enumerate(hk.items(), 5):
        c = r["ticker"]
        cap = q[key]
        ref = a[key]
        row(
            h,
            i,
            [
                base[c]["name"],
                LABELS[key],
                data(r, "sales", U),
                data(r, "growth"),
                data(ref, "auto", 10**4),
                data(ref, "conversion"),
                data(r, "device_price"),
                data(r, "engine_margin"),
                data(r, "core", U),
                data(r, "cash", U),
                data(r, "delay30", U),
                data(cap, "value"),
                data(cap, "price"),
                data(cap, "driver_threshold"),
                data(cap, "extra_days"),
            ],
            [4, 6, 7, 8, 14],
            [3, 5, 9, 10, 11, 12, 13, 15],
            ht=34,
        )
    note(
        h,
        17,
        "¹ 与内部 2026 桥比较。小米不用手机数量倒推整组利润；联想收入按两份 3 月财年预测拆分，12 月季度量以 9 月或 6 月为条件。",
    )
    note(
        h,
        18,
        "² 小米是汽车、AI 等分部毛利率，联想是 ISG 经营利润率。最后两列是从 10% 资本成本、零增长倒算的覆盖条件，不是目标。",
    )
    note(
        h,
        19,
        "联想转股只作条件。额外天数是价格能容纳的额外资金占用；负值表示要回收多少等值天数才盖得住。",
    )
    red(h, "J5:K15")
    red(h, "O5:O15")


def history(b, base, fx):
    s = make(
        b,
        "滚动检验",
        "06    研究回看：次年收入究竟误差多大？",
        "2020–24 年末站位，比较次年收入。历史回看非事前推荐。公司年等权，同一家公司多年的误差并不独立。",
        [18, 14, 14, 14, 15, 14, 15, 15, 15, 15, 15, 16, 14, 14, 14, 16, 16],
        [
            "样本",
            "财年站位",
            "预测年",
            "当年实际",
            "次年实际",
            "对比法 V4.1",
            "研报均值",
            "同比实绩",
            "V4.1绝对误差",
            "研报绝对误差",
            "同行校正绝对误差",
            "披露日",
            "双年研报数",
            "误差参照数",
            "口径事件日",
            "重置基数后的金额",
            "重置后绝对误差",
        ],
    )
    records = [x for x in tab("distribution/calibration") if x["actual"]]
    for i, r in enumerate(
        sorted(records, key=lambda z: (z["held"] != "True", z["ticker"], z["origin"])),
        5,
    ):
        c = r["ticker"]
        t = int(r["origin"])
        row(
            s,
            i,
            [
                base[c]["name"] if c in base else c,
                t,
                t + 1,
                data(r, "actual_base", U),
                data(r, "actual", U),
                data(r, "v41", U),
                data(r, "broker", U),
                data(r, "actual_growth"),
                None,
                None,
                None,
                r["actual_at"],
                int(r["used"]),
                int(r["matched"]),
                r["scope"],
                data(r, "rebased", U),
                None,
            ],
            [8, 9, 10, 11, 17],
            [4, 5, 6, 7, 16],
        )
        fx(
            s,
            "I" + str(i),
            f"ABS(F{i}/E{i}-1)",
            abs(data(r, "v41") / data(r, "actual") - 1),
        )
        if r["broker"]:
            fx(
                s,
                "Q" + str(i),
                f"ABS(P{i}/E{i}-1)",
                abs(data(r, "rebased") / data(r, "actual") - 1),
            )
            fx(
                s,
                "J" + str(i),
                f"ABS(G{i}/E{i}-1)",
                abs(data(r, "broker") / data(r, "actual") - 1),
            )
        if r["next_mean"]:
            s.cell(i, 11).value = abs(data(r, "next_mean") / data(r, "actual") - 1)
    s.auto_filter.ref = f"A4:Q{len(records) + 4}"
    m = make(
        b,
        "误差汇总",
        "07    在完全相同的公司年比较误差",
        "金额误差用 MAPE 与中位数；毛利额误差按真实收入归一化，毛利率误差按百分点。去一敏感性不是置信区间。",
        [15, 15, 14, 17, 22, 11, 12, 14, 14, 14, 14, 15, 14],
        [
            "样本",
            "报告命中",
            "范围",
            "指标",
            "模型",
            "公司年",
            "公司",
            "平均绝对",
            "中位绝对",
            "有符号均值",
            "相对基线差",
            "去一最小差",
            "去一最大差",
        ],
    )
    methods = {
        "base": "当年9M+Q3",
        "v41": "V4.1",
        "broker": "研报原值",
        "newbase": "只换当年基数",
        "rebased": "只换增长倍数",
        "next_mean": "同行偏差均值",
        "next_median": "同行偏差中位",
        "history": "V4.1×原毛利率",
        "replace": "只换收入",
        "direct": "研报收入及成本",
        "calibrated": "同业联合偏差",
        "nine": "9M毛利率不变",
        "graw": "研报毛利率",
        "gross": "毛利误差校正",
        "median_gm": "毛利校正中位",
    }
    n = 4
    for target in ("accuracy", "gross_score"):
        for r in tab("distribution/" + target):
            rev = target == "accuracy"
            if rev and (r["section"] != "all" or r["sample"] == "same"):
                continue
            if not rev and r["kind"] == "CFO-capex":
                continue
            n += 1
            sell = r["source"] == "covered" if rev else r["covered"] == "True"
            label = (
                "收入金额"
                if rev
                else "毛利额/收入"
                if r["kind"] == "gross-profit"
                else "毛利率"
            )
            model = r["model"] if rev else r["method"]
            row(
                m,
                n,
                [
                    "持股回看" if r["held"] == "True" else "非持有同行",
                    "有报告" if sell else "无配对",
                    "全部" if r["sample"] == "all" else "有可比误差",
                    label,
                    methods[model]
                    if sell or model not in ("direct", "replace", "graw")
                    else "无报告基线",
                    int(r["n"]),
                    int(r["issuers"]),
                    data(r, "mape" if rev else "mae"),
                    data(r, "medape" if rev else "medae"),
                    data(r, "bias"),
                    data(r, "delta"),
                    data(r, "drop_min"),
                    data(r, "drop_max"),
                ],
                range(8, 14),
            )
    m.auto_filter.ref = f"A4:M{n}"


def links(b, base):
    s = make(
        b,
        "数据索引",
        "08    年末公开预测  /  表内金额按报告本币亿",
        "原始页行按 pdftotext -layout 物理页与行标记，部分跨行见源表。没有匹配的成本不推断为零。点击蓝色文字访问原表。",
        [16, 17, 13, 13, 16, 14, 14, 14, 14, 15, 15, 20, 15],
        [
            "公司",
            "发布日期",
            "起始年",
            "次年",
            "机构",
            "当期收入",
            "次年收入",
            "当期成本",
            "次年成本",
            "收入页 / 行",
            "成本页 / 行",
            "样本",
            "报告原文",
        ],
    )
    evidence = tab("forecast/reports") + tab("distribution/peer-reports")
    costs = {x["key"]: x for x in tab("cost-pairs")}
    n = 4
    for r in sorted(
        evidence,
        key=lambda x: (
            x["ticker"] not in base,
            -int(x["origin"]),
            x["ticker"],
            x["date"],
        ),
    ):
        n += 1
        key = r["key"]
        c = r["ticker"]
        a = costs.get(key)
        row(
            s,
            n,
            [
                base[c]["name"] if c in base else c,
                r["date"],
                int(r["origin"]),
                int(r["origin"]) + 1,
                r["broker"],
                data(r, "current", U),
                data(r, "next", U),
                data(a, "base") * int(a["scale"]) / U if a else None,
                data(a, "next") * int(a["scale"]) / U if a else None,
                r["page"] + " / " + r["line"] if r["page"] else None,
                a["page"] + " / " + a["line"] if a else None,
                "持股" if c in base else "行业对照",
                "查看原表",
            ],
            nums=[6, 7, 8, 9],
        )
        hyperlink(s.cell(n, 13), r["url"])
    for c, ref in jsonfile(PATH / "notes-hk.json").items():
        n += 1
        t = 2026 if c == "01810.HK" else 2027
        row(
            s,
            n,
            [
                base[c]["name"],
                ref["date"],
                t,
                t + 1,
                ref["broker"],
                ref["origin"] / 100,
                ref["next"] / 100,
                None,
                None,
                "1 / 收入",
                None,
                "12月人民币" if c == "01810.HK" else "3月美元",
                "查看原表",
            ],
            nums=[6, 7],
        )
        hyperlink(s.cell(n, 13), ref["url"])
    s.auto_filter.ref = f"A4:M{n}"


if __name__ == "__main__":
    bundle(Path(sys.argv[1]))
    book()
