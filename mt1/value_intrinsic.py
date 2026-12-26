"""V2.3 只读条件实验。流量年末支付，分红另按两次派息日折现。"""

from datetime import date
from math import isfinite

from .value_growth import DAY, unavailable
from .value_intrinsic_data import B, CN, DATA, FILES, LABELS, RATES, SEEN, T

RF, LONG, AAA, ERP, CRP = 0.015497, 0.019613, 0.019553, 0.0514, 0.0091
STUB = (date(2026, 12, 31) - DAY).days
QUARTER = (date(2026, 12, 31) - date(2026, 9, 30)).days


def wc(row):
    return sum(row[:6]) - row[6] + row[7] - sum(row[8:])


def flow(ebit, tax, da, capex, lease, delta):
    nopat = ebit * (1 - tax)
    return dict(
        ebit=ebit,
        tax=tax,
        op_tax=ebit * tax,
        nopat=nopat,
        da=da,
        capex=capex,
        lease=lease,
        delta_wc=delta,
        fcff=nopat + da - capex - lease - delta,
    )


def history(raw, period):
    op, interest, income, other, invest, fair, disposal, pretax, tax, capex = raw[
        period
    ]
    ebit = op + interest - income - other - invest - fair - disposal
    half = period == "h1"
    scale = 1 if half else 1.5
    start, end = wc(raw["opening"]), wc(raw["june" if half else "sept"])
    return dict(
        flow(
            ebit,
            tax / pretax,
            sum(raw["da"][:4]) * scale,
            capex,
            raw["da"][4] * scale,
            end - start,
        ),
        start_wc=start,
        end_wc=end,
    )


def perpetuity(nopat, rate, g, roic):
    if not (
        all(map(isfinite, (nopat, rate, g, roic)))
        and nopat > 0
        and rate > g >= 0
        and roic > g
    ):
        raise ValueError("终值须正利润、折现率和资本回报率均高于非负增长率")
    return nopat * (1 + g) * (1 - g / roic) / (rate - g)


def years(year, month=12, day=31):
    return (date(year, month, day) - DAY).days / 365


def bridge(raw, shares, paid, elapsed, reserve):
    money, cash, *nonop = raw["assets"]
    *debt, nci = raw["claims"]
    balance = cash + elapsed - paid
    surplus = max(balance - reserve, 0)
    funding = max(reserve - balance, 0)
    net = sum(debt) + funding - surplus
    return dict(
        excluded=money - cash,
        cash=cash,
        paid=paid,
        elapsed=elapsed,
        balance=balance,
        reserve=reserve,
        surplus=surplus,
        funding=funding,
        debt=sum(debt),
        net_debt=net,
        nonop=sum(nonop),
        nci=nci,
        adjustment=sum(nonop) - net - nci,
        shares=shares,
    )


