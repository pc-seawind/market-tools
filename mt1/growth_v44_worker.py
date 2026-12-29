"""V4.4 需求、验收、产能与融资约束。所有路径为条件分析，绝不以目标冒充订单。"""


def ramp44(q, annual):
    a, b = 0.0, 1.0

    def total(k):
        return sum(q * k**i for i in range(1, 5))

    while total(b) < annual:
        b *= 2
    for _ in range(60):
        m = (a + b) / 2
        if total(m) < annual:
            a = m
        else:
            b = m
    return b - 1


def continuation44(n, w, r, k, years):
    # 以 2029 年末为原点，新增利润的投入在首次收款前一期支付。
    return n / w + sum(
        n * k * (1 + k) ** j * (1 / w - 1 / r) / (1 + w) ** j for j in range(years)
    )


def invert44(required, n, w, r, years):
    if n <= 0 or w <= 0:
        return None
    if n / w >= required:
        return 0.0
    if r <= w:
        return None
    a, b = 0.0, 1.0
    while continuation44(n, w, r, b, years) < required:
        b *= 2
    for _ in range(65):
        m = (a + b) / 2
        if continuation44(n, w, r, m, years) < required:
            a = m
        else:
            b = m
    return b


def scale44(x, spec, policy):
    f = x["f"]
    a = x["assets"]
    detail = x["details"]
    base = detail["nine"] + spec["q4"]
    annual = f["run"]
    mix = detail["engine"] / annual
    other = base * (1 - mix)
    product = base * mix
    price = spec["price_factor"]
    repay = policy == "bank"
    extra_delay = 30 if policy == "slow" else 0
    # 票据未明时与 V4.2 相同，只处理明示项；有票按供应商或银行分支，不叠加。
    ar = detail["ar"] - a["advance"]
    input_balance = detail["stock"] - detail["ap"] + a["prepaid"]
    if a["recv_bills"] is not None:
        ar += a["recv_bills"]
    bridge = f["bridge"]
    if a["pay_bills"] is not None:
        if repay:
            bridge -= a["pay_bills"]
        else:
            input_balance -= a["pay_bills"]
    wc_prev = ar + input_balance
    peak = 1
    rows = []
    q = spec["q4"]
    for i, s in enumerate(spec["sales"]):
        if "tons" in spec:
            tons = spec["tons"][i]
            vol = tons / (4 * a["quarter_tons"])
            charge = spec["fee"] * tons
            copper = spec["metal"] * tons
            cost = detail["cost"] + detail["engine_cost"] * (vol - 1) + copper
            s = annual + detail["engine"] * (vol - 1) + charge + copper
            relative = vol
            share = None
        else:
            vol = (s - other) / product / price
            cost = (detail["cost"] + detail["engine_cost"] * (vol - 1)) * base / annual
            relative = vol * base / annual
            share = vol / a["exposure27"] if not i else None
            tons = None
        if vol <= 0:
            raise ValueError("非正驱动量，不能解释为出货")
        total_scale = (1 - mix) * (
            base / annual if tons is None else 1
        ) + mix * relative
        # 固定费用跟随经营规模扩张但不因短期回落裁撤。活用闲置能力时另列纯上量条件。
        new_peak = max(peak, total_scale)
        fixed = f["fixed"] * (1 if policy == "slack" else new_peak)
        operating = s - cost - fixed - s * f["variable"]
        n = operating - max(operating, 0) * f["tax"]
        investment = (
            0 if policy == "slack" else (new_peak - peak) * (a["ppe"] + a["cip"])
        )
        wc = (
            ar * s / annual
            + input_balance * (1 if policy == "slack" else cost / detail["cost"])
            + extra_delay * s / 365
        )
        delta = wc - wc_prev
        cash = n - investment - delta
        k = ramp44(q, s)
        rows.append(
            dict(
                year=2027 + i,
                sales=s,
                cost=cost,
                gm=1 - cost / s,
                growth=s / (rows[-1]["sales"] if i else base) - 1,
                core=operating,
                net=n,
                wc=wc,
                delta_wc=delta,
                investment=investment,
                cash=cash,
                incremental_days=365 * cash / s,
                vol=vol,
                qoq=k,
                q1=q * (1 + k),
                q2=q * (1 + k) ** 2,
                q3=q * (1 + k) ** 3,
                q4=q * (1 + k) ** 4,
                vs_market=share,
                tons=tons,
                advance=ar,
                inputs=input_balance,
                bridge=bridge,
            )
        )
        q = q * (1 + k) ** 4
        peak, wc_prev = new_peak, wc
    return rows


