"""个案交叉检查：三季度毛利、前三季税率和少数损益；2034 起利润回落临界值。"""

if __package__:
    from .growth_v412_worker import next412, pv412
    from .growth_v417 import table417, Q, read, write48, dispatch, base
    from pathlib import Path
    import sys
    import csv
    from . import growth_v417_owner as owner


def follow417(row, g1, g2, m, w, delay=0):
    # 净利归母占比是整家股权归属的独立敏感性代理，不再扣少数账面。
    x = dict(
        row,
        kind="gross",
        bridge=row["bridge"] if row["share"] is None else row["excess"] - row["debt"],
    )
    s = x["s0"]
    last = dict(
        s=s,
        peak=s,
        fee_peak=s,
        cost=s * (1 - x["gm"]),
        m=x["gm"],
        delay_cost=0,
        n=x["n0"],
    )
    rr = []
    for i, g in enumerate([g1, g2, 0, 0, 0, 0, 0]):
        s *= 1 + g
        r = next412(x, s, m, last, delay if i > 0 else 0)
        r["k"] = r["fixed"] + max(0, r["customer"] + r["stock"])
        r["cash"] = r["n"] - r["k"]
        rr.append(r)
        last = r
    val = pv412(x, rr, w)
    if "value" not in val:
        return dict(reason=val["reason"])
    f = x["share"] if x["share"] is not None else 1.0
    units = x["units"]
    v = val["value"] * f
    tv = val["tv"] * f / units
    return dict(
        s27=rr[0]["s"],
        s28=rr[1]["s"],
        n27=rr[0]["n"],
        n28=rr[1]["n"],
        k27=rr[0]["k"],
        k28=rr[1]["k"],
        cash27=rr[0]["cash"],
        cash28=rr[1]["cash"],
        v=v,
        tv=tv,
        loss_to_price=(v - x["price"]) / tv,
        v_no_excess=v - f * x["excess"] / units,
        v_half_terminal=v - 0.5 * tv,
        margin=1 - x["price"] / v if v > 0 else None,
        space=v / x["price"] - 1,
    )


def calculate(x, flow=None, perpetuity=None):
    a = x["data"]
    g1, g2 = a["g27"], a["g28"]
    b1, b2 = min(g1, g1 / 2), min(g2, g2 / 2)
    out = []
    for label, g, h, w, d in [
        ("原增速", g1, g2, 0.1, 0),
        ("减半", b1, b2, 0.10, 0),
        ("联压", b1, b2, 0.12, 30),
        ("无增长", min(g1, 0), min(g2, 0), 0.10, 0),
    ]:
        for z, m in [("Q3", a["q3_gm"]), ("历史", a["h"])]:
            out.append(
                dict(
                    ticker=a["ticker"],
                    name=a["name"],
                    price=a["price"],
                    case=label,
                    gm_case=z,
                    gm=m,
                    tax=a["tax"],
                    share=a["share"],
                    ex=a["ex"],
                    g1=g,
                    g2=h,
                    w=w,
                    delay=d,
                    **follow417(a, g, h, m, w, d),
                )
            )
    return dict(code=x["code"], out=out)


if __name__ == "__main__" and __package__:
    root = Path(sys.argv[1])
    inc = table417(root, "INCOME", Q)
    raw = {r["ticker"]: r for r in read(root / "prepared.json")["firms"]}
    jobs = []
    for a in csv.DictReader((root / "focus.csv").open(encoding="utf-8-sig")):
        c = a["ticker"]
        v = inc[c]
        if not (
            v["TOTAL_PROFIT"] > 0
            and v["NETPROFIT"] > 0
            and 0 < v["PARENT_NETPROFIT"]
            and 0 <= v["INCOME_TAX"] < v["TOTAL_PROFIT"]
        ):
            continue
        share = v["PARENT_NETPROFIT"] / v["NETPROFIT"]
        if share > 1:
            # 少数当期亏损不能永久增加归母比例，单独保留账面少数权益法。
            share = None
        tax = v["INCOME_TAX"] / v["TOTAL_PROFIT"]
        jobs.append(
            (
                c,
                dict(
                    data=dict(
                        raw[c],
                        tax=tax,
                        share=share,
                        g27=float(a["g27"]),
                        g28=float(a["g28"]),
                        q3_gm=float(a["q3_gm"]),
                    )
                ),
            )
        )
    results = dispatch(
        root, "owner", base, jobs, layers=(owner,), version="growth.v4.17.2"
    )
    write48(root / "owner.csv", [t for z in results.values() for t in z["out"]])
