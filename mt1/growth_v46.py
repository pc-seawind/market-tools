"""事后收集公开券商原表，固定目录排序与时间留出。不触碰既有预测。"""

import json
import sys
from pathlib import Path
from collections import Counter
from statistics import mean, median
from .data import atomic_json
from .research_work import lock, read
from .growth_v31 import save
from .growth_v34 import first, DOC
from .growth_v34_bridge import table
from .value_note_source import now
from .value_v216 import dispatch
from .growth_v43_worker import history43
from . import (
    growth_v30_worker as inventory,
    growth_v37_worker as near,
    growth_v43_worker as cap,
    growth_v43_cross as realloc,
    growth_v44_worker as ramp,
    growth_v46_worker as worker,
)

VERSION = "mt1.growth.4.7"
ARCHIVE = DOC / "growth-v43"


def recover46(root, out):
    # 只还原历史未留存的V4.3权重，原现金参数、V4.1预测和本期销售额直接引用。
    conf = read(root / "run/inputs.json")
    v41 = {
        (a["ticker"], int(a["year"])): a
        for a in table(DOC / "growth-v40/forecasts.csv")
        if a["method"] == "scope12" and a["task"] == "FY"
    }
    peermap = {
        (a["ticker"], int(a["year"])): a
        for a in table(root / "run/cash.csv")
        if a["task"] == "FY"
    }
    annual = [a for a in conf["cash"] if a["task"] == "FY"]
    jobs = []
    rows = {}
    for a in annual:
        t, c = a["year"], a["id"]
        if not a["held"] or t < 2020 or (not a["date"] and t != 2026):
            continue
        inc = read(root.parent / "growth-v31/history" / (c + "-income.json"))
        cut = "20261228"
        nine = first(inc["rows"], f"{t}0930", f"{t}1228", ["revenue"])
        current = first(inc["rows"], f"{t}1231", cut, ["revenue"])
        nxt = first(inc["rows"], f"{t + 1}1231", cut, ["revenue"])
        last = v41[c, t]
        old = peermap[c, t]
        key = f"{c}-{t}"
        rows[key] = dict(
            ticker=c,
            origin=t,
            source_at=inc["fetched_at"],
            nine=nine[1],
            base=a["base"],
            actual_base=current[1] if current else None,
            base_at=current[0] if current else None,
            actual=nxt[1] if nxt else None,
            actual_at=nxt[0] if nxt else None,
            official_growth=nxt[1] / current[1] - 1 if nxt and current else None,
            v41=a["base"] * (1 + float(last["sales"])),
        )
        if t < 2026:
            jobs.append(
                (
                    key,
                    dict(
                        kind="recover",
                        row=dict(base=a["base"]),
                        point=a,
                        train=history43(
                            [v for v in annual if v["group"] == a["group"]], t
                        ),
                        past={k: float(last[k]) for k in ("sales", "lam")},
                        forecast={k: float(old[k]) for k in ("p_dual", "p_all")},
                    ),
                )
            )
    calc = dispatch(
        out, "recover", near, jobs, layers=(cap, realloc, worker), version=VERSION
    )
    cur = {
        a["ticker"]: float(a["sales"]) for a in table(root / "check/expectations.csv")
    }
    for k, r in rows.items():
        r["v43"] = cur[r["ticker"]] if r["origin"] == 2026 else calc[k]["v43"]
    atomic_json(out / "history.json", rows)
    return rows, Counter(a["host"] for a in calc.values())


def pair46(root):
    src = root / "evidence"
    picks = read(src / "selected.json")
    records = {r["key"]: r for r in table(ARCHIVE / "pairs.csv")}
    receipt = {
        r["key"]: r
        for r in map(json.loads, (src / "requests.jsonl").read_text().splitlines())
    }
    sources = []
    for a in picks:
        k = a["key"]
        proof = receipt[k]
        if proof["ok"]:
            item = records[k]
            row = {
                v: float(item[v]) * int(item["scale"]) if item[v] else None
                for v in ["current", "next"]
            }
            row.update(
                page=item["page"],
                line=item["line"],
                scale=item["scale"],
                note=item["note"],
            )
        else:
            row = dict(
                current=None,
                next=None,
                page=None,
                line=None,
                scale=None,
                note=f"HTTP {proof['status']} rc={proof['rc']}",
            )
        sources.append(dict(**a, pdf_seen=proof["at"] if proof["ok"] else None, **row))
    return sources


