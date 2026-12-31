"""截点内拟合、跨年递推、双现金桥。模型入口不接收测试标签。"""

from itertools import takewhile
from math import exp, log
from statistics import fmean, median, pstdev
from .growth_v424_worker import STAGES, enrich, stage24, net24
from .growth_v423_worker import forecast

BASE = ("外推", "421P", "422P")
LEARN = ("生命周期", "无阶段", "无现金", "近邻")
MODELS = BASE + LEARN
RATIOS = (
    "cost",
    "sell",
    "admin",
    "fin",
    "other_op",
    "inv",
    "ar",
    "pre",
    "ap",
    "other_cap",
    "buy",
)
AUX = ("rd", "receipt", "da")


def bridge(a, b):
    """两条现金桥不相加，净占用按资产负债表差额计一次。"""
    d = b["cap"] - a["cap"]
    out = dict(
        invest=d,
        ret423=net24(b["op"]) / a["cap"],
        iroic423=(net24(b["op"]) - net24(a["op"])) / d if d > 0 else None,
    )
    if "nopat" in b:
        out.update(
            economic=b["nopat"] - d,
            iroic=(b["nopat"] - a["nopat"]) / d if d > 0 and "nopat" in a else None,
        )
        if "wc" in b and "wc" in a:
            dw = b["wc"] - a["wc"]
            conv = b["cfo"] - b["nopat"] + dw
            out.update(
                dwc=dw,
                conversion=conv,
                other_move=d - dw,
                cash_diff=b["cash"] - out["economic"],
            )
            if b.get("da") is not None:
                out.update(
                    non_da=conv - b["da"], asset_resid=d - dw - b["buy"] + b["da"]
                )
    return out


def features(a, b, z):
    info = stage24(a, b, z)
    s = b["s"]
    values = dict(
        size=log(s),
        growth=log(s / a["s"]),
        lag=info["gprev"],
        gm=b["gm"],
        dg=b["gm"] - a["gm"],
        margin=b["op"] / s,
        fees=b["fees"] / s,
        rd=b["rd"] / s if b["rd"] is not None else None,
        low=info["low"],
        bounce=info["bounce"],
        jump=info["jump"],
    )
    cash = [
        b["turn"],
        b["cash"] / s,
        b["buy"] / s,
        b["inv"] / s,
        b["ar"] / s,
        b["pre"] / s,
        b["ap"] / s,
        b["receipt"] / s if b["receipt"] is not None else None,
    ]
    return (info["stage"], list(values.values()), cash)


def numeric(v, mode):
    stage, x, cash = v
    return (
        x
        + ([] if mode == "无现金" else cash)
        + ([] if mode == "无阶段" else [int(stage == s) for s in STAGES])
    )


def target(b, y):
    t = {k: y[k] / y["s"] for k in RATIOS}
    for k in AUX:
        t[k] = y[k] / y["s"] if y.get(k) is not None else None
    return dict(
        t, dlog=log(y["s"] / b["s"]), conversion=bridge(b, y)["conversion"] / y["s"]
    )


def mean_target(rows):
    out = {}
    for k in rows[0]["target"]:
        v = [r["target"][k] for r in rows if r["target"][k] is not None]
        out[k] = fmean(v) if v else None
    return out


def advance(b, t):
    s = b["s"] * exp(t["dlog"])
    y = {k: t[k] * s for k in RATIOS}
    for k in AUX:
        y[k] = None if t[k] is None else s * t[k]
    ebit = s - y["cost"] - y["sell"] - y["admin"] + y["other_op"]
    wc = y["inv"] + y["ar"] + y["pre"] - y["ap"]
    y.update(
        s=s,
        op=ebit - y["fin"],
        cap=wc + y["other_cap"],
        cfo=net24(ebit) - (wc - b["wc"]) + s * t["conversion"],
    )
    return enrich(y)


