"""V4.8–4.9：同行前瞻收入误差及成对条件推演。与生产评分无关。"""

from statistics import mean, median
from math import ceil

if __name__ != "__main__":
    from .growth_v49_worker import project49, bridge49
    from .growth_v46_worker import operating46
    from .growth_v44_worker import invert44, continuation44


def split48(tot0, tot1, s0, s1):
    """将预测次年金额的有符号偏差对称拆为当年基数/次年倍率。"""
    ratio = tot1 / tot0
    scale = s1 / s0
    return (
        (s0 - tot0) * (ratio + scale) / (2 * tot1),
        (scale - ratio) * (s0 + tot0) / (2 * tot1),
    )


def reference48(records, target):
    """一条历史误差向量对应一次共同的跨期经营冲击，不打乱两年的关联。"""
    sector = target["group"]
    cut = str(target["origin"]) + "1228"
    f = []
    for h in records:
        if (
            h["held"]
            or h["ticker"] == target["ticker"]
            or h["group"] != sector
            or h["origin"] >= target["origin"]
        ):
            continue
        if (
            h["covered"] != target["covered"]
            or not h["eligible"]
            or h["available"] > cut
        ):
            continue
        if h["scope"] and h["scope"] <= cut:
            continue
        f.append(h)
    return f


def pair48(r, p):
    quarter = (
        (r["s0"] - r["nine"]) * (p["actual_base"] - p["nine"]) / (p["s0"] - p["nine"])
    )
    s0 = r["nine"] + quarter
    s1 = r["s1"] * p["actual"] / p["s1"]
    return dict(
        peer=p["ticker"],
        vintage=p["origin"],
        available=p["available"],
        quarter=quarter,
        s0=s0,
        s1=s1,
        g=s1 / s0 - 1,
    )


def qt48(a, k):
    return sorted(a)[ceil(len(a) * k) - 1]


def summary48(t, row, items):
    result = dict(
        **row,
        matched=len(t),
        donors=len({a["ticker"] for a in t}),
        last=max((a["available"] for a in t), default=None),
    )
    keys = [
        "next_mean",
        "next_median",
        "base_mean",
        "q4_mean",
        "growth_mean",
        "growth_low",
        "growth_mid",
        "growth_high",
        "ratio_growth",
        "positive_growth",
        "min_next",
        "max_next",
        "recent",
    ]
    if not items:
        return dict(result, **dict.fromkeys(keys))
    members = {p["peer"] for p in items}
    yrs = {p["vintage"] for p in items}
    subset = [
        mean(b)
        for key, keys_ in (("peer", members), ("vintage", yrs))
        for m in keys_
        if (b := [p["s1"] for p in items if p[key] != m])
    ]
    sales = [p["s1"] for p in items]
    current = [p["s0"] for p in items]
    growth = [p["g"] for p in items]

    def m(keys):
        return mean(p["s1"] for p in items if p["vintage"] in keys)

    return dict(
        result,
        next_mean=mean(sales),
        next_median=median(sales),
        base_mean=mean(current),
        q4_mean=mean(current) - row["nine"],
        growth_mean=mean(growth),
        growth_low=qt48(growth, 0.1),
        growth_mid=median(growth),
        growth_high=qt48(growth, 0.9),
        ratio_growth=mean(sales) / mean(current) - 1,
        positive_growth=mean(v > 0 for v in growth),
        min_next=min(subset, default=None),
        max_next=max(subset, default=None),
        recent=m(sorted(yrs)[-2:]),
    )


def op48(x, r, peer, mode):
    y = peer["s1"]
    f = x["f"]
    d = x["details"]
    if "storage" in x:
        rest = (
            f["run"]
            * sum(
                z[0]
                for z in d["products"].values()
                if z[2] not in ("nand", "dram", "mixed")
            )
            / d["h1"][0]
        )
    else:
        denom = f["run"] if "quarter_tons" in x["assets"] else f["base"]
        rest = denom * (1 - d["engine"] / f["run"])
    if y <= rest:
        return dict(mode=mode, reason="年度金额小于等于冻结业务", **peer)
    prev = next(
        (
            a
            for a in x["borrowed"]
            if a["mode"] == mode and abs(a["sales"] - y) < 0.0001
        ),
        None,
    )
    v = (
        {k: value for k, value in prev.items() if k != "mode"}
        if prev
        else operating46(x, y, mode)
    )
    # 只动 26E Q4 的收入差和贡献，销售费用变动、固定费不动。资金起点仍取原快照。
    core0 = f["core26"] + (peer["s0"] - r["base"]) * (
        1 - f["cost_rate"] - f["variable"]
    )
    return dict(
        mode=mode,
        reason=None,
        **peer,
        **v,
        core0=core0,
        core_yoy=v["core"] / core0 - 1 if core0 > 0 else None,
        taxed=v["core"] - max(0, v["core"]) * f["tax"],
        delay30=v["cash"] - 30 * y / 365,
    )


