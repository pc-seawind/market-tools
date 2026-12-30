"""R2 纯函数。预测阶段不传未来值、股价、旧模型参数或最终标签。"""

import math
from statistics import median, mean


def q(i):
    return f"{i // 4}Q{i % 4 + 1}"


def cut(i):
    return f"{i // 4}-" + ("03-31", "06-30", "09-30", "12-31")[i % 4]


def yok(d):
    return {i: math.log(v / d[i - 4]) for i, v in sorted(d.items()) if i - 4 in d}


def slope(x, y):
    mx, my = mean(x), mean(y)
    var = sum((z - mx) ** 2 for z in x)
    return sum((u - mx) * (v - my) for u, v in zip(x, y)) / var if var else None


def stage(d):
    # 同比去季节；前八期基准，连续两点同侧越界才确认台阶。
    z = yok(d)
    shifts = []
    peaks = []
    for i in z:
        if all(j in z for j in range(i - 9, i)):
            ref = [z[j] for j in range(i - 9, i - 1)]
            m = median(ref)
            bound = max(0.05, 3 * median(abs(v - m) for v in ref))
            if (z[i] - m) * (z[i - 1] - m) > 0 and min(
                abs(z[j] - m) for j in (i, i - 1)
            ) > bound:
                if not shifts or i - shifts[-1] > 3:
                    shifts.append(i)
        if i - 2 in z and i - 1 in z:
            kind = int(z[i - 1] > max(z[i - 2], z[i])) - int(
                z[i - 1] < min(z[i - 2], z[i])
            )
            if kind:
                peaks.append((i - 1, kind))
    arcs = []
    for (a, j), (b, k), (c, last_sign) in zip(peaks, peaks[1:], peaks[2:]):
        if (j, k, last_sign) != (1, -1, 1) or any(a <= u <= c for u in shifts):
            continue
        if all(t in z for t in range(a, c + 1)):
            arcs.append((a, b, c, (z[a] - z[b]) / 2, b - a, c - b))
    stable = False
    if len(arcs) >= 2:
        mid = len(arcs) // 2
        ratios = [
            median(r[j] for r in arcs[:mid]) / median(r[j] for r in arcs[mid:])
            for j in (3, 4, 5)
        ]
        stable = all(0.5 <= r <= 2 for r in ratios)
    else:
        ratios = []
    end = max(d)
    last = peaks[-1] if peaks and peaks[-1][0] == end - 1 else None
    return dict(
        signal_end=q(end),
        yoy=z.get(end),
        breaks=[q(j) for j in shifts],
        new_break=end in shifts,
        turn=last[1] if last else 0,
        arcs=[[q(a), q(b), q(c), v, f, r] for a, b, c, v, f, r in arcs],
        ratios=ratios,
        stable=stable,
        depth=median(v[3] for v in arcs) if stable else None,
        fall=median(v[4] for v in arcs) if stable else None,
        recover=median(v[5] for v in arcs) if stable else None,
    )


def shock(state, h, case):
    # 有可重复的完整峰谷峰，才用估计；其余仅做压力边界。
    if case == "flat" or h <= 0:
        return 0
    if state["stable"] and not state["new_break"]:
        down, up = state["fall"], state["recover"]
        sign = (
            -1 if state["turn"] == 1 or (not state["turn"] and state["yoy"] >= 0) else 1
        )
        depth = state["depth"]
        if sign == 1:
            down, up = up, down
        if case == "stress":
            sign, depth, down, up = -1, 1.5 * depth, down + 1, up + 2
    elif case == "stress":
        sign, depth, down, up = -1, -math.log(0.8), 3, 6
    else:
        return 0
    return sign * depth * max(0, min(h / down, (down + up - h) / up))


