"""V4.22 单一公式源；输入为冻结 R2 与 421 年度表。"""

import csv
import json
import re
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.styles import Font
from . import growth_v421_sheet as sheet, growth_v422_worker as worker
from .research_work import lock
from .value_v216 import dispatch

DATA = Path.home() / "work/data/market-tools/growth-v422"
DOC = Path("docs/growth-v422")
OLD = DOC.parent / "growth-v421"
# 性能倍数、下一代用量变化、净报价提升、额外单位成本率、集成流失、研发、销售
PARAM = {
    "寒武纪": (2, 0, 0.2, 0.14, 0.08, 0.012, 0.003),
    "腾景科技": (2, 0, 0.12, 0.08, 0.25, 0.01, 0.005),
    "小米集团": (1, 0, 0.13, 0.10, 0.03, 0.005, 0.005),
    "工业富联": (1, 0, 0.05, 0.047, 0.1, 0.001, 0.001),
    "兆易创新": (1, 0, 0.08, 0.05, 0.15, 0.008, 0.002),
    "德明利": (1, 0, 0.05, 0.04, 0.12, 0.003, 0.002),
    "德福科技": (1, -0.15, 0.01, 0.008, 0.05, 0.002, 0.001),
    "联想集团": (1, 0, 0.06, 0.052, 0.1, 0.003, 0.003),
}


