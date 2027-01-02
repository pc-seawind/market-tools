"""判卷，保留未决、同键消融与按公司聚类区间。"""

from collections import defaultdict, Counter
from datetime import date
from math import sqrt
from statistics import mean
from .growth_v428_sources import DOC, table, save

METHODS = "季节 仅替换 动态 B BC BH BR BCH BCR BHR BCHR".split()
LAGS = ["18月", "365日", "180日"]


def ratio(a, b):
    return a / b if b else None


def interval(data):
    if not data:
        return None, None, None
    v = mean(x for code, x in data)
    sums = defaultdict(float)
    for code, x in data:
        sums[code] += x - v
    g = len(sums)
    if g < 2:
        return v, None, None
    d = 1.96 * sqrt(sum(x * x for x in sums.values()) * g / (g - 1)) / len(data)
    return v, v - d, v + d


def measures(rows, pool):
    out = dict(
        pool=pool,
        n=len(rows),
        unresolved=pool - len(rows),
        firms=len({r["code"] for r in rows}),
    )
    if not rows:
        return out
    stats = Counter((int(r["hc"]), r["value"]) for r in rows)
    tp, fp, fn, tn = (stats[k] for k in [(1, 1), (0, 1), (1, 0), (0, 0)])
    out.update(
        pos=tp + fn,
        neg=fp + tn,
        positive_firms=len({r["code"] for r in rows if r["hc"] == "1"}),
        TP=tp,
        FP=fp,
        FN=fn,
        TN=tn,
        calls=tp + fp,
        recall=ratio(tp, tp + fn),
        precision=ratio(tp, tp + fp),
        fpr=ratio(fp, fp + tn),
        allow=(fp + tn) // 10,
        actual=(tp + fn) / len(rows),
    )
    prob = [r for r in rows if r.get("prob")]
    out["cal_n"] = len(prob)
    if prob:
        out.update(
            avg_prob=mean(float(r["prob"]) for r in prob),
            base=mean(float(r["prior"]) for r in prob),
            brier=mean((float(r["prob"]) - int(r["hc"])) ** 2 for r in prob),
            base_brier=mean((float(r["prior"]) - int(r["hc"])) ** 2 for r in prob),
        )
    return out


def decision(x, mode):
    key = "boundary" if mode == "界线" and x["arm"].startswith("B") else "call"
    return int(x[key]) if x.get(key) not in (None, "") else None


def groups(rows):
    parts = defaultdict(list)
    first = {}
    for x in sorted(rows, key=lambda x: x["id"]):
        first.setdefault((x["code"], x["arm"]), x)
        parts["总体"].append(x)
        parts[x["sector"]].append(x)
        parts[x["id"][-8:-4]].append(x)
        if x["sector"] != "汽车":
            parts["非车"].append(x)
        if x["short"] == "0":
            parts["非短史"].append(x)
        if x["code"] not in ("600584.SH", "000725.SZ", "600066.SH", "002594.SZ"):
            parts["边界剔除"].append(x)
        if "CH" in x["coverage"]:
            parts["同有CH"].append(x)
        if x["coverage"] == "CHR":
            parts["同有CHR"].append(x)
        for k in "CHR":
            parts[("有" if k in x["coverage"] else "缺") + k].append(x)
    parts["首点"] = list(first.values())
    for g in ["同有CHR", "同有CH", "非车", "缺C", "缺H", "缺R"]:
        parts.setdefault(g, [])
    return parts


def pair(rows, base):
    out = {}
    for label, v in [("recall", "1"), ("fpr", "0")]:
        sample = [
            (x["code"], x["value"] - base[x["id"]]["value"])
            for x in rows
            if x["hc"] == v
        ]
        avg, lo, hi = interval(sample)
        out.update({label: avg, label + "_lo": lo, label + "_hi": hi})
    return out


def lead(rows):
    by = defaultdict(dict)
    for x in rows:
        by[x["role"], x["id"], x["arm"]][x["horizon"]] = x
    for (role, key, m), d in by.items():
        for mode in ["正式", "界线"]:
            values = [decision(d[h], mode) if h in d else None for h in LAGS]
            r = next(iter(d.values()))
            offsets = [
                (date.fromisoformat(r["end"]) - date.fromisoformat(d[h]["day"])).days
                if h in d
                else None
                for h in LAGS
            ]
            yield dict(
                role=role,
                id=key,
                code=r["code"],
                hc=r["hc"],
                arm=m,
                mode=mode,
                n=3 - values.count(None),
                series=values,
                first=next((offsets[i] for i, x in enumerate(values) if x == 1), None),
                sustained=next(
                    (offsets[i] for i in range(2) if all(x == 1 for x in values[i:])),
                    None,
                ),
            )


