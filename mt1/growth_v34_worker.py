"""增长试验的无副作用计算片；远端前置 V3.0 库存递推。"""

from math import exp, fsum
from statistics import mean, pstdev

if __name__ == "__main__":
    memory_calc = globals()["calculate"]
else:
    from .growth_v30_worker import calculate as memory_calc


def fit(rows, dim):
    """标准化岭回归，截距不罚。两列响应共用一次消元。"""
    centers = []
    scales = []
    for j in range(dim):
        v = [r["x"][j] for r in rows if r["x"][j] is not None]
        centers.append(mean(v) if v else 0.0)
        scales.append((pstdev(v) or 1.0) if v else 1.0)

    def vector(row):
        return [1.0] + [
            0.0 if v is None else (v - c) / s
            for v, c, s in zip(row["x"], centers, scales)
        ]

    columns = list(zip(*(vector(r) + r["y"] for r in rows)))
    a = [
        [
            fsum(u * v for u, v in zip(left, right)) + (10.0 if i == j and i else 0.0)
            for j, right in enumerate(columns)
        ]
        for i, left in enumerate(columns[:-2])
    ]
    for j in range(dim + 1):
        pivot = a[j][j]
        a[j] = [z / pivot for z in a[j]]
        for i in range(dim + 1):
            if i != j:
                a[i] = [z - a[i][j] * b for z, b in zip(a[i], a[j])]

    def project(r):
        return [fsum(z[k] * v for z, v in zip(a, vector(r))) for k in (-2, -1)]

    return project


def forecast(panel, kind, dim):
    errors = []
    out = []
    for t in range(2018, 2027):
        cutoff = str(t) + "1228"
        train = [
            r
            for r in panel
            if not r["held"] and r["t"] < t and r["y"] and r["known"] <= cutoff
        ]
        predict = fit(train, dim)
        past = [(s, m) for when, s, m in errors if when <= cutoff]
        for r in panel:
            if r["t"] != t:
                continue
            s, m = predict(r)
            if not r["held"] and r["y"]:
                errors.append((r["known"], r["y"][0] - s, r["y"][1] - m))
            if t < 2020 or not r["held"]:
                continue
            # 同一企业同一期间的残差成对抽取，不能独立拼销量和毛利率。
            cases = [(exp(s + ds), r["gm"] + m + dm) for ds, dm in past]
            gains = sorted(v - 1 for v, _ in cases)
            gp = mean(v * g for v, g in cases)
            out.append(
                dict(
                    ticker=r["ticker"],
                    year=t,
                    task=kind,
                    dim=dim,
                    train=len(train),
                    calibration=len(past),
                    baseline=r["base"],
                    past_growth=exp(r["x"][0]) - 1,
                    peer_growth=exp(r["x"][6]) - 1 if r["x"][6] is not None else None,
                    gross_margin=r["gm"],
                    point=exp(s) - 1,
                    expected=mean(gains),
                    p10=gains[int(0.1 * len(gains))],
                    p90=gains[int(0.9 * len(gains))],
                    p_up=mean(v > 1 for v, g in cases),
                    p_joint=mean(v > 1 and v * g > r["gm"] for v, g in cases),
                    sales=r["base"] * (1 + mean(gains)),
                    gross=r["base"] * gp,
                    actual=exp(r["y"][0]) - 1 if r["y"] else None,
                    actual_gm=r["gm"] + r["y"][1] if r["y"] else None,
                    known=r["known"],
                )
            )
    return out


def shipment(market, share, capacity, delivery):
    return min((1 + market) * (1 + share), 1 + capacity) * delivery


def scenario(x, s):
    f = x["firm"]
    t = x["ticker"]
    if x["sector"] == "memory":
        path = memory_calc(dict(x, scenario=s, rates=[]))
        p = path["periods"][1]
        return dict(
            base=path["fy26"],
            base_core=path["ebit26"],
            sales=p["revenue"],
            core=p["ebit"],
            cash=p["fcff"],
            wc=p["delta_wc"],
            cost=p["cost"] + p["loss"],
        )
    base = f["nine"] + f["q4"]
    engine = f["engine"]
    ec = f["engine_cost"]
    if t == "01810.HK":
        vol = s["autos"] / 403900
        phone = 182314528000
        units = 1 + s["market"]
        sales = f["run"] + engine * (vol - 1) + phone * (units * (1 + s["price"]) - 1)
        cost = (
            f["cost"]
            + ec * (vol - 1)
            + 165586940000 * (units * (1 + s["inflation"]) - 1)
        )
    elif t == "00992.HK":
        idg = 4 * 17365018000 * 30237557 / 31786450
        extra = min(80000000000 * s["conversion"], engine * s["market"])
        sales = f["run"] + extra + idg * ((1 + s["pc"]) * (1 + s["price"]) - 1)
        cost = (
            f["cost"]
            + (extra + idg * ((1 + s["pc"]) * (1 + s["inflation"]) - 1))
            * f["cost"]
            / f["run"]
        )
    else:
        volume = shipment(s["market"], s["share"], s["capacity"], s["delivery"])
        w = base / f["run"]
        sales = base + w * engine * s["exposure"] * (volume * (1 + s["price"]) - 1)
        cost = w * (
            f["cost"] + ec * s["exposure"] * (volume * (1 + s["inflation"]) - 1)
        )
    core = (
        sales - cost - f["variable"] * sales / f["run"] - f["fixed"] * (1 + s["opex"])
    )
    wc = (
        f["ar"] * (sales / f["run"] - 1)
        + (f["stock"] - f["ap"]) * (cost / f["cost"] - 1)
        + s["delay"] * sales / 365
    )
    cash = (
        core - f["tax"] * max(0, core) - wc - sales * (f["capex_rate"] - f["da_rate"])
    )
    return dict(
        base=base,
        base_core=f["nine_core"] + f["q4_core"],
        sales=sales,
        core=core,
        cash=cash,
        wc=wc,
        cost=cost,
    )


def calculate(x, flow=None, perpetuity=None):
    if "panel" in x:
        return dict(code=x["code"], rows=forecast(x["panel"], x["task"], x["dim"]))
    out = []
    for label, s in x["tests"].items():
        p = scenario(x, s)
        out.append(
            dict(
                ticker=x["ticker"],
                name=x["firm"]["name"],
                unit=x["firm"].get("unit", "CNY"),
                case=label,
                growth=p["sales"] / p["base"] - 1,
                core_delta=p["core"] - p["base_core"],
                **p,
            )
        )
    return dict(code=x["code"], rows=out)
