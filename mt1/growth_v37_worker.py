"""V3.7–3.9 分片：订单桥、行业联动、按原披露时钟的联合分布。"""

from math import exp, sqrt, ceil
from statistics import mean, median
from bisect import bisect_left, bisect_right

if __name__ != "__main__":
    from .growth_v30_worker import roll
    from .growth_v34_worker import scenario


def neighbors(train, r, dims):
    # 只用当轮训练集取分位。空特征不当0，缺双方观测时不贡献距离。
    cols = [
        sorted(a["z"][j] for a in train if a["z"][j] is not None) for j in range(dims)
    ]

    def rank(j, v):
        c = cols[j]
        return (bisect_left(c, v) + bisect_right(c, v)) / (2 * len(c))

    def distance(a):
        return mean(
            (rank(j, x) - rank(j, y)) ** 2
            for j, (x, y) in enumerate(zip(r["z"], a["z"]))
            if j < dims and cols[j] and x is not None and y is not None
        )

    ds = [(distance(a), a) for a in train]
    border = sorted(d for d, a in ds)[ceil(sqrt(len(ds))) - 1]
    return [a for d, a in ds if d <= border]


def describe(paths, gm):
    ratios = [exp(u) for u, v in paths]
    gross = [z * (1 - (1 - gm) * exp(v)) for z, (u, v) in zip(ratios, paths)]
    ordered = sorted(ratios)
    return dict(
        n=len(paths),
        growth=mean(ratios) - 1,
        p10=ordered[int(len(paths) * 0.1)] - 1,
        p90=ordered[int(len(paths) * 0.9)] - 1,
        gross_per_base=mean(gross),
        up=mean(z > 1 for z in ratios),
        joint=mean(z > 1 and g > gm for z, g in zip(ratios, gross)),
    )


def running(rows, dims):
    errors = []
    results = []
    for t in range(2018, 2027):
        cut = f"{t}1228"
        past = [
            a
            for a in rows
            if not a["held"] and a["year"] < t and a["date"] and a["date"] <= cut
        ]
        prior = [a for a in errors if a["date"] <= cut]
        for r in rows:
            if r["year"] != t:
                continue
            train = [a for a in past if a["id"] != r["id"]]
            if not train:
                continue
            near = neighbors(train, r, dims)
            u, v = [median(z) for z in zip(*(a["y"] for a in near))]
            if not r["held"]:
                if r["date"]:
                    errors.append(
                        dict(
                            date=r["date"],
                            id=r["id"],
                            year=t,
                            du=r["y"][0] - u,
                            dv=r["y"][1] - v,
                        )
                    )
                continue
            if t < 2020:
                continue
            paths = {
                "local": [a["y"] for a in near],
                "paired": [(u + a["du"], v + a["dv"]) for a in prior],
            }
            realized = describe([r["y"]], r["gm"]) if r["date"] else None
            for mode, pairs in paths.items():
                if not pairs:
                    continue
                result = dict(
                    ticker=r["id"],
                    year=t,
                    dims=dims,
                    mode=mode,
                    train=len(train),
                    base=r["base"],
                    gm=r["gm"],
                    date=r["date"],
                    actual=realized["growth"] if realized else None,
                    hit=realized["joint"] if realized else None,
                    **describe(pairs, r["gm"]),
                )
                results.append(result)
    return results, errors


