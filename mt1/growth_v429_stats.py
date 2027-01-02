"""配对统计和压力项。所有区间在观察集内，不外推同周期以外。"""

from collections import defaultdict
from math import sqrt
from statistics import fmean
from .growth_v429_budget import (
    by,
    quant,
    frac,
    metrics,
    decisions,
    join,
    pairs,
    contrast,
)
from .growth_v429_signal import components


def average(x):
    return fmean(x) if x else None


def summary(data):
    vals = [v for v in data if v is not None]
    top = max(vals, default=None)
    return dict(
        total=len(data),
        n=len(vals),
        mean=average(vals),
        p10=quant(vals, 0.1),
        median=quant(vals, 0.5),
        p90=quant(vals, 0.9),
        minimum=min(vals, default=None),
        maximum=top,
        nonpositive=sum(v <= 0 for v in vals),
        max_share=frac(max(0, top), sum(max(0, v) for v in vals)) if vals else None,
        without_max=frac(sum(vals) - top, len(vals) - 1) if vals else None,
    )


def break_even(miss, error):
    if not miss or not error:
        return dict(solution="缺配对")
    x, y = fmean(miss), fmean(error)
    return dict(
        solution="两正" if min(x, y) > 0 else "非两正",
        ratio=x / y if min(x, y) > 0 else None,
        difference=x - 2 * y,
    )


def jack(value, reps):
    if value is None or len(reps) < 2 or None in reps:
        return None, None
    center = fmean(reps)
    delta = 1.96 * sqrt(
        (len(reps) - 1) / len(reps) * sum((x - center) ** 2 for x in reps)
    )
    return value - delta, value + delta


def cost(block, k, percent=30):
    losses = [
        p
        for p in block
        if p["type"] != "未判" and p["alt_cell"] == "FN" and p[f"alt{percent}"]
    ]
    errors = [p for p in block if p["type"] == "误普通"]
    a, b = ([r for r in rows if r[k] is not None] for rows in (losses, errors))

    def estimate(u, v):
        miss = [x[k] for x in u]
        err = [x[k] for x in v]
        return dict(miss=average(miss), error=average(err), **break_even(miss, err))

    out = estimate(a, b)
    out.update(
        super_cut=percent,
        paired_miss=len(losses),
        paired_error=len(errors),
        missed=len(a),
        errors=len(b),
        miss_firms=len({x["alternative"] for x in a}),
        error_firms=len({x["selected"] for x in b}),
        miss_sectors=len({x["sector"] for x in a}),
        error_sectors=len({x["sector"] for x in b}),
        miss_days=len({x["day"] for x in a}),
        error_days=len({x["day"] for x in b}),
    )
    firms = {x[t] for x in a + b for t in ("selected", "alternative")}
    replicates = []
    for c in sorted(firms):
        u, v = (
            [x for x in items if c not in (x["selected"], x["alternative"])]
            for items in (a, b)
        )
        replicates.append(estimate(u, v))
    for field in ("miss", "error", "difference", "ratio"):
        out[field + "_lo"], out[field + "_hi"] = jack(
            out.get(field), [r.get(field) for r in replicates]
        )
    if a:
        worst = max(a, key=lambda x: x[k])
        out["top"] = worst["alternative"]
        out["no_top"] = average(
            [
                x[k]
                for x in a
                if worst["alternative"] not in (x["selected"], x["alternative"])
            ]
        )
    if k == "ret":
        for label, group in (("miss", losses), ("error", errors)):
            for end in ("low", "high"):
                vals = [x["ret_" + end] for x in group]
                out[label + "_bound_" + end] = (
                    next((x for x in vals if isinstance(x, str)), None)
                    if any(isinstance(x, str) for x in vals)
                    else average(vals)
                )
    return out


