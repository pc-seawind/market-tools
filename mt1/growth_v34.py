"""V3.4–3.6：按披露日滚动的行业增量实验与八家经营情景。"""

import csv
import gzip
import sys
from collections import Counter
from math import log
from pathlib import Path
from statistics import median, mean
from . import growth_v30_worker as inventory
from . import growth_v34_worker as worker
from .growth_v31 import save
from .data import atomic_json
from .research_work import read, lock
from .value_v216 import dispatch
from .value_note_source import now

DOC = Path(__file__).resolve().parents[1] / "docs"
VERSION = "mt1.growth.3.6.0"
TARGETS = {
    "603986.SH": "memory",
    "001309.SZ": "memory",
    "688195.SH": "optics",
    "301511.SZ": "board",
    "601138.SH": "server",
    "688256.SH": "server",
    "01810.HK": "vehicle",
    "00992.HK": "terminal",
}


def first(rows, end, cut, fields):
    candidates = {}
    for row in rows:
        if row["report_type"] != "1" or row["end_date"] != end or not row["ann_date"]:
            continue
        at = max(row["ann_date"], row["f_ann_date"] or row["ann_date"])
        if at <= cut:
            candidates.setdefault(at, set()).add(tuple(row[k] for k in fields))
    if not candidates:
        return None
    at = min(candidates)
    if len(candidates[at]) != 1:
        return None
    values = next(iter(candidates[at]))
    return (at, *values) if None not in values else None


def assemble(data):
    peers = read(data / "groups.json")
    groups = {c: g for g, names in peers.items() for c in names}
    groups.update({c: g for c, g in TARGETS.items() if not c.endswith("HK")})
    states = []
    receipts = []
    for c, g in groups.items():
        src = data.parent / "growth-v31/history" if c in TARGETS else data / "industry"
        buf = []
        for api in ("income", "balancesheet"):
            raw = read(src / f"{c}-{api}.json")
            buf.append(raw["rows"])
            receipts.append(
                dict(
                    ticker=c,
                    api=api,
                    group=g,
                    first_local=raw["fetched_at"],
                    n=len(raw["rows"]),
                    reused=c in TARGETS,
                )
            )
        income, bs = buf
        for t in range(2015, 2027):
            cut = f"{t}1228"

            def sales(end, limit=cut, rows=income):
                return first(rows, end, limit, ["revenue", "oper_cost"])

            old = sales(f"{t - 1}0930")
            cur = sales(f"{t}0930")
            h = sales(f"{t}0630")
            if not (old and cur and h) or not cur[1] > h[1] > 0 or old[1] <= 0:
                continue
            inv = first(bs, f"{t}0930", cut, ["inventories"])
            prev = first(bs, f"{t - 1}0930", cut, ["inventories"])
            order = first(bs, f"{t}0930", cut, ["contract_liab"])
            margin = 1 - cur[2] / cur[1]
            x = [
                log(cur[1] / old[1]),
                1 - h[1] / cur[1],
                margin,
                margin - 1 + old[2] / old[1],
                inv[1] / cur[1] - prev[1] / old[1] if inv and prev else None,
                order[1] / cur[1] if order else None,
            ]
            state = dict(
                t=t,
                ticker=c,
                group=g,
                held=c in TARGETS,
                gm=margin,
                x=x,
                history=[old, cur, h, prev, inv, order],
                labels={},
            )
            for task, suffix in [("FY", "1231"), ("9M", "0930")]:
                actual = sales(f"{t + 1}{suffix}", "20261228")
                state["labels"][task] = actual if actual and actual[1] > 0 else None
            states.append(state)
    return states, receipts