class Fit:
    """按截止日和排除公司拟合。空列或常量不参与距离；不估计空目标。"""

    def __init__(self, rows, mode):
        self.mode = mode
        self.rows = rows
        if mode == "生命周期":
            return
        X = [numeric(r["features"], mode) for r in rows]
        self.params = []
        for i, col in enumerate(zip(*X)):
            obs = [x for x in col if x is not None]
            if not obs:
                continue
            fill = median(obs)
            values = [fill if x is None else x for x in col]
            scale = pstdev(values)
            if scale:
                self.params.append((i, fill, fmean(values), scale))
        self.x = [self.transform(x) for x in X]

    def transform(self, x):
        return tuple(
            ((x[i] if x[i] is not None else fill) - mu) / sd
            for i, fill, mu, sd in self.params
        )

    def select(self, v):
        if self.mode == "生命周期":
            return [r for r in self.rows if r["features"][0] == v[0]]
        q = self.transform(numeric(v, self.mode))
        dist = [sum((left - r) ** 2 for left, r in zip(x, q)) for x in self.x]
        return [
            self.rows[i] for i in sorted(range(len(dist)), key=dist.__getitem__)[:12]
        ]


def predict(model, z, a, b, steps=6):
    path = []
    for _ in range(steps):
        inputs = features(a, b, z)
        peers = model.select(inputs)
        if not peers:
            break
        nxt = advance(b, mean_target(peers))
        nxt.update(
            train_stage=inputs[0],
            n=len(peers),
            neighbors=";".join(r["id"] for r in peers),
            phase=stage24(b, nxt, a)["stage"],
        )
        path.append(nxt)
        z, a, b = a, b, nxt
    return path


def legacy(a, b, model):
    """V423只提供前五年；完整五年需另推一个桥年，延续相同公式。"""

    def to23(x):
        return dict(
            x,
            fee=x["fees"] / x["s"] if "fees" in x else None,
            ap=x["ap"] / x["s"],
            lev=1 - x["equity"] / x["assets"],
        )

    # 旧版 signals 会读杠杆；仅优势消融使用，此处三基准都无缓释。
    path = forecast(to23(a), to23(b), model)
    g = max(-0.4, min(0.4, b["s"] / a["s"] - 1))
    m = b["op"] / b["s"]
    if model == "外推":
        x = {k: v * (1 + g) for k, v in path[-1].items()}
    else:
        k = int(model == "422P")
        q = b["s"] * (1 - 0.02 * k)
        for i in range(1, 7):
            q *= 1 + g / 2**i
        s = q * (1 - 0.02 * k)
        normal = (m + a["op"] / a["s"]) / 2
        op = q * (normal + (m - normal) / 64) - (q - s) - s * 0.01 * k
        cap = q * b["cap"] / b["s"] + s * 15 / 365 * k
        x = dict(s=s, op=op, cap=cap, cash=net24(op) - (cap - path[-1]["cap"]))
    return path + [x]


def summary(a, b, path, skip):
    seq = [a, b] + path
    start = seq[1 + skip]
    years = path[skip:]
    end = years[-1]
    g = (end["s"] / start["s"]) ** (1 / len(years)) - 1
    high = end["s"] / start["s"] >= 1.15 ** len(years)
    speed = [r["s"] / p["s"] for p, r in zip(seq[skip:], seq[skip + 1 :])]
    diff = [v - u for u, v in zip(speed, speed[1:])]
    run = len(list(takewhile(lambda x: x >= 1.15, speed[1:])))

    def first(flag):
        return next((i for i, d in enumerate(diff, 1) if flag(d)), None)

    cum = gap = 0
    excess = True
    prior = start
    for r in years:
        excess = excess and net24(r["op"]) / prior["cap"] > 0.1
        cum += r["cash"]
        gap = max(gap, -cum)
        prior = r
    out = dict(
        g=g,
        duration=run,
        accel_at=first(lambda d: d >= 0.1),
        brake_at=first(lambda d: d <= -0.1),
        high=int(high),
        persist=int(excess),
        positive=int(cum > 0),
        joint=int(high and excess and cum > 0),
        funded=int(gap == 0),
        sustain=int(run == len(years)),
        cum=cum,
        gap=gap,
        state="成长"
        if high and excess and cum > 0
        else "失速"
        if g < 0 or end["op"] < 0
        else "普通",
    )
    for k in ("accel", "brake"):
        out[k] = int(out[k + "_at"] is not None)
    for k in ("s", "op", "cash"):
        out[k] = end[k]
        out[k + "_base"] = start[k]
        out[k + "_up"] = int(end[k] > start[k])
    return out