def join46(root, rows, pairs):
    out = []
    for k, r in rows.items():
        picked = [
            p
            for p in pairs
            if p["ticker"] == r["ticker"] and p["origin"] == r["origin"]
        ]
        lst = [p for p in picked if p["next"] is not None and p["current"] is not None]
        a = mean(p["next"] for p in lst) if lst else None
        b = mean(p["current"] for p in lst) if lst else None
        index = root / "evidence" / (k + ".json")
        hits = read(index)["payload"]["hits"] if index.exists() else None
        out.append(
            dict(
                **r,
                hits=hits,
                selected=len(picked),
                firms_now=len(lst),
                brokerbase=b,
                broker=a,
                implied_growth=a / b - 1 if lst else None,
                rebased=r["base"] * a / b if lst else None,
                q4_broker=b - r["nine"] if lst else None,
            )
        )
    return out


def payload46(root, rows, pairs):
    facts = read(DOC / "growth-v40/inputs.json")
    firms = read(DOC / "growth-v34/assumptions.json")
    source = read(ARCHIVE / "anchors.json")
    products = read(DOC / "growth-v37/drivers.json")
    saved = table(root / "ramp/plan.csv")
    work = []
    for r in rows:
        t = r["ticker"]
        job = dict(kind="training", ticker=t, row=r, allrows=rows)
        if r["origin"] == 2026:
            job.update(
                f=facts[t]["f"],
                details=firms[t]["firm"],
                brokers=[
                    p
                    for p in pairs
                    if p["ticker"] == t
                    and p["origin"] == 2026
                    and p["next"]
                    and p["current"]
                ],
            )
            if t in source:
                old = [
                    v
                    for v in saved
                    if v["ticker"] == t
                    and v["year"] == "2027"
                    and v["policy"] == "scale"
                    and v["case"].startswith("broker_")
                    and v["price_factor"] == "1.0"
                ]
                job.update(
                    assets=source[t],
                    cached={
                        str(float(v["sales"])): {
                            k: float(v[k]) if v[k] else None
                            for k in [
                                "vol",
                                "sales",
                                "core",
                                "cash",
                                "cost",
                                "delta_wc",
                                "tons",
                            ]
                        }
                        for v in old
                    },
                )
            else:
                cases = products[t]
                job["storage"] = dict(
                    main=cases["hold" if t == "603986.SH" else "reprice"],
                    weak=cases["weak"],
                )
        work.append((t + "-" + str(r["origin"]), job))
    return work


def scores46(rows):
    report = []
    for group, methods in [
        ("all", ["base", "v41", "v43", "broker", "rebased"]),
        ("paired", ["base", "v41", "broker", "rebased"]),
        ("fit", ["base", "v41", "broker", "blend"]),
    ]:
        test = [
            r for r in rows if r["actual"] and all(r[k] is not None for k in methods)
        ]
        for m in methods:
            err = [a[m] / a["actual"] - 1 for a in test]
            unit = [(a[m] - a["actual"]) / a["base"] for a in test]
            report.append(
                dict(
                    sample=group,
                    method=m,
                    n=len(test),
                    issuers=len({a["ticker"] for a in test}),
                    ape=mean(map(abs, err)),
                    medape=median(map(abs, err)),
                    bias=mean(err),
                    med_base=median(map(abs, unit)),
                    rmse_base=mean(d * d for d in unit) ** 0.5,
                    wape=sum(abs(a[m] - a["actual"]) for a in test)
                    / sum(a["actual"] for a in test),
                )
            )
    return report


def run(root, stage):
    out = root / "forecast"
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        if stage == "history":
            if (out / "prior.json").exists():
                print(read(out / "prior.json"))
                return
            rows, hosts = recover46(root, out)
            atomic_json(
                out / "prior.json",
                dict(version=VERSION, at=now(), devices=hosts, rows=len(rows)),
            )
            return
        if stage != "paired":
            raise ValueError(stage)
        pairs = pair46(root)
        save(out / "reports.csv", pairs)
        rows = join46(root, read(out / "history.json"), pairs)
        save(out / "panel.csv", rows)
        work = payload46(root, rows, pairs)
        results = dispatch(
            out, "blend", inventory, work, layers=(near, ramp, worker), version=VERSION
        )
        paths = [p for a in results.values() for p in a["paths"]]
        preds = [a["prediction"] for a in results.values()]
        save(out / "predictions.csv", preds)
        save(out / "outcomes.csv", paths)
        save(out / "scores.csv", scores46(preds))
        receipt = dict(
            version=VERSION,
            at=now(),
            devices=Counter(a["host"] for a in results.values()),
            n=len(preds),
            reports=len(pairs),
            paths=len(paths),
        )
        atomic_json(out / "published.json", receipt)
        print(receipt)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
