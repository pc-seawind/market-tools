"""只跑新增的未筛选周期、独立价差边界及R1尾段，不再执行原情景。"""

import math
from statistics import median

if __package__:
    from .growth_v418_r2_worker import predict, value, q, cut


def suffix(a, old, stress):
    y = old[1]
    rate = 0.12 if stress else 0.1
    # 只替换29-33和终值；冻结28年费用、延收占用，收入不增长。
    out = []
    for branch in ["fade", "hold"]:
        s = y[1]["s"]
        initial = m = y[1]["m"]
        pv = old[2]["explicit"] - sum(
            y[i]["n"] / (1 + rate) ** (i + 1) - y[i]["k"] / (1 + rate) ** i
            for i in range(2, 7)
        )
        for i in range(2, 7):
            prev = m
            m = initial + (a["h"] - initial) * (
                min(1, (i - 1) / 3) if branch == "fade" else 0
            )
            op = s * m - y[1]["fees"]
            n = op - max(0, op) * a["tax"]
            k = max(0, (prev - m) * a["ki"] * s)
            pv += n / (1 + rate) ** (i + 1) - k / (1 + rate) ** i
        v = (
            (pv + n / rate / (1 + rate) ** 7 + a["excess"] - a["debt"])
            * a["share"]
            / a["units"]
            if n > 0
            else None
        )
        out.append(dict(branch=branch, v=v, terminal=n))
    return dict(
        jump=old[2]["v"],
        gm28=initial,
        normal=a["h"],
        fade=out[0]["v"],
        hold=out[1]["v"],
        hold_net=out[1]["terminal"],
    )


def calculate(x, flow=None, perpetuity=None):
    al = {int(k): v for k, v in x["al"].items()}
    shadow = []
    for s in x["states"]:
        if not s["arcs"] or (s["stable"] and not s["new_break"]):
            continue
        t = int(s["origin"][:4]) * 4 + int(s["origin"][-1]) - 1
        state = dict(
            s,
            stable=True,
            new_break=False,
            depth=median(r[3] for r in s["arcs"]),
            fall=median(r[4] for r in s["arcs"]),
            recover=median(r[5] for r in s["arcs"]),
        )
        visible = [v for v in x["hist"] if v["i"] <= t and v["visible"] <= cut(t)]
        path = predict(
            visible, {k: v for k, v in al.items() if k <= t}, t, "base", shadow=state
        )[2]
        for v in path:
            if v["h"] > 0 and v["q"] <= x["hist"][-1]["q"]:
                shadow.append(
                    dict(
                        origin=q(t),
                        target=v["q"],
                        op=v["op"],
                        cash=v["cash"],
                        inv=v["inv"],
                    )
                )
    # 铝用截面日收盘替代四季度均价；存储用售价-20%独立敏感性，均不加延收和采购冲击。
    step = math.log(17625 / al[8107] if al else 0.8)
    path = predict(
        x["hist"], al, 8107, "base", short_exposure=x["short_exposure"], step=step
    )[2]
    return dict(
        code=x["code"],
        shadow=shadow,
        step=step,
        path=path,
        step_value=value(path, x["a"], False, "fade")["v"],
        tails={
            case: suffix(x["a"], x["old"][case], case == "stress")
            for case in ("base", "stress")
        },
    )


if __name__ == "__main__" and __package__:
    from .growth_v418_r2 import ROOT, read, dispatch, lock, w
    from . import growth_v418_r2_check as layer
    from .growth_v418_collect import CODES

    def jobs():
        for c in CODES:
            x = read(ROOT / "r2/inputs" / (c + ".json"))["facts"]
            prior = read(
                ROOT
                / ("delta" if c == "000933.SZ" else "six")
                / "results"
                / (c + ".json")
            )
            if c == "000933.SZ":
                prior = prior["out"]
            yield (
                c,
                dict(
                    x,
                    states=read(ROOT / "r2/results" / (c + ".json"))["states"],
                    old={k: prior[k] for k in ("base", "stress")},
                ),
            )

    with lock(ROOT / "r2-control", blocking=False):
        dispatch(
            ROOT,
            "r2-check",
            w,
            jobs(),
            layers=(layer,),
            version="growth.v4.18.r2-check",
        )
