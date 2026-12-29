"""两年回放、经营投入的时变斜率、价格要求与同组连续高增长支持。"""

from statistics import mean
from math import exp, log1p

if __name__ != "__main__":
    from .growth_v411_fit import slope411, fit411
    from .growth_v412_worker import (
        next412,
        begin412,
        pv412,
        earnings412,
        RATES,
    )

COEFFS = ("kf", "kd", "ki")


def project413(a, learn, horizon, cut):
    eligible = [p for p in learn if p["horizon"] == horizon and p["label"] <= cut]
    if "h" not in a or not eligible:
        return
    info = dict(
        horizon=horizon,
        last=max(p["label"] for p in eligible),
        n=len(eligible),
        firms=len({r["ticker"] for r in eligible}),
        cut=cut,
    )
    for k in COEFFS:
        delta = slope411(eligible, "dev_" + k, "next_" + k)
        if delta is None:
            return
        a0 = a["med_" + k]
        info.update(
            {k: a0 + delta * a["dev_" + k], "med_" + k: a0, "slope_" + k: delta}
        )
    return info


def validation413(x, r):
    past = [
        q
        for q in x["pairs"]
        if q["ticker"] != r["ticker"] and not q["held"] and q["label"] <= r["cut"]
    ]
    a = r["a"]
    sales = r["p2"]
    m = r["m2"]
    k = project413(a, x["training"], 2, r["cut"]) if a else None
    actual = r["actual2"]
    meta = dict(
        origin=r["origin"],
        cut=r["cut"],
        group=r["group"],
        known=r["known"],
        label=r["label"],
        held=r["held"],
        history=len(past),
        last=max((d["label"] for d in past), default=None),
    )

    def one(mode, s, mg, coef, op=None, increment=None):
        o = dict(
            meta,
            method=mode,
            sales=s,
            m=mg,
            sales_err=s / actual - 1,
            margin_err=mg - r["gm2"],
        )
        if not a or a["ex"] is None or not coef or coef["kf"] < 0:
            return o
        f = max(0, s - max(a["annual_q3"], r["p1"]))
        if op is None:
            op = s * (mg - a["ex"])
        if increment is None:
            increment = (
                f * coef["kf"]
                + coef["kd"] * (s - r["p1"])
                + coef["ki"] * (s * (1 - mg) - r["p1"] * (1 - r["m1"]))
            )
        o.update(op=op, k=increment)
        if "op" in r:
            o["op_err"] = (op - r["op"]) / actual
        if "dk" in r:
            o["k_err"] = (increment - r["dk"]) / actual
        if "cash" in r:
            cash = earnings412(op, 0.2) - increment
            o.update(cash=cash, cash_err=(cash - r["cash"]) / actual)
        if coef is k:
            o.update(k_usable=k["n"], k_latest=k["last"])
        return o

    yield one("report", sales, m, a)
    yield one("hold", r["p1"], r["m1"], a)
    yield one("no_capital", sales, m, a, increment=0.0)
    if k and k["kf"] >= 0:
        yield one("capital", sales, m, k)
    if "mref" in r:
        f = fit411(x["labels"], r["cut"])
        if f["margin"] is not None and f["growth"] is not None:
            h = r["mref"]
            f_s = r["p1"] * exp(f["growth"] * log1p(r["g1"]))
            f_m = h + f["margin"] * (r["m1"] - h)
            yield dict(one("annual", f_s, f_m, a), fit_latest=f["last"])
    if past:
        sims = [
            one(
                "example",
                sales * q["actual2"] * q["p1"] / (q["actual1"] * q["p2"]),
                m + q["gm2"] - q["gm1"] - q["m2"] + q["m1"],
                a,
            )
            for q in past
        ]
        vectors = (
            "sales",
            "m",
            "sales_err",
            "margin_err",
            "op",
            "k",
            "cash",
            "op_err",
            "k_err",
            "cash_err",
        )
        yield dict(
            meta,
            method="transferred",
            **{key: mean(b[key] for b in sims) for key in vectors if key in sims[0]},
        )


def runs413(x, rates):
    for mark in rates:
        for n in range(1, 7):
            sample = [t for t in x["trails"] if len(t["seq"]) > n]
            starters = [t for t in sample if t["seq"][0] >= mark]
            kept = [t for t in starters if min(t["seq"][1 : n + 1]) >= mark]
            avg = [
                t
                for t in starters
                if sum(log1p(z) for z in t["seq"][1 : n + 1]) / n >= log1p(mark)
            ]
            yield dict(
                threshold=mark,
                additional=n,
                full=len(sample),
                starts=len(starters),
                starters=len({q["firm"] for q in starters}),
                kept=len(kept),
                cagr=len(avg),
                kept_ids=";".join(v["firm"] + ":" + str(v["year"]) for v in kept),
                censored=sum(
                    t["seq"][0] >= mark and len(t["seq"]) <= n for t in x["trails"]
                ),
            )


def gap413(x, start, two, three, years, rate):
    rows = [start]
    for i in range(years + 1):
        ratios = two if not i else three
        d = next412(
            dict(x, **{key: ratios[key] for key in COEFFS}),
            rows[-1]["s"] * (1 + rate),
            x["base_m"],
            rows[-1],
        )
        rows.append(dict(year=2028 + i, **d))
    return rows