def cluster(diffs):
    if not diffs:
        return dict(n=0, firms=0)
    m = fmean(x for _, x in diffs)
    e = defaultdict(float)
    for c, x in diffs:
        e[c] += x - m
    n, g = len(diffs), len(e)
    out = dict(n=n, firms=g, delta=m)
    if g >= 2:
        width = 1.96 * sqrt(g / (g - 1) * sum(v * v for v in e.values())) / n
        out.update(lo=m - width, hi=m + width)
    return out


def paired(block, other):
    right = {(r["id"], r["day"]): r for r in other if r["cell"]}
    comparisons = []
    for r in block:
        s = right.get((r["id"], r["day"]))
        if s and r["cell"]:
            comparisons.append((r, s))
    for label, kind in (("recall", 1), ("fpr", 0), ("super", 1)):
        diffs = [
            (r["code"], r["pick"] - s["pick"])
            for r, s in comparisons
            if r["hc"] == kind and (label != "super" or r["super30"])
        ]
        yield dict(metric=label, paired=len(comparisons), **cluster(diffs))


def stress(rows, ctrl):
    # 逐股和共同冲击剔除均先重新分桶，后重新排位。原模型保留冻结系数。
    # 不在主窗之间借用更晚结局；首点按原可排名时钟选。
    base = [r for r in rows if r["common"]]

    def run(sample, tag, recompute):
        if recompute:
            sample = [
                {k: v for k, v in r.items() if k not in ("D", "I")} for r in sample
            ]
            components(sample, ctrl)
            for r in sample:
                r["common"] = int("D" in r)
        result = dict(case=tag)
        for arm in ("D", "B", "动态"):
            choice = []
            for period in by(sample, "day").values():
                choice.extend(x for x in decisions(period, arm, "K") if x["common"])
            join(choice, sample)
            stats = metrics(choice)
            if arm == "D":
                result.update(stats)
                exchanges = []
                for period in by(choice, "day").values():
                    exchanges.extend(contrast(a, b) for a, b in pairs(period, ctrl))
                for k in ("ret", "op_value"):
                    t = cost(exchanges, k)
                    result.update(
                        {
                            k + "_" + f: t.get(f)
                            for f in (
                                "miss",
                                "error",
                                "difference",
                                "ratio",
                                "missed",
                                "errors",
                            )
                        }
                    )
            else:
                for f in ("recall", "TP", "FP", "mean_return", "hit30"):
                    result[arm + "_" + f] = stats[f]
        return result

    yield run(base, "全", False)
    earliest = [min(a, key=lambda r: r["day"]) for a in by(base, "code").values()]
    yield run(earliest, "每股首窗", False)
    yield run([r for r in base if not r["short"]], "长史", False)
    yield run([r for r in base if r["code"] != "000541.SZ"], "剔后查并购", False)
    yield run(
        [r for r in rows if r["code"] not in {"000541.SZ", "300582.SZ"}],
        "后查双并表",
        True,
    )
    yield run([r for r in base if r["sector"] != "其他电子Ⅲ"], "剔综合", False)
    yield run([dict(x, D=x["only_self"]) for x in base], "仅剔自身同池", False)
    for sector, group in by(base, "sector").items():
        yield run(group, "仅行业:" + sector, False)
        yield run([r for r in base if r["sector"] != sector], "剔行业:" + sector, False)
    for day, group in by(base, "day").items():
        yield run(group, "仅年度:" + day, False)
    for c in sorted({r["code"] for r in rows}):
        yield run([r for r in rows if r["code"] != c], "剔股:" + c, True)
    for metric in ("excess", "op_value"):
        selected = [
            x
            for group in by(base, "day").values()
            for x in decisions(group, "D", "K")
            if x["pick"]
        ]
        join(selected, base)
        vals = [r for r in selected if r[metric] is not None]
        if vals:
            c = max(vals, key=lambda r: r[metric])["code"]
            yield run(
                [r for r in rows if r["code"] != c], "剔最大:" + metric + ":" + c, True
            )
