"""按截点及步长分别拟合。推断入口只接收可见原点；各年均从原点出发。"""

from itertools import takewhile
from math import exp, log
from statistics import fmean, median, pstdev
from .growth_v424_model import features, numeric, summary, predict, legacy, RATIOS, AUX
from .growth_v424_worker import enrich

OLD_MODELS = ("外推", "422P", "近邻")
DIRECT = ("B", "BT", "BO", "BL", "BTO", "BTL", "BOL", "BTOL")
MODELS = OLD_MODELS + DIRECT
INDUSTRIES = ("印制电路板", "其他计算机设备", "光学元件", "数字芯片设计", "综合乘用车")
LABELS = (
    "high",
    "persist",
    "positive",
    "funded",
    "joint",
    "hc",
    "stall",
    "s_turn",
    "op_turn",
    "cash_turn",
)


def labels(a, b, path):
    d = summary(a, b, path, 1)
    d.update(hc=d["high"] * d["positive"], stall=int(d["state"] == "失速"))
    for k in ("s", "op", "cash"):
        series = (
            [y["s"] - x["s"] for x, y in zip([b] + path, path)]
            if k == "s"
            else [x[k] for x in path]
        )
        first = next(
            (i for i in range(1, len(series)) if series[i - 1] <= 0 < series[i]), None
        )
        d[k + "_turn"] = int(first is not None)
        d[k + "_first"] = first
        d[k + "_run"] = (
            len(list(takewhile(lambda v: v > 0, series[first:]))) if first else 0
        )
    return d


def rate(x, k):
    return x[k] / x["s"] if x.get(k) is not None else None


def change(a, b, k):
    if a.get(k) is not None and b.get(k) is not None:
        return rate(b, k) - rate(a, k)


def inputs(o):
    m, z, a, b = (o[k] for k in ("meta", "z", "a", "b"))
    f = features(a, b, z)
    x = {"B" + str(i): v for i, v in enumerate(numeric(f, "近邻"))}
    x.update({"B" + name: int(m["group"] == name) for name in INDUSTRIES})
    s = b["s"]
    ds = s - a["s"]
    x.update(
        Tdev=rate(b, "r_and_d"),
        Tdr=change(a, b, "rd"),
        Tcollect=change(a, b, "receipt"),
        Tdev_change=change(a, b, "r_and_d"),
        Tsales=ds / a["rd"] if a["rd"] else None,
        Tgross=(b["gross"] - a["gross"]) / a["rd"] if a["rd"] else None,
    )
    for k in (
        "advance",
        "contract_assets",
        "cip_one",
        "fix_assets_one",
        "pre",
        "ar",
        "inv",
        "buy",
    ):
        if k not in ("pre", "ar", "inv", "buy"):
            x["O" + k] = rate(b, k)
        basis = {
            "advance": "advance_basis",
            "cip_one": "cip_basis",
            "fix_assets_one": "fix_assets_basis",
        }.get(k)
        x["Od_" + k] = None if basis and a[basis] != b[basis] else change(a, b, k)
    x.update(
        Ostock_cash=change(a, b, "wc"),
        Ldturn=b["turn"] - a["turn"],
        Ldf=change(a, b, "fees"),
        Lslope=(b["op"] - a["op"]) / ds if ds else None,
        Lscale=(b["gross"] - b["fees"]) / s,
        Ldep=rate(b, "dep"),
        Lsell=rate(b, "sell"),
        Ladmin=rate(b, "admin"),
        Lddep=change(a, b, "dep"),
    )
    for k in (
        "invest_income",
        "fv_value_chg_gain",
        "asset_disp_income",
        "oth_income",
        "impairment",
        "credit",
    ):
        x["L" + k] = rate(b, k)
    return x


def scale_fit(rows):
    # 用训练起点横截面的分段营业利润率，折点、左右斜率和盈亏平衡都不看测试值
    pivot = median(r["x"]["B0"] for r in rows)
    fits = []
    for upper in (False, True):
        side = [
            (r["x"]["B0"] - pivot, r["x"]["B5"])
            for r in rows
            if (r["x"]["B0"] > pivot) == upper
        ]
        if not side:
            fits.append((None, None, None))
            continue
        mx, my = map(fmean, zip(*side))
        den = sum((x - mx) ** 2 for x, y in side)
        slope = sum((x - mx) * (y - my) for x, y in side) / den if den else 0
        intercept = my - slope * mx
        zero = -intercept / slope if slope else None
        if zero is not None and not min(x for x, _ in side) <= zero <= max(
            x for x, _ in side
        ):
            zero = None
        fits.append((intercept, slope, zero))
    # 同阶段毛利中位数作为贡献率代理，营业成本没有固定/变动明细。
    margins = {}
    for j in range(19, 24):
        key = f"B{j}"
        seen = [r["x"]["B3"] for r in rows if r["x"][key]]
        if seen:
            margins[key] = median(seen)
    return pivot, fits, margins


