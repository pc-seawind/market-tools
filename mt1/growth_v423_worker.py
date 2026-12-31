"""分片纯函数：预测不接收标签，事后按同一公司、截点、期限评分。"""


def tax23(op):
    return op - max(op, 0) * 0.2


def signals(a, b):
    # 不把研发费用本身当垄断力：同时要求毛利不降；规模须费用率下降、资本周转不差
    return dict(
        tech=int(b["rd"] is not None and b["rd"] > 0 and b["gm"] >= a["gm"]),
        sticky=int(b["s"] >= a["s"] and b["gm"] >= a["gm"]),
        scale=int(
            None not in (a["fee"], b["fee"])
            and b["fee"] < a["fee"]
            and b["s"] / b["cap"] >= a["s"] / a["cap"]
        ),
        supply=int(b["ap"] >= a["ap"] and b["lev"] < 0.6),
    )


def forecast(a, b, model):
    g = max(-0.4, min(0.4, b["s"] / a["s"] - 1))
    m = b["op"] / b["s"]
    normal = (m + a["op"] / a["s"]) / 2
    base = b["s"]
    prev = b["cap"]
    flags = signals(a, b)
    out = []
    for t in range(1, 6):
        base *= 1 + (g if model == "外推" else g / 2**t)
        if model == "外推":
            op = m * base
            cf = b["cash"] / b["s"] * base
            s = base
            cap = base * b["cap"] / b["s"]
        else:
            k = 0 if model == "421P" else min(t / 3, 1)

            def mode(key):
                return 0.5 * flags[key] if model in ("优势P", key) else 0

            q = base * (1 - 0.02 * k * (1 - mode("sticky")))
            s = q * (1 - 0.02 * k * (1 - mode("tech")))
            op = (
                q * (normal + (m - normal) / 2**t)
                - (q - s)
                - s * 0.01 * k * (1 - mode("scale"))
            )
            cap = q * b["cap"] / b["s"] + s * 15 / 365 * k * (1 - mode("supply"))
            cf = tax23(op) - (cap - prev)
        out.append(dict(s=s, op=op, cap=cap, cash=cf))
        prev = cap
    return out


def metrics(b, path):
    x = path[-1]
    g = (x["s"] / b["s"]) ** (1 / len(path)) - 1
    dc = x["cap"] - b["cap"]
    excess = [tax23(r["op"]) / p["cap"] - 0.1 for p, r in zip([b] + path, path)]
    persist = int(min(excess) > 0)
    success = g >= 0.15 and persist and sum(i["cash"] for i in path) > 0
    return dict(
        s=x["s"],
        margin=x["op"] / x["s"],
        cash=x["cash"],
        g=g,
        persist=persist,
        spread=min(excess),
        iroic=(tax23(x["op"]) - tax23(b["op"])) / dc if dc > 0 else None,
        state="成长" if success else "失速" if g < 0 or x["op"] < 0 else "普通",
    )


def replace23(b, pred, actual):
    parts = dict(volume=0, margin=0, capital=0, conversion=0, pv=0)
    p = a = b
    for i, (x, y) in enumerate(zip(pred, actual, strict=True), 1):
        scale = 1 / (1.10**i * b["s"])
        xp = tax23(x["op"])
        yp = tax23(y["op"])
        mid = tax23(y["s"] * x["op"] / x["s"])
        dx = x["cap"] - p["cap"]
        dy = y["cap"] - a["cap"]
        parts["volume"] += (mid - xp) * scale
        parts["margin"] += (yp - mid) * scale
        parts["capital"] += (dx - dy) * scale
        parts["conversion"] += (y["cash"] - yp + dy - (x["cash"] - xp + dx)) * scale
        parts["pv"] += (y["cash"] - x["cash"]) * scale
        p, a = x, y
    return parts


def calculate(x, flow=None, perpetuity=None):
    rows = []
    for origin in x["origins"]:
        a, b = origin["prev"], origin["anchor"]
        for model in [
            "外推",
            "421P",
            "422P",
            "优势P",
            "tech",
            "sticky",
            "scale",
            "supply",
        ]:
            projected = forecast(a, b, model)
            for obs in origin["tests"]:
                h = obs["meta"]["h"]
                actual = obs["path"]
                pred = projected[:h]
                m = metrics(b, actual)
                f = metrics(b, pred)
                r = dict(
                    **obs["meta"],
                    model=model,
                    stage="快" if b["s"] / a["s"] >= 1.15 else "慢",
                    debt="高" if b["lev"] >= 0.6 else "低",
                    s0=b["s"],
                    m0=b["op"] / b["s"],
                    cash0=b["cash"],
                    **signals(a, b),
                )
                for k in m:
                    r["a_" + k] = m[k]
                    r["p_" + k] = f[k]
                r.update(replace23(b, pred, actual))
                r["actual_flow"] = ";".join(str(i["cash"]) for i in actual)
                r["pred_flow"] = ";".join(str(i["cash"]) for i in pred)
                rows.append(r)
    return dict(code=x["code"], rows=rows)