def panel(states, task):
    rows = []
    for a in states:
        basket = [
            b
            for b in states
            if not b["held"]
            and a["group"] == b["group"]
            and a["t"] == b["t"]
            and b["ticker"] != a["ticker"]
        ]
        industry = []
        for j in (0, 3, 4, 5):
            vals = [p["x"][j] for p in basket if p["x"][j] is not None]
            industry.append(median(vals) if vals else None)
        _, cur, h, *_ = a["history"]
        base = cur[1] + (cur[1] - h[1] if task == "FY" else 0)
        actual = a["labels"][task]
        rows.append(
            dict(
                ticker=a["ticker"],
                held=a["held"],
                t=a["t"],
                base=base,
                gm=a["gm"],
                x=a["x"] + industry,
                known=actual[0] if actual else None,
                y=[log(actual[1] / base), 1 - actual[2] / actual[1] - a["gm"]]
                if actual
                else None,
            )
        )
    return rows


def settings(c, g):
    if g == "memory":
        # 上游比特供给仅作约束实验，并非公司可购量或已获订单。
        def price(v, level, delay, scope):
            return dict(
                scope=scope,
                q4=1.0,
                q1=-0.025 if level else 0.0,
                level=level,
                stock=1.0,
                delay=delay,
                mcu=0,
                demand=v,
                supply=0.275,
                fade=1.0,
                **{"pass": 0.5},
            )

        scope = "mixed" if c == "603986.SH" else "nand"
        return {
            "carry": price(0, 0, 0, scope),
            "volume": price(0.15, 0, 0, scope),
            "transmit": price(0.15, -0.15, 0, scope),
            "scarcity": price(0.35, -0.15, 0, scope),
            "strain": price(0, -0.30, 30, scope),
            "mild": price(0.15, -0.05, 0, scope),
        }
    base = dict(opex=0, delay=0, price=0, inflation=0)
    if g in ("vehicle", "terminal"):
        if g == "vehicle":
            base.update(autos=600000, market=0)
            q = dict(base, market=-0.158, price=0.165, inflation=0.165)
            return dict(
                carry=base,
                transmit=q,
                half_price=dict(q, price=0.0825),
                autos50=dict(q, autos=500000),
                autos70=dict(q, autos=700000),
                strain=dict(q, autos=500000, price=0.0825, opex=0.1, delay=30),
            )
        base.update(conversion=0, pc=0, market=0.285)
        q = dict(base, pc=-0.112, price=0.157, inflation=0.157, conversion=0.1)
        return dict(
            carry=base,
            transmit=q,
            half_price=dict(q, price=0.0785),
            pipeline5=dict(q, conversion=0.05),
            pipeline15=dict(q, conversion=0.15),
            strain=dict(q, conversion=0.05, price=0.0785, opex=0.1, delay=30),
        )
    base.update(
        market=14400 / 7822 - 1 if g == "optics" else 0.285,
        exposure=0,
        delivery=1,
        share=0,
        capacity=1,
    )
    q = dict(base, exposure=0.5)
    return dict(
        carry=base,
        transmit=q,
        full=dict(q, exposure=1),
        cap10=dict(q, capacity=0.10),
        share10=dict(q, share=0.1),
        strain=dict(q, capacity=0.10, delivery=0.95, price=-0.03, opex=0.10, delay=30),
    )


def score(rows, field):
    err = [a[field] - a["actual"] for a in rows]
    out = dict(
        n=len(err),
        mae=mean(map(abs, err)),
        bias=mean(err),
        under=sum(e < 0 for e in err),
    )
    if field == "expected":
        out.update(
            hits=sum(r["p10"] <= r["actual"] <= r["p90"] for r in rows),
            brier=mean((r["p_up"] - (r["actual"] > 0)) ** 2 for r in rows),
            joint_brier=mean(
                (
                    r["p_joint"]
                    - (
                        r["actual"] > 0
                        and (1 + r["actual"]) * r["actual_gm"] > r["gross_margin"]
                    )
                )
                ** 2
                for r in rows
            ),
        )
    return out