def calibrate(hist, al, window):
    # 不用终点横截面权重；无足够同比对时，留在独立的无行业信号边界。
    a = hist[-1]
    by = {v["i"]: v for v in hist}
    win = hist[-window:]
    ys = yok({t: r["sales"] for t, r in by.items()})
    yc = yok({t: r["cost"] for t, r in by.items()})
    beta, gamma = 1.0, 0.0
    if al:
        x = yok(al)
        keys = sorted(x.keys() & ys.keys())
        if len(keys) >= 8:
            beta = slope([x[t] for t in keys], [ys[t] for t in keys])
            gamma = slope([x[t] for t in keys], [yc[t] for t in keys])
            beta = max(0, min(1, beta)) if beta is not None else 0
            gamma = max(0, min(1, gamma)) if gamma is not None else 0
        else:
            beta = gamma = 0
    else:
        x = {t: ys[t] - yc[t] for t in ys}
    growth = [ys[t] - beta * x[t] for t in sorted(ys.keys() & x.keys())[-8:]]

    def ratio(k, den):
        return median(v[k] / v[den] for v in win)

    adjacent = [(by[v["i"] - 1], v) for v in win if v["i"] - 1 in by]
    # 现金残差包含税、折旧、票据、供应商信用等，绝不再加应付变化。
    receipt = median(
        (v["receipts"] - v["sales"] + v["ar"] - u["ar"]) / v["sales"]
        for u, v in adjacent
    )
    other = median(
        (v["cfo"] - v["op"] - (v["receipts"] - v["sales"]) + v["inv"] - u["inv"])
        / v["sales"]
        for u, v in adjacent
    )
    return dict(
        anchor=q(a["i"]),
        beta=beta,
        gamma=gamma,
        annual=max(-0.1, min(0.1, median(growth))) if growth else 0,
        cover=ratio("inv", "cost"),
        ar_rate=ratio("ar", "sales"),
        fee=ratio("fee", "sales"),
        cap=ratio("capex", "sales"),
        receipt=receipt,
        other=other,
    )


def inventory(open_units, opening, volume, cover, unit):
    count = max(0, volume * (1 + cover) - open_units)
    purchase = count * unit
    avg = (opening + purchase) / (open_units + count)
    cost = avg * volume
    return count, purchase, cost, opening + purchase - cost, open_units + count - volume


def predict(hist, al, origin, case, window=8, short_exposure=None, shadow=None, step=0):
    a = hist[-1]
    d = al if al else {v["i"]: v["sales"] / v["cost"] for v in hist}
    state = stage(d) if shadow is None else shadow
    p = calibrate(hist, al, window)
    if short_exposure is not None:
        p["beta"] = short_exposure
    units = a["inv"] / a["cost"]
    inv, ar = a["inv"], a["ar"]
    result = []
    for i in range(a["i"] + 1, origin + 9):
        h = i - origin
        # 已实现的行业变化只读至起点，未披露公司季必须逐季搭桥。
        diff = math.log(d[min(i, max(d))] / d[a["i"]]) + shock(state, i - max(d), case)
        if h > 0:
            diff += step
        volume = math.exp(p["annual"] * (i - a["i"]) / 4)
        price = math.exp(p["beta"] * diff)
        buy = math.exp(p["gamma"] * diff)
        if case == "stress" and h > 0:
            buy *= 1 + 0.1 * min(h / 2, 1)
        sales = a["sales"] * price * volume
        count, purchase, cost, end, new_units = inventory(
            units, inv, volume, p["cover"], a["cost"] * buy
        )
        end_ar = sales * (
            p["ar_rate"] + (30 / 91.25 if case == "stress" and h >= 5 else 0)
        )
        receipts = sales + ar - end_ar + sales * p["receipt"]
        fee = sales * p["fee"]
        op = sales - cost - fee
        capex = sales * p["cap"]
        cfo = receipts - purchase - fee + sales * p["other"]
        result.append(
            dict(
                q=q(i),
                h=h,
                volume=volume,
                driver_log=diff,
                price=price,
                buy=buy,
                sales=sales,
                opening=inv,
                open_units=units,
                new_qty=count,
                purchase=purchase,
                cost=cost,
                inv=end,
                ar0=ar,
                ar=end_ar,
                receipts=receipts,
                fee=fee,
                op=op,
                cfo=cfo,
                capex=capex,
                cash=cfo - capex,
            )
        )
        units, inv, ar = new_units, end, end_ar
    return p, state, result


