"""增量资本先投入、经营利润后回收；每条反解均从独立正算复核。物理分片只读输入。"""

from math import log1p, exp, expm1, ceil, log
from statistics import mean, median
from collections import defaultdict

RATES = (0.08, 0.10, 0.12)


def earnings412(ebit, tax):
    return ebit - max(0, ebit) * tax


def from_net412(n, tax):
    return n / (1 - tax) if n > 0 else n


def metric412(x, ops):
    equity = ops + x["bridge"]
    value = equity / x["units"]
    return dict(
        equity=equity,
        value=value,
        cover=value >= x["price"],
        surplus=equity - x["units"] * x["price"],
        mos=1 - x["price"] / value if value > 0 else None,
        space=value / x["price"] - 1,
    )


def next412(x, s, m, last, delay=0):
    ds = s - last["s"]
    peak = max(last["peak"], s)
    if x["kind"] == "gross":
        c = s * (1 - m)
        fee = x["variable"] * s + (x["ex"] - x["variable"]) * max(last["fee_peak"], s)
        op = s - c - fee
        steady = m - x["ex"]
    else:
        c = s * x["cost_rate"]
        fee = None
        op = m * s
        steady = m
    n = earnings412(op, x["tax"])
    fixed = x["kf"] * (peak - last["peak"])
    customer = ds * x["kd"] + s * delay / 365 - last["delay_cost"]
    stock = (c - last["cost"]) * x["ki"]
    k = fixed + customer + stock
    no_mix = (last["n"] / last["s"]) * ds
    unit = x["kf"] + x["kd"] + x["ki"] * (c / s) + delay / 365
    return dict(
        s=s,
        cost=c,
        m=m,
        op=op,
        n=n,
        fees=fee,
        peak=peak,
        fee_peak=max(last["fee_peak"], s),
        g=s / last["s"] - 1,
        delta_sales=ds,
        delta_gm=m - last["m"],
        delayed=delay,
        delay_cost=s * delay / 365,
        fixed=fixed,
        customer=customer,
        stock=stock,
        k=k,
        cash=n - k,
        delta_n=n - last["n"],
        scale_effect=no_mix,
        rate_effect=n - last["n"] - no_mix,
        delta_roc=(n - last["n"]) / k if k > 0 else None,
        reinvest=k / n if n > 0 else None,
        unit_k=unit,
        unit_roc=earnings412(steady, x["tax"]) / unit if unit > 0 else None,
    )


def begin412(x):
    s, m = x["sales"], x["margin"]
    return dict(
        year=2027,
        s=s,
        m=m,
        g=x["g1"],
        op=x["core"],
        n=x["net"],
        cash=x["cash"],
        k=x["net"] - x["cash"],
        cost=s * (1 - m if x["kind"] == "gross" else x["cost_rate"]),
        peak=max(x["run"], s),
        fee_peak=s,
        delay_cost=0,
    )


def trajectory412(x, *, s2=None, m2=None, rho=None, alpha=None, delay=0):
    rows = [begin412(x)]
    s = x["base_s"] if s2 is None else s2
    m = x["base_m"] if m2 is None else m2
    for year in range(2028, 2034):
        last = rows[-1]
        if year > 2028:
            s = last["s"] * exp((x["rho"] if rho is None else rho) * log1p(last["g"]))
            m = x["h"] + (last["m"] - x["h"]) * (x["alpha"] if alpha is None else alpha)
        rows.append(dict(year=year, **next412(x, s, m, last, delay)))
    return rows