def forecast(code, s, shares, h, n, g):
    raw = DATA[code]
    sales9, profit9 = s["actual_9m"]
    tax, minor = s["tax"], s["minority"]
    # 只移植归母率变化；融资/非经营及少数损益不直接进企业现金流。
    spread = (n["ebit"] - profit9 / ((1 - tax) * (1 - minor))) / sales9
    qsales = s["q4_sales"]
    qebit = s["q4_profit"] / ((1 - tax) * (1 - minor)) + spread * qsales
    base = s["path"][0]["sales"]
    run = sales9 * 4 / 3
    fixed = sum(raw["capital"])
    intensity = fixed / run
    wc_end = h["start_wc"] if code == B else n["end_wc"] * (1 + qsales / run)
    wc_rate = wc_end / base
    da = h["da"] * 2
    lease = h["lease"] * 2
    qcap = n["capex"] - h["capex"]
    q = flow(qebit, tax, da / 4, qcap, lease / 4, wc_end - n["end_wc"])
    fraction = STUB / QUARTER
    interest = raw["nine"][1] * 4 / 3
    paid = raw["dps"][1] * shares if code == B else 0
    reserve = (sales9 - n["ebit"] - n["da"]) / 9
    b = bridge(
        raw,
        shares,
        paid,
        (q["fcff"] - interest / 4 * (1 - tax)) * (1 - fraction),
        reserve,
    )
    b.update(
        outstanding=shares - raw["treasury"][0],
        end_shares=s["path"][-1]["shares"] - raw["treasury"][0],
    )
    # 稳态回报代理：9M税后经营利润年化/固定经营资产及正营运资本；负营运资本不放大回报。
    roic = n["nopat"] * 4 / 3 / (fixed + max(0, n["end_wc"]))
    rows = []
    prev = base
    for y in s["path"][1:]:
        sales = y["sales"]
        ebit = y["profit"] / ((1 - tax) * (1 - minor)) + spread * sales
        dep = da * sales / run
        rou = lease * sales / run
        expansion = max(0, sales - prev) * intensity
        maintenance = max(0, dep - rou)
        cap = maintenance + expansion
        if code == T:
            cap = max(cap, 4 * qcap * (2029 - y["year"]) / 2)
        f = flow(ebit, tax, dep, cap, rou, (sales - prev) * wc_rate)
        rows.append(
            dict(
                f,
                year=y["year"],
                sales=sales,
                profit=y["profit"],
                expansion=expansion,
                maintenance=maintenance,
            )
        )
        prev = sales
    last = rows[-1]
    growth = prev / rows[-2]["sales"] - 1
    # 2030/31 将净投资率线性收敛；不把净投资再扣一次。
    for y, w in [(2030, 0.5), (2031, 1)]:
        sales = prev * (1 + growth * (1 - w) + g * w)
        nopat = last["nopat"] * sales / last["sales"]
        net = (last["nopat"] - last["fcff"]) * sales / last["sales"] * (
            1 - w
        ) + nopat * g / roic * w
        delta = (sales - prev) * wc_rate
        dep = da * sales / run
        rou = lease * sales / run
        f = flow(nopat / (1 - tax), tax, dep, net + dep - rou - delta, rou, delta)
        rows.append(
            dict(f, year=y, sales=sales, profit=last["profit"] * sales / last["sales"])
        )
        prev = sales
    for r, y in zip(rows, s["path"][1:] + [s["path"][-1]] * 2, strict=True):
        r["parent_cash"] = (r["fcff"] - interest * (1 - tax)) * (1 - minor)
        r["dps_cap"] = max(0, min(r["profit"], r["parent_cash"])) / (
            y["shares"] - raw["treasury"][0]
        )
    return dict(
        q4=q,
        stub_days=STUB,
        quarter_days=QUARTER,
        stub=q["fcff"] * fraction,
        bridge=b,
        rows=rows,
        roic=roic,
        spread=spread,
        wc_rate=wc_rate,
        intensity=intensity,
        interest=interest,
    )


def dividend(rows, shares, ke, g, equity_roe, paid):
    """派息上限同时受归母、扣税后利息后的现金份额及历史派息约束。"""
    if not (
        all(map(isfinite, (ke, g, equity_roe))) and ke > g >= 0 and equity_roe >= 0
    ):
        raise ValueError("股权终值须 Ke > g ≥ 0 且增量ROE非负")
    if g and equity_roe <= g:
        raise ValueError("增量ROE不足以同时支持增长和正派息")
    if not sum(paid):
        return dict(
            annual=[dict(year=r["year"], cap=r["dps_cap"], dps=0, pv=0) for r in rows],
            next_dps=0,
            terminal_pv=0,
            pv=0,
        )

    def factor(y):
        return sum(
            part / (1 + ke) ** years(y, m, 18)
            for part, m in zip(paid, (6, 12), strict=True)
        ) / sum(paid)

    annual = []
    for i, r in enumerate(rows):
        cap = r["dps_cap"]
        dps = min(cap, sum(paid) * (1 + g) ** i)
        annual.append(
            dict(year=r["year"], cap=cap, dps=dps, pv=dps * factor(r["year"]))
        )
    end = rows[-1]
    eps = end["profit"] * (1 + g) / shares
    if eps <= 0:
        raise ValueError("股权稳态须有正归母盈利")
    retention = g / equity_roe if g else 0
    earning_cap = eps * (1 - retention)
    cash_cap = max(0, end["parent_cash"]) * (1 + g) / shares
    planned = annual[-1]["dps"] * (1 + g)
    needed = 1 - planned / eps
    required_roe = (g / needed if needed > 0 else None) if g else 0
    next_dps = min(planned, earning_cap, cash_cap)
    # 终值从2032年两次支付开始，随后以年为周期。
    tv = next_dps * factor(2032) * (1 + ke) / (ke - g)
    return dict(
        annual=annual,
        terminal_weight=tv / (tv + sum(x["pv"] for x in annual)) if tv else None,
        equity_roe=equity_roe,
        required_roe=required_roe,
        retention=retention,
        next_eps=eps,
        planned=planned,
        earning_cap=earning_cap,
        cash_cap=cash_cap,
        roe_binding=earning_cap < min(planned, cash_cap),
        next_dps=next_dps,
        terminal_pv=tv,
        pv=tv + sum(x["pv"] for x in annual),
    )