def value(path, a, stress, branch):
    # 仅沿用原股债、税率、折现和归属。报表CFO含利息等残差，不再用作FCFF。
    rate = 0.12 if stress else 0.10
    rows = []
    for i in (1, 5):
        block = [v for v in path if i <= v["h"] < i + 4]
        s = sum(v["sales"] for v in block)
        op = sum(v["op"] for v in block)
        net = op - max(0, op) * a["tax"]
        wc = block[-1]["inv"] - block[0]["opening"] + block[-1]["ar"] - block[0]["ar0"]
        fixed = a["kf"] * max(0, s - max([a["s0"]] + [r["s"] for r in rows]))
        rows.append(
            dict(
                s=s,
                gm=1 - sum(v["cost"] for v in block) / s,
                n=net,
                k=fixed + max(0, wc),
                fixed=fixed,
                wc=wc,
            )
        )
    gm = rows[-1]["gm"]
    prior = gm
    # 无恢复只锁毛利。费用率同样归一，隔离毛利切换影响。
    for j in range(1, 6):
        scale = {"jump": 1, "fade": min(j / 3, 1), "hold": 0}[branch]
        m = gm + (a["h"] - gm) * scale
        op = s * (m - a["ex"])
        wc = a["ki"] * s * (prior - m)
        rows.append(
            dict(s=s, gm=m, n=op - max(0, op) * a["tax"], k=max(0, wc), fixed=0, wc=wc)
        )
        prior = m
    pv = sum(
        r["n"] / (1 + rate) ** (i + 1) - r["k"] / (1 + rate) ** max(1, i)
        for i, r in enumerate(rows)
    )
    net = rows[-1]["n"]
    tv = net / rate / (1 + rate) ** 7 if net > 0 else None
    bridge = a["excess"] - a["debt"]
    val = (pv + tv + bridge) * a["share"] / a["units"] if tv is not None else None
    return dict(branch=branch, rate=rate, pv=pv, tv=tv, v=val, rows=rows)


def evaluate(hist, al, t, market):
    visible = [v for v in hist if v["visible"] <= cut(t) and v["i"] <= t]
    if len(visible) < 5:
        return None
    known = {v["i"]: v for v in visible}
    j = max(known)
    if j - 4 not in known or not any(i - 1 in known for i in sorted(known)[-8:]):
        return None
    signal = {k: v for k, v in al.items() if k <= t}
    p, state, path = predict(visible, signal, t, "base")
    flat = (
        predict(visible, signal, t, "flat")[2]
        if state["stable"] and not state["new_break"]
        else path
    )
    short = predict(visible, signal, t, "base", window=4)[2]
    actual = {v["i"]: v for v in hist}
    px = [market.get(i) for i in range(t - 2, t + 1)]
    stock_turn = None
    if None not in px:
        stock_turn = int(px[1] > max(px[0], px[2])) - int(px[1] < min(px[0], px[2]))
    out = []
    for r, b, s, prev in zip(path[1:], flat[1:], short[1:], path[:-1]):
        i = t + r["h"]
        if r["h"] < 1 or i not in actual:
            continue
        old = next((k for k in range(i - 4, min(known) - 1, -4) if k in known), None)
        if old is None:
            continue
        factor = (known[j]["sales"] / known[j - 4]["sales"]) ** ((i - j) / 4)
        for k in ("sales", "cost", "op", "inv", "ar", "receipts", "capex", "cash"):
            out.append(
                dict(
                    origin=q(t),
                    cut=cut(t),
                    anchor=q(j),
                    last_clock=max(v["visible"] for v in visible),
                    season_q=q(old),
                    target=q(i),
                    h=r["h"],
                    metric=k,
                    actual=actual[i][k],
                    previous=actual[i - 1][k],
                    pred_previous=prev[k],
                    short=s[k],
                    stock_turn=stock_turn,
                    driver_yoy=state["yoy"],
                    last=known[j][k],
                    season=known[old][k],
                    old=known[j][k] * factor,
                    model=r[k],
                    flat=b[k],
                    turn=state["turn"],
                    active=state["stable"] and not state["new_break"],
                )
            )
    return out, dict(origin=q(t), **p, **state)


def calculate(x, flow=None, perpetuity=None):
    hist = x["hist"]
    al = {int(k): v for k, v in x["al"].items()}
    market = {int(k): v for k, v in x["prices"].items()}
    tests = []
    states = []
    for t in range(hist[0]["i"], hist[-1]["i"]):
        result = evaluate(hist, al, t, market)
        if result:
            tests.extend(result[0])
            states.append(result[1])
    paths = {}
    for case in ("base", "stress"):
        p, state, path = predict(
            hist, al, 2026 * 4 + 3, case, short_exposure=x["short_exposure"]
        )
        paths[case] = dict(
            path=path,
            values=[
                value(path, x["a"], case == "stress", branch)
                for branch in ("jump", "fade", "hold")
            ],
        )
    return dict(
        code=x["code"], states=states, tests=tests, params=p, state=state, paths=paths
    )