def pv412(x, rows, w, *, lag=0, terminal=None):
    # t=0对应26年底，27年的全部净现金用已封版口径，28年增量投入于27年末。
    n_years = len(rows)
    op = rows[0]["cash"] / (1 + w) + sum(
        r["n"] / (1 + w) ** i for i, r in enumerate(rows[1:], 2)
    )
    invest = sum(r["k"] / (1 + w) ** (i + lag) for i, r in enumerate(rows[1:], 1))
    running = rows[0]["cash"]
    hole = max(-running, 0)
    for r in rows[1:]:
        hole = max(hole, r["k"] - running)
        running += r["cash"]
        hole = max(hole, -running)
    end = rows[-1]
    last = end if terminal is None else terminal
    tax = x["tax"]
    net = last["n"]
    close = 0 if terminal is None else terminal["k"]
    explicit = op - invest - close / (1 + w) ** n_years
    gap = x["units"] * x["price"] - x["bridge"] - explicit
    crit = gap * w * (1 + w) ** n_years
    out = dict(
        w=w,
        explicit=explicit,
        pv_net_and_c27=op,
        pv_k=invest,
        reset_k=close,
        end_sales=end["s"],
        end_margin=last["m"],
        end_net=net,
        need_net=crit,
        need_op_margin=from_net412(crit, tax) / end["s"],
        years=n_years,
        net_flow=running,
        hole=hole,
    )
    if net <= 0:
        return dict(out, reason="稳态经营利润非正")
    tv = net / w / (1 + w) ** n_years
    ev = explicit + tv
    return dict(
        out, ev=ev, tv=tv, tv_ratio=tv / ev if ev > 0 else None, **metric412(x, ev)
    )


def years412(gap, first, ratio):
    """需额外 n 期、以 first 为首项的等比增量。递减序列在极限处不报有限年。"""
    if gap <= 0:
        return 0
    if first <= 0:
        return None
    if ratio == 1:
        n = gap / first
    else:
        z = gap * (ratio - 1) / first
        if z <= -1:
            return None
        n = log1p(z) / log(ratio)
    return round(n) if abs(n - round(n)) < 1e-11 else ceil(n)


def scale_pv412(x, a, g, w, years):
    k = a["unit_k"]
    rate = a["n"] / a["s"]
    # 固定经营利润率、资本强度；扩张于期初付款。增长为零时不投入。
    begin = pv412(x, [begin412(x), a], w)["ev"]
    r = (1 + g) / (1 + w)
    term = a["s"] * g * (rate / w - k) / (1 + w) ** 2
    return begin + term * (years if r == 1 else expm1(years * log(r)) / (r - 1))


def duration412(x, base, w, label):
    # 只在已达到新产能基数后做不变投入强度的扩张门槛。
    a = base[1]
    if a["n"] <= 0 or a["peak"] > a["s"] or a["g"] <= 0:
        yield (
            "duration",
            dict(w=w, capital=label, reason="未到高水位或非正增长、利润"),
        )
        return
    g = a["g"]
    k = a["unit_k"]
    spread = a["n"] / a["s"] / w - k
    initial = scale_pv412(x, a, g, w, 0)
    need = x["price"] * x["units"] - x["bridge"]
    first = a["s"] * g * spread / (1 + w) ** 2
    num = years412(need - initial, first, (1 + g) / (1 + w))
    common = dict(
        w=w,
        capital=label,
        g=g,
        k=k,
        net_margin=a["n"] / a["s"],
        unit_roc=a["unit_roc"],
        first_pv=first,
        immediate=(initial + x["bridge"]) / x["units"],
        begin_sales=a["s"],
        hold=num,
        min_gm_for_add=x["ex"] + w * k / (1 - x["tax"]),
    )
    if x["kind"] == "gross":
        # 变动毛利也改变单位存货投入，反算联动后的盈亏线
        den = 1 - x["tax"] + w * x["ki"]
        common["min_gm_for_add"] = (
            (x["ex"] * (1 - x["tax"]) + w * (x["kf"] + x["kd"] + x["ki"])) / den
            if den > 0
            else None
        )
    if num is None:
        yield "duration", dict(common, reason="增量回报不足或收敛上界不足")
    else:
        rows = base[:2]
        for i in range(num):
            rows.append(
                dict(
                    year=2029 + i,
                    **next412(x, rows[-1]["s"] * (1 + g), a["m"], rows[-1]),
                )
            )
        v = pv412(x, rows, w)
        prev = pv412(x, rows[:-1], w) if num else {}
        yield (
            "duration",
            dict(
                common,
                through=2028 + num,
                required_s=rows[-1]["s"],
                prior=prev.get("value"),
                value=v["value"],
                net_flow=v["net_flow"],
                peak_gap=v["hole"],
                last_cash=rows[-1]["cash"],
                algebra_gap=(scale_pv412(x, a, g, w, num) - v["ev"]) / x["units"],
            ),
        )
    for years in (3, 5):
        if need <= initial:
            b = 0.0
        elif spread <= 0:
            yield "required", dict(common, years=years, reason="正增长不增加价值")
            continue
        else:
            lo, b = 0.0, 1.0
            while scale_pv412(x, a, b, w, years) < need:
                b *= 2
            for _ in range(65):
                mid = (lo + b) / 2
                if scale_pv412(x, a, mid, w, years) < need:
                    lo = mid
                else:
                    b = mid
        path = base[:2]
        for i in range(years):
            path.append(
                dict(
                    year=2029 + i,
                    **next412(x, path[-1]["s"] * (1 + b), a["m"], path[-1]),
                )
            )
        pv = pv412(x, path, w)
        yield (
            "required",
            dict(
                common,
                years=years,
                g_required=b,
                sales=path[-1]["s"],
                price_check=pv["value"],
                delta=pv["value"] - x["price"],
                hole=pv["hole"],
                already=initial >= need,
            ),
        )