def hinge(x, fit):
    pivot, parts, margins = fit
    margin = next((v for k, v in margins.items() if x[k]), None)
    burden = x["B3"] - x["B5"]
    dx = x["B0"] - pivot
    c, v, zero = parts[dx > 0]
    return dict(
        x,
        Lhinge=max(0, dx),
        Lbe=burden / margin if margin is not None and margin > 0 else None,
        Lnormal=c + v * dx if c is not None else None,
        Ldist=dx - zero if zero is not None else None,
    )


def estimate(b, peers):
    s = b["s"] * exp(fmean(log(r["y"]["s"] / r["s0"]) for r in peers))
    y = {"s": s}
    for k in RATIOS + AUX + ("cfo", "dep"):
        available = [rate(r["y"], k) for r in peers if r["y"].get(k) is not None]
        y[k] = s * fmean(available) if available else None
    y["op"] = s - y["cost"] - y["sell"] - y["admin"] + y["other_op"] - y["fin"]
    y["cap"] = y["inv"] + y["ar"] + y["pre"] - y["ap"] + y["other_cap"]
    y["neighbors"] = ";".join(r["id"] for r in peers)
    return enrich(y)


class Direct:
    def __init__(self, rows):
        self.rows = rows
        self.scale = scale_fit(rows)
        xs = [hinge(r["x"], self.scale) for r in rows]
        self.params = {}
        for k in xs[0]:
            good = [x[k] for x in xs if x[k] is not None]
            if not good:
                continue
            fill = median(good)
            col = [x[k] if x[k] is not None else fill for x in xs]
            sd = pstdev(col)
            if sd:
                self.params[k] = (fill, fmean(col), sd)
        self.matrix = [self.transform(x) for x in xs]
        self.base = (
            {k: fmean(r["truth"][k] for r in rows) for k in LABELS}
            if "truth" in rows[0]
            else {}
        )

    def transform(self, x):
        return {
            k: ((x[k] if x[k] is not None else fill) - mu) / sd
            for k, (fill, mu, sd) in self.params.items()
        }

    def select(self, x):
        q = self.transform(hinge(x, self.scale))
        distances = []
        for r in self.matrix:
            g = dict.fromkeys("BTOL", 0.0)
            for k, v in q.items():
                g[k[0]] += (r[k] - v) ** 2
            distances.append(g)
        for name in DIRECT:
            order = sorted(
                range(len(self.rows)), key=lambda i: sum(distances[i][j] for j in name)
            )
            yield name, [self.rows[i] for i in order[:12]]


def eligible(rows, cut):
    return [r for r in rows if r["label"] < cut]


def enough(rows):
    return len(rows) >= 12 and len({r["code"] for r in rows}) >= 6


def infer(o, old, fits):
    a, b = o["a"], o["b"]
    paths = {m: legacy(a, b, m) for m in OLD_MODELS[:2]}
    probs = []
    if not b["missing"]:
        if old is not None:
            paths["近邻"] = predict(old, o["z"], a, b)
        x = inputs(o)
        for t, fit in enumerate(fits, 1):
            if fit is None:
                break
            for name, peers in fit.select(x):
                step = estimate(b, peers)
                if name == "BTOL":
                    term = hinge(x, fit.scale)
                    step.update(
                        {k: term[k] for k in ("Lnormal", "Ldist", "Lbe", "Lhinge")}
                    )
                paths.setdefault(name, []).append(step)
                if fit.base:
                    probs.append(
                        dict(
                            h=t - 1,
                            model=name,
                            **{
                                "p_" + k: fmean(r["truth"][k] for r in peers)
                                for k in LABELS
                            },
                            **{"base_" + k: v for k, v in fit.base.items()},
                        )
                    )
    return dict(paths=paths, probs=probs)
