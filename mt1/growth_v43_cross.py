"""跨公司、跨时间检验。每次排除一家全部年份，原六家从不参与拟合。"""

from math import exp

if __name__ != "__main__":
    from .growth_v40_worker import rolling
    from .growth_v37_worker import neighbors
    from .growth_v43_worker import cash43, history43, dual43


def reallocate43(cells, p_dual, p_all):
    # 四种同业状态 0/1/2/3，前两种原权重不动。无支持时不虚构公司年。
    total = {k: sum(a["weight"] for a in cells if a["state"] == k) for k in (2, 3)}
    want = {2: p_dual - p_all, 3: p_all}
    if any(total[k] == 0 and want[k] > 0 for k in total):
        return None
    return [
        a["weight"]
        if a["state"] < 2
        else want[a["state"]] * a["weight"] / total[a["state"]]
        for a in cells
    ]


def compare43(train, r, v, p):
    loc = neighbors(train, r, 12)
    lam = p["lam"]
    cells = [
        dict(
            state=2 * int(dual43(a)) + int(a["cashrate"] > 0),
            weight=(1 - lam) / len(train) + lam * int(a in loc) / len(loc),
            scale=exp(a["u"]),
        )
        for a in train
    ]
    new = reallocate43(cells, v["p_dual"], v["p_all"])
    return dict(
        old_growth=p["sales"],
        new_growth=sum(w * a["scale"] for w, a in zip(new, cells, strict=True)) - 1
        if new
        else None,
        sales_growth=exp(r["u"]) - 1,
    )


def calculate(x, flow=None, perpetuity=None):
    out = []
    if x["kind"] == "challenge":
        data = x["panel"]
        c = x["ticker"]
        panel = [dict(a, held=a["id"] == c) for a in data if not a["held"]]
        alpha = [a for a in panel if a["group"] == x["group"]]
        forecasts = rolling(alpha, 12, True)["predictions"]
        for f in forecasts:
            if f["real"] is None:
                continue
            v = cash43(panel, [f])[0][0]
            r = next(a for a in alpha if a["id"] == c and a["year"] == f["year"])
            train = history43(alpha, r["year"])
            out.append(dict(**v, **compare43(train, r, v, f)))
    elif x["kind"] == "overlay":
        c = x["ticker"]
        old = x["draws"]
        f = x["f"]
        rows = [
            dict(weight=float(a["weight"]), state=int(a["peer_joint"])) for a in old
        ]
        new = reallocate43(rows, x["p_dual"], x["p_all"])
        if new is None:
            return dict(code=x["code"], rows=[], summary=dict(ticker=c, mapped=False))

        def result(key):
            return sum(w * float(r[key]) for w, r in zip(new, old, strict=True))

        summary = dict(
            ticker=c,
            mapped=True,
            old_weighted_growth=sum(float(a["sales"]) * float(a["weight"]) for a in old)
            / f["base"]
            - 1,
            sales=result("sales"),
            growth=result("sales") / f["base"] - 1,
            core=result("core"),
            core_growth=result("core") / f["core26"] - 1,
            nopat=result("after"),
            cash=result("cash"),
            cash_positive=sum(
                w for w, a in zip(new, old, strict=True) if float(a["cash"]) > 0
            ),
            n_eff=1 / sum(w * w for w in new),
        )
        return dict(
            code=x["code"],
            rows=[
                dict(
                    ticker=c,
                    peer=r["peer"],
                    origin=r["origin"],
                    event=r["peer_joint"],
                    old=r["weight"],
                    weight=w,
                )
                for w, r in zip(new, old, strict=True)
            ],
            summary=summary,
        )
    return dict(code=x["code"], rows=out)
