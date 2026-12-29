"""增长研究独立分发；不改旧观察、仓位或正式估值。"""

import sys
from collections import defaultdict, Counter
from math import log
from statistics import median, mean
from pathlib import Path

from . import (
    growth_v30_worker as inventory,
    growth_v34_worker as prior,
    growth_v37_worker as worker,
)
from .growth_v34 import assemble, first, DOC
from .growth_v31 import save
from .growth_v34_bridge import table
from .value_v216 import dispatch
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now

VERSION = "mt1.growth.3.9.0"


def prepare(data):
    old = data.parent / "growth-v34/run"
    new, files = assemble(data)
    states = read(old / "states.json") + [a for a in new if not a["held"]]
    cache = {}
    for a in states:
        c = a["ticker"]
        if c not in cache:
            src = (
                data.parent / "growth-v31/history"
                if a["held"]
                else (data if a in new else old.parent) / "industry"
            )
            cache[c] = [
                read(src / f"{c}-{api}.json")["rows"]
                for api in ("income", "balancesheet")
            ]
        t = a["t"]
        cut = f"{t}1228"
        old9, cur, h, _, inv, cl = a["history"]
        oldh = first(cache[c][0], f"{t - 1}0630", cut, ["revenue"])
        oldcl = first(cache[c][1], f"{t - 1}0930", cut, ["contract_liab"])
        q = cur[1] - h[1]
        speed = (
            log(q / (old9[1] - oldh[1])) - a["x"][0]
            if oldh and old9[1] > oldh[1]
            else None
        )
        change = cl[1] / cur[1] - oldcl[1] / old9[1] if cl and oldcl else None
        a["extra"] = [oldh, oldcl]
        a["z"] = a["x"][:5] + [
            speed,
            inv[1] / cur[2] if inv and cur[2] > 0 else None,
            a["x"][5],
            change,
        ]
    return states, [f for f in files if not f["reused"]]


def pool(states, sector, task):
    items = []
    for a in states:
        if a["group"] != sector or a["gm"] >= 1:
            continue
        label = a["labels"][task]
        _, cur, h, *_ = a["history"]
        base = cur[1] + (cur[1] - h[1] if task == "FY" else 0)
        y = (
            [log(label[1] / base), log((label[2] / label[1]) / (1 - a["gm"]))]
            if label and label[2] > 0
            else None
        )
        items.append(
            dict(
                id=a["ticker"],
                year=a["t"],
                held=a["held"],
                gm=a["gm"],
                base=base,
                z=a["z"],
                date=label[0] if y else None,
                y=y,
            )
        )
    return items


def deviations(rows):
    years = defaultdict(list)
    for r in rows:
        if not r["held"] and r["date"] and r["date"] <= "20261228":
            years[r["year"]].append(r)
    out = []
    for year, group in years.items():
        if len(group) < 2:
            continue
        a, b = [median(col) for col in zip(*(r["y"] for r in group))]
        for r in group:
            out.append(
                dict(
                    year=year,
                    ticker=r["id"],
                    du=r["y"][0] - a,
                    dv=r["y"][1] - b,
                    n=len(group),
                )
            )
    return out


def drivers(c, x):
    g = x["sector"]
    if g == "memory":
        # 分开常规 DRAM 与 NAND。混合存储产品只给显式代理，不猜内部比例。
        def state(nand, dram, mix, growth=0.15, delay=0):
            return dict(
                nand=nand,
                dram=dram,
                mixed=mix,
                delivery=growth,
                cost_pass=0.5,
                delay=delay,
            )

        if c == "603986.SH":
            return {
                k: state([0, 0], [0, 0], [v, v], vol, delay)
                for k, v, vol, delay in [
                    ("reprice", 0.055, 0.15, 0),
                    ("weak", -0.055, 0.15, 0),
                    ("hold", 0, 0.10, 0),
                    ("squeeze", -0.08, 0.05, 30),
                ]
            }
        return {
            "reprice": state([-0.055, -0.055], [0.055, 0.055], [0, 0]),
            "weak": state([-0.055, -0.15], [0.055, 0], [0, 0]),
            "hold": state([-0.03, -0.03], [0.08, 0.08], [0, 0]),
            "squeeze": state([-0.08, -0.30], [0.03, -0.08], [0, 0], 0.05, 30),
        }
    s = x["tests"]["transmit"]
    if g == "vehicle":
        return {
            k: dict(s, autos=num, price=p)
            for k, num, p in [
                ("reprice", 600000, 0.12),
                ("weak", 550000, 0.12),
                ("hold", 650000, 0.165),
                ("squeeze", 550000, 0.08),
            ]
        }
    if g == "terminal":
        return {
            k: dict(s, conversion=rate, price=p)
            for k, rate, p in [
                ("reprice", 0.10, 0.12),
                ("weak", 0.05, 0.12),
                ("hold", 0.125, 0.157),
                ("squeeze", 0.05, 0.08),
            ]
        }
    # 量的传导分解为放量起点与年度等效交付。固定部分保持不变。
    if g == "board":
        return {
            k: dict(
                s, exposure=1, capacity=50000 * ratio / 195000, price=price, delay=delay
            )
            for k, ratio, price, delay in [
                ("reprice", 0.50, 0, 0),
                ("weak", 0.25, 0, 0),
                ("hold", 1, 0, 0),
                ("squeeze", 0.25, -0.03, 30),
            ]
        }
    return {
        k: dict(
            s,
            exposure=1,
            share=share,
            capacity=2,
            delivery=delivery,
            price=price,
            delay=delay,
        )
        for k, share, delivery, price, delay in [
            ("reprice", 0, 0.95, 0, 0),
            ("weak", 0, 0.85, 0, 0),
            ("hold", 0.10, 0.98, 0, 0),
            ("squeeze", 0, 0.85, -0.03, 30),
        ]
    }


