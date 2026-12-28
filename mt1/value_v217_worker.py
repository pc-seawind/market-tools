"""独立增量片，只读原列和已算的显性现金流。"""

from decimal import Decimal
from statistics import median


def num(x):
    return Decimal(str(x))


def finance(job):
    h, q = job["h1"], job["m9"]
    row = dict(job["info"])
    for tag, cols in [("h1", h), ("m9", q)]:
        for k, c in cols.items():
            row[tag + "_" + k] = c["value"] if c and c["unit"] == "元" else None
    for k in h:
        a, b = row.get("h1_" + k), row.get("m9_" + k)
        row["q3_" + k] = (
            str(num(b) - num(a))
            if None not in (a, b) and row["bridge"] == "同口径倒挤"
            else None
        )
    for tag in ["h1", "m9", "q3"]:
        a, b = row.get(tag + "_cfo"), row.get(tag + "_capex")
        row[tag + "_after"] = str(num(a) - num(b)) if None not in (a, b) else None
    evidence = job["leases"]
    for k, v in evidence.items():
        row[k] = v["value"]
    if "outflow" in row and "financing" in row:
        row["outside_financing_line"] = str(num(row["outflow"]) - num(row["financing"]))
    return dict(row=row)


def normal(history, years):
    data = [history.get(str(i) + "1231", {}) for i in range(2026 - years, 2026)]
    row = dict(years=years)
    if not all((r.get("revenue") or 0) > 0 for r in data):
        return dict(row, reason="缺可比完整年度收入")
    for field, metric in [
        ("gross", "grossprofit_margin"),
        ("dedt", "profit_dedt"),
        ("cash", "n_cashflow_act"),
        ("investment", "capex"),
        ("residual", None),
    ]:
        if metric:
            vals = [r.get(metric) for r in data]
        else:
            vals = [
                r["n_cashflow_act"] - r["capex"]
                if None not in (r.get("n_cashflow_act"), r.get("capex"))
                else None
                for r in data
            ]
        if None in vals:
            row[field + "_missing"] = True
            continue
        ratios = [
            v / 100 if field == "gross" else v / r["revenue"]
            for v, r in zip(vals, data)
        ]
        row[field + "_median"] = median(ratios)
        row[field + "_pool"] = sum(
            v * r["revenue"] for v, r in zip(ratios, data)
        ) / sum(r["revenue"] for r in data)
        row[field + "_fy25"] = ratios[-1]
        row[field + "_positive"] = sum(v > 0 for v in ratios)
        omit = [median(ratios[:i] + ratios[i + 1 :]) for i in range(years)]
        row[field + "_loo_min"] = min(omit)
        row[field + "_loo_max"] = max(omit)
    return row


def tail(old, last, n, price, change):
    """保持至2030年的显性期及桥；只换2031末年及以后。"""
    w, g, r = old["wacc"], old["g"], old["roic"]
    if not (w > g >= 0 and r > g):
        return dict(reason="资本或再投资无效")
    u = last["sales"] * (1 - last["tax"])
    if u <= 0 or old["last"] <= 0:
        return dict(reason="稳态利润非正")
    m = old["last"] / u
    a = (1 - g / r) / (1 + w) ** (last["days"] / 365)
    b = a * (1 + g) / (w - g)
    k = u * (a + b) / n
    critical = m + (price - old["value"]) / k
    out = dict(
        old=old["value"],
        wacc=w,
        g=g,
        roic=r,
        retention=g / r,
        margin=m,
        shift=change,
        critical=critical,
    )
    if not 0 < m + change <= 1:
        return dict(out, reason="正常化后经营率不适用")
    v = old["value"] + k * change
    tv = old["terminal_pv"] + u * b * change
    ev = old["ev"] + k * change * n
    core = v - tv / n
    return dict(
        out,
        value=v,
        nonpositive=v <= 0,
        covers=v >= price,
        safety=1 - price / v if v > 0 else None,
        space=v / price - 1,
        terminal_pv=tv,
        terminal_share=tv / ev if ev else None,
        without_terminal=core,
        required_tail=(price - core) * n,
        reverse=old["value"] + k * (critical - m) if 0 < critical <= 1 else None,
        flip=(v >= price) != (old["value"] >= price),
    )


def cycles(job):
    stats = [normal(job["periods"], n) for n in (3, 5)]
    paths = []
    for case in job["cases"]:
        for key in ("基档", "联合"):
            test = case["tests"].get(key, {})
            for h in stats:
                out = dict(
                    slot=case["slot"],
                    status=case["status"],
                    stress=key,
                    years=h["years"],
                    price=job["price"],
                )
                if not job["comparable"]:
                    out.update(reason="合并或业务断点，留历史不推稳态")
                elif case["status"] == "上市不足":
                    out.update(reason="上市不足")
                elif test.get("value") is None or not case["last"]:
                    out.update(reason=test.get("reason") or "无原路径")
                elif "gross_median" not in h:
                    out.update(reason="年度毛利缺列")
                else:
                    out.update(
                        tail(
                            test,
                            case["last"],
                            job["shares"],
                            job["price"],
                            h["gross_median"] - h["gross_fy25"],
                        )
                    )
                paths.append(out)
    return dict(stats=stats, paths=paths)


def exit_rows(job):
    rows = []
    for rec in job["conditions"]:
        after = num(rec["net_total"]) + num(job["market_delta"])
        shares = num(job["shares"])
        need = num(rec["required"]) + (num(job["close"]) - num(rec["price"])) * shares
        for paid in job["advance"]:
            for retain in (True, False):
                required = need + paid + (0 if retain else max(num(rec["retained"]), 0))
                slack = after - required
                rows.append(
                    dict(
                        slot=rec["period"] + rec["method"],
                        branch=rec["branch"],
                        ref=rec["exit_row"],
                        previous_price=rec["price"],
                        close=job["close"],
                        required_before=rec["required"],
                        recognized=retain,
                        paid=paid,
                        net_before=rec["net_total"],
                        market_delta=job["market_delta"],
                        net=str(after),
                        need=str(required),
                        headroom=str(slack),
                        covers=slack >= 0,
                        net_fraction=str(required / after) if after else None,
                        critical_cost=str(slack) if slack >= 0 else None,
                        per_share=str(num(job["close"]) + slack / shares),
                        need_after_other=str(
                            required - num(rec["other_net"]) - num(job["market_delta"])
                        ),
                    )
                )
    return dict(exit=rows)


def calculate(job, flow, perpetuity):
    return dict(
        code=job["code"],
        ticker=job["ticker"],
        **{"f": finance, "c": cycles, "a": exit_rows}[job["type"]](job),
    )
