"""无网络分片；金额亿报表币、数量万、单位价万报表币。"""


def terminal(profit, g, r, w=0.1):
    if not w > g or r <= 0 or g > r:
        raise ValueError("终值条件")
    return profit * (1 - g / r) / (w - g)


def market(x, t):
    # 2028 已冻结；过渡到独立的 30/35 行业节点
    y = 2028 + t
    start, u0, u1, u2 = x["market"]
    demand = (
        u0 + (u1 - u0) * (y - start) / (2030 - start)
        if t <= 2
        else u1 + (u2 - u1) * (t - 2) / 5
    )
    content = x["usage"] * (1 + x["density"]) ** (y - start)
    total = demand * content
    return demand, content, total, total * x["access"]


def plan(x, case):
    q = x["q"]
    rows = []
    for t in range(1, 8):
        demand, content, total, sam = market(x, t)
        share = x["share30"] + (x["share35"] - x["share30"]) * max(t - 2, 0) / 5
        cap = q * (1 + x["ramp"]) ** min(t, 2) * (1 + x["late"]) ** max(t - 2, 0)
        if case == "突破":
            share *= 1.5
            cap *= 1.15 ** min(t, 3)
        if case == "竞争":
            share *= 1 - 0.35 * t / 7
        want = sam * share if t > 1 else (q + market(x, 2)[3] * share) / 2
        amt = min(want, cap, sam)
        price = x["asp"] * (1 + x["erosion"]) ** t * x["cycle"][t - 1]
        if case == "竞争":
            price *= 1 - 0.10 * t / 7
        parts = []
        for part, s in x["rest"].items():
            volume = (1 + x["legacy"].get(part, 0.02)) ** t
            p = s * (x["cycle"][t - 1] if part in x["linked"] else 1)
            parts.append(dict(part=part, qty=volume, price=p, sales=volume * p))
        rows.append(
            dict(
                year=2028 + t,
                demand=demand,
                content=content,
                total=total,
                sam=sam,
                tamMoney=total * price,
                samMoney=sam * price,
                orders=want,
                cap=cap,
                qty=amt,
                price=price,
                parts=parts,
            )
        )
    return rows


def evaluate(x, case="正推", target=None):
    rows = plan(x, case)
    base = x["base"]
    peak = base
    wc = base * x["wc"]
    last = base * x["normal"] * (1 - x["tax"])
    balance = x["cash28"]
    gap = x["gap28"]
    pv = x["explicit"]
    q30 = rows[1]["qty"]
    for t, row in enumerate(rows, 1):
        q = row["qty"]
        if target is not None:
            q = (x["q"] + target) / 2 if t == 1 else target * q / q30
        main = q * row["price"]
        sales = main + sum(a["sales"] for a in row["parts"])
        physical = q * x["asp"] + sum(
            a["qty"] * x["rest"][a["part"]] for a in row["parts"]
        )
        m = x["normal"]
        fee = x["expense"]
        if case == "平":
            sales = physical = base
        if case not in ("平", "量"):
            gain = x["scale"] * min(t / 2, 1)
            fee -= gain
            m += (
                gain
                - x["fade"] * max(t - 2, 0) / 5
                + x["beta"] * (x["cycle"][t - 1] - 1)
            )
            if case == "竞争":
                m -= 0.025 * t / 7
            if case == "突破":
                m += 0.02 * min(t / 2, 1)
            if case == "成本":
                m -= 0.03 * (1 - m - fee)
        op = sales * m
        tax = max(0, op) * x["tax"]
        nopat = op - tax
        delay = sales * 15 / 365 if case == "延收" else 0
        end = sales * x["wc"] + delay
        da = peak * x["kf"] / 10
        build = max(physical - peak, 0) * x["kf"]
        net = end - wc + build
        free = nopat - (0 if case in ("量", "率") else net)
        balance += free
        gap = max(gap, -balance)
        disc = free / 1.1 ** (2 + t)
        pv += disc
        row.update(
            qty=q,
            share=q / row["sam"],
            main=main,
            sales=sales,
            physical=physical,
            margin=m,
            cost=sales * (1 - m - fee),
            expense=fee * sales,
            op=op,
            tax=tax,
            nopat=nopat,
            delay=delay,
            wc=end,
            dwc=end - wc,
            da=da,
            maintenance=da,
            expansion=build,
            capex=da + build,
            net=net,
            iroic=(nopat - last) / net if net > 1e-8 else None,
            free=free,
            pv=disc,
            balance=balance,
            gap=gap,
            issue=gap / (0.8 * x["price"] * x["fx"]),
            excess=max(0, q - min(row["sam"], row["cap"])),
        )
        peak = max(peak, physical)
        wc, last = end, nopat
    g = 0 if case in ("平", "量", "率", "投入") else 0.02
    r = x["return35"] if case != "竞争" else 0.08
    tv = terminal(last, g, r) / 1.1**9
    equity = pv + tv + x["bridge"]
    return dict(
        rows=rows,
        tv=tv,
        tvEV=tv / (pv + tv) if pv + tv else None,
        value=equity / x["shares"] / x["fx"],
        gap=gap,
        g=g,
        r=r,
        feasible=all(a["excess"] < 1e-7 for a in rows),
        build=sum(a["expansion"] for a in rows),
    )


def roots(lines, fn):
    # 所有累计实物产能峰值切换点；每段现金与终值对销量皆仿射
    cuts = {0.0}
    for a, b in lines:
        for c, d in lines:
            if b != d and (z := (c - a) / (b - d)) > 0:
                cuts.add(z)
    cuts = sorted(cuts)
    ans = []
    for i, lo in enumerate(cuts):
        h = cuts[i + 1] if i + 1 < len(cuts) else None
        u = h if h is not None else lo + max(lo, 1)
        f, k = fn(lo), fn(u)
        if abs(f - k) < 1e-10:
            if abs(f) < 1e-9:
                ans.append((lo, h, "区间"))
        else:
            z = lo - f * (u - lo) / (k - f)
            if (
                z >= lo - 1e-9
                and (h is None or z <= h + 1e-9)
                and not any(abs(z - a[0]) < 1e-7 for a in ans)
            ):
                ans.append((max(0, z), h, "点"))
    return ans


def calculate(x, flow=None, perpetuity=None):
    cases = {
        label: evaluate(x, label)
        for label in ("平", "量", "率", "投入", "正推", "突破", "竞争", "成本", "延收")
    }

    def solve(z):
        return evaluate(x, target=z)

    lines = [(x["base"], 0)]
    for a, b in zip(solve(0)["rows"], solve(x["q"])["rows"]):
        lines.append((a["physical"], (b["physical"] - a["physical"]) / x["q"]))
    inverse = [
        dict(kind=kind, upper=h if kind == "区间" else None, **solve(z))
        for z, h, kind in roots(lines, lambda z: solve(z)["value"] - x["price"])
    ]
    return dict(code=x["code"], cases=cases, inverse=inverse)
