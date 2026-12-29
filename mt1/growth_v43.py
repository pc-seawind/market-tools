"""V4.3 周期持续性与条件现金兑现。原始披露和 V4.1 留出预测只读。"""

import sys
from pathlib import Path
from statistics import mean, median
from collections import Counter
from .growth_v34 import first, DOC
from .growth_v34_bridge import table
from .growth_v31 import save
from .research_work import read, lock
from .value_v216 import dispatch
from .value_note_source import now
from .data import atomic_json
from . import growth_v43_worker as worker

VERSION = "mt1.growth.4.3"
BASE = DOC / "growth-v40"
NARROW = {
    "memory": ["301308.SZ", "688525.SH", "688766.SH", "688110.SH"],
    "board": ["600110.SH", "301217.SZ", "688388.SH"],
}
CYCLE = ["603986.SH", "001309.SZ", "301511.SZ"]


def build43(data):
    screens = {r["ticker"]: r for r in table(BASE / "scope.csv")}
    additions = read(data / "growth-v37/groups.json")
    panel = []
    sources = []
    for row in table(BASE / "sources.csv"):
        c, group, held = row["ticker"], row["group"], row["held"] == "True"
        directory = (
            "growth-v31/history"
            if held
            else "growth-v37/industry"
            if c in additions[group]
            else "growth-v34/industry"
        )
        raw = read(data / directory / (c + "-income.json"))

        def report(end, cut="20261228", items=raw["rows"]):
            obs = first(items, end, cut, ["revenue", "oper_cost"])
            return (
                (obs[0], 1 - obs[2] / obs[1])
                if obs and obs[1] > 0 and obs[2] > 0
                else None
            )

        sources.append(
            dict(
                ticker=c,
                held=held,
                group=group,
                observed=raw["fetched_at"],
                first_end=min(o["end_date"] for o in raw["rows"]),
                api=raw["api"],
                rows=len(raw["rows"]),
            )
        )
        for t in range(2017, 2027):
            hist = [report(f"{i}1231", f"{t}1228") for i in range(t - 3, t)]
            latest = report(f"{t}0930", f"{t}1228")
            if not all(hist) or not latest:
                continue
            center = median(r[1] for r in hist)
            for horizon in (1, 2, 3):
                target = report(f"{t + horizon}1231")
                s = screens.get(c)
                scope = (
                    s["public_by"]
                    if s and t - 3 <= int(s["year"]) <= t + horizon
                    else None
                )
                panel.append(
                    dict(
                        id=c,
                        held=held,
                        group=group,
                        year=t,
                        horizon=horizon,
                        gm=latest[1],
                        gm_at=latest[0],
                        history=hist,
                        center=center,
                        scope=scope,
                        target=target[1] if target else None,
                        date=target[0] if target else None,
                    )
                )
    return panel, sources


def prior43(data):
    cash = read(data / "growth-v40/run/panel.json")
    fields = ["ticker", "year", "task", "group", "prior", "joint", "both"]
    pred = [
        {
            k: int(r[k]) if k == "year" else float(r[k]) if k in fields[-3:] else r[k]
            for k in fields
        }
        for r in table(BASE / "forecasts.csv")
        if r["method"] == "scope12"
    ]
    return cash, pred


def jobs43(panel, cash, predictions):
    jobs = []
    for h in (1, 2, 3):
        for g in ("memory", "board", "server", "optics"):
            base = [r for r in panel if r["group"] == g and r["horizon"] == h]
            jobs.append((f"{g}-{h}-all", dict(kind="phase", panel=base)))
            if g in NARROW:
                jobs.append(
                    (
                        f"{g}-{h}-direct",
                        dict(
                            kind="phase",
                            panel=[
                                r for r in base if r["held"] or r["id"] in NARROW[g]
                            ],
                        ),
                    )
                )
    for task in ("FY", "9M"):
        for t in sorted({r["year"] for r in predictions if r["task"] == task}):
            jobs.append(
                (
                    f"cash-{task}-{t}",
                    dict(
                        kind="cash",
                        panel=[r for r in cash if r["task"] == task and r["year"] <= t],
                        predictions=[
                            r
                            for r in predictions
                            if r["year"] == t and r["task"] == task
                        ],
                    ),
                )
            )
    return jobs


