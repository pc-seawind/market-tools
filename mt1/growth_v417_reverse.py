"""七年平价检验：27–28 以相同 g 交付，自 29 年起不再增长，2033 后可另损失一部分利润。"""

if __name__ != "__main__":
    from .growth_v412_worker import next412, pv412


def flat417(x, g1, g2, gm, w=0.12, delay=30, loss=0):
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
    rows = []
    for i, g in enumerate([g1, g2, 0, 0, 0, 0, 0]):
        s *= 1 + g
        r = next412(x, s, gm, last, delay if i > 0 else 0)
        r["k"] = r["fixed"] + max(0, r["customer"] + r["stock"])
        r["cash"] = r["n"] - r["k"]
        rows.append(r)
        last = r
    a = pv412(x, rows, w)
    if a.get("value") is None:
        return None
    return dict(
        v=a["value"] - loss * a["tv"] / x["units"],
        n28=rows[1]["n"],
        k28=rows[1]["k"],
        cash27=rows[0]["cash"],
        cash28=rows[1]["cash"],
        tv=a["tv"] / x["units"],
        s28=s,
    )


def reverse417(x, rate, delay, margin, loss):
    def price(g):
        r = flat417(x, g, g, margin, rate, delay, loss)
        return r["v"] if r else None

    lo, hi = 0.0, 2.0
    p = x["price"]
    vl, vh = price(lo), price(hi)
    if vl is None or vh is None:
        return dict(state="无正稳态")
    if vl >= p:
        return dict(state="零增长覆盖", g=0, s28=x["s0"], check=vl)
    if vh < p:
        return dict(state="0–200%内无上穿")
    # 在增长为正、成本率固定时 K、N 为销售收入仿射函数；价格为 g 的二次式或一次式。
    for _ in range(52):
        m = (lo + hi) / 2
        if price(m) >= p:
            hi = m
        else:
            lo = m
    return dict(state="平价", g=hi, s28=x["s0"] * (1 + hi) ** 2, check=price(hi))


def calculate(x, flow=None, perpetuity=None):
    out = []
    for row in x["focus"]:
        a = dict(row, kind="gross")
        tag = dict(ticker=a["ticker"], name=a["name"], price=a["price"])
        for label, m in [
            ("TTM", a["gm"]),
            ("近三年中位", a["h"]),
            ("TTM回落5点", a["gm"] - 0.05),
            *[(f"毛利{i}", i / 100) for i in a["margins"]],
        ]:
            for w, delay, loss in ((0.10, 0, 0), (0.12, 30, 0), (0.12, 30, 0.5)):
                q = reverse417(a, w, delay, m, loss)
                exp = flat417(a, a["g27"], a["g28"], m, w, delay, loss)
                slow = flat417(
                    a,
                    min(a["g27"] / 2, a["g27"]),
                    min(a["g28"] / 2, a["g28"]),
                    m,
                    w,
                    delay,
                    loss,
                )
                out.append(
                    dict(
                        **tag,
                        label=label,
                        margin=m,
                        w=w,
                        delay=delay,
                        loss=loss,
                        **q,
                        forecast_v=exp["v"] if exp else None,
                        slow_v=slow["v"] if slow else None,
                    )
                )
    return dict(code=x["code"], out=out)