def return48(f, w, r, core, net, cash, sh, bridge, fx):
    # 27现金与28起五笔新增投入的支付时点分开。对正N只求非负要求。
    market = f["price"] * fx * sh
    required = (market - bridge) * (1 + w) - cash
    g = invert44(required, net, w, r, 5)
    required_g = g if net > 0 else None
    back = (
        (bridge + (cash + continuation44(net, w, r, g, 5)) / (1 + w)) / (fx * sh)
        if g is not None
        else None
    )
    return dict(
        price=f["price"],
        fx=fx,
        shares=sh,
        w=w,
        roic=r,
        bridge=bridge,
        core=core,
        net=net,
        cash=cash,
        required_g=required_g,
        reinvest=g / r if g is not None else None,
        back=back,
        flat=(bridge + (cash + net / w) / (1 + w)) / (fx * sh) if net > 0 else None,
        reason="N非正"
        if net <= 0
        else "增量回报不超过资本成本"
        if g is None
        else "零增长已覆盖"
        if g == 0
        else "初期须外部融资或动用余额"
        if g > r
        else "有非负根",
    )


def operating_summary48(x, items, mode):
    valid = [p for p in items if not p["reason"]]

    def avg(k):
        v = [p[k] for p in valid]
        return mean(v) if v and None not in v else None

    def fraction(k):
        return mean(p[k] > 0 for p in valid) if valid else None

    return dict(
        ticker=x["ticker"],
        mode=mode,
        count=len(items),
        supported=len(valid),
        volume=avg("units"),
        tons=avg("tons"),
        sales=avg("sales"),
        core26=avg("core0"),
        core=avg("core"),
        core_growth=avg("core_yoy"),
        net=avg("taxed"),
        cash=avg("cash"),
        delay30=avg("delay30"),
        wc=avg("wc"),
        days=365 * avg("cash") / avg("sales") if valid else None,
        positive_cash=fraction("cash"),
        positive_net=fraction("taxed"),
        joint=mean(
            p["cash"] > 0 and p["core"] > p["core0"] and p["g"] > 0 for p in valid
        )
        if valid
        else None,
    )


def calculate(x, flow=None, perpetuity=None):
    rows = []
    samples = []
    ops = []
    sums = []
    burden = []
    gross = []
    gross_samples = []
    bridge = []
    c = x["ticker"]
    for a in x["points"]:
        peers = reference48(x["panel"], a) if a["s0"] > a["nine"] else []
        items = [pair48(a, p) for p in peers]
        rows.append(summary48(peers, a, items))
        margin, sampled = project49(a, peers)
        gross.append(margin)
        if a["origin"] != 2026:
            continue
        gross_samples.extend(dict(ticker=c, **h) for h in sampled)
        for method, sales, gm in (
            ("raw", margin["sales"], margin["graw"]),
            (
                "joint",
                margin["expected"],
                (
                    margin["calibrated"] / margin["expected"]
                    if margin["expected"]
                    else None
                ),
            ),
        ):
            if sales and gm is not None:
                result = op48(
                    x, a, dict(s0=a["s0"], s1=sales, g=sales / a["s0"] - 1), "main"
                )
                if result["reason"] is None:
                    bridge.append(bridge49(x, result, gm, method))
        samples.extend([dict(ticker=c, **o) for o in items])
        modes = (
            list(x["storage"])
            if "storage" in x
            else (
                ["main", "premium", "metal"]
                if "quarter_tons" in x["assets"]
                else ["main", "discount"]
            )
        )
        for mode in modes:
            paths = [op48(x, a, p, mode) for p in items]
            stats = operating_summary48(x, paths, mode)
            sums.append(stats)
            ops.extend([dict(ticker=c, **o) for o in paths])
            if paths and stats["supported"] == len(paths):
                f = x["f"]
                for w in (0.08, 0.10, 0.12):
                    for ratio in (0.15, 0.20, 0.30):
                        b = return48(
                            f,
                            w,
                            ratio,
                            stats["core"],
                            stats["net"],
                            stats["cash"],
                            f["shares"],
                            f["bridge"],
                            1,
                        )
                        burden.append(dict(ticker=c, mode=mode, **b))
    price = []
    for v in x.get("seed", []) + [
        dict(
            sales=z["sales"],
            core=z["core"],
            net=z["net"],
            cash=z["flex_wc"] if z["flex_wc"] is not None else z["fixed_wc"],
            mode=z["mechanism"],
            claim="base",
        )
        for z in bridge
    ]:
        f = x["f"]
        for w in (0.08, 0.1, 0.12):
            for roic in (0.15, 0.2, 0.3):
                b = return48(
                    f,
                    w,
                    roic,
                    v["core"],
                    v["net"],
                    v["cash"],
                    f["shares"],
                    f["bridge"],
                    f.get("fx", 1),
                )
                price.append(
                    dict(
                        ticker=c,
                        mode=v["mode"],
                        claim=v["claim"],
                        sales=v["sales"],
                        **b,
                    )
                )
    return dict(
        code=x["code"],
        price_bridge=price,
        calibration=rows,
        gross=gross,
        gross_samples=gross_samples,
        margin_bridge=bridge,
        samples=samples,
        operating=ops,
        summary=sums,
        burden=burden,
    )