def critical413(x, base, two, three):
    # 直接对 2028 年后的增长持续期做前推；不是外推企业的可实现年数。
    for w in RATES:
        for n in range(0, 7):
            rows = gap413(x, base[0], two, three, n, x["base_g"])
            s = rows[-1]
            v = pv412(x, rows, w)
            yield dict(
                w=w,
                years=n,
                g=x["base_g"],
                op=s["op"],
                s=s["s"],
                value=v.get("value"),
                net=s["n"],
                unit_roc=s["unit_roc"],
                cash=s["cash"],
                cover=v.get("cover"),
                reason=v.get("reason"),
                hole=v["hole"],
            )


def cash_strength413(x, start, w):
    # 利润率与周转均按该年的单位经济；下一年同利润率且收入处在高水位时。
    a = x["cash"] + x["net"] / w
    last = begin412(x)
    pv_scale = pv_margin = pv_k = 0
    out = []
    for j, r in enumerate(start[1:], 1):
        pv_scale += r["scale_effect"] / w / (1 + w) ** j
        pv_margin += r["rate_effect"] / w / (1 + w) ** j
        pv_k += r["k"] / (1 + w) ** j
        out.append(
            dict(
                year=r["year"],
                w=w,
                scale=pv_scale / x["units"],
                profitability=pv_margin / x["units"],
                investment=-pv_k / x["units"],
                stop27=(a / (1 + w) + x["bridge"]) / x["units"],
                value=(a / (1 + w) + x["bridge"] + pv_scale + pv_margin - pv_k)
                / x["units"],
                new_money=r["k"],
                gross_effect=r["delta_n"] / w,
                net_created=r["delta_n"] / w - r["k"],
                funding_after=last["n"] - r["k"],
            )
        )
        last = r
    return out


def earnings_strength413(z, base):
    # 反解在同样销售路径下，28年起每一年持平的经营费后利润率。
    for w in RATES:
        pv_sales = (
            sum(r["s"] / (1 + w) ** i for i, r in enumerate(base[1:], 2))
            + base[-1]["s"] / w / (1 + w) ** 7
        )

        def equity(m):
            r = base[:1]
            for v in base[1:]:
                r.append(dict(year=v["year"], **next412(z, v["s"], m, r[-1])))
            return pv412(z, r, w)

        # 变动的是整段经营率，营运资金按原毛利成本轨迹不变，差额只走经营费用。
        pv = pv412(z, base, w)
        target = z["price"] * z["units"] - z["bridge"]
        need = (target - z["cash"] / (1 + w) + pv["pv_k"]) / pv_sales
        needed = need if need < 0 else need / (1 - z["tax"])
        constant = (pv["ev"] - z["cash"] / (1 + w) + pv["pv_k"]) / pv_sales
        margin = constant if constant < 0 else constant / (1 - z["tax"])
        result = dict(
            w=w,
            required_op=needed,
            equivalent=margin,
            gap=needed - margin,
            baseline=pv["value"],
            pv_sales=pv_sales,
            fully_solved=(
                earnings412(needed, z["tax"]) * pv_sales
                + z["cash"] / (1 + w)
                - pv["pv_k"]
                + z["bridge"]
            )
            / z["units"],
        )
        if z["kind"] == "gross":
            # 毛利口径另反推：成本亦改变，按对应存货比例重新传到投入。
            lo = z["ex"]
            if equity(1.0)["value"] >= z["price"]:
                hi = 1.0
                for _ in range(58):
                    mid = (lo + hi) / 2
                    test = equity(mid)
                    if test.get("value") is None or test["value"] < z["price"]:
                        lo = mid
                    else:
                        hi = mid
                result.update(need_gm=hi, gm_check=equity(hi)["value"])
            else:
                result["gm_reason"] = "毛利即使100%也不足"
        yield result


def calculate(x, flow=None, perpetuity=None):
    c = x["code"]
    dst = {
        k: []
        for k in (
            "valid",
            "efficiency",
            "history",
            "runs",
            "projections",
            "comp",
            "component",
            "boundary",
            "strength",
        )
    }

    def add(k, values):
        dst[k].extend(dict(ticker=c, **v) for v in values)

    for item in x["pairs"]:
        if item["ticker"] == c:
            add("valid", validation413(x, item))
    if "target" in x:
        z = x["target"]
        a = x["a"]
        base = [r for r in x["seq"] if r["case"] == "link"]
        plan = [project413(a, x["training"], j, "20261228") for j in (1, 2, 3)]
        add("efficiency", plan)
        add("runs", runs413(x, [z["g1"], z["base_g"]]))
        add(
            "history",
            (
                dict(
                    firm=v["firm"],
                    year=v["year"],
                    series=";".join(str(s) for s in v["seq"]),
                )
                for v in x["trails"]
                if v["seq"][0] >= min(z["g1"], z["base_g"])
            ),
        )
        for w in RATES:
            add("component", cash_strength413(z, base, w))
        add("strength", earnings_strength413(z, base))
        if min(m["kf"] for m in plan[1:]) < 0:
            add("comp", [dict(reason="预测固定资产投入为负，未算")])
        else:
            seq = base[:1]
            for i, r in enumerate(base[1:]):
                k = plan[1] if i == 0 else plan[2]
                arg = dict(z, **{key: k[key] for key in COEFFS})
                seq.append(
                    dict(year=r["year"], **next412(arg, r["s"], r["m"], seq[-1]))
                )
            add("projections", seq[1:])
            add("comp", [pv412(z, seq, w) for w in RATES])
            add("boundary", critical413(z, base, plan[1], plan[2]))
    return dict(code=c, **dst)