def discount(f, wacc, g):
    end = f["rows"][-1]
    tv = perpetuity(end["nopat"], wacc, g, f["roic"])
    tv_pv = tv / (1 + wacc) ** years(end["year"])
    explicit = f["stub"] / (1 + wacc) ** years(2026) + sum(
        r["fcff"] / (1 + wacc) ** years(r["year"]) for r in f["rows"]
    )
    ev = explicit + tv_pv
    b = f["bridge"]
    equity = ev + b["adjustment"]
    return dict(
        tv=tv,
        tv_pv=tv_pv,
        terminal_weight=tv_pv / ev if ev else None,
        explicit=explicit,
        ev=ev,
        equity=equity,
        registered=equity / b["shares"],
        per_share=equity / b["end_shares"],
        undiluted=equity / b["outstanding"],
    )


def case(code, s, shares, price, h, n):
    raw = DATA[code]
    debt = sum(raw["claims"][:-1])
    wd = debt / (debt + price * shares + raw["claims"][-1])
    kd = max(AAA, raw["nine"][1] * 4 / 3 / debt)
    scenarios = []
    for g in [0, RF, LONG]:
        f = forecast(code, s, shares, h, n, g)
        grid = []
        for ke in [RF + ERP - CRP, RF + ERP, RF + ERP + CRP]:
            wacc = ke * (1 - wd) + kd * (1 - s["tax"]) * wd
            cell = dict(discount(f, wacc, g), ke=ke, wacc=wacc)
            b = f["bridge"]
            cell["profit_split"] = (
                (cell["equity"] + b["nci"]) * (1 - s["minority"]) / b["end_shares"]
            )
            cell["no_surplus"] = (cell["equity"] - b["surplus"]) / b["end_shares"]
            # 2032起增量资本只赚成本：TV=NOPAT32/WACC，不重算显性期。
            tv_flat = f["rows"][-1]["nopat"] * (1 + g) / wacc
            cell["no_moat"] = (
                cell["explicit"] + tv_flat / (1 + wacc) ** years(2031) + b["adjustment"]
            ) / b["end_shares"]
            if code == B:
                cell["ddm"] = dividend(
                    f["rows"], shares, ke, g, equity_roe=RF + ERP, paid=raw["dps"]
                )
            grid.append(cell)
        scenarios.append(dict(f, g=g, grid=grid))
    return dict(wd=wd, kd=kd, scenarios=scenarios)


def build(pack, at, share):
    code = pack["code"]
    growth = pack["growth_research"]
    keys = ["rates.html", "erp.html"] + (
        ["1225709627"] if code == T else ["1225482824", "1225362502", "1225718384"]
    )
    clocks = {
        **growth["seen"],
        "shares": share.get("seen"),
        **{k: SEEN.get(k) for k in keys},
    }
    gaps = list(dict.fromkeys(growth["gaps"] + unavailable(clocks, at)))
    if not gaps and not share.get("shares"):
        gaps.append("缺直接股数")
    meta = dict(
        seen=clocks, gaps=gaps, price_day=DAY.isoformat(), research_at=at.isoformat()
    )
    if gaps:
        return meta
    raw = DATA[code]
    h, n = history(raw, "h1"), history(raw, "nine")
    return dict(
        meta,
        **(
            {
                "subsidiary_h1": dict(
                    name="嘉士伯重庆啤酒有限公司",
                    minority_stake=0.4858,
                    minority_profit=790310788.43,
                    minority_declared=470857715.37,
                    dividend_to_parent=480262800,
                    pages=[46, 132, 156],
                )
            }
            if code == B
            else {}
        ),
        raw=raw,
        units=dict(amount="CNY", shares="股", per_share="元/股", rates="小数"),
        proxies=[
            "9M折摊与租赁新增按半年年化折算，工程设备应付沿用六月",
            "现金余额按季内均布推算，非价格日实报；少数权益按账面",
            "Ke单位市场暴露，末期ROIC按9M年化及期末资产估算",
        ],
        labels=LABELS,
        links={**RATES, **{k: CN + v + ".PDF" for k, v in FILES[code].items()}},
        rates=dict(rf=RF, long=LONG, aaa=AAA, erp=ERP, crp=CRP),
        half=h,
        nine=n,
        cases={
            k: case(code, s, share["shares"], growth["price"], h, n)
            for k, s in growth["cases"].items()
        },
    )
