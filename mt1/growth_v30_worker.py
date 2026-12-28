"""V3.0：产品月度数量与库存成本联动。纯计算；金额人民币元，量以各产品Q3单月=1。"""

from collections import defaultdict


def roll(units, book, sold, target, replacement, price):
    """以月为期，先补库再发货。跌价只在净存货和当期损益各出现一次。"""
    buy = max(0.0, sold + target - units)
    outlay = buy * replacement
    avg = (book + outlay) / (units + buy)
    closing = max(0.0, units + buy - sold)
    loss = max(0.0, avg - price) * closing
    return closing, closing * avg - loss, sold * avg, outlay, loss


def reverse(needed, explicit, wacc, years):
    # 零增长、维持性投入=折摊；求2032年起所需的每年税后经营现金。
    return (needed - explicit) * (1 + wacc) ** years * wacc


def value(d, periods, wacc):
    if wacc <= 0:
        raise ValueError("零增长永续要求正折现率")
    shares = d["shares_sep"] + sum(d["share_changes"].values())
    q = periods[0]
    stub = 3 / 92
    # 期前FCFF以减净债方式结存，减息后；期后仅折现剩余3天和后5年。
    net = d["cash"] - sum(d["debt"]) - d["minority"] + sum(d["q4_cash"].values())
    net += (q["fcff"] - q["interest"]) * (1 - stub)
    reserve = (q["cost"] + q["opex"] - q["da"]) / 3
    bridge = net - reserve
    dt = 3 / 365
    explicit = q["fcff"] * stub / (1 + wacc) ** dt + sum(
        p["fcff"] / (1 + wacc) ** (i + dt) for i, p in enumerate(periods[1:], 1)
    )
    asset = sum(d["asset_proxy"].values())
    terminal = periods[-1]["nopat"]
    pv = terminal / wacc / (1 + wacc) ** (5 + dt) if terminal > 0 else None
    cap = d["price"] * shares
    out = dict(
        wacc=wacc,
        shares=shares,
        bridge=bridge,
        reserve=reserve,
        asset=asset,
        explicit=explicit,
        terminal_pv=pv,
        tv_fraction=pv / (pv + explicit) if pv and pv + explicit > 0 else None,
    )
    for key, recovery in [("core", 0), ("book", asset)]:
        need = reverse(cap - bridge - recovery, explicit, wacc, 5 + dt)
        per = (explicit + pv + bridge + recovery) / shares if pv is not None else None
        out[key] = dict(
            per_share=per,
            need=need,
            required_margin=need / periods[-1]["revenue"] / (1 - d["tax"] / d["pbt"]),
            margin_of_safety=1 - d["price"] / per if per and per > 0 else None,
        )
    return out


def calculate(x, flow=None, perpetuity=None):
    d = x["firm"]
    s = x["scenario"]
    tax = d["tax"] / d["pbt"]
    sales = (d["sales"] - d["h1"][0]) / 3
    cost = (d["cost"] - d["h1"][1]) / 3
    income9 = d["sales"] - d["cost"] - sum(d["expenses"])
    stock_months = d["stock"] / cost
    wc = d["stock"] + sum(d["ar"]) + d["prepay"] - d["ap"] - d["contract"]
    parts = {}
    for name, (r, c, kind) in d["products"].items():
        p = sales * r / d["h1"][0]
        k = cost * c / d["h1"][1]
        parts[name] = [p, k, kind, stock_months, k * stock_months]
    periods = []
    lag = [(sales, cost)] * 3
    for year in range(2026, 2032):
        a = defaultdict(float)
        detail = {name: defaultdict(float) for name in parts}
        # 2027 年路径与 2028–31 年新采购成本收敛分开。
        fade = max(0, year - 2027) / 4 * s["fade"]
        for m in range(10 if year == 2026 else 1, 13):
            revenue = outlay = 0.0
            for name, row in parts.items():
                p, k, kind, qty, book = row
                vol = 1.0
                shock = 0.0
                if year == 2026:
                    vol = s["q4"]
                else:
                    if kind in ("mixed", "nand", "dram"):
                        vol = min(1 + s["demand"], 1 + s["supply"])
                        if s["scope"] == "all" or s["scope"] == kind:
                            shock = s["q1"] if year == 2027 and m <= 3 else s["level"]
                    elif kind == "mcu":
                        vol = 1 + s["mcu"]
                price = p * (1 + shock)
                raw = k * (1 + shock * s["pass"])
                # 同一公司各产品单位成本按原相对结构同比例调整至FY25总成本率锚。
                normal = k * sales / cost * d["fy25"][1] / d["fy25"][0] * (1 + shock)
                unit_cost = raw * (1 - fade) + normal * fade
                target = (
                    stock_months
                    * vol
                    * (
                        1
                        if year == 2026
                        else 1 + (s["stock"] - 1) * (m / 12 if year == 2027 else 1)
                    )
                )
                row[3], row[4], cogs, buy, loss = roll(
                    qty, book, vol, target, unit_cost, price
                )
                b = detail[name]
                b["volume"] += vol
                b["volume_effect"] += p * (vol - 1)
                b["price_effect"] += p * vol * shock
                b["revenue"] += price * vol
                b["cost"] += cogs
                b["loss"] += loss
                b["purchases"] += buy
                b["inventory"] = row[4]
                revenue += price * vol
                outlay += buy
            lag = (lag + [(revenue, outlay)])[-3:]
        for k in (
            "volume_effect",
            "price_effect",
            "revenue",
            "cost",
            "loss",
            "purchases",
            "inventory",
        ):
            a[k] = sum(b[k] for b in detail.values())
        rev = a["revenue"]
        rev3 = sum(z[0] for z in lag)
        buy3 = sum(z[1] for z in lag)
        a["ar"] = rev3 * (
            sum(d["ar"]) / (sales * 3) + (s["delay"] / 91.25 if year > 2026 else 0)
        )
        a["ap_net"] = buy3 * (d["ap"] - d["prepay"]) / (cost * 3)
        a["contract"] = rev3 * d["contract"] / (sales * 3)
        closing = a["inventory"] + a["ar"] - a["ap_net"] - a["contract"]
        a["delta_wc"] = closing - wc
        wc = closing
        months = 3 if year == 2026 else 12
        a["opex"] = (
            sum(d["expenses"][:2]) * rev / d["sales"]
            + sum(d["expenses"][2:]) * months / 9
        )
        a["ebit"] = rev - a["cost"] - a["opex"] - a["loss"]
        a["nopat"] = a["ebit"] - max(a["ebit"], 0) * tax
        a["interest"] = d["interest"] * months / 9
        a["da"] = sum(d["depr_h1"]) * months / 6
        a["capex"] = max(
            a["da"], rev * d["capex"] / d["sales"] + d["depr_h1"][1] * months / 6
        )
        a["fcff"] = a["nopat"] + a["da"] - a["capex"] - a["delta_wc"]
        periods.append(dict(year=year, parts=detail, **a))
    q = periods[0]
    fy26 = d["sales"] + q["revenue"]
    e26 = income9 + q["ebit"]
    return dict(
        code=x["code"],
        ticker=x["ticker"],
        scenario=s,
        periods=periods,
        fy26=fy26,
        ebit26=e26,
        stock_months=stock_months,
        sales_growth=periods[1]["revenue"] / fy26 - 1,
        ebit_growth=periods[1]["ebit"] / e26 - 1 if e26 > 0 else None,
        values=[value(d, periods, r) for r in x["rates"]],
    )
