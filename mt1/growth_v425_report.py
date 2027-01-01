"""只消费揭盲后的同键结果。公司是抽样单元；误报不除以报正数。"""

from collections import defaultdict, Counter
from statistics import fmean
from .growth_v423_history import interval
from .growth_v424_report import binary, stats, frac, AMOUNT
from .growth_v425_model import LABELS, OLD_MODELS
from .growth_v425_sources import save

FULL = "BTOL"
PAIRS = [(FULL, k) for k in (*OLD_MODELS, "B", "BTO", "BTL", "BOL")] + [
    (k, "B") for k in ("BT", "BO", "BL")
]


def groups(data, *keys):
    out = defaultdict(list)
    for r in data:
        out[tuple(r[k] for k in keys)].append(r)
    return out


def reduce_windows(rows, h):
    kept = []
    for g in groups(rows, "code").values():
        last = -h
        for r in sorted(g, key=lambda x: x["year"]):
            if r["year"] - last >= h:
                kept.append(r)
                last = r["year"]
    return kept


def paired(a, b):
    match = {(r["code"], r["year"], r["h"]): r for r in b}
    return [(r, match[r["code"], r["year"], r["h"]]) for r in a]


def diff(a, b):
    pairs = paired(a, b)
    v = [r["loss"] - s["loss"] for r, s in pairs]
    delta, lo, hi = interval(a, v)
    by = defaultdict(list)
    for (r, _), d in zip(pairs, v):
        by[r["code"]].append(d)
    left = [
        dict(
            code=c,
            n=len(g),
            own=fmean(g),
            without=(sum(v) - sum(g)) / (len(v) - len(g)) if len(g) < len(v) else None,
        )
        for c, g in by.items()
    ]
    out = dict(
        n=len(a),
        firms=len(by),
        delta=delta,
        low=lo,
        high=hi,
        equal=fmean(map(fmean, by.values())),
        loo_max=max(r["without"] for r in left) if len(by) > 1 else None,
    )
    for k in AMOUNT:
        for scaled in (False, True):
            key = k + ("_scaled" if scaled else "_raw")
            d = [
                (abs(x["a_" + k] - x["p_" + k]) - abs(y["a_" + k] - y["p_" + k]))
                / (x["s0"] if scaled else 1)
                for x, y in pairs
            ]
            out[key], out[key + "_lo"], out[key + "_hi"] = interval(a, d)
    for k in ("high", "hc", "stall"):
        x, y = binary(a, k), binary(b, k)
        for z in ("precision", "recall"):
            out[k + "_" + z] = (
                x[z] - y[z] if x[z] is not None and y[z] is not None else None
            )
    return out, left


def condition(d, reduced):
    return (
        d["firms"] >= 20
        and d["high"] < 0
        and d["loo_max"] < 0
        and reduced["delta"] < 0
        and all(d[k + "_raw"] <= 0 for k in AMOUNT)
        and all(
            d[k + "_" + v] is not None and d[k + "_" + v] >= 0
            for k in ("high", "hc", "stall")
            for v in ("precision", "recall")
        )
    )


def paired_tables(details):
    comparisons, leave, decision = [], [], []
    for (split, h), g in groups(
        [r for r in details if r["common"]], "split", "h"
    ).items():
        models = groups(g, "model")
        results = {}
        for x, y in PAIRS:
            a, b = models[x,], models[y,]
            meta = dict(split=split, h=h, model=x, ref=y)
            d, loo = diff(a, b)
            less, _ = diff(reduce_windows(a, h), b)
            comparisons.extend(
                [dict(meta, band="交集", **d), dict(meta, band="不重叠", **less)]
            )
            leave.extend(dict(meta, **r) for r in loo)
            results[x, y] = d
            decision.append(dict(meta, test="稳定整体", passed=int(condition(d, less))))
        for k in "TOL":
            on = results["B" + k, "B"]
            off = results[FULL, FULL.replace(k, "")]
            decision.append(
                dict(
                    split=split,
                    h=h,
                    model=k,
                    test="双向独立增益",
                    passed=int(
                        on["firms"] >= 20
                        and all(
                            d[z + "_scaled_hi"] < 0
                            for d in (on, off)
                            for z in ("s", "cash")
                        )
                    ),
                )
            )
    save("配对", comparisons)
    save("逐股剔除", leave)
    save("判据", decision)


