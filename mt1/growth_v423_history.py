"""同起点配对误差、留公司前推及校准。"""

from .growth_v423_duration import duration
from collections import Counter, defaultdict
from math import sqrt
from statistics import mean
from .growth_v423_sources import DATA, save, lock
from .growth_v423_panel import prepare
from . import growth_v423_worker as worker
from .value_v216 import dispatch

STATES = ("成长", "普通", "失速")
HS = (1, 3, 5)


def groupby(rows, *keys):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    return groups


def interval(rows, values):
    if not values:
        return None, None, None
    center = mean(values)
    by = defaultdict(float)
    for r, v in zip(rows, values, strict=True):
        by[r["code"]] += v - center
    n = len(by)
    if n == 1:
        return center, None, None
    half = 1.96 * sqrt(n / (n - 1) * sum(v * v for v in by.values())) / len(rows)
    return center, center - half, center + half


def summary(rows):
    z = dict(n=len(rows), firms=len({r["code"] for r in rows}))
    for k in ("pv", "volume", "margin", "capital", "conversion"):
        z[k], z[k + "_lo"], z[k + "_hi"] = interval(rows, [i[k] for i in rows])
    for k in ("s", "g", "margin", "cash", "iroic", "persist", "spread"):
        paired = [
            r for r in rows if r["p_" + k] is not None and r["a_" + k] is not None
        ]
        dif = [r["p_" + k] - r["a_" + k] for r in paired]
        z[k + "_n"] = len(paired)
        if not paired:
            continue
        z[k + "_bias"], z[k + "_bias_lo"], z[k + "_bias_hi"] = interval(paired, dif)
        z[k + "_mae"], z[k + "_mae_lo"], z[k + "_mae_hi"] = interval(
            paired, list(map(abs, dif))
        )
        z[k + "_under"] = sum(d < 0 for d in dif) / len(dif)

        def direction(r, prefix):
            origin = {
                "s": r["s0"],
                "margin": r["m0"],
                "cash": r["cash0"],
                "g": 0,
                "spread": 0,
                "persist": 0,
                "iroic": 0.1,
            }
            return r[prefix + k] > origin[k]

        z[k + "_direction"] = mean(
            direction(r, "p_") == direction(r, "a_") for r in paired
        )
    pos = [r for r in rows if r["a_state"] == "成长"]
    neg = [r for r in rows if r["a_state"] != "成长"]
    z.update(
        positive=len(pos),
        negative=len(neg),
        tp=sum(r["p_state"] == "成长" for r in pos),
        fp=sum(r["p_state"] == "成长" for r in neg),
    )
    for key, sub in [("recall", pos), ("fpr", neg)]:
        z[key], z[key + "_lo"], z[key + "_hi"] = interval(
            sub, [int(r["p_state"] == "成长") for r in sub]
        )
    return z


def predict(r, pool):
    train = [
        a
        for a in pool
        if a["layer"] == "主"
        and a["code"] != r["code"]
        and a["h"] == r["h"]
        and a["label"] < r["cut"]
    ]
    for mode, obs in [
        ("基率", train),
        ("分层", [a for a in train if a["stage"] == r["stage"]]),
    ]:
        counts = Counter(x["a_state"] for x in obs)
        if not obs:
            continue
        yield dict(
            mode=mode,
            n=len(obs),
            firms=len({x["code"] for x in obs}),
            last=max(x["label"] for x in obs),
            **{s: counts[s] / len(obs) for s in STATES},
        )


def calibrate(pool):
    scored = []
    for r in pool:
        pair = list(predict(r, pool))
        if len(pair) != 2:
            continue
        for p in pair:
            loss = sum((p[s] - int(s == r["a_state"])) ** 2 for s in STATES)
            scored.append(
                dict(
                    code=r["code"],
                    cut=r["cut"],
                    h=r["h"],
                    stage=r["stage"],
                    actual=r["a_state"],
                    brier=loss,
                    **p,
                )
            )
    save("留出逐笔", scored)
    tests = []
    reliability = []
    for (h, mode), rows in groupby(scored, "h", "mode").items():
        center, lo, hi = interval(rows, [r["brier"] for r in rows])
        tests.append(
            dict(
                h=h,
                mode=mode,
                n=len(rows),
                companies=len({i["code"] for i in rows}),
                brier=center,
                lo=lo,
                hi=hi,
            )
        )
        for s in STATES:
            for j in range(5):
                selected = [r for r in rows if min(int(5 * r[s]), 4) == j]
                if not selected:
                    continue
                actual, left, right = interval(
                    selected, [int(r["actual"] == s) for r in selected]
                )
                reliability.append(
                    dict(
                        h=h,
                        mode=mode,
                        state=s,
                        left=j / 5,
                        n=len(selected),
                        pred=mean(r[s] for r in selected),
                        actual=actual,
                        lo=left,
                        hi=right,
                    )
                )
    for t in tests:
        hold = [r for r in scored if r["h"] == t["h"] and r["mode"] == t["mode"]]
        ref = {
            (r["code"], r["cut"]): r["brier"]
            for r in scored
            if r["h"] == t["h"] and r["mode"] == "基率"
        }
        t["diff"], t["diff_lo"], t["diff_hi"] = interval(
            hold, [r["brier"] - ref[r["code"], r["cut"]] for r in hold]
        )
    save("校准", tests)
    save("可靠性", reliability)