def scores43(cash, phase):
    scores = []

    def add(task, rows, field, truth, reference):
        errors = [a[field] - a[truth] for a in rows]
        gap = [
            (a[field] - a[truth]) ** 2 - (a[reference] - a[truth]) ** 2 for a in rows
        ]
        ids = sorted({a["ticker"] for a in rows})
        jack = (
            [mean(b for b, a in zip(gap, rows) if a["ticker"] != c) for c in ids]
            if len(ids) > 1
            else []
        )
        scores.append(
            dict(
                task=task,
                model=field,
                ref=reference,
                n=len(rows),
                issuers=len(ids),
                bias=mean(errors),
                medae=median(map(abs, errors)),
                mae=mean(map(abs, errors)),
                mse=mean(e * e for e in errors),
                diff_mse=mean(gap),
                drop_min=min(jack, default=None),
                drop_max=max(jack, default=None),
            )
        )

    for task in ["FY", "9M"]:
        test = [a for a in cash if a["real"] is not None and a["task"] == task]
        for m in ["sector", "previous", "p_all"]:
            add(task, test, m, "real", "sector")
    for h in (1, 2, 3):
        for sample in ["all", "direct"]:
            test = [
                a
                for a in phase
                if a["actual"] is not None
                and a["fitted"] is not None
                and a["horizon"] == h
                and a["sample"] == sample
            ]
            if test:
                for m in ["gm", "center", "fitted"]:
                    add(f"GM+{h}-{sample}", test, m, "actual", "center")
    return scores


def run(data, out):
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print("已复用", read(out / "published.json")["published"])
            return
        if not (out / "registration.json").exists():
            phase, sources = build43(data)
            cash, predictions = prior43(data)
            atomic_json(
                out / "inputs.json", dict(panel=phase, cash=cash, pred=predictions)
            )
            save(out / "sources.csv", sources)
            atomic_json(
                out / "registration.json",
                dict(
                    version=VERSION,
                    at=now(),
                    cutoff="20261228",
                    baseline="V4.1 scope12 (on rolling holdout)",
                    cash="Pr(dual) x ridge-logit Pr(CFO−capex>0 | dual); pooled peers, unit penalty on all parameters, sector intercepts, 6 empirical centered ranks",
                    phase="GM(t+h) minus median FY t-3:t-1 regressed on GM(9M) minus same median, no constant, h=1/2/3, sector and narrower samples",
                    narrow=NARROW,
                    cycle="2027 prior operating path, flat volume and costs vs flat revenue, 2028–29 sector slopes then own normal; alternatives immediate reset, one extra year; w=8%,10%,12%",
                    prices="20261229",
                ),
            )
        src = read(out / "inputs.json")
        runs = dispatch(
            out,
            "panel",
            worker,
            jobs43(src["panel"], src["cash"], src["pred"]),
            version=VERSION,
        )
        persistence = [
            dict(sample=k.split("-")[-1], **a)
            for k, r in runs.items()
            for a in r.get("persistence", [])
        ]
        cash = [a for r in runs.values() for a in r.get("cash", [])]
        save(out / "cash.csv", cash)
        save(out / "coefficients.csv", [r["fit"] for r in runs.values() if "fit" in r])
        save(out / "persistence.csv", persistence)
        save(out / "scores.csv", scores43(cash, persistence))
        catalog = read(BASE / "inputs.json")
        jobs = []
        for c in CYCLE:
            a = catalog[c]
            m = [
                r
                for r in persistence
                if r["ticker"] == c and r["year"] == 2026 and r["sample"] == "all"
            ]
            levels = {f"y{v['horizon']}": v["fitted"] for v in m}
            levels["center"] = m[0]["center"]
            jobs.append(
                (
                    c,
                    dict(
                        kind="cycle",
                        ticker=c,
                        f=a["f"],
                        p=a["cases"]["hold" if c == "603986.SH" else "reprice"],
                        margins=levels,
                    ),
                )
            )
        values = dispatch(out, "cycle", worker, jobs, version=VERSION)
        for name in ["prices", "flows"]:
            save(out / (name + ".csv"), [r for v in values.values() for r in v[name]])
        receipt = dict(
            version=VERSION,
            published=now(),
            devices={
                k: Counter(v["host"] for v in rs.values())
                for k, rs in [("panel", runs), ("cycle", values)]
            },
        )
        atomic_json(out / "published.json", receipt)
        print(receipt)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