def bands(g, h):
    yield "可用", g
    both = [r for r in g if r["common"]]
    if not both:
        return
    yield "交集", both
    yield "不重叠", reduce_windows(both, h)
    if h == 3:
        for k in ("year", "short", "group", "stage", "jump", "low"):
            for (v,), rows in groups(both, k).items():
                yield k + "=" + str(v), rows


def counts(manifest, detail):
    cover = []
    seen = {(r["code"], r["year"], r["h"]): r for r in detail if r["model"] == "外推"}
    for (split, h), g in groups(manifest, "split", "h").items():
        ok = [r for r in g if r["status"] == "可比"]
        missing = [
            r for r in g if not r["problem"] and r["status"] not in ("未成熟", "可比")
        ]
        due = len(ok) + len(missing)
        for k in LABELS:
            a = sum(seen[r["code"], r["year"], h]["a_" + k] for r in ok)
            cover.append(
                dict(
                    split=split,
                    h=h,
                    label=k,
                    candidates=len(g),
                    firms=len({r["code"] for r in g}),
                    bad=sum(bool(r["problem"]) for r in g),
                    immature=sum(r["status"] == "未成熟" for r in g),
                    observed=len(ok),
                    common=sum(r["common"] for r in g),
                    censored=len(missing),
                    due=due,
                    yes=a,
                    lower=frac(a, due),
                    upper=frac(a + len(missing), due),
                    reasons=dict(Counter(r["status"] for r in g)),
                )
            )
    save("覆盖及删失界", cover)


def calibration(probs):
    bins = []
    for r in probs:
        r["model"] = r["prob"]["model"]
    for (split, h, model), g in groups(probs, "split", "h", "model").items():
        for label in LABELS:
            for band in ("全", 0, 1, 2, 3):
                data = [
                    (
                        r["prob"]["p_" + label],
                        r["prob"]["base_" + label],
                        r["a_" + label],
                    )
                    for r in g
                    if band == "全" or min(3, int(4 * r["prob"]["p_" + label])) == band
                ]
                if not data:
                    continue
                p, b, a = map(fmean, zip(*data))
                bins.append(
                    dict(
                        split=split,
                        h=h,
                        model=model,
                        label=label,
                        bin=band,
                        n=len(data),
                        rate=a,
                        p=p,
                        base=b,
                        brier=fmean((i - k) ** 2 for i, j, k in data),
                        base_brier=fmean((j - k) ** 2 for i, j, k in data),
                    )
                )
    save("校准", bins)


def report(manifest, detail, probs):
    counts(manifest, detail)
    numbers, results = [], []
    for (split, h, model), g in groups(detail, "split", "h", "model").items():
        for band, rows in bands(g, h):
            meta = dict(split=split, h=h, model=model, band=band)
            data = stats(rows)
            for k in AMOUNT:
                data[k + "_run_mae"] = fmean(
                    abs(r["a_" + k + "_run"] - r["p_" + k + "_run"]) for r in rows
                )
                data[k + "_first_exact"] = fmean(
                    r["a_" + k + "_first"] == r["p_" + k + "_first"] for r in rows
                )
            numbers.append(dict(meta, **data))
            for k in LABELS:
                z = binary(rows, k)
                results.append(
                    dict(meta, label=k, negative=z["n"] - z["positive"], **z)
                )
    save("误差", numbers)
    save("识别", results)
    paired_tables(detail)
    calibration(probs)
