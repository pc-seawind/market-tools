"""固定名额、按时滚动的阈值、公司留出与同层匹配。无参数优化。"""

from collections import defaultdict
from math import sqrt
from statistics import fmean, median

from .growth_v429_signal import related
from .growth_v430_sources import save, DOC, OLD, table

ARMS = ("G", "Q", "P", "GQ", "GP", "sum", "interaction", "I", "D", "dynamic")
HORIZONS = ("18月", "365日")
METRICS = ("recall", "relative", "cash_realized", "ret", "op_value")


def groups(rows, *keys):
    out = defaultdict(list)
    for r in rows:
        out[tuple(r.get(k) for k in keys)].append(r)
    return out


def mean(xs):
    return fmean(xs) if xs else None


def fraction(a, b):
    return a / b if b else None


def difference(a, b):
    return a - b if a is not None and b is not None else None


def values(rows, k):
    return [r[k] for r in rows if r.get(k) is not None]


def common(r):
    return all(r.get(k) is not None for k in ARMS)


def picks(block, arm):
    order = sorted(block, key=lambda r: (-r[arm], r["code"]))
    return {r["code"] for r in order[: len(order) // 10]}


def threshold(train, arm):
    pos = [r[arm] for r in train if r["hc"] == 1]
    neg = sorted((r[arm] for r in train if r["hc"] == 0), reverse=True)
    info = dict(npos=len(pos), nneg=len(neg), pos_mean=mean(pos), neg_mean=mean(neg))
    if len(pos) < 8 or len(neg) < 15:
        return dict(info, status="训练不足")
    if fmean(pos) <= fmean(neg):
        return dict(info, status="方向不正")
    return dict(info, status="有效", limit=neg[len(neg) // 10])


def training(rows, arm, day, early):
    # 早组永不进正式测试；测试日以前才使用成熟标签。
    return [
        r
        for r in rows
        if r["year"] in ("2017", "2018")
        and r["code"] in early
        and r["label_at"]
        and r["label_at"] < day
        and r["hc"] is not None
        and r.get(arm) is not None
    ]


def summary(rows):
    pool = [r for r in rows if r["call"] is not None]
    selected = [r for r in pool if r["call"]]
    pos = [r for r in pool if r["hc"] == 1]
    neg = [r for r in pool if r["hc"] == 0]
    tp = sum(r["call"] for r in pos)
    fp = sum(r["call"] for r in neg)
    ret = sorted(values(selected, "ret"))
    upside = [x for x in ret if x > 0]
    n = len(selected)
    stats = dict(
        n=len(rows),
        eligible=len(pool),
        undecided=len(rows) - len(pool),
        firms=len({r["code"] for r in pos + neg}),
        winners=len(pos),
        winner_firms=len({r["code"] for r in pos}),
        censored=len(pool) - len(pos) - len(neg),
        calls=n if pool else None,
        judged=tp + fp if pool else None,
        TP=tp if pool else None,
        FP=fp if pool else None,
        FN=len(pos) - tp if pool else None,
        TN=len(neg) - fp if pool else None,
        negatives=len(neg),
        precision=fraction(tp, tp + fp),
        recall=fraction(tp, len(pos)),
        fpr=fraction(fp, len(neg)),
        over=int(fp * 10 > len(neg)) if neg else None,
        super_hits=sum(r["call"] for r in pos if r.get("super30")),
        priced=len(ret),
        missing=n - len(ret),
        lower=fraction(sum(ret) - (n - len(ret)), n),
        upper="+∞" if n > len(ret) else mean(ret),
        median=median(ret) if ret else None,
        p10=ret[(len(ret) - 1) // 10] if ret else None,
        loss=fraction(sum(x < 0 for x in ret), len(ret)),
        top_share=fraction(max(upside), sum(upside)) if upside else None,
    )
    for k in (
        "ret",
        "relative",
        "excess",
        "cash_realized",
        "op_value",
        "profit_delta",
        "cash_scale",
    ):
        x = values(selected, k)
        stats.update({k: mean(x), "n_" + k: len(x)})
    return stats


def comparison(rows, log=False):
    """每次调用限一个时距；共池选择不读取结局。"""
    byarm = defaultdict(list)
    detail = []
    for (day,), block in groups(rows, "day").items():
        pool = [r for r in block if common(r)]
        for arm in ARMS:
            chosen = picks(pool, arm)
            for r in pool:
                call = int(r["code"] in chosen)
                byarm[arm].append(dict(r, call=call))
                if log:
                    detail.append(
                        dict(
                            id=r["id"],
                            day=day,
                            arm=arm,
                            mode="K",
                            call=call,
                            K=len(pool) // 10,
                        )
                    )
    return {k: summary(byarm[k]) for k in ARMS}, detail


def matched(rows, ctrl):
    """同日同业同增长档的双正对非双正；各双正点等权。"""
    matched_rows = []
    for (day, sector, band), bucket in groups(
        [r for r in rows if "band" in r], "day", "sector", "band"
    ).items():
        for r in bucket:
            if r["cell"] != "11":
                continue
            alt = [
                a
                for a in bucket
                if a["cell"] != "11" and not related(r["code"], a["code"], ctrl)
            ]
            x = dict(
                id=r["id"],
                day=day,
                sector=sector,
                band=band,
                code=r["code"],
                alternatives=";".join(a["code"] for a in alt),
                n=len(alt),
            )
            for k in ("G", "cash_realized", "relative", "hc", "ret", "op_value"):
                vals = values(alt, k)
                x[k] = difference(r.get(k), mean(vals))
                x["n_" + k] = len(vals)
            matched_rows.append(x)
    return matched_rows


def stress_result(rows, ctrl):
    stats, _ = comparison(rows)
    pairs = matched(rows, ctrl)
    a = stats["sum"]
    x = {k: a[k] for k in METRICS}
    for k in ("cash_realized", "relative", "hc", "ret"):
        vs = values(pairs, k)
        x["match_" + k] = mean(vs)
        x["match_n_" + k] = len(vs)
    for arm in ARMS:
        if arm != "sum":
            for k in METRICS:
                x[arm + "_" + k] = difference(a[k], stats[arm][k])
    return x


def interval(full, deletes):
    if full is None or len(deletes) < 2 or None in deletes:
        return None, None
    n = len(deletes)
    center = fmean(deletes)
    err = sqrt((n - 1) / n * sum((v - center) ** 2 for v in deletes))
    return full - 1.96 * err, full + 1.96 * err


def pressures(rows, ctrl, prepare):
    full = stress_result(rows, ctrl)
    out = [dict(kind="全", drop="", **full)]
    firms = sorted({r["code"] for r in rows if not r["problem"]})
    for c in firms:
        sub = prepare([r.copy() for r in rows if r["code"] != c], ctrl)
        out.append(dict(kind="逐股", drop=c, **stress_result(sub, ctrl)))
    bands = []
    for k, x in full.items():
        if k.startswith("match_n_"):
            continue
        vals = [t[k] for t in out[1:]]
        lo, hi = interval(x, vals)
        observed = [v for v in vals if v is not None]
        bands.append(
            dict(
                metric=k,
                estimate=x,
                lo=lo,
                hi=hi,
                n=len(vals),
                finite=len(observed),
                positive=sum(v > 0 for v in observed),
                least=min(observed, default=None),
                largest=max(observed, default=None),
            )
        )
    for key in ("year", "sector"):
        for (v,), part in groups(rows, key).items():
            if v:
                out.append(dict(kind=key, drop=v, **stress_result(part, ctrl)))
                sub = [r for r in rows if r.get(key) != v]
                out.append(dict(kind="剔" + key, drop=v, **stress_result(sub, ctrl)))
    for label, years in (("早", ("2017", "2018")), ("晚", ("2021", "2022"))):
        out.append(
            dict(
                kind="时期",
                drop=label,
                **stress_result([r for r in rows if r["year"] in years], ctrl),
            )
        )
    first = {}
    for r in sorted(rows, key=lambda x: x["day"]):
        if common(r):
            first.setdefault(r["code"], r)
    out.append(dict(kind="首窗", drop="", **stress_result(list(first.values()), ctrl)))
    leaders = [
        r
        for (_,), block in groups(rows, "day").items()
        for r in block
        if r["code"] in picks([t for t in block if common(t)], "sum")
        and r["ret"] is not None
    ]
    if leaders:
        c = max(leaders, key=lambda r: r["ret"])["code"]
        out.append(
            dict(
                next(r for r in out if r["kind"] == "逐股" and r["drop"] == c),
                kind="剔最大",
            )
        )
    return out, bands


def evaluate(panel, ctrl, prepare):
    decisions, results, limits, training_rows, pairs, cells, pressure, bands = (
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    )
    old = {(r["day"], r["arm"]): r for r in table(OLD / "新增阈值.csv")}
    early = {
        r["code"]
        for r in table(DOC / "区间.csv")
        if not r["reason"] and set(r["cuts"].split(";")) & {"2017", "2018"}
    }
    for h in HORIZONS:
        rows = [r for r in panel if r["horizon"] == h]
        _, detail = comparison(rows, True)
        decisions.extend(detail)
        calls = defaultdict(list)
        for (day,), block in groups(rows, "day").items():
            pool = [r for r in block if common(r)]
            for scope, method in (("全", "全体"), ("共同", "全体")):
                calls[scope, method, "all"].extend(
                    dict(r, call=1) for r in (block if scope == "全" else pool)
                )
            for arm in ARMS:
                train = training(rows, arm, day, early)
                info = threshold(train, arm)
                limits.append(dict(horizon=h, day=day, arm=arm, **info))
                training_rows.extend(
                    dict(
                        day=day,
                        horizon=h,
                        arm=arm,
                        id=t["id"],
                        at=t["label_at"],
                        score=t[arm],
                        hc=t["hc"],
                    )
                    for t in train
                )
                for scope, universe in (("全", block), ("共同", pool)):
                    avail = [r for r in universe if r.get(arm) is not None]
                    chosen = picks(avail, arm)
                    for r in universe:
                        score = r.get(arm)
                        k = int(r["code"] in chosen) if score is not None else None
                        eligible = (
                            score is not None
                            and r["code"] not in early
                            and "limit" in info
                        )
                        call = int(score > info["limit"]) if eligible else None
                        calls[scope, "K", arm].append(dict(r, call=k))
                        calls[scope, "正式", arm].append(dict(r, call=call))
                        if scope == "全":
                            decisions.append(
                                dict(
                                    id=r["id"],
                                    day=day,
                                    arm=arm,
                                    mode="各自",
                                    K=len(avail) // 10,
                                    call=k,
                                    formal=call,
                                    early=int(r["code"] in early),
                                )
                            )
                        if arm in ("I", "D"):
                            prior = old.get((day, arm))
                            ok = (
                                prior
                                and prior["status"] == "正式"
                                and score is not None
                            )
                            calls[scope, "429阈值", arm].append(
                                dict(
                                    r,
                                    call=int(score > float(prior["limit"]))
                                    if ok
                                    else None,
                                )
                            )
        for (scope, mode, arm), items in calls.items():
            for day, b in [
                ("合并", items),
                *((d[0], v) for d, v in groups(items, "day").items()),
            ]:
                results.append(
                    dict(
                        horizon=h,
                        day=day,
                        scope=scope,
                        mode=mode,
                        arm=arm,
                        **summary(b),
                    )
                )
        pairs.extend(dict(horizon=h, **r) for r in matched(rows, ctrl))
        high = [r for r in rows if "band" in r]
        for day, b in [
            ("合并", high),
            *((d[0], v) for d, v in groups(high, "day").items()),
        ]:
            for cell in ("00", "01", "10", "11"):
                items = [dict(r, call=1) for r in b if r["cell"] == cell]
                cells.append(
                    dict(
                        horizon=h,
                        day=day,
                        cell=cell,
                        companies=len({r["code"] for r in items}),
                        avg_G=mean(values(items, "G")),
                        **summary(items),
                    )
                )
        stress, ci = pressures(rows, ctrl, prepare)
        pressure.extend(dict(horizon=h, **t) for t in stress)
        bands.extend(dict(horizon=h, **t) for t in ci)
    for name, data in (
        ("判定", decisions),
        ("集合", results),
        ("正式线", limits),
        ("训练", training_rows),
        ("同层对照", pairs),
        ("高增四格", cells),
        ("压力", pressure),
        ("区间估计", bands),
    ):
        save(name, data)