def storage(f, s):
    """Q4延续三季度；Q1及之后分品类设置价格、成本和交付。"""
    revenue = (f["sales"] - f["h1"][0]) / 3
    cost = (f["cost"] - f["h1"][1]) / 3
    months = f["stock"] / cost
    state = {}
    for name, (r, c, kind) in f["products"].items():
        p = revenue * r / f["h1"][0]
        k = cost * c / f["h1"][1]
        state[name] = [p, k, kind, months, k * months]
    # 价格和量均按Q3为1；先滚Q4，避免将9月存货错作12月末。
    wc0 = f["stock"] + sum(f["ar"]) + f["prepay"] - f["ap"] - f["contract"]
    logs = []
    for m in range(15):
        rev = outlay = stock = cogs = loss = 0.0
        for a in state.values():
            p, k, kind, qty, book = a
            shock = 0.0
            vol = 1.0
            if m >= 3 and kind in ("nand", "dram", "mixed"):
                vol = 1 + s["delivery"]
                shock = s[kind][int(m >= 6)]
            price = p * (1 + shock)
            a[3], a[4], sold, buy, mark = roll(
                qty, book, vol, months * vol, k * (1 + s["cost_pass"] * shock), price
            )
            rev += price * vol
            cogs += sold
            loss += mark
            stock += a[4]
            outlay += buy
        logs.append(
            dict(month=m, rev=rev, cogs=cogs, loss=loss, stock=stock, buy=outlay)
        )

    def wc(end):
        rr = sum(a["rev"] for a in logs[end - 3 : end])
        pay = sum(a["buy"] for a in logs[end - 3 : end])
        return (
            logs[end - 1]["stock"]
            + (sum(f["ar"]) - f["contract"]) * rr / (revenue * 3)
            - (f["ap"] - f["prepay"]) * pay / (cost * 3)
        )

    rev = sum(a["rev"] for a in logs[3:])
    c = sum(a["cogs"] + a["loss"] for a in logs[3:])
    core = (
        rev
        - c
        - sum(f["expenses"][:2]) * rev / f["sales"]
        - sum(f["expenses"][2:]) * 4 / 3
    )
    da = 2 * sum(f["depr_h1"])
    cap = max(da, rev * f["capex"] / f["sales"] + 2 * f["depr_h1"][1])
    change = wc(15) - wc(3) + rev * s["delay"] / 365
    cash = core - max(0, core) * f["tax"] / f["pbt"] + da - cap - change
    return dict(
        sales=rev, cost=c, core=core, cash=cash, wc=change, logs=logs, q4_wc=wc(3) - wc0
    )


def transfer(f, mem, path, shocks, core26, goal):
    # 在当前产业路径上只加相对同组中位的经营误差。价格与成本共同变动。
    variable = sum(f["expenses"][:2]) / f["sales"] if mem else f["variable"] / f["run"]
    fixed = path["sales"] * (1 - variable) - path["cost"] - path["core"]
    values = []
    for u, v in shocks:
        rev = path["sales"] * exp(u)
        core = rev * (1 - variable) - path["cost"] * exp(u + v) - fixed
        values.append((rev, core))
    return dict(
        draws=len(values),
        sales_mean=mean(p for p, q in values),
        core_mean=mean(q for p, q in values),
        core_up=mean(q > core26 for p, q in values),
        joint_up=mean(q > core26 and p > goal for p, q in values),
    )


def calculate(x, flow=None, perpetuity=None):
    if "history" in x:
        rows, errors = running(x["history"], x["dims"])
        return dict(code=x["code"], rows=rows, errors=errors)
    f = x["firm"]
    mem = x["sector"] == "memory"
    paths = []
    monthly = []
    for label, s in x["drivers"].items():
        p = storage(f, s) if mem else scenario(x, s)
        if mem:
            monthly.extend(
                dict(case=label, ticker=x["ticker"], **m) for m in p.pop("logs")
            )
        if x["shocks"]:
            p.update(transfer(f, mem, p, x["shocks"], x["core26"], x["base26"]))
        paths.append(
            dict(
                ticker=x["ticker"],
                name=f["name"],
                unit=f.get("unit", "CNY"),
                case=label,
                base26=x["base26"],
                core26=x["core26"],
                sales_growth=p["sales"] / x["base26"] - 1,
                core_growth=p["core"] / x["core26"] - 1,
                **p,
            )
        )
    return dict(code=x["code"], paths=paths, monthly=monthly)
