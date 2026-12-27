"""给定变现/资金桥，反解末年起永久营业利润率差额。"""


def calculate(job, flow, perpetuity):
    t = job["tests"]
    f = job["last"]
    rows = []
    for x in job["rows"]:
        stress = x["stress"]
        old = t[stress]
        w, g, r = old["wacc"], old["g"], old["roic"]
        n = job["shares"]
        head = float(x["headroom"])
        anchor = float(x["price"])
        source = dict(
            exit_row=x["index"],
            code=x["code"],
            slot=x["period"] + x["method"],
            stress=stress,
            branch=x["branch"],
            spread=w - g,
        )
        if not (w > g >= 0 and r > g and old["last"] > 0):
            rows.append(dict(source, reverse="不适用"))
            continue
        slope = f["sales"] * (1 - f["tax"])
        a = slope * (1 - g / r) * (1 + w) ** (-f["days"] / 365)
        b = a * (1 + g) / (w - g)
        m = old["last"] / slope
        change = -head / (a + b)
        feasible = 0 < m + change <= 1
        record = dict(
            source,
            margin=m,
            change=change,
            required=m + change,
            reverse="唯一" if feasible else "无解",
            check=anchor + (head + change * (a + b)) / n if feasible else None,
            explicit_per_margin=a,
            tv_per_margin=b,
        )
        shocks = {k: shift for k, shift in job["shifts"].items()}
        if not shocks and stress == "基档":
            shocks["专项价差仅末年起"] = -t["专项"]["loss"]
        if not shocks:
            rows.append(record)
        for tag, shift in shocks.items():
            if not 0 < m + shift <= 1:
                rows.append(dict(record, scenario=tag, status="冲击后利润率不适用"))
                continue
            delta = (a + b) * shift
            after = head + delta
            value = anchor + after / n
            rows.append(
                dict(
                    record,
                    scenario=tag,
                    shock=shift,
                    ev_change=delta,
                    tv_after=old["terminal_pv"] + b * shift,
                    required_net_after=float(x["required"]) - delta,
                    head_after=after,
                    value=value,
                    covers=after >= 0,
                    flip=(head >= 0) != (after >= 0),
                    status="非正" if value <= 0 else "有值",
                )
            )
    return dict(code=job["code"], rows=rows)