def read(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# 分片原字段保持不变；只在读者表头澄清合并口径。
HEADERS = {"余部毛利调节": "集团锚差（含余部）"}


def make(s, x, annual, parts):
    anchor = next(
        a
        for a in read(OLD.parent / "growth-v420/r2/驱动.csv")
        if a["code"] == x["code"] and a["part"] == x["part"]
    )
    ratio = float(anchor["cost"]) / float(anchor["sales"])
    perf, use, up, cost, lost, rd, sell = PARAM[x["name"]]
    params = [
        ("代际", 1),
        ("市场", 1),
        ("竞争", 1),
        ("投入", 1),
        ("终值", 1),
        ("采用倍率", 1),
        ("推迟年", 0),
        ("准入倍率", 1),
        ("份额倍率", 1),
        ("追加账期天", 15),
        ("降价倍率", 1),
        ("终端回报变化", -0.01),
        ("反解份额倍", 1),
        ("反解净价倍", 1),
        ("反解集团利润率差", 0),
        ("冻结价", x["price"]),
        ("汇率", x["fx"]),
        ("股数", x["shares"]),
        ("权益桥", x["bridge"]),
        ("八季PV", x["explicit"]),
        ("WACC长端", 0.1),
        ("g", 0.02),
        ("原ROIC", x["return35"]),
        ("税率", x["tax"]),
        ("营运率", x["wc"]),
        ("固定系数", x["kf"]),
        ("旧单位价", x["asp"]),
        ("性能倍数", perf),
        ("单耗变化", use),
        ("新品加价", up),
        ("新增成本/旧价", cost),
        ("架构流失", lost),
        ("研发增率", rd),
        ("销售增率", sell),
        ("新增市场比例", 0.1),
        ("客户重合", 0.5),
        ("区域重合", 0.5),
        ("内部抵销率", 0.1),
    ]
    for i, (k, v) in enumerate(params, 2):
        s.cell(i, 1, k)
        s.cell(i, 2, v)
    s["A47"] = "竞争净价让步"
    s["B47"] = min(0.05, (1 - ratio) / 4)
    # 每行自左至右；冻结 29 过渡份额由原订单反算。
    formulas = {
        "采用": "B2*MIN(1,MAX(0,(A@-2028-B8)/7)*B7)",
        "认证": "MIN(1,MAX(0,(A@-2028-B8)/7)*B9)",
        "产品增量": "B3*认证*B36*原TAM",
        "新客净": "B3*认证*(原TAM-原SAM)*0.3*(1-B37)",
        "区域净": "B3*认证*(原TAM-原SAM-新客净)*0.2*(1-B38)",
        "单耗因子": "1+采用*B30",
        "TAM": "(原TAM+产品增量)*单耗因子",
        "流失": "采用*B33*(原SAM+新客净+区域净)",
        "SAM": "(原SAM+新客净+区域净-流失+产品增量*原SAM/原TAM*(1-B39))*单耗因子",
        "目标份额": "MIN(1,原单/原SAM*(1+B4*(B10-1)*认证)*B14)",
        "意向": "SAM*目标份额",
        "良率": "1-采用*0.06*(1-认证)",
        "验收率": "1-B5*(1-认证)*0.05",
        "可交": "上限*良率*验收率",
        "量": "MIN(意向,可交,SAM)",
        "实际份额": "IF(SAM<=0,NA(),量/SAM)",
        "替代量": "量*采用*(1+B30)/单耗因子",
        "旧量": "量-替代量",
        "折扣": "B4*认证*B47*B12",
        "旧价": "基价*(1-折扣)*B15",
        "新价": "旧价*(1+B31)",
        "均价": "旧价*(1+采用*(1+B30)*B31/单耗因子)",
        "性价比": "B29*基价/新价",
        "核心": "量*均价",
        "收入": "核心+余收",
        "实物": "量*B28+余量价",
        "良损": "量*基价*基成本率*(1/良率-1)",
        "规模省": "B4*认证*0.015*量*基价*基成本率",
        "研发": "B4*认证*B34*收入",
        "销售": "B4*认证*B35*收入",
        "成本": "(量*基价+余收)*(1-原率-原费)+替代量*基价*B32+良损-规模省-B16*收入",
        "费用": "原费*收入+研发+销售",
        "经营": "收入-成本-费用",
        "利润率": "经营/收入",
        "税": "MAX(0,经营)*B25",
        "延收": "B5*B11*收入/365",
        "营运": "收入*B26+延收",
        "净回收代理": "收入-延收+前延收",
        "峰值": "MAX(前峰值,实物)",
        "扩产": "(峰值-前峰值)*B27*(1+B5*0.1)",
        "维护": "前峰值*B27/10",
        "资本开支": "扩产+维护",
        "净投": "营运-前营运+扩产",
        "NOPAT": "经营-税",
        "增量回报": 'IF(净投<=0,"—",(NOPAT-前利润)/净投)',
        "现金": "NOPAT-净投",
        "超限": "MAX(0,意向-可交)",
        "TAM金额": "TAM*均价",
        "SAM金额": "SAM*均价",
        "抵销": "产品增量*原SAM/原TAM*B39*单耗因子",
        "量产下限": "量/验收率/良率",
        "新收入": "替代量*新价",
        "旧收入": "旧量*旧价",
        "费用率": "费用/收入",
        "余部毛利调节": "余收+量*基价*基成本率-(量*基价+余收)*(1-原率-原费)",
        "核心毛利": "核心-量*基价*基成本率-替代量*基价*B32-良损+规模省",
        "现金余额": "前余额+现金",
        "折现": "现金/(1+B22)^(A@-2026)",
    }
    head = [
        "年",
        "原TAM",
        "原SAM",
        "原单",
        "上限",
        "基价",
        "余收",
        "余量价",
        "原率",
        "原费",
        "基成本率",
    ]
    cols = {k: get_column_letter(i) for i, k in enumerate(head + list(formulas), 1)}
    for k, c in cols.items():
        s[c + "49"] = HEADERS.get(k, k)
    for i, (k, v) in enumerate(
        [
            ("每股", "=(B21+B20+SUM({disc}50:{disc}56)+B41)/B19/B18"),
            (
                "终值PV",
                "=IF(OR(B22<=B23,B45<=0,B45<B23),NA(),B46*(1-B23/B45)/(B22-B23)/(1+B22)^9)",
            ),
            ("资金峰值", "=MAX(" + str(x["gap28"]) + ",-MIN({bal}50:{bal}56))"),
            ("压力增发亿股", "=B42/(0.8*B17*B18)"),
            ("募资留存每股", "=(B40*B19+B42/B18)/(B19+B43)"),
            ("终值回报", "=B24+B6*B13"),
            ("2036稳态NOPAT", "={nop}56"),
        ],
        40,
    ):
        s.cell(i, 1, k)
        s.cell(
            i, 2, v.format(disc=cols["折现"], bal=cols["现金余额"], nop=cols["NOPAT"])
        )
    prev = {
        "前延收": ("延收", 0),
        "前峰值": ("峰值", x["base"]),
        "前营运": ("营运", x["base"] * x["wc"]),
        "前利润": ("NOPAT", x["base"] * x["normal"] * (1 - x["tax"])),
        "前余额": ("现金余额", x["cash28"]),
    }
    pattern = re.compile("|".join(sorted([*prev, *cols], key=len, reverse=True)))
    for i, r in enumerate(annual, 50):
        rest = [
            p
            for p in parts
            if p["year"] == r["year"] and not p["part"].endswith("核心")
        ]
        sales = sum(float(p["sales"]) for p in rest)
        real = sum(float(p["qty"]) * x["rest"][p["part"]] for p in rest)
        fee = float(r["expense"]) / float(r["sales"])
        m = float(r["margin"])
        vals = [
            int(r["year"]),
            *[float(r[k]) for k in ["total", "sam", "orders", "cap", "price"]],
            sales,
            real,
            m,
            fee,
            ratio,
        ]
        for j, v in enumerate(vals, 1):
            s.cell(i, j, v)

        def sub(match):
            k = match.group()
            if k in prev:
                key, init = prev[k]
                return "(" + str(init) + ")" if i == 50 else cols[key] + str(i - 1)
            return cols[k] + str(i)

        for k, f in formulas.items():
            s[cols[k] + str(i)] = "=" + pattern.sub(sub, f.replace("@", str(i)))
    # 仅为展示勾稽，不把降本二次传给成本、利润或反解。
    saving, check = (get_column_letter(len(cols) + j) for j in (1, 2))
    s[saving + "49"] = "反解降本额"
    s[check + "49"] = "毛利勾稽差"
    s["D47"] = (
        "集团锚差含余部及集团与核心成本口径差，并非实际余部毛利。反解降本已计入成本。"
    )
    for i in range(50, 57):
        s[f"{saving}{i}"] = f"=B16*{cols['收入']}{i}"
        s[f"{check}{i}"] = (
            f"={cols['核心毛利']}{i}+{cols['余部毛利调节']}{i}+{saving}{i}"
            f"-({cols['收入']}{i}-{cols['成本']}{i})"
        )
    s.freeze_panes = "B2"
    s.column_dimensions["A"].width = 24
    for c in [*list(cols.values())[1:], saving, check]:
        s.column_dimensions[c].width = 17
    s.column_dimensions[cols["余部毛利调节"]].width = 24
    for row in s:
        for cell in row:
            if cell.value is not None:
                cell.font = Font(
                    color="1267AC" if cell.data_type == "n" else "143D33",
                    bold=cell.row == 49,
                )
    return cols


def build(xs):
    annual = read(OLD / "年度.csv")
    parts = read(OLD / "分部.csv")
    wb = Workbook()
    wb.remove(wb.active)
    for x in xs.values():

        def select(data):
            return [r for r in data if r["case"] == "正推" and r["name"] == x["name"]]

        cols = make(wb.create_sheet(x["name"]), x, select(annual), select(parts))
    dest = DATA / "副本.xlsx"
    wb.save(dest)
    return cols


def jobs(xs, cols):
    wb = load_workbook(DATA / "副本.xlsx")
    for c, x in xs.items():
        yield (
            c,
            dict(
                cols=cols,
                cells={
                    a.coordinate: a.value
                    for row in wb[x["name"]]
                    for a in row
                    if a.value is not None
                },
            ),
        )


def run():
    xs = json.loads((OLD / "输入.json").read_text())
    with lock(DATA, blocking=False):
        cols = build(xs)
        results = dispatch(
            DATA,
            "r1",
            sheet,
            jobs(xs, cols),
            layers=(worker,),
            version="mt1.growth.4.22.0",
        )
        from .growth_v422_report import publish

        from .growth_v422_audit import audit

        checks = audit(xs, cols, results)
        extra = dispatch(
            DATA,
            "mix",
            sheet,
            ((c, dict(j, extra={"小众高配": (0.55, 1.15)})) for c, j in jobs(xs, cols)),
            layers=(worker,),
            version="mt1.growth.4.22.0.mix",
        )
        for c, z in extra.items():
            results[c]["inverse"].update(z["inverse"])
        publish(xs, results, checks, cols, extra)


if __name__ == "__main__":
    run()
