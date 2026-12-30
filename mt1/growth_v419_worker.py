"""随 R2 纯函数发送。仅使用冻结的逐起点参数，标签不传入 project。"""

import math
from statistics import median

if __package__:
    from .growth_v418_r2_worker import cut, q, inventory, value


def features(t, hist, months, bits, metal):
    clock = "2026-12-30" if t == 8107 else cut(t)
    h = [r for r in hist if r["visible"] <= clock and r["i"] < t]
    m = next(
        (r for r in reversed(months) if r["i"] == t - 1 and r["visible"] <= clock), None
    )
    b = next((r for r in reversed(bits) if r["visible"] <= clock), None)
    if not h or not m or (not metal and not b):
        return None
    a = h[-1]
    # 存货/结转覆盖相对前期中位数，不能用未来季末的真实备货。
    ref = [r["inv"] / r["cost"] for r in h[-9:-1]]
    if not ref:
        return None
    excess = a["inv"] / a["cost"] / median(ref) - 1
    if metal:
        d = (m["auto_pct"] + m["cement_pct"]) / 200
        s = m["al_pct"] / 100
        c = -(m["hydro_pct"] + m["coal_pct"]) / 200
    else:
        d = (m["phone_pct"] + m["pc_pct"]) / 200
        s = (b["dram"] + b["nand"]) / 200 - 0.15
        c = d - s
    return dict(
        source=q(m["i"]),
        release=m["visible"],
        bits=None if metal else b["visible"],
        anchor=q(a["i"]),
        d=d,
        s=s,
        z=max(-1, min(1, excess)),
        c=c,
    )


def project(a, p, al, t, f, omit="", stress=False, mix=None):
    d, s, z, c = [0 if k == omit or omit == "all" else f[k] for k in "dszc"]
    metal = bool(al)
    if not metal and omit in ("s", "d"):
        c = d - s
    inv, ar = a["inv"], a["ar"]
    units = inv / a["cost"]
    path = []
    for i in range(a["i"] + 1, t + 9):
        h = i - t
        u = 2 ** (-max(0, h - 1) / 2) if h > 0 else 0
        lag = 2 ** (-(h - 2) / 2) if h >= 2 else 0
        pulse = max(0, min(h / 3, (9 - h) / 6)) if stress else 0
        shock = math.log(0.8) * pulse
        base = math.log(al[str(min(t, i))] / al[str(a["i"])]) if metal else 0
        sell = 0.25 * (d - s) * u
        cost = 0.1 * c * lag
        if mix:
            if metal:
                sell = sell * mix["al"] - pulse * (
                    0.1 * mix["coal"] + 0.08 * mix["external"]
                )
                cost += pulse * (0.12 * mix["power"] - 0.08 * mix["buy"])
            else:
                sell *= sum(mix["mix"][:2])
                cost *= mix["pass_rate"]
        volume = math.exp(p["annual"] * (i - a["i"]) / 4 + 0.2 * d * u)
        price = math.exp(p["beta"] * (base + shock) + sell)
        buy = math.exp(p["gamma"] * (base + shock) + cost) * (
            1 + 0.1 * min(1, h / 2) if stress else 1
        )
        cover = p["cover"] * (1 + 0.25 * z * u)
        count, purchase, used, end, left = inventory(
            units, inv, volume, cover, a["cost"] * buy
        )
        sales = a["sales"] * price * volume
        receivable = sales * (p["ar_rate"] + (30 / 91.25 if stress and h >= 5 else 0))
        receipts = sales * (1 + p["receipt"]) + ar - receivable
        fee = sales * p["fee"]
        capex = sales * p["cap"]
        cfo = receipts - purchase - fee + sales * p["other"]
        path.append(
            dict(
                q=q(i),
                h=h,
                volume=volume,
                driver_log=base + shock,
                price=price,
                buy=buy,
                cover=cover,
                sales=sales,
                opening=inv,
                open_units=units,
                new_qty=count,
                purchase=purchase,
                cost=used,
                gm=1 - used / sales,
                inv=end,
                ar0=ar,
                ar=receivable,
                receipts=receipts,
                fee=fee,
                op=sales - used - fee,
                capex=capex,
                cfo=cfo,
                cash=cfo - capex,
            )
        )
        units, inv, ar = left, end, receivable
    return path


def reverse(a, v):
    rate = v["rate"]
    need = a["price"] * a["units"] / a["share"] - a["excess"] + a["debt"] - v["pv"]
    if need <= 0:
        return dict(required=None, back=None)
    profit = need * rate * (1 + rate) ** 7
    back = (
        (v["pv"] + profit / rate / (1 + rate) ** 7 + a["excess"] - a["debt"])
        * a["share"]
        / a["units"]
    )
    return dict(required=profit, back=back)


def calculate(x, flow=None, perpetuity=None):
    hist = x["hist"]
    al = x["al"]
    by = {r["q"]: r for r in hist}
    tests = []
    signals = []
    for p in x["states"]:
        origin = p["origin"]
        t = int(origin[:4]) * 4 + int(origin[-1]) - 1
        f = features(t, hist, x["months"], x["bits"], bool(al))
        rows = [r for r in x["tests"] if r["origin"] == origin]
        if f:
            signals.append(dict(origin=origin, **f))
            pred = {
                key: {r["h"]: r for r in project(by[f["anchor"]], p, al, t, f, omit)}
                for key, omit in [
                    ("full", ""),
                    ("noD", "d"),
                    ("noS", "s"),
                    ("noZ", "z"),
                    ("noC", "c"),
                    ("control", "all"),
                ]
            }
            for r in rows:
                r.update({k: path[r["h"]][r["metric"]] for k, path in pred.items()})
        tests.extend(rows)
    f = features(8107, hist, x["months"], x["bits"], bool(al))
    signals.append(dict(origin="2026Q4", **f))
    paths = {}
    effects = []
    for case in ("base", "stress"):
        stress = case == "stress"
        for omit in ("", "d", "s", "z", "c", "all", "segment"):
            path = project(
                hist[-1],
                x["params"],
                al,
                8107,
                f,
                omit,
                stress,
                x["mix"] if omit == "segment" else None,
            )
            vals = [value(path, x["a"], stress, b) for b in ("jump", "fade", "hold")]
            if not omit:
                paths[case] = dict(path=path, values=vals)
            v = vals[1]
            effects.append(
                dict(
                    case=case,
                    omit=omit or "full",
                    v=v["v"],
                    pv=v["pv"],
                    tv=v["tv"],
                    **reverse(x["a"], v),
                )
            )
    return dict(
        code=x["code"],
        signals=signals,
        tests=tests,
        paths=paths,
        effects=effects,
        params=x["params"],
    )
