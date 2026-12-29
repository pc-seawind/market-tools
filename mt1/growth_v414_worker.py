"""同一企业同一连续三年中，收入、毛利、资金占用不可拆成独立抽样。"""

from math import exp, log, log1p
from statistics import mean, median

if __name__ != "__main__":
    from .growth_v412_worker import begin412, next412


def slope414(blocks, k, target):
    x = [b[k] for b in blocks]
    y = [b[target] for b in blocks]
    xm = mean(x)
    ym = mean(y)
    dist = sum((a - xm) ** 2 for a in x)
    if not dist:
        return
    beta = sum((a - xm) * (b - ym) for a, b in zip(x, y)) / dist
    return dict(beta=beta, intercept=ym - beta * xm, lo=min(x), hi=max(x))


def fits414(blocks):
    if len(blocks) <= 2:
        return
    fit = {}
    for j in (1, 2, 3):
        for state, feature in (("x", "y"), ("d", "z")):
            name = feature + str(j)
            f = slope414(blocks, state, name)
            if f is None:
                return
            fit[name] = f
    return fit


def simulate414(p, blocks, f, mode):
    # 两条序列分别控制规模和成本率，整块残差三年都出自同一公司年。
    x = log1p(p["g1"])
    d = log((1 - p["margin"]) / (1 - p["h"])) if p["kind"] == "gross" else None
    for b in blocks:
        seq = []
        last = begin412(p)
        total = 0
        for j in range(1, 4):
            y = "y" + str(j)
            z = "z" + str(j)
            size = b[y]
            prof = b[z]
            if mode == "direct":
                size += f[y]["beta"] * (x - b["x"])
                prof += f[z]["beta"] * (d - b["d"])
            s = p["sales"] * exp(size)
            if p["kind"] == "gross":
                # 原始轨迹不做回归时，使用同一起点到终点的成本率倍数变化。
                c = (
                    (1 - p["h"]) * exp(prof)
                    if mode == "direct"
                    else (1 - p["margin"]) * exp(prof - b["d"])
                )
                m = 1 - c
            else:
                m = p["margin"] + prof
            r = next412(p, s, m, last)
            total += r["cash"]
            seq.append(
                dict(
                    firm=b["firm"],
                    origin=b["year"],
                    label=b["label"],
                    horizon=j,
                    s=s,
                    m=m,
                    op=r["op"],
                    n=r["n"],
                    k=r["k"],
                    cash=r["cash"],
                    cumulative=total,
                )
            )
            last = r
        yield seq


def summarize414(sims, horizon):
    rows = [s[horizon - 1] for s in sims]
    out = dict(horizon=horizon, n_yrs=len(rows), n_firms=len({r["firm"] for r in rows}))
    for key in ("s", "m", "op", "n", "k", "cash", "cumulative"):
        a = [r[key] for r in rows]
        out[key] = mean(a)
        out[key + "_median"] = median(a)
    out.update(
        gross_cov=mean(r["m"] * r["s"] for r in rows) - out["m"] * out["s"],
        cash_positive=sum(r["cash"] > 0 for r in rows),
        cum_positive=sum(r["cumulative"] > 0 for r in rows),
    )
    return out


def forecast414(p, train, f, mode):
    sims = list(simulate414(p, train, f, mode))
    for j in (1, 2, 3):
        yield dict(mode=mode, **summarize414(sims, j))


def support414(p, pool, f):
    for name, v in f.items():
        value = (
            log1p(p["g1"]) if name[0] == "y" else log((1 - p["margin"]) / (1 - p["h"]))
        )
        yield dict(
            response=name,
            **v,
            anchor=value,
            extrapolate=not v["lo"] <= value <= v["hi"],
            rows=len(pool),
            firms=len({b["firm"] for b in pool}),
            last=max(b["label"] for b in pool),
        )