def cycle412(x, w, case):
    # 27年收入和利润固定一整年。H=0从28年起转为新稳态；H=1则从29年起。
    s, m = x["sales"], x["margin"]
    h = x["h"]
    n = x["net"]
    new_s = s if case == "cost" else s * (1 - m) / (1 - h)
    new = next412(x, new_s, h, begin412(x))
    take = new["n"]
    target = x["price"] * x["units"]
    high = (x["cash"] + n / w) / (1 + w) + x["bridge"]
    change = (n - take) / w + new["k"]
    low = high - change / (1 + w)
    if low >= target:
        years = 0
    elif high <= target or change <= 0:
        years = None
    else:
        years = years412(target - low, change * w / (1 + w) ** 2, 1 / (1 + w))
    demand = (target - x["bridge"]) * (1 + w) - x["cash"]

    # 反解 H=0 的盈亏平衡毛利，允许营运资本随价格/成本联动。
    def check(margin):
        if case == "price":
            sale = s * (1 - m) / (1 - margin)
        else:
            sale = s
        r = next412(x, sale, margin, begin412(x))
        return r["n"] / w - r["k"] - demand

    a, b = h, m
    threshold = None
    if check(a) <= 0 <= check(b):
        for _ in range(60):
            mid = (a + b) / 2
            if check(mid) < 0:
                a = mid
            else:
                b = mid
        threshold = b
    meta = dict(
        w=w,
        shock=case,
        s1=s,
        peak=m,
        normal=h,
        s2=new_s,
        net_before=n,
        net_after=take,
        delta_k=new["k"],
        cash_reset=new["cash"],
        k_customer=new["customer"],
        k_inventory=new["stock"],
        retention=take / n,
        high=high / x["units"],
        required=years,
        gm_needed=threshold,
        gm_gap=check(threshold) / (1 + w) / x["units"]
        if threshold is not None
        else None,
        no_release=(min(new["k"], 0) / (1 + w) + low) / x["units"],
    )
    for i in sorted(
        set([0, 1, 2, 3, 5] + ([years, max(0, years - 1)] if years is not None else []))
    ):
        v = high - change / (1 + w) ** (1 + i)
        yield dict(meta, keep=i, through=2027 + i, **metric412(x, v - x["bridge"]))


def transfer412(x):
    for d in x["donors"]:
        sales = x["base_s"] * exp(d["ds"])
        mar = x["base_m"] + d["dm"]
        record = dict(**d, g=sales / x["sales"] - 1, s=sales, m=mar)
        if mar > 1:
            yield dict(record, reason="毛利超过100%")
            continue
        seq = trajectory412(x, s2=sales, m2=mar)
        r = seq[1]
        last = seq[-1]
        pv = pv412(x, seq, 0.1)
        yield dict(
            record,
            n=r["n"],
            k=r["k"],
            cash=r["cash"],
            gp=sales * mar,
            s30=seq[3]["s"],
            n30=seq[3]["n"],
            cash30=seq[3]["cash"],
            s33=last["s"],
            n33=last["n"],
            value=pv.get("value"),
            reason=pv.get("reason"),
        )


