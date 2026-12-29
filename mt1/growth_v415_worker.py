"""增长是否能持续：反解半衰期，并在同公司年传递连续两年的误差。"""

from math import exp, log, log1p, expm1
from statistics import mean, median

if __name__ != "__main__":
    from .growth_v412_worker import RATES, begin412, next412, pv412, trajectory412
    from .growth_v411_fit import slope411


def half415(persistence):
    return log(0.5) / log(persistence) if 0 < persistence < 1 else None


def cross415(evaluate, price):
    """仅用于已证明递增的两个一维问题。允许刚好等于不衰减边界。"""
    floor, ceiling = evaluate(0), evaluate(1)
    answer = dict(floor=floor, ceiling=ceiling)
    if floor >= price:
        return dict(answer, reason="立即停止已覆盖", alpha=0)
    if ceiling < price:
        return dict(answer, reason="不衰减仍不足")
    lo, hi = 0.0, 1.0
    for _ in range(58):
        mid = (lo + hi) / 2
        if evaluate(mid) < price:
            lo = mid
        else:
            hi = mid
    return dict(answer, alpha=hi, half=half415(hi), gap=evaluate(hi) - price)


def fixed415(x, b, w, decay, years):
    """从28年末的经营规模起，不变净利率和单位增量投入；每年增长对数递减。"""
    level = b["s"]
    sale = level
    gain = b["n"] / level / w - b["unit_k"]
    cash = x["cash"] / (1 + w) + (b["n"] / w - b["k"]) / (1 + w)
    pace = log1p(b["g"])
    for j in range(1, years + 1):
        inc = sale * expm1(pace * decay**j)
        cash += inc * gain / (1 + w) ** (1 + j)
        sale += inc
    return dict(value=(x["bridge"] + cash) / x["units"], end=sale)


def scale415(x, b, w, years):
    spread = b["n"] / b["s"] / w - b["unit_k"]
    r = dict(
        w=w, years=years, spread=spread, reference=x["rho"], ref_half=half415(x["rho"])
    )
    if b["g"] <= 0 or b["s"] < b["peak"] or spread <= 0:
        return dict(r, reason="正增长不增加价值，或未过高水位")

    def trial(a):
        return fixed415(x, b, w, a, years)["value"]

    need = cross415(trial, x["price"])
    if need.get("alpha") is not None:
        k = need["alpha"]
        need.update(
            g29=expm1(log1p(b["g"]) * k), end=fixed415(x, b, w, k, years)["end"]
        )
    return dict(r, ref_value=trial(x["rho"]), **need)


def memory415(x, w, mode, alpha):
    """2028年起，保持销量/成本或销售额，毛利回归至历史中位。计入库存与回款传导。"""
    s = x["sales"]
    h = x["h"]
    gap = x["margin"] - h
    tau = 1 - x["tax"]
    if mode == "cost":
        # 截至27年末：N按同一毛利增量线性变动，存货相关占用在期初按成本增加。
        base = tau * s * (h - x["ex"])
        ops = base / w + tau * s * gap * alpha / (1 + w - alpha)
        cash = ops - x["ki"] * s * gap * (1 - alpha) * (1 + w) / (1 + w - alpha)
    else:
        # COGS和固定投入不变；将变动收入部分的应收首差按年初投入望远镜展开。
        cost = s * (1 - x["margin"])
        reset = cost / (1 - h)
        base = tau * (
            (1 - x["variable"]) * reset - cost - s * (x["ex"] - x["variable"])
        )
        delta = sum(
            (cost / (1 - h - gap * alpha**j) - reset) / (1 + w) ** j
            for j in range(1, 501)
        )
        cash = (
            base / w
            + x["kd"] * (s - reset)
            + (tau * (1 - x["variable"]) - w * x["kd"]) * delta
        )
    return (x["bridge"] + (x["cash"] + cash) / (1 + w)) / x["units"]


def decay415(x, w, mode):
    a = begin412(x)
    sale = a["s"] if mode == "cost" else a["cost"] / (1 - x["h"])
    r = next412(x, sale, x["h"], a)
    if (
        r["n"] <= 0
        or x["h"] >= x["margin"]
        or min(
            1 - x["tax"] + w * x["ki"],
            (1 - x["tax"]) * (1 - x["variable"]) - w * x["kd"],
        )
        <= 0
    ):
        raise ValueError("并非全程正经营利润或单调毛利回落")
    q = x["alpha"]
    if not 0 < q < 1:
        raise ValueError("毛利偏离不收敛，不能反推")

    def trial(v):
        return memory415(x, w, mode, v)

    ans = cross415(trial, x["price"])
    need = ans.get("alpha")
    return dict(
        w=w,
        mode=mode,
        normal=x["h"],
        original=x["margin"],
        reference=q,
        ref_half=half415(q),
        ref_value=trial(q),
        steady_n=r["n"],
        need28=x["h"] + need * (x["margin"] - x["h"]) if need is not None else None,
        **ans,
    )


