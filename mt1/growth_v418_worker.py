"""独立六股分片；金额元；历史与情景分开。"""

from statistics import mean
from math import log, pi, cos, sin, sqrt
from datetime import date, timedelta

if __package__:
    from .growth_v412_worker import next412, pv412, earnings412


def corr(pairs):
    if len(pairs) < 8:
        return None
    x, y = zip(*pairs)
    a, b = mean(x), mean(y)
    den = sqrt(sum((v - a) ** 2 for v in x) * sum((v - b) ** 2 for v in y))
    return sum((i - a) * (j - b) for i, j in pairs) / den if den else None


def wave(series):
    # 仅历史描述。分段线性对数趋势 + 月虚拟变量（同月差估年斜率）。
    n = len(series)
    if n < 36:
        return [], {}
    y = list(map(log, series))
    slope = mean(y[i] - y[i - 12] for i in range(12, n)) / 12
    z = [v - i * slope for i, v in enumerate(y)]
    m = [mean(z[i::12]) for i in range(12)]
    z = [v - m[i % 12] for i, v in enumerate(z)]
    if max(z) - min(z) < 1e-7:
        return z, {}
    ac = {i: corr(list(zip(z[i:], z))) for i in range(6, n // 2 + 1)}
    power = {
        n / k: sum(
            sum(v * f(2 * pi * k * i / n) for i, v in enumerate(z)) ** 2
            for f in (sin, cos)
        )
        for k in range(2, n // 6 + 1)
    }
    turns = []
    for i in range(4, n - 4):
        w = z[i - 4 : i + 5]
        sign = 1 if z[i] == max(w) else -1 if z[i] == min(w) else 0
        if not sign:
            continue
        if turns and turns[-1][1] == sign:
            if sign * (z[i] - z[turns[-1][0]]) > 0:
                turns[-1] = (i, sign)
        else:
            turns.append((i, sign))
    falls = [(j - i, z[i] - z[j]) for (i, s), (j, _) in zip(turns, turns[1:]) if s == 1]
    return z, dict(
        ac=ac,
        spectrum=power,
        turns=turns,
        falls=falls,
        period=max(power, key=power.get),
        acf=max(ac, key=ac.get),
    )


def quarter(i):
    return f"{i // 4}Q{i % 4 + 1}"


def oos(hist, driver, price, clock):
    a = {r["i"]: r for r in hist}

    def visible(t, cut):
        return t in a and a[t]["visible"] <= cut

    def feature(t, cut):
        if max(clock.get(t - 1, ""), clock.get(t - 5, "")) > cut:
            return None
        if t - 1 in driver and t - 5 in driver:
            return log(driver[t - 1] / driver[t - 5])

    data = []
    for t, r in a.items():
        cut = (date(t // 4, t % 4 * 3 + 1, 1) + timedelta(days=59)).isoformat()
        if not visible(t - 8, cut) or feature(t, cut) is None:
            continue
        j = next((k for k in range(t - 1, t - 8, -1) if visible(k, cut)), None)
        if j is None:
            continue
        base = a[t - 8]
        train = [
            (feature(u, cut), (a[u]["profit"] - a[u - 8]["profit"]) / a[u - 8]["sales"])
            for u in a
            if u < t
            and visible(u, cut)
            and visible(u - 8, cut)
            and feature(u, cut) is not None
        ]
        if len(train) < 8:
            continue
        x, y = zip(*train)
        mx, my = mean(x), mean(y)
        var = sum((v - mx) ** 2 for v in x)
        if not var:
            continue
        beta = sum((v - mx) * (w - my) for v, w in train) / var
        data.append(
            dict(
                q=quarter(t),
                cut=cut,
                n=len(train),
                known=quarter(j),
                actual=r["profit"],
                last=a[j]["profit"],
                season=a[t - 4]["profit"] if visible(t - 4, cut) else base["profit"],
                span=4 if visible(t - 4, cut) else 8,
                trend=base["profit"] + base["sales"] * my,
                cycle=base["profit"]
                + base["sales"] * (my + beta * (feature(t, cut) - mx)),
                signal=feature(t, cut),
                beta=beta,
            )
        )
    lag = []
    change = {
        t: (r["profit"] - a[t - 4]["profit"]) / a[t - 4]["sales"]
        for t, r in a.items()
        if t - 4 in a
    }
    for name, d in [("driver", driver), ("stock", price)]:
        for k in range(-4, 5):
            p = [
                (log(d[t - k] / d[t - k - 4]), v)
                for t, v in change.items()
                if t - k in d and t - k - 4 in d
            ]
            lag.append(dict(source=name, lead=k, n=len(p), r=corr(p)))
    return data, lag


def annual(a, rows, w, delay):
    s = a["s0"]
    last = dict(
        s=s,
        peak=s,
        fee_peak=s,
        cost=s * (1 - a["gm"]),
        m=a["gm"],
        delay_cost=0,
        n=a["n0"],
    )
    out = []
    for i, (sales, gm) in enumerate(rows):
        r = next412(dict(a, kind="gross"), sales, gm, last, delay if i else 0)
        r["k"] = r["fixed"] + max(0, r["customer"] + r["stock"])
        r["cash"] = r["n"] - r["k"]
        out.append(r)
        last = r
    f = a["share"]
    bridge = a["excess"] - a["debt"]
    val = pv412(dict(a, bridge=bridge), out, w)
    need = (a["price"] * a["units"] / f - bridge - val["explicit"]) * w * (1 + w) ** 7
    return out, dict(
        v=val["value"] * f if "value" in val else None,
        explicit=val["explicit"],
        tv=val.get("tv"),
        need=need,
        critical_gm=a["ex"] + need / ((1 - a["tax"] if need > 0 else 1) * sales),
        terminal=out[-1]["n"],
    )


def scenario(a, p, stress, cost=True):
    metal = "al" in p
    start = a["q3"]
    qs = []
    for i in range(9):
        trough = min(5, max(1, round(p["length"] / 3))) + (1 if stress else 0)
        u = min(
            i / trough,
            1,
            max(0, ((10 if stress else 8) - i) / ((10 if stress else 8) - trough)),
        )
        volume = (1 + p["growth"] * (0.5 if stress else 1)) ** (i / 4) * (
            1 - u * (0.08 if stress else 0.02)
        )
        if metal:
            al = (
                p["bridge"]
                if not i
                else p["last"]
                + (p["normal"] - p["last"]) * min(1, (i - 1) / 6)
                - u * (p["last"] * p["depth"] if stress else 0)
            )
            ao = p["ao4"] if not i else p["ao4"] + u * (400 if stress else -100)
            price = p["al"] * (al / p["al3"] - 1) + p["external"] * (ao / p["ao3"] - 1)
            coal = p["coal"] * (-0.2 if stress else -0.05) * u
            price += coal
            unit = p["buy"] * (ao / p["ao3"] - 1) + p["power"] * u * (
                0.12 if stress else 0.02
            )
            detail = dict(al=al, ao=ao, coal=coal)
        else:
            # 各产品价格相对Q3；采购成本滞后一季，不另扣同批跌价。
            spot = [
                (1 + b) * (1 - u * d * (1.6 if stress else 1))
                for b, d in zip(p["b"], p["depth"])
            ]
            price = sum(w * (v - 1) for w, v in zip(p["mix"], spot))
            buy = 1 + price
            lag = qs[-1]["buy"] if i else 1
            unit = (1 - a["q3_gm"]) * p["pass_rate"] * ((lag + buy) / 2 - 1)
            detail = dict(dram=spot[0], nand=spot[1], nor=spot[2], buy=buy, lag=lag)
        s = start * volume * (1 + price)
        c = start * volume * (1 - a["q3_gm"] + (unit if cost else 0))
        qs.append(
            dict(
                q=quarter(2026 * 4 + 3 + i),
                volume=volume,
                shock=u,
                price_delta=price,
                unit=unit,
                s=s,
                cost=c,
                m=1 - c / s,
                **detail,
            )
        )
    rows = []
    for i in (1, 5):
        sales = sum(r["s"] for r in qs[i : i + 4])
        rows.append((sales, 1 - sum(r["cost"] for r in qs[i : i + 4]) / sales))
    # 回归历史毛利；固定费高水位仍按原式。
    rows.extend([(sales, a["h"])] * 5)
    years, val = annual(a, rows, 0.12 if stress else 0.1, 30 if stress else 0)
    for i, r in enumerate(qs):
        if not i:
            fee = a["variable"] * r["s"] + (a["ex"] - a["variable"]) * max(
                a["s0"] / 4, r["s"]
            )
            r.update(fee=fee, n=earnings412(r["s"] - r["cost"] - fee, a["tax"]))
            continue
        y = years[(i - 1) // 4]
        part = r["s"] / y["s"]
        fee = part * y["fees"]
        op = r["s"] - r["cost"] - fee
        net = op * (1 - a["tax"] if y["op"] > 0 else 1)
        r.update(
            fee=fee,
            n=net,
            fixed=part * y["fixed"],
            wc=part * (y["k"] - y["fixed"]),
            cash=net - part * y["k"],
        )
    return qs, years, val


def calculate(x, flow=None, perpetuity=None):
    a, p = x["a"], x["p"]
    d = {int(k): v for k, v in x["d"].items()}
    prices = {int(k): v for k, v in x["prices"].items()}
    tests, lags = oos(x["hist"], d, prices, {int(k): v for k, v in x["clock"].items()})
    old = []
    s = a["s0"]
    for g in [a["g27"], a["g28"], 0, 0, 0, 0, 0]:
        s *= 1 + g
        old.append((s, a["q3_gm"]))
    oldv = annual(a, old, 0.1, 0)[1]["v"]
    norm = annual(a, old[:2] + [(s, a["h"])] * 5, 0.1, 0)[1]["v"]
    flat = scenario(a, p, False, False)[2]["v"]
    q, yr, v = scenario(a, p, False)

    # 只对27/28两年毛利做平行移动；不更改终值口径。
    def shifted(b):
        return annual(
            a,
            [(r["s"], r["m"] + (b if i < 2 else 0)) for i, r in enumerate(yr)],
            0.1,
            0,
        )[1]["v"]

    lo, hi = -0.5, 0.5
    implied = None
    if shifted(lo) <= a["price"] <= shifted(hi):
        for _ in range(42):
            mid = (lo + hi) / 2
            if shifted(mid) < a["price"]:
                lo = mid
            else:
                hi = mid
        implied = hi
    return dict(
        code=x["code"],
        implied=implied,
        tests=tests,
        lags=lags,
        old=oldv,
        norm=norm,
        flat=flat,
        base=(q, yr, v),
        stress=scenario(a, p, True),
    )