def expected412(rows):
    if not rows:
        return
    for metric in (
        "s",
        "m",
        "g",
        "gp",
        "n",
        "k",
        "cash",
        "s30",
        "n30",
        "cash30",
        "s33",
        "n33",
        "value",
    ):
        values = defaultdict(list)
        years = defaultdict(list)
        for v in rows:
            if v.get(metric) is not None:
                values[v["firm"]].append(v[metric])
                years[v["year"]].append(v[metric])
        all_values = sorted(q for vs in values.values() for q in vs)
        if not all_values:
            yield dict(item=metric, total=len(rows), n=0)
            continue
        m = mean(all_values)
        firms = [mean(v) for v in values.values()]
        rec = dict(
            item=metric,
            total=len(rows),
            n=len(all_values),
            firms=len(firms),
            mean=m,
            median=median(all_values),
            minimum=min(all_values),
            maximum=max(all_values),
            firm_equal=mean(firms),
            positive=sum(q > 0 for q in all_values),
        )
        for k, group in [("firm", values), ("year", years)]:
            if len(group) > 1:
                skip = [
                    (sum(all_values) - sum(v)) / (len(all_values) - len(v))
                    for v in group.values()
                ]
                rec[k + "_lo"] = min(skip)
                rec[k + "_hi"] = max(skip)
        yield rec


def calculate(x, flow=None, perpetuity=None):
    c = x["code"]
    a = x["base_s"]
    m = x["base_m"]
    g = x["base_g"]
    cases = {
        "link": {},
        "flat": dict(s2=x["sales"], m2=x["margin"], rho=0, alpha=1),
        "stop28": dict(rho=0, alpha=1),
        "cash30": dict(delay=30),
        "normal28": dict(m2=x["h"], alpha=1),
        "no_growth29": dict(rho=0),
        "no_fade_m": dict(alpha=1),
    }
    if x["kind"] == "gross":
        cases["organic"] = dict(
            s2=x["sales"] * exp(x["rho"] * log1p(x["g1"])),
            m2=x["h"] + x["alpha"] * (x["margin"] - x["h"]),
        )
        if x["pair_n"]:
            cases["flat2"] = dict(s2=x["sales"], m2=x["margin"])
    else:
        cases["self"] = dict(rho=x["self_rho"])
        cases["broker_shift"] = dict(m2=m + x["shift"])
    for b in x["rows"]:
        cases[b["key"]] = dict(s2=x["sales"] * (1 + b["growth"]), m2=b["margin"])
    # 费率分解仅用于“价格冲击 vs 成本冲击”；统一的比较不更换估值分母。
    result = defaultdict(list)
    base = trajectory412(x)
    for case, kwargs in cases.items():
        seq = base if case == "link" else trajectory412(x, **kwargs)
        for r in seq:
            result["annual"].append(dict(case=case, **r))
        for w in RATES:
            result["values"].append(dict(case=case, **pv412(x, seq, w)))
    earlier = dict(x, **x["prior"])
    alt = trajectory412(earlier)
    result["annual"].extend(dict(case="capital_annual", **r) for r in alt)
    for w in RATES:
        result["values"].append(dict(case="end_paid", **pv412(x, base, w, lag=1)))
        end = base[-1]
        result["values"].append(
            dict(
                case="terminal_reset",
                **pv412(x, base, w, terminal=next412(x, end["s"], x["h"], end)),
            )
        )
        result["values"].append(dict(case="capital_annual", **pv412(earlier, alt, w)))
        for capital, inputs, seq in [("sep26", x, base), ("annual", earlier, alt)]:
            for kind, row in duration412(inputs, seq, w, capital):
                result[kind].append(row)
        if x["group"] == "memory":
            for side in ("cost", "price"):
                result["cycle"].extend(cycle412(x, w, side))
    result["replay"] = list(transfer412(x))
    result["expect"] = list(expected412(result["replay"]))
    row = base[1]
    result["reference"].append(
        dict(
            s28=a,
            growth=g,
            m28=m,
            tax=x["tax"],
            net=row["n"],
            cash=row["cash"],
            k=row["k"],
            unit_k=row["unit_k"],
            unit_roc=row["unit_roc"],
            days=row["cash"] * 365 / a,
            days_joint=(row["cash"] + x["cash"]) * 365 / a,
        )
    )
    return dict(
        code=c, **{k: [dict(ticker=c, **v) for v in vs] for k, vs in result.items()}
    )
