"""V4 独立增长与反向估值。沿用持股研究，不触碰正式观察。"""

import sys
from math import log
from pathlib import Path
from statistics import mean, median
from collections import Counter
from .growth_v34 import DOC, first
from .growth_v31 import save
from .growth_v34_bridge import table
from .research_work import read, lock
from .data import atomic_json
from .value_v216 import dispatch
from .value_note_source import now
from . import growth_v37_worker as knn, growth_v40_worker as worker

BASE = DOC / "growth-v40"
VERSION = "mt1.growth.4.2"
GROUPS = ["server", "board", "memory", "optics"]


def prepare(root):
    states = read(root.parent / "growth-v37/run/states.json")
    events = {r["ticker"]: r for r in table(BASE / "scope.csv")}
    streams = {}
    profiles = {}
    status = []
    points = []
    for b in states:
        if b["group"] not in GROUPS:
            continue
        c = b["ticker"]
        if c not in streams:
            new = read(root / "cash" / (c + ".json"))
            cf = (
                read(root.parent / "growth-v31/history" / (c + "-cashflow.json"))
                if b["held"]
                else new
            )
            streams[c] = [new["rows"], cf["rows"]]
            status.append(
                dict(
                    ticker=c,
                    held=b["held"],
                    group=b["group"],
                    collections_seen=new["fetched_at"],
                    cash_seen=cf["fetched_at"],
                    rows=len(new["rows"]),
                    more=new["has_more"],
                )
            )
        collected, cash = streams[c]
        yr = b["t"]
        cutoff = f"{yr}1228"
        end = f"{yr}0930"
        y9 = b["history"][1][1]
        q = y9 - b["history"][2][1]
        fields = ["n_cashflow_act", "c_pay_acq_const_fiolta"]
        cs = first(collected, end, cutoff, ["c_fr_sale_sg"])
        now9 = first(cash, end, cutoff, fields)
        z = b["z"] + [
            cs[1] / y9 if cs else None,
            now9[1] / y9 if now9 else None,
            now9[2] / y9 if now9 else None,
        ]
        if b["held"] and yr == 2026:
            profiles[c] = dict(
                period="2026M1–9",
                sales=y9,
                received=cs[1],
                ratio=cs[1] / y9,
                cfo=now9[1],
                capex=now9[2],
                balance=now9[1] - now9[2],
                cl=b["history"][-1][1] if b["history"][-1] else None,
            )
        event = events.get(c)
        # 同一例穿越：前一年的标签、并表当年非完整基数、后一年的同比特征。
        scope = (
            event["public_by"] if event and abs(yr - int(event["year"])) <= 1 else None
        )
        for task, suffix in [("FY", "1231"), ("9M", "0930")]:
            base = y9 + (q if task == "FY" else 0)
            label = b["labels"][task]
            cf = first(cash, f"{yr + 1}{suffix}", "20261228", fields)
            if label and cf and label[2] > 0:
                date = max(cf[0], label[0])
                u = log(label[1] / base)
                gm = 1 - label[2] / label[1]
                fc = (cf[1] - cf[2]) / label[1]
            else:
                u = gm = fc = date = None
            points.append(
                dict(
                    id=c,
                    year=yr,
                    group=b["group"],
                    held=b["held"],
                    z=z,
                    gm=b["gm"],
                    scope=scope,
                    task=task,
                    base=base,
                    date=date,
                    u=u,
                    gm1=gm,
                    cashrate=fc,
                )
            )
    return points, status, profiles


def firms(root, profiles):
    props = read(BASE / "bridge.json")
    assumptions = read(DOC / "growth-v34/assumptions.json")
    paths = table(DOC / "growth-v37/paths.csv")
    allfacts = {}
    for c, x in assumptions.items():
        rows = [r for r in paths if r["ticker"] == c]
        f = x["firm"]
        base = float(rows[0]["base26"])
        facts = dict(name=f["name"], base=base, core26=float(rows[0]["core26"]))
        if x["sector"] == "memory":
            props[c] = f
            rate = (f["cost"] - f["h1"][1]) / (f["sales"] - f["h1"][0])
            da = 2 * sum(f["depr_h1"])
            facts.update(
                run=4 * (f["sales"] - f["h1"][0]),
                cost_rate=rate,
                recv=sum(f["ar"]) - f["contract"],
                netstock=f["stock"] + f["prepay"] - f["ap"],
                capex_rate=f["capex"] / f["sales"] + 2 * f["depr_h1"][1] / base,
                depr=da,
                fixed=sum(f["expenses"][2:]) * 4 / 3,
                variable=sum(f["expenses"][:2]) / f["sales"],
                tax=f["tax"] / f["pbt"],
            )
        else:
            facts.update(
                run=f["run"],
                cost_rate=f["cost"] / f["run"],
                recv=f["ar"],
                netstock=f["stock"] - f["ap"],
                capex_rate=f["capex_rate"],
                depr=f["da_rate"] * base,
                fixed=f["fixed"],
                variable=f["variable"] / f["run"],
                tax=f["tax"],
            )
        p = props[c]
        if c.endswith("HK"):
            profiles[c] = dict(
                period=p["period"],
                sales=107239525000 if c == "01810.HK" else 57180323000,
                received=None,
                ratio=None,
                cfo=p["cfo"],
                capex=p["capex"],
                balance=p["cfo"] - p["capex"],
                cl=None,
            )
            facts.update(
                price=p["price"],
                shares=p["shares"],
                fx=p["fx"],
                seen="20261229 evening",
            )
        else:
            doc = read(root / "cash" / (c + "-snapshot.json"))
            (snap,) = doc["rows"]
            facts.update(
                price=snap["close"],
                shares=round(snap["total_share"] * 1e4),
                fx=1.0,
                seen=doc["fetched_at"],
            )
        reserve = (
            facts["run"] * facts["cost_rate"]
            + facts["run"] * facts["variable"]
            + facts["fixed"]
            - facts["depr"]
        ) / 12
        other = sum(p.get("q4_cash", {}).values())
        debt = sum(p["debt"])
        extra = p.get("extra_assets", sum(p.get("asset_proxy", {}).values()))
        facts.update(
            cash=p["cash"],
            debt=debt,
            minority=p["minority"],
            reserve=reserve,
            actions=other,
            asset_alternative=extra,
            bridge=p["cash"] + other - debt - p["minority"] - reserve,
        )
        cases = {
            r["case"]: {k: float(r[k]) for k in ["sales", "cash", "core"]} for r in rows
        }
        allfacts[c] = dict(f=facts, cases=cases)
    return allfacts