def ablate(rows):
    # 只在同一公司、起点、期限内取差，避免不同规模公司产生组合效应。
    def key(r):
        return r["code"], r["year"], r["h"]

    ref = {key(r): r for r in rows if r["model"] == "422P"}
    for (h, model), pool in groupby(rows, "h", "model").items():
        if model == "422P":
            continue
        main = [r for r in pool if r["layer"] == "主"]
        for band, group in [
            ("全部", main),
            ("时间外2022+", [r for r in main if int(r["year"]) >= 2022]),
        ]:
            if not group:
                continue
            out = dict(
                h=h,
                model=model,
                split=band,
                n=len(group),
                firms=len({r["code"] for r in group}),
            )
            for field in ("cash", "margin", "g", "persist", "pv"):

                def loss(r):
                    return (
                        abs(r[field])
                        if field == "pv"
                        else abs(r["p_" + field] - r["a_" + field])
                    )

                diff = [loss(r) - loss(ref[key(r)]) for r in group]
                out[field], out[field + "_lo"], out[field + "_hi"] = interval(
                    group, diff
                )
            yield out


def summarize(rows, manifest):
    summaries = []
    for (layer, h, model), sub in groupby(rows, "layer", "h", "model").items():
        cuts = {"全部": sub}
        if layer == "主":
            for key in ["a_state", "group", "stage", "debt", "year"]:
                for (v,), group in groupby(sub, key).items():
                    cuts[key + ":" + str(v)] = group
            cuts["时间外2022+"] = [r for r in sub if int(r["year"]) >= 2022]
            cuts["不含后来退市"] = [r for r in sub if not r["delist"]]
        for k, g in cuts.items():
            if g:
                summaries.append(
                    dict(layer=layer, h=h, model=model, split=k, **summary(g))
                )
    save("历史汇总", summaries)
    save("配对消融", ablate(rows))
    firms = []
    for (code, h, model), sub in groupby(rows, "code", "h", "model").items():
        if model in ("422P", "优势P"):
            firms.append(dict(code=code, h=h, model=model, **summary(sub)))
    save("公司误差", firms)
    base = [r for r in rows if r["model"] == "422P" and r["layer"] == "主"]
    bounds = []
    for h in HS:
        qualified = [
            m
            for m in manifest
            if m["layer"] == "主"
            and m["eligible"]
            and m["h"] == h
            and m["status"] != "未成熟"
        ]
        sub = [r for r in base if r["h"] == h]
        counts = Counter(r["a_state"] for r in sub)
        bounds.append(
            dict(
                h=h,
                at_risk=len(qualified),
                n=len(sub),
                censored=len(qualified) - len(sub),
                **counts,
                lower=counts["成长"] / len(qualified),
                upper=(counts["成长"] + len(qualified) - len(sub)) / len(qualified),
            )
        )
    save("删失界", bounds)
    calibrate(base)


def history():
    items = list(prepare())
    manifest = [r["meta"] for r in items]
    save("进出", manifest)
    visible = []
    jobs = defaultdict(list)
    for r in items:
        m = r["meta"]
        if m["h"] == 1:
            v = dict(
                code=m["code"],
                year=m["year"],
                cut=m["cut"],
                layer=m["layer"],
                eligible=m["eligible"],
            )
            for k in ("prev", "anchor"):
                if r[k]:
                    v.update({k + "_" + a: b for a, b in r[k].items()})
            visible.append(v)
        if r["path"]:
            c = m["code"]
            if not jobs[c] or jobs[c][-1]["year"] != m["year"]:
                jobs[c].append(
                    dict(year=m["year"], prev=r["prev"], anchor=r["anchor"], tests=[])
                )
            jobs[c][-1]["tests"].append(dict(meta=m, path=r["path"]))
    save("起点", visible)
    results = dispatch(
        DATA,
        "history",
        worker,
        ((c, dict(origins=origins)) for c, origins in sorted(jobs.items())),
        version="mt1.growth.4.23.history",
    )
    rows = [r for v in results.values() for r in v["rows"]]
    save("历史逐笔", rows)
    summarize(rows, manifest)
    duration(items, interval, groupby)


if __name__ == "__main__":
    with lock(DATA, blocking=False):
        history()