def publish(root, full, inputs):
    models = [r for k, d in full.items() if k.startswith("fit") for r in d["rows"]]
    cases = [r for k, d in full.items() if not k.startswith("fit") for r in d["rows"]]
    save(root / "cases.csv", cases)
    save(root / "forecasts.csv", models)
    metrics = {}
    for task, last in [("FY", 2024), ("9M", 2025)]:
        for first_year in (2020, 2024):
            for dim in (6, 10):
                pool = [
                    r
                    for r in models
                    if r["task"] == task
                    and first_year <= r["year"] <= last
                    and r["actual"] is not None
                    and r["dim"] == dim
                ]
                for r in pool:
                    r["flat"] = 0
                metrics[f"{task}-{first_year}-{dim}"] = {
                    f: score(pool, f) for f in ("point", "expected", "flat")
                }
    with gzip.open(
        DOC / "growth-v31/backtest.csv.gz", "rt", encoding="utf-8-sig"
    ) as stream:
        old = {(r["ticker"], int(r["year"])): r for r in csv.DictReader(stream)}
    comp = []
    for r in models:
        k = (r["ticker"], r["year"])
        if k not in old or r["dim"] != 10 or r["task"] != "9M":
            continue
        comp.append(
            dict(
                ticker=k[0],
                origin=k[1],
                actual=r["actual"],
                previous_actual=float(old[k]["actual"]),
                previous=float(old[k]["pred"]),
                now=r["expected"],
            )
        )
    save(root / "matched.csv", comp)
    bridges = []
    for a in read(DOC / "growth-v31/analysts.json"):
        c = a["ticker"]
        h = inputs[c]
        if h["sector"] == "memory":
            continue
        f = h["firm"]
        s = h["tests"]["transmit"]
        required = (a["r27"] / (f["nine"] + f["q4"]) - 1) * f["run"] / f["engine"]
        bridges.append(
            dict(
                ticker=c,
                broker=a["broker"],
                report=a["report"],
                sales=a["r27"],
                growth=a["r27"] / a["r26"] - 1,
                required_engine=required,
                market=s["market"],
                required_exposure=required / s["market"],
                share_full=(1 + required) / (1 + s["market"]) - 1,
            )
        )
    save(root / "required.csv", bridges)
    atomic_json(root / "metrics.json", metrics)


def main(data, root):
    with lock(root, blocking=False):
        pub = root / "published.json"
        if pub.exists():
            print("已发布", read(pub)["at"])
            return
        start = root / "registration.json"
        if not start.exists():
            states, sources = assemble(data)
            inputs = {}
            old = read(DOC / "growth-v31/inputs.json")
            memory = read(DOC / "growth-v30/inputs.json")
            for c, g in TARGETS.items():
                inputs[c] = dict(
                    ticker=c,
                    sector=g,
                    firm=memory[c] if g == "memory" else old[c]["firm"],
                    tests=settings(c, g),
                )
            atomic_json(root / "states.json", states)
            atomic_json(root / "assumptions.json", inputs)
            save(root / "sources.csv", sources)
            atomic_json(
                start,
                dict(
                    at=now(), version=VERSION, cut="20261228", ridge=10, targets=TARGETS
                ),
            )
        states = read(root / "states.json")
        inputs = read(root / "assumptions.json")
        jobs = [
            (f"fit-{task}-{dim}", dict(task=task, dim=dim, panel=panel(states, task)))
            for task in ("FY", "9M")
            for dim in (6, 10)
        ]
        full = dispatch(
            root,
            "jobs",
            inventory,
            jobs + list(inputs.items()),
            layers=(worker,),
            version=VERSION,
        )
        publish(root, full, inputs)
        atomic_json(
            pub,
            dict(
                at=now(),
                version=VERSION,
                registration=read(start),
                hosts=dict(Counter(r["host"] for r in full.values())),
                jobs={k: [v["host"], v["computed_at"]] for k, v in full.items()},
            ),
        )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