def plan(states):
    requests = []
    base = read(DOC / "growth-v34/assumptions.json")
    prev = {
        r["ticker"]: r
        for r in table(DOC / "growth-v34/cases.csv")
        if r["case"] == "transmit"
    }
    paired = {}
    for g in ("board", "server", "memory", "optics"):
        for task in ("FY", "9M"):
            history = pool(states, g, task)
            if task == "FY":
                paired[g] = deviations(history)
            for d in (7, 9):
                requests.append((f"{g}-{task}-{d}", dict(history=history, dims=d)))
    for c, x in base.items():
        requests.append(
            (
                c,
                dict(
                    ticker=c,
                    sector=x["sector"],
                    firm=x["firm"],
                    core26=float(prev[c]["base_core"]),
                    base26=float(prev[c]["base"]),
                    drivers=drivers(c, x),
                    shocks=[[a["du"], a["dv"]] for a in paired.get(x["sector"], [])],
                ),
            )
        )
    return requests, paired


def summary(rows):
    err = [r["growth"] - r["actual"] for r in rows]
    return dict(
        n=len(rows),
        median_ae=median(map(abs, err)),
        mae=mean(map(abs, err)),
        bias=mean(err),
        under=sum(e < 0 for e in err),
        interval=sum(r["p10"] <= r["actual"] <= r["p90"] for r in rows),
        brier=mean((r["joint"] - r["hit"]) ** 2 for r in rows),
        joint=mean(r["joint"] for r in rows),
        realized=mean(r["hit"] for r in rows),
    )


def report(root, jobs):
    predictions = []
    paths = []
    logs = []
    errors = []
    for k, x in jobs.items():
        if "paths" in x:
            paths += x["paths"]
            logs += x["monthly"]
        else:
            g, task, d = k.split("-")
            predictions.extend(dict(task=task, group=g, **r) for r in x["rows"])
            errors.extend(dict(task=task, group=g, dims=d, **r) for r in x["errors"])
    save(
        root / "paths.csv",
        [
            {k: r.get(k) for k in dict.fromkeys(k for z in paths for k in z)}
            for r in paths
        ],
    )
    save(root / "monthly.csv", logs)
    save(root / "forecasts.csv", predictions)
    save(root / "errors.csv", errors)
    earlier = table(DOC / "growth-v34/forecasts.csv")
    scores = []
    matched = []
    for task in ("FY", "9M"):
        for start in (2020, 2024):
            old = {
                (r["ticker"], int(r["year"])): r
                for r in earlier
                if r["task"] == task
                and int(r["year"]) >= start
                and r["actual"]
                and r["dim"] == "10"
            }
            for dims in (7, 9):
                for mode in ("local", "paired"):
                    part = [
                        r
                        for r in predictions
                        if r["task"] == task
                        and r["mode"] == mode
                        and r["dims"] == dims
                        and (r["ticker"], r["year"]) in old
                    ]
                    scores.append(
                        dict(
                            task=task,
                            origin=start,
                            model=f"{dims}-{mode}",
                            **summary(part),
                        )
                    )
                    if dims == 9 and mode == "paired":
                        refs = []
                        for r in part:
                            o = old[r["ticker"], r["year"]]
                            refs.append(
                                dict(
                                    r,
                                    growth=float(o["expected"]),
                                    joint=float(o["p_joint"]),
                                    p10=float(o["p10"]),
                                    p90=float(o["p90"]),
                                )
                            )
                            if start == 2020:
                                matched.append(
                                    dict(
                                        ticker=r["ticker"],
                                        origin=r["year"],
                                        task=task,
                                        actual=r["actual"],
                                        old=float(o["expected"]),
                                        new=r["growth"],
                                        p_old=float(o["p_joint"]),
                                        p_new=r["joint"],
                                        joint_hit=r["hit"],
                                    )
                                )
                        scores.append(
                            dict(
                                task=task,
                                origin=start,
                                model="v36_matched",
                                **summary(refs),
                            )
                        )
    save(root / "matched.csv", matched)
    save(root / "metrics.csv", scores)


def main(data, root):
    with lock(root, blocking=False):
        pub = root / "published.json"
        if pub.exists():
            print("已发布", read(pub)["at"])
            return
        reg = root / "registration.json"
        if not reg.exists():
            states, files = prepare(data)
            atomic_json(root / "states.json", states)
            save(root / "sources.csv", files)
            atomic_json(
                reg,
                dict(
                    version=VERSION,
                    at=now(),
                    financial_cutoff="20261228",
                    industry_as_of="20261229",
                    model="paired",
                    dims=9,
                    compare=[7, 9],
                    test=[2020, 2024],
                ),
            )
        jobs, paired = plan(read(root / "states.json"))
        atomic_json(root / "shocks.json", paired)
        atomic_json(
            root / "drivers.json", {c: x["drivers"] for c, x in jobs if "drivers" in x}
        )
        full = dispatch(
            root, "jobs", inventory, jobs, layers=(prior, worker), version=VERSION
        )
        report(root, full)
        atomic_json(
            pub,
            dict(
                version=VERSION,
                at=now(),
                registration=read(reg),
                hosts=dict(Counter(r["host"] for r in full.values())),
                jobs={k: [v["host"], v["computed_at"]] for k, v in full.items()},
            ),
        )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