def main():
    states = {(r["id"], r["horizon"]): r for r in table(DOC / "时点.csv")}
    mature = [r for r in table(DOC / "逐笔.csv") if r["outcome"] == "成熟"]
    calls = []
    for r in mature:
        for mode in ("正式", "界线"):
            v = decision(r, mode)
            calls.append(
                dict(
                    id=r["id"],
                    role=r["role"],
                    arm=r["arm"],
                    horizon=r["horizon"],
                    mode=mode,
                    hc=r["hc"],
                    value=v,
                    result=(
                        "未决"
                        if v is None
                        else ("T" if int(r["hc"]) == v else "F") + ("P" if v else "N")
                    ),
                )
            )
    save("判别", calls)
    leads = list(lead(mature))
    save("提前", leads)
    issues = defaultdict(list)
    for r in leads:
        issues[r["role"], r["mode"], r["arm"], r["hc"]].append(r)
    lead_stats = []
    for (role, mode, m, y), sub in issues.items():
        a = dict(
            role=role,
            mode=mode,
            arm=m,
            hc=y,
            pool=len(sub),
            valid=sum(r["n"] > 0 for r in sub),
            complete=sum(r["n"] == 3 for r in sub),
        )
        for k in ["first", "sustained"]:
            v = [r[k] for r in sub if r[k] is not None]
            a[k] = len(v) if a["valid"] else None
            a[k + "_days"] = mean(v) if v else None
        lead_stats.append(a)
    save("提前汇总", lead_stats)
    counts = []
    paired = []
    errors = []
    amounts = []
    for role in ["新链", "427留出", "回放"]:
        for h in LAGS:
            data = [r for r in mature if r["role"] == role and r["horizon"] == h]
            for g, block in groups(data).items():
                meta = dict(role=role, horizon=h, group=g)
                pool = len({x["id"] for x in block})
                for mode in ["正式", "界线"]:
                    by = defaultdict(dict)
                    for x in block:
                        v = decision(x, mode)
                        if v is not None:
                            by[x["arm"]][x["id"]] = dict(x, value=v)
                    for m in METHODS:
                        counts.append(
                            dict(
                                meta,
                                mode=mode,
                                arm=m,
                                **measures(list(by[m].values()), pool),
                            )
                        )
                    for base in METHODS[:-1]:
                        a = by["BCHR"]
                        b = by[base]
                        ids = sorted(a.keys() & b.keys())
                        rows = [a[i] for i in ids]
                        other = [b[i] for i in ids]
                        paired.append(
                            dict(
                                meta,
                                mode=mode,
                                base=base,
                                n=len(ids),
                                **pair(rows, b),
                                **{
                                    "full_" + k: v
                                    for k, v in measures(rows, pool).items()
                                },
                                **{
                                    "base_" + k: v
                                    for k, v in measures(other, pool).items()
                                },
                            )
                        )
                for task in ["q", "rest"]:
                    for target in ["s", "op", "net"]:
                        k = task + "_" + target
                        by = defaultdict(dict)
                        for r in block:
                            x = states[r["id"], h]
                            if x[k] and r[k]:
                                e = (float(r[k]) - float(x[k])) / float(x["scale"])
                                by[r["arm"]][r["id"]] = e
                                if g == "总体":
                                    amounts.append(
                                        dict(
                                            meta,
                                            id=r["id"],
                                            arm=r["arm"],
                                            metric=k,
                                            actual=x[k],
                                            prediction=r[k],
                                            scale=x["scale"],
                                            error=e,
                                            clock=x[task + "_clock"],
                                        )
                                    )
                        for m in METHODS:
                            d = by[m]
                            test = by["BCHR"]
                            delta = [
                                (i.split(":")[0], abs(test[i]) - abs(d[i]))
                                for i in sorted(test.keys() & d.keys())
                            ]
                            avg, lo, hi = interval(delta)
                            errors.append(
                                dict(
                                    meta,
                                    metric=k,
                                    arm=m,
                                    n=len(d),
                                    pool=pool,
                                    bias=mean(d.values()) if d else None,
                                    mae=mean(map(abs, d.values())) if d else None,
                                    paired=len(delta),
                                    full_minus=avg,
                                    lo=lo,
                                    hi=hi,
                                )
                            )
    save("判卷", counts)
    save("配对", paired)
    save("金额", amounts)
    save("误差", errors)
    print(len(mature), len(counts), len(amounts))


if __name__ == "__main__":
    main()
