"""只对已结算 CSV 做中文投影、阈值和工作簿，不再调用行情或估值器。"""

import csv
import sys
import json
from pathlib import Path
from collections import Counter
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font, Alignment
from openpyxl.utils import get_column_letter
from .growth_v48 import write48


def rows(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def build(root, dest):
    dest.mkdir(exist_ok=True)
    a = rows(root / "screen.csv")
    b = {z["ticker"]: z for z in rows(root / "stable.csv")}
    names = {v["ticker"]: v["name"] for v in a}
    comp = {v["ticker"]: v for v in rows(root / "focus.csv")}
    principal = []
    cases = rows(root / "owner.csv")
    lookup = {(t["ticker"], t["gm_case"], t["case"]): t for t in cases}
    for row in cases:
        if row["gm_case"] == "Q3" and row["case"] == "减半":
            c = row["ticker"]
            p = comp[c]
            variants = {
                z["case"]: z for z in cases if z["ticker"] == c and z["gm_case"] == "Q3"
            }
            principal.append(
                dict(
                    **row,
                    org=p["n_org"],
                    pe=p["pe"],
                    industry=p["sub"],
                    hist=p["hist"],
                    peer=p["comp_pe"],
                    nc=p["fcttm"],
                    sl=variants["联压"]["v"],
                    hi=variants["原增速"]["v"],
                    none=variants["无增长"]["v"],
                    tv_pct=float(row["tv"]) / float(row["v"])
                    if row["v"] and float(row["v"]) > 0
                    else None,
                )
            )
    both = []
    for x in a:
        c = x["ticker"]
        if c in b:
            x.update(b[c])
            for field, key in [("mid", "both"), ("delay", "joint")]:
                vals = [x[field + "_ttm"], x[field + "_history"]]
                if all(vals):
                    x[key] = (
                        "覆盖" if min(map(float, vals)) >= float(x["price"]) else "不足"
                    )
                else:
                    x[key] = "缺值"
            if x["both"] == "覆盖":
                both.append(x)
    cen = [("ticker", "代码", "s"), ("name", "公司", "s"), ("price", "收盘元", "p")]
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(title, rr, fields):
        tab = wb.create_sheet(title)
        tab.freeze_panes = "C2"
        tab.sheet_view.showGridLines = False
        tab.append([v[1] for v in fields])
        tab.row_dimensions[1].height = 32
        for i, (key, t, f) in enumerate(fields, 1):
            cell = tab.cell(1, i)
            cell.fill = PatternFill("solid", fgColor="124964")
            cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF", size=10)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            tab.column_dimensions[get_column_letter(i)].width = (
                max(len(t) * 1.85 + 6, 15) if key not in ("reason", "title") else 55
            )
        fmt = {
            "%": "0.0%;[Red](0.0%);0.0%",
            "p": "#,##0.00;[Red](#,##0.00);0.00",
            "n": "0",
            "y": "#,##0.00;[Red](#,##0.00);0.00",
        }
        for i, x in enumerate(rr, 2):
            for j, (key, t, f) in enumerate(fields, 1):
                y = tab.cell(i, j)
                v = x.get(key)
                if v is not None and v != "":
                    if f == "s":
                        y.value = v
                    else:
                        y.value = float(v) / (1e8 if f == "y" else 1)
                if f in fmt:
                    y.number_format = fmt[f]
                if key in {
                    "cash28",
                    "mid_history",
                    "both",
                    "joint",
                    "all_four",
                    "v",
                    "sl",
                    "g",
                }:
                    y.fill = PatternFill("solid", fgColor="DDF2EB")
                elif i % 2 == 0:
                    y.fill = PatternFill("solid", fgColor="F0F5FA")
        tab.auto_filter.ref = tab.dimensions

    def cols(s):
        return [v.split(":") for v in s.split()]

    covered = {r["ticker"] for r in both}
    tested = []
    for x in principal:
        c = x["ticker"]
        if c not in covered:
            continue
        alt = lookup[c, "历史", "减半"]
        alt_delay = lookup[c, "历史", "联压"]
        q3_delay = lookup[c, "Q3", "联压"]
        values = [x["v"], alt["v"], q3_delay["v"], alt_delay["v"]]
        result = None
        if all(values):
            result = "覆盖" if min(map(float, values)) >= float(x["price"]) else "不足"
        tested.append(
            dict(
                **x,
                historical=alt["v"],
                hist_sl=alt_delay["v"],
                hist_no_cash=alt["v_no_excess"],
                joint_no_cash=alt_delay["v_no_excess"],
                all_four=result,
                cfo9=comp[c]["cfo9"],
                capex9=comp[c]["capex9"],
            )
        )
    selections = []
    for t in tested:
        recent = float(t["cfo9"]) - float(t["capex9"])
        annual = float(t["nc"])
        growth = (1 + float(t["g1"])) * (1 + float(t["g2"])) - 1

        def covers(*fields):
            return all(t[k] and float(t[k]) >= float(t["price"]) for k in fields)

        earn = covers("v", "historical")
        core = covers("v_no_excess", "hist_no_cash")
        selections.append(
            dict(
                **t,
                real9=recent,
                cumulative=growth,
                pass_margin="是" if earn else "否",
                cash_free="是" if core else "否",
                recent_selection="是" if core and recent > 0 else "否",
                annual_selection="是" if core and annual > 0 else "否",
            )
        )
    selections.sort(
        key=lambda x: (x["recent_selection"] == "是", x["cumulative"]), reverse=True
    )
    sheet(
        "成长与现金",
        selections,
        cen
        + cols(
            "pass_margin:双毛利覆盖:s real9:前三季现金差亿:y cash_free:双毛利剔余现覆盖:s recent_selection:前三季口径入选:s annual_selection:滚动口径入选:s cumulative:两年合计增长:% v:三季度毛利元:p historical:历史毛利元:p sl:联压三季度元:p hist_sl:联压历史元:p hist_no_cash:历史不计余现元:p joint_no_cash:历史联压无余现元:p org:样本机构:n"
        ),
    )
    write48(dest / "selection.csv", selections)
    sheet(
        "38家复核",
        tested,
        cen
        + cols(
            "org:样本机构:n g1:27增速:% g2:28增速:% v:三季度毛利元:p historical:历史毛利元:p sl:联压三季度元:p hist_sl:联压历史元:p all_four:四项均覆盖:s v_no_excess:三季不计余现元:p hist_no_cash:历史不计余现元:p joint_no_cash:历史联压无余现元:p cfo9:9月累计经营现金亿:y capex9:9月累计购建亿:y industry:申万三级:s"
        ),
    )
    write48(dest / "recheck.csv", tested)
    sheet(
        "重点·三季度毛利",
        principal,
        cen
        + cols(
            "org:机构数:n g1:27增速:% g2:28增速:% s27:27收入亿:y s28:28收入亿:y n28:28经营净利亿:y k28:28新增投入亿:y cash28:28余缺亿:y v:减半值元:p sl:联压元:p none:零正增长元:p hi:原增速元:p margin:安全边际:% space:相对空间:% v_no_excess:不计余现元:p tv_pct:终值占比:% v_half_terminal:终值折半元:p pe:滚动PE:p hist:三年PE中位:p peer:同业PE中位:p nc:滚动现金差亿:y industry:申万三级:s"
        ),
    )
    sheet(
        "现价反求·重点",
        rows(root / "hurdle.csv"),
        cen[:2]
        + cols(
            "market:收盘元:p case:条件:s sales_growth:平价增速下限:% s28:平价收入亿:y minimum_gm:平价毛利率:% check:情景复算元:p v_extra1:额外成本1点元:p v_extra3:额外成本3点元:p v_2028_0:两年持平元:p"
        ),
    )
    wide = cen + cols(
        "industry:申万二级:s old:原450家:s pe:滚动PE:p n_org:机构数:n g27:原27增速:% g28:原28增速:% gm:滚动毛利率:% h:历史毛利率:% mid_ttm:减半·滚动元:p mid_history:减半·历史元:p both:双口径:s delay_ttm:联压·滚动元:p delay_history:联压·历史元:p joint:联压双口径:s cf23:23现金差亿:y cf24:24现金差亿:y cf25:25现金差亿:y fcttm:滚动现金差亿:y"
    )
    sheet("双毛利对照", both, wide)
    sheet(
        "逐案情景",
        rows(root / "owner.csv"),
        cen
        + cols(
            "case:情景:s gm_case:毛利基础:s gm:毛利率:% tax:税率:% share:归母比例代理:% g1:27增速:% g2:28增速:% w:折现率:% delay:回款延迟天:n s27:27收入亿:y s28:28收入亿:y n27:27经营净利亿:y n28:28经营净利亿:y k27:27增投亿:y k28:28增投亿:y cash27:27现金余缺亿:y cash28:28现金余缺亿:y v:每股元:p v_no_excess:不含余现元:p v_half_terminal:终值折半元:p tv:终值贡献元:p margin:安全边际:% space:相对空间:%"
        ),
    )
    sheet("全市场", a, wide + cols("reason:初筛经营递推缺因:s"))
    sheet(
        "反求增长·初筛",
        rows(root / "reverse.csv"),
        cen
        + cols(
            "label:毛利口径:s margin:毛利率:% w:折现率:% delay:延迟天数:n loss:终值损失率:% state:反解结果:s g:年增速要求:% s28:28收入要求亿:y check:回代元:p forecast_v:输入增速每股:p slow_v:正增长减半每股:p"
        ),
    )
    sheet(
        "机构收入·重点",
        [
            dict(x, name=names[x["ticker"]])
            for x in rows(root / "pairs.csv")
            if x["ticker"] in comp
        ],
        cen[:2]
        + cols(
            "org:机构:s day:日期:s s26:26收入亿:y s27:27收入亿:y s28:28收入亿:y g1:27增速:% g2:28增速:% title:报告:s"
        ),
    )
    sh = wb.create_sheet("说明", 0)
    sh.sheet_view.showGridLines = False
    sh.column_dimensions["A"].width = 24
    sh.column_dimensions["B"].width = 115
    for i, (title, text) in enumerate(
        [
            (
                "成长与现金｜4.17",
                "2026年12月30日收盘  ·  A股  ·  金额为人民币  ·  静态可筛选底稿，情景不是目标价或概率",
            ),
            (
                "先看重点",
                "重点表：以前三季税率、三季度单季毛利为例；合并现金先扣新增投入。其后用归母/合计净利润近似股权归属。少数亏损时比例留空，改扣账面少数。",
            ),
            (
                "与初筛的差别",
                "全市场表和反求增长：按自身多期税率中位数和少数账面；固定滚动毛利与2023–25毛利中位两套假设。不能直接用这两表回代重点表。",
            ),
            (
                "增长",
                "起点=截至2026Q3滚动12个月。27/28取同一机构三年全年营收预测的逐年增速中位；缺预测用行业同比延续。机构数仅限已取样本。2029年起收入持平。",
            ),
            (
                "减半",
                "只将2027/28正增速减半，折现10%。联压再将折现率提到12%、2028年起回款慢30天。终值折半单独假设从2034年起利润永久减少一半。",
            ),
            (
                "现金",
                "历史现金差为经营现金净流入减购建长资产的支出。预测现金余缺为税后核心经营利润减增量资本；均不是可直接分配的现金。",
            ),
            (
                "筛选",
                "全市场无值保留空白，原因指初筛经营递推；双毛利对照不代表推荐。同行和历史PE只取正数，同行为申万三级剔除自己。",
            ),
            (
                "复查",
                "重点反求固定三季度毛利率，取两年相同的非负增速；零为不需要正增长，空为无解或缺项。毛利率反求则固定减半增速。详见同目录 README.md。",
            ),
        ],
        1,
    ):
        sh.row_dimensions[i].height = 54 if i == 1 else 43
        for col, v in enumerate([title, text], 1):
            z = sh.cell(i, col, v)
            z.fill = PatternFill(
                "solid",
                fgColor="124964" if i == 1 else ("DBF0EB" if col == 1 else "F3F8FA"),
            )
            z.font = Font(
                name="Microsoft YaHei",
                size=12 if i == 1 else 11,
                color="FFFFFF" if i == 1 else "17364D",
                bold=col == 1,
            )
            z.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    wb.active = 0
    wb.save(dest / "growth-screen.xlsx")
    write48(dest / "shortlist.csv", principal)
    write48(dest / "coverage.csv", both)
    print(
        len(principal),
        len(both),
        Counter(z.get("joint") for z in a),
        json.loads((root / "stats.json").read_text())["hosts"],
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
