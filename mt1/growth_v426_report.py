"""V426只读评价。决策、连续分数和金额的同池分开计算。"""

from collections import Counter
from itertools import groupby
from statistics import fmean, pstdev
from .growth_v423_history import interval
from .growth_v424_report import frac
from .growth_v425_report import groups, reduce_windows
from .growth_v426_panel import AMT
from .growth_v426_sources import save


def strata(rows, common):
    yield "可用", rows
    paired = [r for r in rows if r[common]]
    if paired:
        yield "交集", paired
        if (
            paired[0]["split"] == "晚"
            and paired[0].get("h", paired[0].get("t", 0) - 1) == 3
        ):
            for key in ("group", "year"):
                for (val,), g in groups(paired, key).items():
                    yield str(val), g


def counts(rows):
    tp, fp, tn, fn = (
        sum(r["actual"] == a and r["decision"] == p for r in rows)
        for a, p in ((1, 1), (0, 1), (0, 0), (1, 0))
    )
    n = tp + fp + tn + fn
    return dict(
        n=n,
        firms=len({r["code"] for r in rows}),
        positive=tp + fn,
        negative=tn + fp,
        predicted=tp + fp,
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        recall=frac(tp, tp + fn),
        precision=frac(tp, tp + fp),
        fpr=frac(fp, fp + tn),
    )


def ap(rows, key):
    # 同分整组进入，不借行序打破并列。
    tp = n = 0
    area = 0.0
    for _, ties in groupby(sorted(rows, key=lambda r: -r[key]), lambda r: r[key]):
        obs = [r["actual"] for r in ties]
        new = sum(obs)
        tp += new
        n += len(obs)
        area += new * tp / n
    return frac(area, tp)


def probability(rows, key):
    return dict(
        n=len(rows),
        firms=len({r["code"] for r in rows}),
        positive=sum(r["actual"] for r in rows),
        mean=fmean(r[key] for r in rows),
        actual=fmean(r["actual"] for r in rows),
        brier=fmean((r[key] - r["actual"]) ** 2 for r in rows),
    )


def class_summary(classes):
    confusion, probs, reliability = [], [], []
    for (split, h, k, model), rows in groups(
        classes, "split", "h", "task", "model"
    ).items():
        tag = dict(split=split, h=h, task=k, model=model)
        for band, g in strata(rows, "common"):
            confusion.append(
                dict(
                    **tag,
                    band=band,
                    available=len(g),
                    **counts([r for r in g if r["decision"] is not None]),
                )
            )
        if "p" not in rows[0]:
            continue
        for common in ("prob_common", "common"):
            for band, g in strata(rows, common):
                if common == "common" and band == "可用":
                    continue
                if common == "common":
                    band = "决策" + band
                for key in ("p", "raw") if "raw" in g[0] else ("p",):
                    info = dict(tag, band=band, score=key)
                    probs.append(
                        dict(
                            **info,
                            ap=ap(g, key),
                            calibrated=sum(
                                r["status"] == "有阈值" and key == "p" for r in g
                            ),
                            **probability(g, key),
                        )
                    )
                    if band not in ("可用", "交集", "决策交集"):
                        continue
                    for i in range(4):
                        part = [r for r in g if min(3, int(r[key] * 4)) == i]
                        reliability.append(
                            dict(
                                info,
                                lo=i / 4,
                                hi=(i + 1) / 4,
                                **(probability(part, key) if part else dict(n=0)),
                            )
                        )
    save("识别", confusion)
    save("分数", probs)
    save("可靠性", reliability)


def diff_interval(rows, values, name):
    d, lo, hi = interval(rows, values)
    return {name: d, name + "_lo": lo, name + "_hi": hi}


def classify_pair(rows):
    a = counts(rows)
    b = counts([dict(r, decision=r["ref"]) for r in rows])
    out = dict(a, **{"ref_" + k: v for k, v in b.items()})
    for name, cls in (("recall", 1), ("fpr", 0)):
        group = [r for r in rows if r["actual"] == cls]
        out.update(
            diff_interval(
                group, [r["decision"] - r["ref"] for r in group], name + "_delta"
            )
        )
    return out


def pairing(rows, method, ref):
    refmap = {
        r["id"]: r["decision"]
        for r in rows
        if r["model"] == ref and r["decision"] is not None
    }
    return [
        dict(r, ref=refmap[r["id"]])
        for r in rows
        if r["model"] == method and r["decision"] is not None and r["id"] in refmap
    ]


