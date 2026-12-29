"""毛利、收入和现金兑现的同公司年联合偏差。只用截点前可见的外部同行。"""

from statistics import mean, median


def proposal49(r):
    # 已有卖方但利润表读不出成本的，不冒充无报告样本或假设成本为0。
    if r["covered"]:
        return (r["paired1"], r["pairgm1"]) if r["cost_n"] else (None, None)
    if not r["complete"] or r["selected"]:
        return None, None
    return r["s1"], r["gm"]


def project49(target, peers):
    s, m = proposal49(target)
    samples = []
    cut = str(target["origin"]) + "1228"
    for p in peers:
        if not p["gross_at"] or p["gross_at"] > cut or s is None:
            continue
        ps, pm = proposal49(p)
        if ps is None:
            continue
        y = s * p["actual"] / ps
        q = m + p["gm1"] - pm
        samples.append(
            dict(
                peer=p["ticker"],
                vintage=p["origin"],
                last=p["gross_at"],
                sales=y,
                gm=q,
                gp=y * q,
                cf=y * p["cashrate"],
            )
        )
    n = len(samples)

    def avg(k):
        return mean(p[k] for p in samples) if samples else None

    g = target["gm"]
    a = target["actual"]

    def inband(k, actual):
        if not n or actual is None:
            return None
        return min(p[k] for p in samples) <= actual <= max(p[k] for p in samples)

    ans = dict(
        ticker=target["ticker"],
        origin=target["origin"],
        held=target["held"],
        covered=target["covered"],
        cost_n=target["cost_n"],
        actual=a,
        observed=target["gm1"],
        gp=a * target["gm1"] if target["gm1"] is not None else None,
        rawcf=target["cashrate"],
        nine=g,
        poscf=target["now_cash"],
        sales=s,
        graw=m,
        history=target["v41"] * g,
        replace=s * g if s else None,
        direct=s * m if s else None,
        matched=n,
        donors=len({p["peer"] for p in samples}),
        last=max((p["last"] for p in samples), default=None),
        calibrated=avg("gp"),
        gross=avg("gm"),
        expected=avg("sales"),
        median_gm=median(p["gm"] for p in samples) if samples else None,
        low=min([p["gm"] for p in samples], default=None),
        high=max([p["gm"] for p in samples], default=None),
        gm_in_range=inband("gm", target["gm1"]),
        cf=avg("cf"),
        pos=mean(p["cf"] > 0 for p in samples) if samples else None,
        all_up=mean(
            p["cf"] > 0 and p["sales"] > target["base"] and p["gp"] > target["base"] * g
            for p in samples
        )
        if samples
        else None,
        cross_term=avg("gp") - avg("sales") * avg("gm") if samples else None,
    )
    return ans, samples


def bridge49(x, base, gm, mechanism):
    """同一销量及产能，替换当期成本。库存周转已在原桥内，另估期间付现的纯成本差。"""
    sales = base["sales"]
    dc = (1 - gm) * sales - base["cost"]
    f = x["f"]
    core = base["core"] - dc
    tax = f["tax"] if "storage" not in x else x["details"]["tax"] / x["details"]["pbt"]
    n = core - tax * max(core, 0)
    last_net = base["core"] - tax * max(base["core"], 0)
    if "storage" not in x:
        a = x["assets"]
        d = x["details"]
        k = (
            d["stock"]
            - d["ap"]
            + a["prepaid"]
            - (a["pay_bills"] if a["pay_bills"] is not None else 0)
        ) / d["cost"]
        dw = k * dc
    else:
        # 只作为会计毛利-现金敏感度。月度存货/跌价的经营路径另列，不用毛利率推未知期末存货。
        dw = None
    static = base["cash"] + n - last_net
    return dict(
        ticker=x["ticker"],
        mechanism=mechanism,
        sales=sales,
        old_margin=1 - base["cost"] / sales,
        margin=gm,
        change=dc,
        old_core=base["core"],
        core=core,
        net=n,
        old_cash=base["cash"],
        fixed_wc=static,
        added_wc=dw,
        flex_wc=static - dw if dw is not None else None,
    )
