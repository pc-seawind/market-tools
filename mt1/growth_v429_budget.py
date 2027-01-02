"""同名额、原界线、同业换位三者分开。没有结局时仍可冻结每个名额和配对。"""

from collections import Counter, defaultdict
from statistics import fmean
from math import floor
from .growth_v429_signal import ARMS, related

FIXED = (*ARMS, "中性B", "代码")


def by(rows, k):
    buckets = defaultdict(list)
    for r in rows:
        buckets[r[k]].append(r)
    return buckets


def neutral(pool, k):
    groups = by(pool, "sector")
    size = len(pool)
    quota = {s: k * len(a) // size for s, a in groups.items()}
    order = sorted(groups, key=lambda s: (-(k * len(groups[s]) % size), s))
    for s in order[: k - sum(quota.values())]:
        quota[s] += 1
    return {
        r["code"]
        for s, b in groups.items()
        for r in sorted(b, key=lambda r: (-r["B"], r["code"]))[: quota[s]]
    }


def decisions(block, arm, mode):
    """一个截点；共同K不由未来缺价或分类阈值是否有效决定。"""
    pool = [r for r in block if r["common"]]
    k = len(pool) // 10
    key = "B" if arm == "中性B" else arm

    def score(r):
        return -int(r["code"][:6]) if arm == "代码" else r.get(key)

    order = sorted(pool, key=lambda r: (-score(r), r["code"]))
    ranks = {r["code"]: i for i, r in enumerate(order, 1)}
    selected = neutral(pool, k) if arm == "中性B" else set(list(ranks)[:k])
    for r in block:
        c = r["code"]
        pick = (
            r.get("call_" + arm)
            if mode != "K"
            else int(c in selected)
            if r["common"]
            else None
        )
        yield dict(
            id=r["id"],
            code=c,
            sector=r["sector"],
            horizon=r["horizon"],
            day=r["day"],
            arm=arm,
            mode=mode,
            score=score(r),
            pick=pick,
            rank=ranks.get(c),
            common=r["common"],
            K=k if mode == "K" else None,
            reason=""
            if pick is not None
            else (
                r["problem"]
                or (
                    "同池不足"
                    if mode == "K"
                    else "同业稀疏"
                    if score(r) is None
                    else "无阈值"
                )
            ),
        )


def pairs(block, ctrl):
    for pool in by([r for r in block if r["pick"] is not None], "sector").values():
        yes = sorted(
            (r for r in pool if r["pick"]), key=lambda r: (r["score"], r["code"])
        )
        no = sorted(
            (r for r in pool if not r["pick"]), key=lambda r: (-r["score"], r["code"])
        )
        for a in yes:
            b = next((x for x in no if not related(a["code"], x["code"], ctrl)), None)
            if b:
                no.remove(b)
                a["peer"] = b["code"]
                b["peer"] = a["code"]
                yield a, b


def freeze(rows, ctrl):
    decisions_all, swaps = [], []
    for block in by(rows, "day").values():
        for mode, arms in [("K", FIXED), ("阈值", ARMS)]:
            for arm in arms:
                batch = list(
                    decisions(
                        block, arm, "机械" if mode == "阈值" and arm == "动态" else mode
                    )
                )
                swaps.extend(pairs(batch, ctrl))
                decisions_all.extend(batch)
    return decisions_all, swaps


def classify(pick, hc):
    if pick is None or hc is None:
        return None
    return (("TN", "FN"), ("FP", "TP"))[pick][hc]


def join(items, rows):
    data = {(r["id"], r["day"]): r for r in rows}
    for x in items:
        r = data[x["id"], x["day"]]
        x.update(
            {
                k: r.get(k)
                for k in (
                    "name",
                    "short",
                    "origin",
                    "end",
                    "status",
                    "hc",
                    "kind",
                    "super25",
                    "super30",
                    "super35",
                    "op_value",
                    "profit_delta",
                    "cash_scale",
                    "ret",
                    "excess",
                    "gap",
                )
            }
        )
        x["cell"] = classify(x["pick"], x["hc"])


def contrast(a, b):
    meta = {k: a[k] for k in ("mode", "arm", "horizon", "day", "sector")}
    row = dict(
        meta,
        selected=a["code"],
        alternative=b["code"],
        sel_cell=a["cell"],
        alt_cell=b["cell"],
        selected_kind=a["kind"],
        alt_kind=b["kind"],
        alt25=b["super25"],
        alt30=b["super30"],
        alt35=b["super35"],
    )
    row["type"] = (
        "未判"
        if not a["cell"] or not b["cell"]
        else "漏" + b["kind"]
        if b["cell"] == "FN"
        else "误" + a["kind"]
        if a["cell"] == "FP"
        else "命中"
    )
    for k in ("op_value", "profit_delta", "cash_scale", "ret"):
        u, v = a[k], b[k]
        row["in_" + k], row["out_" + k] = u, v
        row[k] = v - u if u is not None and v is not None else None
    row["ret_low"] = (
        row["ret"]
        if row["ret"] is not None
        else "-∞"
        if a["ret"] is None
        else -1 - a["ret"]
    )
    row["ret_high"] = (
        row["ret"]
        if row["ret"] is not None
        else "+∞"
        if b["ret"] is None
        else b["ret"] + 1
    )
    return row


def frac(x, y):
    return x / y if y else None


def quant(vals, p):
    if not vals:
        return None
    a = sorted(vals)
    q = p * (len(a) - 1)
    i = floor(q)
    return a[i] + (q - i) * (a[min(i + 1, len(a) - 1)] - a[i])


def metrics(rows):
    known = [r for r in rows if r["cell"]]
    selected = [r for r in rows if r["pick"]]
    cells = Counter(r["cell"] for r in known)
    tp, fp, fn, tn = (cells[x] for x in ("TP", "FP", "FN", "TN"))
    pos, neg = tp + fn, fp + tn
    n = len(selected)
    out = dict(
        pool=len(rows),
        unavailable=sum(r["pick"] is None for r in rows),
        ungraded=sum(r["pick"] is not None and not r["cell"] for r in rows),
        n=len(known),
        firms=len({x["code"] for x in known}),
        pos=pos,
        neg=neg,
        winners=len({x["code"] for x in known if x["hc"]}),
        calls=n,
        judged_calls=tp + fp,
        TP=tp,
        FP=fp,
        FN=fn,
        TN=tn,
        base=frac(pos, len(known)),
        precision=frac(tp, tp + fp),
        recall=frac(tp, pos),
        fpr=frac(fp, neg),
        allow=neg // 10 if neg else None,
        within=int(fp * 10 <= neg) if neg else None,
        paired=sum(bool(x.get("peer")) for x in selected),
    )
    for pct in (25, 30, 35):
        sup = [x for x in known if x["super" + str(pct)]]
        hit = sum(x["pick"] for x in sup)
        out.update(
            {
                f"total{pct}": len(sup),
                f"firms{pct}": len({x["code"] for x in sup}),
                f"hit{pct}": hit,
                f"capture{pct}": frac(hit, len(sup)),
            }
        )
    for m in ("op_value", "excess"):
        tail = [
            x for x in rows if x["pick"] is not None and x[m] is not None and x[m] > 0
        ]
        den = sum(x[m] for x in tail)
        val = sum(x[m] for x in tail if x["pick"])
        out.update({m + "_den": den, m + "_part": val, m + "_capture": frac(val, den)})
    ret = [r["ret"] for r in selected if r["ret"] is not None]
    count = Counter(x["sector"] for x in selected)
    out.update(
        priced=len(ret),
        missing=n - len(ret),
        mean_return=frac(sum(ret), len(ret)),
        median=quant(ret, 0.5),
        p10=quant(ret, 0.10),
        worst=min(ret, default=None),
        down=frac(sum(t < 0 for t in ret), len(ret)),
        lower=frac(sum(ret) - (n - len(ret)), n),
        upper="+∞" if n > len(ret) else frac(sum(ret), n),
        hhi=frac(sum(v * v for v in count.values()), n * n),
        largest=frac(max(count.values(), default=0), n),
    )
    for m in ("op_value", "profit_delta", "cash_scale", "excess"):
        values = [x[m] for x in selected if x[m] is not None]
        out["mean_" + m] = fmean(values) if values else None
    return out


def uniform(pool):
    k = len(pool) // 10
    a = [r for r in pool if r["cell"]]
    pos = sum(r["hc"] for r in a)
    neg = len(a) - pos
    prob = frac(k, len(pool))
    ret = [r["ret"] for r in pool if r["ret"] is not None]
    out = dict(
        pool=len(pool),
        n=len(a),
        calls=k,
        pos=pos,
        neg=neg,
        base=frac(pos, len(a)),
        precision=frac(pos, len(a)) if k else None,
        recall=prob if pos else None,
        fpr=prob if neg else None,
        mean_return=frac(sum(ret), len(ret)),
        priced_pool=len(ret),
    )
    if pool:
        out.update(
            TP=prob * pos,
            FP=prob * neg,
            FN=(1 - prob) * pos,
            TN=(1 - prob) * neg,
            hit30=sum(r["super30"] for r in a) * prob,
            down=frac(sum(t < 0 for t in ret), len(ret)),
            op_value_capture=prob,
            excess_capture=prob,
        )
    return out