def gate(rows):
    if not rows:
        return dict(n=0, conclusion="交集为空")
    out = classify_pair(rows)
    pos_firms = len({r["code"] for r in rows if r["actual"]})
    non = classify_pair(reduce_windows(rows, 3))
    loo = [
        dict(omit=c, **classify_pair([r for r in rows if r["code"] != c]))
        for c in sorted({r["code"] for r in rows})
    ]
    save("逐股剔除", loo)
    brier = probability(rows, "p")["brier"]
    base = probability(rows, "rate")["brier"]
    sufficient = (
        out["firms"] >= 50
        and out["positive"] >= 20
        and pos_firms >= 12
        and out["negative"] > 0
    )
    budget = (
        out["negative"] > 0
        and out["fpr"] <= min(0.10, out["ref_fpr"])
        and out["predicted"] <= out["ref_predicted"]
    )
    precise = (
        out["precision"] is not None
        and out["ref_precision"] is not None
        and out["precision"] >= out["ref_precision"]
    )
    improve = out["recall_delta_lo"] is not None and out["recall_delta_lo"] > 0
    robust = (
        non["recall_delta"] is not None
        and non["recall_delta"] > 0
        and all(g["recall_delta"] is not None and g["recall_delta"] > 0 for g in loo)
    )
    ok = sufficient and budget and precise and improve and robust and brier < base
    return dict(
        out,
        positive_firms=pos_firms,
        brier=brier,
        base_brier=base,
        support=sufficient,
        budget=budget,
        precision_ok=precise,
        improve=improve,
        robust=robust,
        non_n=non["n"],
        non_delta=non["recall_delta"],
        loo_up=sum((r["recall_delta"] or 0) > 0 for r in loo),
        conclusion="通过" if ok else "证据不足" if not sufficient else "不通过",
    )


def classification_pairs(classes):
    compare = []
    for (split, h, task), g in groups(classes, "split", "h", "task").items():
        if task not in ("high", "hc", "stall"):
            continue
        for band, items in strata(g, "common"):
            models = sorted({r["model"] for r in items if "raw" in r})
            for m in models:
                for reference in [
                    "BTOLA",
                    *(["BTOLX", m[:2] + "A"] if m.endswith("X") else []),
                ]:
                    pairs = pairing(items, m, reference)
                    if not pairs:
                        continue
                    tag = dict(
                        split=split, h=h, task=task, model=m, ref=reference, band=band
                    )
                    compare.append(dict(tag, **classify_pair(pairs)))
                    if band == "交集":
                        compare.append(
                            dict(
                                tag,
                                band="不重叠",
                                **classify_pair(reduce_windows(pairs, h)),
                            )
                        )
    save("分类配对", compare)
    main = [
        r
        for r in classes
        if r["split"] == "晚" and r["h"] == 3 and r["task"] == "hc" and r["common"]
    ]
    save("判据", [gate(pairing(main, "RFX", "BTOLA"))])


def point_summary(details):
    stats, deltas = [], []
    for (split, h), all_rows in groups(details, "split", "h").items():
        for band, rows in strata(all_rows, "common"):
            models = {k: data for (k,), data in groups(rows, "model").items()}
            for m, g in models.items():
                head = dict(split=split, h=h, band=band, model=m)
                keys = [*AMT, *(k + "_bridge" for k in AMT), "cum", "implied"]
                if "direct" in g[0]:
                    keys.append("direct")
                for k in keys:
                    actual = "a_" + ("implied" if k == "direct" else k)
                    growth = k in ("direct", "implied")
                    err = [r[k] - r[actual] for r in g]
                    scaled = [
                        abs(e) / (1 if growth else r["s0"]) for r, e in zip(g, err)
                    ]
                    line = dict(
                        head,
                        target=k,
                        n=len(g),
                        firms=len({r["code"] for r in g}),
                        mae=fmean(map(abs, err)),
                        bias=fmean(err),
                        scaled=fmean(scaled),
                        obs_sd=pstdev(r[actual] for r in g),
                        pred_sd=pstdev(r[k] for r in g),
                    )
                    if k in AMT:
                        line["direction"] = fmean(
                            (r[k] > r[k + "_bridge"])
                            == (r[actual] > r[actual + "_bridge"])
                            for r in g
                        )
                    if growth:
                        line["negative"] = sum(r[k] < 0 for r in g)
                        line["high"] = sum(r[k] >= 0.15 for r in g)
                        line["obs_high"] = sum(r[actual] >= 0.15 for r in g)
                    stats.append(line)
                    if band != "交集" or m not in ("RFX", "GBX", "RFA", "GBA", "BTOLX"):
                        continue
                    for ref, b in models.items():
                        if ref == m:
                            continue
                        other = {r["id"]: r for r in b}
                        refkey = k if k in b[0] else "implied"
                        ds = [
                            abs(e) - abs(other[r["id"]][refkey] - r[actual])
                            for r, e in zip(g, err)
                        ]
                        sc = [v / (1 if growth else r["s0"]) for r, v in zip(g, ds)]
                        deltas.append(
                            dict(
                                head,
                                n=len(g),
                                ref=ref,
                                target=k,
                                ref_target=refkey,
                                **diff_interval(g, ds, "mae"),
                                **diff_interval(g, sc, "scaled"),
                            )
                        )
    save("误差", stats)
    save("金额配对", deltas)


