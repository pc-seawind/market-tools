"""复用 4.12 现金时点。扩面样本的收入基数、账期和行业延续率独立输入。"""

from math import log1p, expm1
from statistics import median, mean

if __name__ != "__main__":
    from .growth_v412_worker import next412, pv412


def slope417(points):
    den = sum(u * u for u, v in points)
    return sum(u * v for u, v in points) / den if den else None


def project417(x, gs, delay=0, pressure=0, unfunded=False):
    # 2026E=前三季+上年第四季；季末资本强度取滚动全年分母。
    s = x["s0"]
    m = x["gm"]
    last = dict(s=s, peak=s, fee_peak=s, cost=s * (1 - m), m=m, delay_cost=0, n=x["n0"])
    rows = []
    for t in range(7):
        g = gs[t] if t < 2 else expm1(x["rho"] * log1p(last["g"]))
        m = x["h"] + (m - x["h"]) * x["alpha"]
        row = next412(x, s * (1 + g), m - pressure, last, delay if t > 0 else 0)
        if unfunded:
            row["k"] = row["fixed"] + max(0, row["customer"] + row["stock"])
            row["cash"] = row["n"] - row["k"]
        row["year"] = 2027 + t
        rows.append(row)
        last = row
        s = row["s"]
    return rows


def eval417(a):
    x = dict(a)
    x["kind"] = "gross"
    r = x["rho"]
    organic = expm1(r * log1p(x["growth"]))
    base = x["pairs"]
    fallback = (organic, expm1(r * log1p(organic)))
    g = (median(i[0] for i in base), median(i[1] for i in base)) if base else fallback
    normal = project417(x, g)
    pure = project417(x, fallback)
    slow = project417(x, [min(i, i / 2) for i in g], 30, 0.01, True)
    flat = project417(x, [min(i, 0) for i in g], 30, 0.01, True)
    if any(i["m"] > 1 for i in normal + slow + flat + pure):
        return dict(ticker=x["ticker"], reason="收入成本关系失效")
    vals = pv412(x, normal, 0.10)
    trial = pv412(x, slow, 0.12)
    p = x["price"]
    o = dict(
        ticker=x["ticker"],
        g27=g[0],
        g28=g[1],
        S27=normal[0]["s"],
        S28=normal[1]["s"],
        m27=normal[0]["m"],
        m28=normal[1]["m"],
        N27=normal[0]["n"],
        N28=normal[1]["n"],
        K27=normal[0]["k"],
        K28=normal[1]["k"],
        F27=normal[0]["cash"],
        F28=normal[1]["cash"],
        Fsum=sum(i["cash"] for i in normal),
        terminal_net=normal[-1]["n"],
        m33=normal[-1]["m"],
        S33=normal[-1]["s"],
        tv=vals.get("tv_ratio"),
        critop=vals["need_op_margin"],
        hole=vals["hole"],
        v10=vals.get("value"),
        mos=vals.get("mos"),
        space=vals.get("space"),
        reason=vals.get("reason", ""),
        v8=pv412(x, normal, 0.08).get("value"),
        v12=pv412(x, normal, 0.12).get("value"),
        v_organic=pv412(x, pure, 0.10).get("value"),
        v_slow10=pv412(x, slow, 0.10).get("value"),
        v_slow=trial.get("value"),
        v_flat=pv412(x, flat, 0.12).get("value"),
        n_org=len(base),
        annual=[
            [
                r["s"],
                r["m"],
                r["n"],
                r["fixed"],
                r["customer"],
                r["stock"],
                r["k"],
                r["cash"],
            ]
            for path in (normal, slow)
            for r in path
        ],
        slow_s28=slow[1]["s"],
        slow_f28=slow[1]["cash"],
        slow_n28=slow[1]["n"],
        slow_k28=slow[1]["k"],
    )
    if trial.get("value") is not None:
        o.update(
            fade=(
                trial["equity"]
                - 0.5 * max(0, slow[-1]["n"] - max(0, x["n0"])) / 0.12 / 1.12**7
            )
            / x["units"],
            slow_space=trial["value"] / p - 1,
            slow_nocash=(trial["equity"] - x["excess"]) / x["units"],
        )
    if base:
        # 一家算一条完整路径，非线性计算后才能跨机构取均值。
        paths = [project417(x, pt) for pt in base]
        vs = [pv412(x, path, 0.10).get("value") for path in paths]
        o.update(
            org_s28=mean(i[1]["s"] for i in paths),
            org_cash28=mean(i[1]["cash"] for i in paths),
            org_v=mean(vs) if None not in vs else None,
            org_g27_lo=min(i[0] for i in base),
            org_g27_hi=max(i[0] for i in base),
        )
    return o


def calculate(x, flow=None, perpetuity=None):
    out = []
    for firm in x["firms"]:
        try:
            out.append(eval417(firm))
        except OverflowError:
            out.append(dict(ticker=firm["ticker"], reason="行业增长递推溢出"))
    return dict(code=x["code"], out=out)
