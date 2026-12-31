"""八股诊断。阶段只读完整年度；短期公告独列，不把已走完的季度再预测。"""

from .growth_v424_sources import OLD, DOC, read, table, save, FREEZE
from .growth_v424_worker import snapshot24, stage24

CHECK = {
    "688256.SH": "芯片与板卡验收增收，核软件单独收款；若存货继续快于收入且购建后现金仍负，不能确认自偿。",
    "688195.SH": "阵列批量复购要与连接器验证分开；看新增毛利能否覆盖扩产付现、应收是否继续快于收入。",
    "01810.HK": "把汽车交付与互联网付费分开；看下一季库存去化、CFO能否覆盖当季资本开支。",
    "601138.SH": "以机柜验收而非客户预算核量；看应收加存货净增是否吞掉增量毛利、供应商账期有无缩短。",
    "603986.SH": "拆存储价格和销量；若连续降价同时毛利率下滑、应收上升，不能把周期回升当持续高增。",
    "001309.SZ": "区分颗粒涨价、模组出货和外售主控；看库存、预付及减值，销售回款能否补回采购缺口。",
    "301511.SZ": "剔除铜价看吨加工差与高频客户批量验收；看转固后购建和营运占用能否由经营现金覆盖。",
    "00992.HK": "下一财季拆ISG经营贡献与集团现金；若库存和应收快于出货、半年现金反转，不确认扩张自偿。",
}


def interim():
    r2 = OLD.parent / "growth-v420/r2"
    for r in table(r2 / "港股季度.csv"):
        if r["q"] == "2026Q3":
            yield r


def current(panels):
    lines = table(OLD / "版本原值.csv")
    hkq = {r["code"]: r for r in interim()}
    names = read(OLD.parent / "growth-v421/输入.json")
    raw = table(DOC / "中期原行.csv")
    diag = []
    for c, n in names.items():
        if c.endswith(".HK"):
            years = []
            for year in ("2023", "2024", "2025"):
                rows = [
                    dict(r, id=f"423:{i}")
                    for i, r in enumerate(lines, 2)
                    if r["code"] == c and r["year"] == year
                ]
                b, err = snapshot24(rows, FREEZE)
                if err:
                    raise ValueError((c, err))
                years.append(b)
            z, a, b = years
            q = hkq[c]
            period = "FY26/27上半年" if c == "00992.HK" else "26Q3单季"
            latest = dict(
                clock=q["ann"],
                cfo=float(q["raw_cfo"]) / 1e8,
                buy=float(q["raw_capex"]) / 1e8,
                url=q["url"],
                lines=q["lines"],
            )
        else:
            origin = next(
                i for i in panels[c]["origins"] if i["meta"]["split"] == "八股"
            )
            z, a, b = origin["z"], origin["a"], origin["b"]
            latest, err = snapshot24([r for r in raw if r["code"] == c], FREEZE)
            if err:
                raise ValueError((c, err))
            period = "26年前三季"
            latest = dict(
                clock=latest["at"],
                cfo=latest["cfo"],
                buy=latest["buy"],
                s=latest["s"],
                inv=latest["inv"],
                ar=latest["ar"],
                lines=latest["refs"],
            )
        diag.append(
            dict(
                code=c,
                name=n["name"],
                unit="USD亿" if c == "00992.HK" else "CNY亿",
                end="20260331" if c == "00992.HK" else "20251231",
                annual_clock=b["at"],
                prev_stage=stage24(z, a)["stage"] if z else None,
                **stage24(a, b, z),
                s=b["s"],
                op=b["op"],
                gm=b["gm"],
                cap_turn=b["turn"],
                cash=b["cash"],
                sales_15=b["s"] * 1.15,
                op_excess=b["cap"] * 0.1 / 0.8,
                period=period,
                **{"latest_" + k: v for k, v in latest.items()},
                latest_cash=latest["cfo"] - latest["buy"],
                annual_refs=b["refs"],
                test=CHECK[c],
                product_basis="../growth-v423/" + n["name"] + ".md",
            )
        )
    save("八股", diag)