def stock44(x, lines, w, r):
    f = x["f"]
    pv_cash = sum(a["cash"] / (1 + w) ** i for i, a in enumerate(lines, 1))
    end = lines[-1]
    n = end["net"]
    bridge = end["bridge"]
    required = (f["shares"] * f["price"] - bridge - pv_cash) * (1 + w) ** 3
    per_share = (
        (pv_cash + bridge + n / w / (1 + w) ** 3) / f["shares"] if n > 0 else None
    )
    k = invert44(required, n, w, r, 5)
    reproduce = (
        None
        if k is None
        else (pv_cash + bridge + continuation44(n, w, r, k, 5) / (1 + w) ** 3)
        / f["shares"]
    )
    deficit = -min(0, *[sum(a["cash"] for a in lines[:i]) for i in (1, 2, 3)])
    return dict(
        w=w,
        roic=r,
        price=f["price"],
        shares=f["shares"],
        bridge=bridge,
        pv_cash=pv_cash,
        terminal_n=n,
        required_n=w * required,
        flat=per_share,
        margin=1 - f["price"] / per_share if per_share and per_share > 0 else None,
        rate=k,
        reinvest=k / r if k is not None else None,
        back=reproduce,
        capital_shortfall=deficit,
        release_assets=a / f["shares"]
        if (a := x["assets"]["trading"]) is not None
        else None,
    )


def solve_fee44(x, spec, policy, w):
    # 全部吨位同一新增加工毛利；营运资本变动与销售费用也重算。
    def value(fee):
        p = scale44(x, dict(spec, fee=fee), policy)
        return stock44(x, p, w, 0.20)["flat"]

    lo, hi = 0, 1000
    if (v := value(lo)) is not None and v >= x["f"]["price"]:
        return 0.0
    while (v := value(hi)) is None or v < x["f"]["price"]:
        hi *= 2
    for _ in range(48):
        m = (lo + hi) / 2
        if (v := value(m)) is None or v < x["f"]["price"]:
            lo = m
        else:
            hi = m
    return hi


def baskets44(x, s):
    out = []
    a = x["assets"]
    if "units" not in a:
        return out
    total = sum(t["share26"] for t in a["units"])
    for t in a["units"]:
        if "sales25" not in t:
            continue
        for year, sales in enumerate(s["sales"], 2027):
            exposed = sales * t["share26"] / total
            if x["ticker"] == "688256.SH":
                exposed = sales - x["f"]["base"] * (
                    1 - x["details"]["engine"] / x["f"]["run"]
                )
            asp = t["revenue25"] / t["sales25"] * s["price_factor"]
            units = exposed / asp
            out.append(
                dict(
                    year=year,
                    label=t["label"],
                    unit=t["unit"],
                    exposed=exposed,
                    asp_proxy=asp,
                    required=units,
                    mult_sales=units / t["sales25"],
                    mult_production=units / t["production25"],
                )
            )
    return out


def calculate(x, flow=None, perpetuity=None):
    results = dict(code=x["code"], plan=[], estimate=[], baskets=[])
    for s in x["scenarios"]:
        ident = dict(ticker=x["ticker"], case=s["id"], price_factor=s["price_factor"])
        results["baskets"].extend(dict(**ident, **u) for u in baskets44(x, s))
        for policy in ["scale", "slack", "slow"] + (
            ["bank"] if x["assets"]["pay_bills"] is not None else []
        ):
            lines = scale44(x, s, policy)
            results["plan"].extend(dict(**ident, policy=policy, **t) for t in lines)
            for w in (0.08, 0.10, 0.12):
                required = (
                    solve_fee44(x, s, policy, w)
                    if "tons" in s and s["fee"] == 0 and s["metal"] == 0
                    else None
                )
                for r in (0.15, 0.20, 0.30):
                    val = stock44(x, lines, w, r)
                    results["estimate"].append(
                        dict(**ident, policy=policy, **val, fee_needed=required)
                    )
    return results
