"""超额经营利润与增长共同衰减。项目级不可辨识，历史只校验每元销售的公司级差额。"""

from math import log, log1p, exp, ceil


def rate416(s):
    return log(0.5) / log(s) if 0 < s < 1 else None


def estimated416(history, at, w, bank):
    key = (at, w)
    if key not in bank:
        data = [r for r in history if r["closed"] <= at and r["length"] == 1]
        x = [r["p"] - w * r["k"] for r in data]
        y = [r["p1"] - w * r["k1"] for r in data]
        cov = sum(a * b for a, b in zip(x, y))
        var = sum(a * a for a in x)
        bank[key] = dict(
            coef=cov / var if var > 0 else None,
            n=len(x),
            firms=len({r["company"] for r in data}),
            last=max((r["closed"] for r in data), default=None),
        )
    return bank[key]


def breakdown416(x, w, speed, years):
    """增长逐年减慢；2029起超额利润按比例衰减，剩余收入仅赚资本成本。"""
    k = x["unit_k"]
    r = x["n"] / x["s"]
    excess = r - w * k
    v = 1 + w
    base = (x["bridge"] + (x["c27"] - x["k"]) / v + (x["n"] + k * x["s"]) / v**2) / x[
        "units"
    ]
    sales = x["s"]
    trace = []
    capital = 0
    for t in range(1, years + 1):
        nxt = sales * exp(log1p(x["g"]) * speed**t)
        capital += k * (nxt - sales) / v ** (t + 1)
        trace.append(nxt)
        sales = nxt

    def value(lam):
        q = lam / v
        # 2030 等各期逐年利润，扩张结束之后再加收敛的几何尾和
        rent = sum(s * q**i for i, s in enumerate(trace, 1)) + sales * q ** (
            years + 1
        ) / (1 - q)
        return base + excess * rent / (x["units"] * v**2)

    flat = base + excess * x["s"] / (w * v**2 * x["units"])
    result = dict(
        years=years,
        speed=speed,
        w=w,
        k=k,
        unit_roc=r / k if k > 0 else None,
        rent=excess,
        start=x["s"],
        end=sales,
        price=x["price"],
        zero=base,
        full=value(1),
        no_expansion=flat,
        capital_pv=capital,
    )
    price = x["price"]
    if capital > 0:
        need = w * (1 + (price - flat) * x["units"] / capital)
        result.update(new_required=need)
        # 另一个独立实验：存量利润不变，各批新资本只在前 L 年赚 2028 超额，随后仅赚 w。
        result["excess_pv"] = value(1) - flat
        if price <= flat:
            result["life"] = 0
        elif price < value(1):
            required = (price - flat) / (value(1) - flat)
            life = -log1p(-required) / log1p(w)
            L = ceil(life)
            result.update(
                fraction=required,
                life=L,
                life_exact=life,
                prior_life_price=flat + (value(1) - flat) * (1 - v ** (1 - L)),
                life_price=flat + (value(1) - flat) * (1 - v ** (-L)),
            )
    if excess <= 0:
        result["reason"] = "超额非正，不按正向衰减反解"
    elif price <= base:
        result.update(reason="超额立即归零仍覆盖", required=0)
    elif price > value(1):
        result["reason"] = "不衰减仍不足"
    else:
        a, b = 0, 1
        for _ in range(64):
            u = (a + b) / 2
            if value(u) < price:
                a = u
            else:
                b = u
        result.update(
            required=b, half=rate416(b), check=value(b), residual=value(b) - price
        )
    return result, value


def calculate(x, flow=None, perpetuity=None):
    bank = {}
    out = dict(code=x["code"], tests=[], stress=[], paths=[])
    for r in x["test"]:
        w = 0.10
        info = estimated416(x["history"], r["cut"], w, bank)
        e = r["p"] - w * r["k"]
        future = r["p1"] - w * r["k1"]
        k = info["coef"]
        row = dict(**r, **info, origin_e=e, future_e=future, change=future - e)
        if k is not None:
            row.update(
                transfer=k ** r["length"] * e,
                err=k ** r["length"] * e - future,
                flat=e - future,
                zero=-future,
            )
        out["tests"].append(row)
    if x.get("plan"):
        p = x["plan"]
        for w in (0.08, 0.1, 0.12):
            info = estimated416(x["history"], "20261228", w, bank)
            ref = info["coef"]
            if p["unit_k"] <= 0 or p["s"] < p["peak"] or p["g"] <= 0:
                out["stress"].append(
                    dict(w=w, **info, reason="收入未过峰值或单位投入、增长非正")
                )
                continue
            scenarios = {(5, 1.0), (10, 1.0), (5, p["rho"]), (10, p["rho"])}
            if str(w) in x["minimum"]:
                scenarios.add((x["minimum"][str(w)], 1.0))
            for yrs, pace in sorted(scenarios):
                a, calc = breakdown416(p, w, pace, yrs)
                q = ref if ref is not None and 0 <= ref <= 1 else None
                if q is not None:
                    a.update(proxy_value=calc(q), proxy_half=rate416(q))
                out["stress"].append(dict(a, **info))
                if w != 0.1:
                    continue
                for case, lam in [("cross", a.get("required")), ("peer", q)]:
                    if lam is None:
                        continue
                    for j in range(0, yrs + 1):
                        sales = p["s"] * exp(
                            log1p(p["g"]) * sum(pace**m for m in range(1, j + 1))
                        )
                        surplus = a["rent"] * lam**j
                        op_rate = surplus + p["unit_k"] * w
                        out["paths"].append(
                            dict(
                                year=2028 + j,
                                years=yrs,
                                speed=pace,
                                case=case,
                                coef=lam,
                                sales=sales,
                                op_rate=op_rate,
                                capital_rate=op_rate / p["unit_k"],
                                profit=op_rate * sales,
                                surplus=surplus,
                                reference=calc(lam),
                            )
                        )
    return out