def pin(y, q, tau):
    return (tau - int(y < q)) * (y - q)


def quant_summary(rows):
    stats = []
    for (split, t, k), g in groups(
        [r for r in rows if r["actual"] is not None], "split", "t", "target"
    ).items():
        pools = ("A",) if split == "已见" else ("A", "X")
        ids = set.intersection(*[{r["id"] for r in g if r["pool"] == p} for p in pools])
        for r in g:
            r["common"] = int(r["id"] in ids)
        for band, b in strata(g, "common"):
            for (pool,), sample in groups(b, "pool").items():
                for alg, pr in (("QR", "q"), ("经验", "e")):
                    meta = dict(
                        split=split,
                        t=t,
                        target=k,
                        band=band,
                        pool=pool,
                        method=alg,
                        n=len(sample),
                        firms=len({r["code"] for r in sample}),
                    )

                    def scale(r):
                        return r["s0"] if k in AMT else 1

                    lo, md, hi = [pr + v for v in ("10", "50", "90")]

                    def mean(fn):
                        return fmean(fn(r) for r in sample)

                    stats.append(
                        dict(
                            meta,
                            cross=sum(r["crossed"] for r in sample)
                            if alg == "QR"
                            else 0,
                            below=mean(lambda r: r["actual"] < r[lo]),
                            above=mean(lambda r: r["actual"] > r[hi]),
                            cover=mean(lambda r: r[lo] <= r["actual"] <= r[hi]),
                            width=mean(lambda r: r[hi] - r[lo]),
                            width_scaled=mean(lambda r: (r[hi] - r[lo]) / scale(r)),
                            **{
                                "pin" + str(q): mean(
                                    lambda r: (
                                        pin(r["actual"], r[pr + str(q)], q / 100)
                                        / scale(r)
                                    )
                                )
                                for q in (10, 50, 90)
                            },
                            **{
                                "mae_" + col: mean(
                                    lambda r: abs(r["actual"] - r[col]) / scale(r)
                                )
                                for col in (md, "RF", "GB", "avg")
                            },
                        )
                    )
    save("分位校准", stats)


def summarize(classes, details, quant, manifest):
    class_summary(classes)
    classification_pairs(classes)
    point_summary(details)
    quant_summary(quant)
    summary = []
    for (split, h), rows in groups(manifest, "split", "h").items():
        covers = Counter(r["status"] for r in rows)
        known = [r for r in rows if not r["problem"] and r["status"] != "未成熟"]
        pos = {
            r["id"]
            for r in classes
            if r["split"] == split and r["h"] == h and r["task"] == "hc" and r["actual"]
        }
        n = len(known)
        censored = n - covers["可比"]
        summary.append(
            dict(
                split=split,
                h=h,
                n=len(rows),
                firms=len({r["code"] for r in rows}),
                at_risk=n,
                censored=censored,
                hc_low=frac(len(pos), n),
                hc_high=frac(len(pos) + censored, n),
                point_common=sum(r["point_common"] for r in rows),
                hc_common=sum(r.get("hc_common", 0) for r in rows),
                **covers,
            )
        )
    save("覆盖", summary)