def hist414(case, items):
    y = case["year"]
    train = [r for r in items if r["label"] <= case["cut"]]
    f = fits414(train)
    if not f:
        return
    p = case["plan"]
    for mode in ("direct", "raw"):
        for row in forecast414(p, train, f, mode):
            j = row["horizon"]
            bounds = case["test"][j - 1]
            rec = dict(
                year=y, cut=case["cut"], last=max(b["label"] for b in train), **row
            )
            for key in ("s", "m", "cash", "cumulative"):
                if key not in bounds:
                    continue
                denom = (
                    1
                    if key == "m"
                    else bounds["sales_total"]
                    if key == "cumulative"
                    else bounds["s"]
                )
                for method in ("flat", "fit"):
                    a = bounds[method]
                    if key in a:
                        rec[method + "_" + key] = (a[key] - bounds[key]) / denom
                rec["err_" + key] = (row[key] - bounds[key]) / denom
            yield rec


def funding414(z, linked):
    s0 = z["sales"]
    s = linked["s"]
    m = linked["m"]
    # 公司账面现金已通过原桥处理，这里只对该年自身现金是否为正做反解。
    cash = linked["cash"]
    output = dict(
        sales=s,
        net=linked["n"],
        k=linked["k"],
        cash=cash,
        days=365 * cash / s,
        peak_days=365 * cash / linked["cost"],
        k_relief=-cash / linked["k"] if linked["k"] > 0 else None,
        collected=linked["customer"],
        factory=linked["fixed"],
        chain=linked["stock"],
    )
    opening = begin412(z)
    # 分段线性：变动率与固定投资在既有产能处有折点。
    base = max(s0, z["run"])
    a = next412(z, base, m, opening)
    drag = linked["unit_k"] - linked["n"] / s
    output.update(high_water=base, drag=drag)
    if a["cash"] >= 0 and drag > 0:
        end = base + a["cash"] / drag
        output.update(
            max_sales=end,
            max_g=end / s0 - 1,
            residual=next412(z, end, m, opening)["cash"],
        )
    elif a["cash"] >= 0:
        output.update(reason="现有比例下超过高水位后新增现金不为负")
    else:
        output.update(reason="高水位已不自足，未外推")
    if z["kind"] == "gross":
        # 按成本周转项联动，求同收入下所需毛利；若全额毛利亦不足则留缺。
        low = z["ex"]
        high = 1.0
        if (
            next412(z, s, low, opening)["cash"]
            <= 0
            <= next412(z, s, high, opening)["cash"]
        ):
            for _ in range(55):
                mid = (low + high) / 2
                if next412(z, s, mid, opening)["cash"] < 0:
                    low = mid
                else:
                    high = mid
            output.update(
                cash_gm=high,
                cash_gm_gap=high - m,
                cash_gm_check=next412(z, s, high, opening)["cash"],
            )
        else:
            output["cash_gm_reason"] = "在零经营利润与100%毛利间无交点"
    return output


def calculate(x, flow=None, perpetuity=None):
    c = x["code"]
    out = {k: [] for k in ("errors", "fit", "blocks", "forecast", "omit", "funding")}

    def gather(k, v):
        out[k].append(dict(ticker=c, group=x["group"], held=x["held"], **v))

    for q in x["cases"]:
        for v in hist414(q, x["base"]):
            gather("errors", v)
    if x["held"]:
        z = x["plan"]
        gather("funding", funding414(z, x["linked"]))
        items = x["base"]
        if z["kind"] == "gross":
            f = fits414(items)
            for v in support414(z, items, f):
                gather("fit", v)
            for key in ("firm", "year"):
                for item in sorted({p[key] for p in items}):
                    subset = [p for p in items if p[key] != item]
                    alt = fits414(subset)
                    if alt:
                        for r in forecast414(z, subset, alt, "direct"):
                            gather("omit", dict(dropped=key, which=item, **r))
            modes = ("raw", "direct")
        else:
            f = None
            modes = ("self",)
        for mode in modes:
            paths = list(simulate414(z, items, f, mode))
            for path in paths:
                for step in path:
                    gather("blocks", dict(mode=mode, **step))
            for j in (1, 2, 3):
                gather("forecast", dict(mode=mode, **summarize414(paths, j)))
    return dict(code=c, **out)