def score(preds):
    old = {
        (r["ticker"], r["origin"], r["task"]): r
        for r in table(DOC / "growth-v37/matched.csv")
    }
    metrics = []
    for task in ("9M", "FY"):
        block = [r for r in preds if r["task"] == task and r["real"] is not None]

        def key(r):
            return r["ticker"], str(r["year"]), r["task"]

        parts = {
            method: {key(r): r for r in block if r["method"] == method}
            for method in ("raw9", "scope9", "scope12")
        }
        ids = sorted(set(old).intersection(*parts.values()))
        for label in ["v36", "v39", *parts]:
            ref = [parts["scope12"][i] for i in ids]
            rows = [parts[label][i] for i in ids] if label in parts else None
            growth = (
                [r["sales"] for r in rows]
                if rows
                else [float(old[i]["old" if label == "v36" else "new"]) for i in ids]
            )
            p = (
                [r["joint"] for r in rows]
                if rows
                else [
                    float(old[i]["p_old" if label == "v36" else "p_new"]) for i in ids
                ]
            )
            gap = [abs(y - r["real"]) for y, r in zip(growth, ref)]
            metrics.append(
                dict(
                    task=task,
                    method=label,
                    n=len(ids),
                    median=median(gap),
                    mae=mean(gap),
                    brier_joint=mean(
                        (q - int(r["outcome"] >= 2)) ** 2 for q, r in zip(p, ref)
                    ),
                    brier_four=mean(r["brier"] for r in rows) if rows else None,
                    brier_both=mean(
                        (r["both"] - int(r["outcome"] == 3)) ** 2 for r in rows
                    )
                    if rows
                    else None,
                    prior_both=mean(
                        (r["prior"] - int(r["outcome"] == 3)) ** 2 for r in ref
                    ),
                )
            )
    return metrics


def run(root, out):
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json")["published"])
            return
        if not (out / "registration.json").exists():
            points, status, profiles = prepare(root)
            inputs = firms(root, profiles)
            save(out / "sources.csv", status)
            save(
                out / "receipts.csv", [dict(ticker=c, **r) for c, r in profiles.items()]
            )
            save(
                out / "bridges.csv",
                [dict(ticker=c, **x["f"]) for c, x in inputs.items()],
            )
            atomic_json(out / "inputs.json", inputs)
            atomic_json(out / "panel.json", points)
            atomic_json(
                out / "registration.json",
                dict(
                    at=now(),
                    version=VERSION,
                    main="scope12",
                    historical="20261228",
                    prices="20261229",
                    costs=[0.08, 0.10, 0.12],
                    return_on_increment=[0.15, 0.20, 0.30],
                    windows=["FY", "9M"],
                ),
            )
        points = read(out / "panel.json")
        inputs = read(out / "inputs.json")
        jobs = []
        for sector in GROUPS:
            for task in ("FY", "9M"):
                data = [a for a in points if a["group"] == sector and a["task"] == task]
                for model, d, scope in [
                    ("raw9", 9, False),
                    ("scope9", 9, True),
                    ("scope12", 12, True),
                ]:
                    jobs.append(
                        (
                            f"{sector}-{task}-{model}",
                            dict(points=data, dims=d, scope=scope),
                        )
                    )
        trained = dispatch(
            out, "calibration", knn, jobs, layers=(worker,), version=VERSION
        )
        preds = []
        draws = []
        for k, res in trained.items():
            g, task, method = k.split("-")
            preds.extend(
                [
                    dict(group=g, task=task, method=method, **r)
                    for r in res["predictions"]
                ]
            )
            if task == "FY":
                draws.extend(res["paths"])
        save(out / "forecasts.csv", preds)
        save(out / "scores.csv", score(preds))
        jobs = [
            (c, dict(**x, draws=[p for p in draws if p["ticker"] == c]))
            for c, x in inputs.items()
        ]
        result = dispatch(
            out, "valuation", knn, jobs, layers=(worker,), version=VERSION
        )
        save(out / "paths.csv", [r for z in result.values() for r in z["distribution"]])
        save(out / "values.csv", [r for z in result.values() for r in z["valuations"]])
        atomic_json(
            out / "published.json",
            dict(
                version=VERSION,
                published=now(),
                calibration=Counter(r["host"] for r in trained.values()),
                valuation=Counter(r["host"] for r in result.values()),
                samples=len(points),
                draws=len(draws),
            ),
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