def transfer415(x, f, h):
    """27年经营结果直接引用V4.10，28年只传递相邻年误差，不再加一次基数差。"""
    s = f["sales"]
    anchor = dict(
        x,
        s0=f["s0"],
        sales=s,
        g1=f["g"],
        margin=f["margin"],
        core=f["core"],
        net=f["net"],
        cash=f["cash"],
        ex=f["margin"] - f["core"] / s,
    )
    if x["pair_n"]:
        baseg = log1p(x["base_g"])
        basem = f["margin"] + x["base_m"] - x["margin"]
    else:
        baseg = x["rho"] * log1p(f["g"])
        basem = x["h"] + x["alpha"] * (f["margin"] - x["h"])
    mg = basem + h["dm"]
    detail = dict(
        firm=h["firm"],
        year=h["year"],
        known=max(f["last"], f["gm_date"], h["label"]),
        ds=h["ds"],
        dm=h["dm"],
        s0=f["s0"],
        s1=s,
        g1=f["g"],
        m1=f["margin"],
        n1=f["net"],
        c1=f["cash"],
        m2=mg,
    )
    if mg > 1:
        return dict(detail, reason="成本为负")
    flow = trajectory412(anchor, s2=s * exp(baseg + h["ds"]), m2=mg)
    r = flow[1]
    value = pv412(anchor, flow, 0.1)
    return dict(
        detail,
        s2=r["s"],
        g2=r["g"],
        n2=r["n"],
        c2=r["cash"],
        k2=r["k"],
        core2=r["op"],
        growth2=r["s"] / f["s0"] - 1,
        compound=(r["s"] / f["s0"]) ** 0.5 - 1,
        c12=f["cash"] + r["cash"],
        s3=flow[2]["s"],
        n3=flow[2]["n"],
        value=value.get("value"),
        reason=value.get("reason"),
    )


def expected415(rows):
    for k in (
        "s0",
        "s1",
        "g1",
        "m1",
        "n1",
        "c1",
        "s2",
        "g2",
        "n2",
        "m2",
        "k2",
        "core2",
        "c2",
        "c12",
        "compound",
        "s3",
        "n3",
        "value",
    ):
        a = [r for r in rows if r.get(k) is not None]
        if not a:
            continue
        values = [r[k] for r in a]
        firms = {r["firm"] for r in a}
        record = dict(
            field=k,
            donors=len(rows),
            used=len(a),
            firms=len(firms),
            mean=mean(values),
            median=median(values),
            positive=sum(v > 0 for v in values),
            firm_equal=mean(
                mean(r[k] for r in a if r["firm"] == f) for f in sorted(firms)
            ),
        )
        for group in ("firm", "year"):
            keys = sorted({r[group] for r in a})
            if len(keys) > 1:
                drop = [mean(r[k] for r in a if r[group] != f) for f in keys]
                record[group + "_low"] = min(drop)
                record[group + "_high"] = max(drop)
        yield record


def goal415(x, source):
    # 已保留 2027 原有条件，不置换为公司目标；只替换最后一个有目标的年份。
    final = source["end"]
    start = begin412(x)
    seq = [start]
    if final == 2029:
        seq.append(dict(year=2028, **next412(x, x["base_s"], x["base_m"], start)))
    hurdle = source["thresholds"][-1] * 1e8
    if source["metric"] == "cumulative":
        hurdle -= x["sales"] + x["s0"]
    r = next412(x, hurdle, x["base_m"], seq[-1])
    price = pv412(x, seq + [r], 0.1)
    return dict(
        end=final,
        metric=source["metric"],
        requirement=hurdle,
        rate=r["g"],
        k=r["k"],
        n=r["n"],
        cash=r["cash"],
        value=price.get("value"),
        source=source["url"],
    )


def calculate(x, flow=None, perpetuity=None):
    c = x["code"]
    z = x["plan"]
    out = {"linked": [], "means": [], "fade": [], "memory": [], "omit": [], "goals": []}

    def add(key, r):
        out[key].append(dict(ticker=c, **r))

    past = {(r["peer"], r["vintage"]): r for r in x["first"]}
    for h in z["donors"]:
        d = past.get((h["firm"], str(h["year"])))
        if d:
            add("linked", transfer415(z, d, h))
    for v in expected415(out["linked"]):
        add("means", v)
    for k in ("ticker", "year"):
        for label in sorted({r[k] for r in x["training"]}):
            a = [p for p in x["training"] if p[k] != label]
            r = slope411(a, "x", "y")
            m = slope411(a, "dev", "ret")
            add(
                "omit",
                dict(
                    field=k,
                    which=label,
                    n=len(a),
                    rho=r,
                    alpha=m,
                    growth_half=half415(r),
                    margin_half=half415(m),
                ),
            )
    if x["target"]:
        add("goals", goal415(z, x["target"]))
    b = x["second"]
    for w in RATES:
        for j in (5, 10, 20):
            add("fade", scale415(z, b, w, j))
        if z["group"] == "memory":
            for mode in ("cost", "price"):
                add("memory", decay415(z, w, mode))
    return dict(code=c, **out)
