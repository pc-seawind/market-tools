"""原披露时钟的同业联合分布、现金与反向定价。"""

from math import exp
from statistics import mean

if __name__ != "__main__":
    from .growth_v37_worker import neighbors


def event(a):
    return 2 * int(a["u"] > 0 and exp(a["u"]) * a["gm1"] > a["gm"]) + int(
        a["cashrate"] > 0
    )


def probs(sample):
    return [mean(event(a) == k for a in sample) for k in range(4)]


def mix(logs):
    # 严格只用过去已兑现的同行留出预测；四分类 Brier 闭式最小点。
    dot = den = 0.0
    for r in logs:
        for i, (p, q) in enumerate(zip(r["sector"], r["local"])):
            dot += ((r["event"] == i) - p) * (q - p)
            den += (q - p) ** 2
    return max(0, min(1, dot / den)) if den else 0.0


def opinion(train, r, d):
    loc = neighbors(train, r, d)
    return probs(train), probs(loc), loc


def summary40(a, p, weights, rows):
    def avg(f):
        return sum(w * f(x) for w, x in zip(weights, rows))

    real = a["u"] is not None
    return dict(
        ticker=a["id"],
        year=a["year"],
        n=len(rows),
        sales=avg(lambda x: exp(x["u"])) - 1,
        gross=avg(lambda x: exp(x["u"]) * x["gm1"]),
        cash=avg(lambda x: exp(x["u"]) * x["cashrate"]),
        joint=p[2] + p[3],
        cash_pos=p[1] + p[3],
        both=p[3],
        real=exp(a["u"]) - 1 if real else None,
        outcome=event(a) if real else None,
        brier=sum((q - int(event(a) == k)) ** 2 for k, q in enumerate(p))
        if real
        else None,
    )


def rolling(points, d, scope):
    predictions = []
    logs = []
    paths = []
    for t in sorted({r["year"] for r in points if r["year"] >= 2018}):
        cut = f"{t}1228"

        def eligible(a):
            return not (scope and a["scope"] and a["scope"] <= cut)

        old = [
            a
            for a in points
            if not a["held"]
            and a["year"] < t
            and a["date"]
            and a["date"] <= cut
            and eligible(a)
        ]
        earlier = [a for a in logs if a["date"] <= cut and eligible(a)]
        lam = mix(earlier)
        for r in points:
            if r["year"] != t or not eligible(r):
                continue
            train = [a for a in old if a["id"] != r["id"]]
            if not train:
                continue
            s, h, loc = opinion(train, r, d)
            if not r["held"]:
                if r["date"]:
                    logs.append(
                        dict(
                            date=r["date"],
                            event=event(r),
                            scope=r["scope"],
                            sector=s,
                            local=h,
                        )
                    )
                continue
            if t < 2020:
                continue
            p = [(1 - lam) * q + lam * z for q, z in zip(s, h)]
            w = [(1 - lam) / len(train) + lam * int(a in loc) / len(loc) for a in train]
            result = summary40(r, p, w, train)
            result.update(
                lam=lam,
                cal_n=len(earlier),
                near=len(loc),
                prior=mean(event(a) == 3 for a in train),
            )
            predictions.append(result)
            if t == 2026 and d == 12 and scope:
                for a, wt in zip(train, w):
                    paths.append(
                        dict(
                            ticker=r["id"],
                            peer=a["id"],
                            origin=a["year"],
                            date=a["date"],
                            weight=wt,
                            near=int(a in loc),
                            mult=exp(a["u"]),
                            cost_ratio=(1 - a["gm1"]) / (1 - a["gm"]),
                            cashrate=a["cashrate"],
                            peer_joint=event(a),
                        )
                    )
    return dict(predictions=predictions, paths=paths)


def pv(cash, nopat, w, k, r):
    # 2027首年现金单列；2028–31期初再投，期末兑现，2032+零增长
    present = (cash + nopat / w) / (1 + w)
    for j in range(4):
        delta = nopat * (1 + k) ** j * k
        present += delta * (1 / w - 1 / r) / (1 + w) ** (1 + j)
    return present


def inverse40(cash, nopat, w, r, required):
    if nopat <= 0 or r <= w:
        return None
    lo, hi = 0.0, 1.0
    if pv(cash, nopat, w, lo, r) >= required:
        return 0.0
    while pv(cash, nopat, w, hi, r) < required:
        hi *= 2
    for _ in range(70):
        k = (hi + lo) / 2
        if pv(cash, nopat, w, k, r) < required:
            lo = k
        else:
            hi = k
    return hi


def quote40(f, p, w, r):
    tax = f["tax"]
    n = p["after"] if "after" in p else p["core"] - max(p["core"], 0) * tax
    cash = p["cash"]
    equity = f["shares"] * f["price"] * f["fx"]
    need = equity - f["bridge"]
    bar = (need * (1 + w) - cash) * w
    v = (
        (pv(cash, n, w, 0, r) + f["bridge"]) / (f["shares"] * f["fx"])
        if n > 0
        else None
    )
    k = inverse40(cash, n, w, r, need)
    return dict(
        wacc=w,
        roic=r,
        nopat=n,
        required=bar,
        required_margin=bar / p["sales"],
        flat=v,
        margin=1 - f["price"] / v if v and v > 0 else None,
        gap=bar - n,
        rate=k,
        back=(pv(cash, n, w, k, r) + f["bridge"]) / (f["shares"] * f["fx"])
        if k is not None
        else None,
    )


def project(f, a):
    # 量价的合计变化与成本率保持同一原始观测；不把收现率混作利润率。
    rev = f["base"] * a["mult"]
    cost = rev * f["cost_rate"] * a["cost_ratio"]
    core = rev * (1 - f["variable"]) - cost - f["fixed"]
    cap = max(f["capex_rate"] * rev, f["depr"]) - f["depr"]
    wc = f["recv"] * (rev / f["run"] - 1) + f["netstock"] * (
        cost / (f["run"] * f["cost_rate"]) - 1
    )
    cash = core - max(core, 0) * f["tax"] - cap - wc
    return dict(sales=rev, cost=cost, core=core, net_invest=cap, delta_wc=wc, cash=cash)


def firm40(x):
    f = x["f"]
    results = []
    dist = []
    paths = x["cases"]
    if x["draws"]:
        for a in x["draws"]:
            p = project(f, a)
            n = p["core"] - max(0, p["core"]) * f["tax"]
            dist.append(dict(**a, **p, after=n))

        def avg(k):
            return sum(a["weight"] * a[k] for a in dist)

        # 税按路径先算，不能对平均利润直接征税
        paths["stat"] = {k: avg(k) for k in ["sales", "cost", "core", "cash"]}
        paths["stat"]["after"] = avg("after")
    for case, p in paths.items():
        for w in (0.08, 0.10, 0.12):
            for r in (0.15, 0.20, 0.30):
                result = quote40(f, p, w, r)
                results.append(
                    dict(
                        ticker=x["code"],
                        name=f["name"],
                        case=case,
                        price=f["price"],
                        sales=p["sales"],
                        core=p["core"],
                        cash=p["cash"],
                        **result,
                    )
                )
    return dict(valuations=results, distribution=dist)


def calculate(x, flow=None, perpetuity=None):
    if "points" in x:
        return dict(code=x["code"], **rolling(x["points"], x["dims"], x["scope"]))
    return dict(code=x["code"], **firm40(x))
