"""独立同行检验及公司年路径再分配。"""

import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median
from . import (
    growth_v37_worker as knn,
    growth_v40_worker as base,
    growth_v43_worker as core,
    growth_v43_cross as cross,
)
from .data import atomic_json
from .growth_v31 import save
from .growth_v34_bridge import table
from .growth_v43 import BASE, VERSION, scores43
from .research_work import read, lock
from .value_note_source import now
from .value_v216 import dispatch


def go(run, out):
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        data = read(run / "inputs.json")
        held = read(BASE / "inputs.json")
        forecasts = [
            a
            for a in table(run / "cash.csv")
            if a["year"] == "2026" and a["task"] == "FY"
        ]
        paths = table(BASE / "paths.csv")
        jobs = []
        for task in ["FY", "9M"]:
            pool = [r for r in data["cash"] if not r["held"] and r["task"] == task]
            for c, g in sorted({(a["id"], a["group"]) for a in pool}):
                jobs.append(
                    (
                        c + "-" + task,
                        dict(kind="challenge", ticker=c, panel=pool, group=g),
                    )
                )
        for a in forecasts:
            c = a["ticker"]
            jobs.append(
                (
                    c,
                    dict(
                        kind="overlay",
                        ticker=c,
                        f=held[c]["f"],
                        draws=[v for v in paths if v["ticker"] == c],
                        p_dual=float(a["p_dual"]),
                        p_all=float(a["p_all"]),
                    ),
                )
            )
        if not (out / "registration.json").exists():
            atomic_json(
                out / "registration.json",
                dict(
                    at=now(),
                    v=VERSION,
                    training="33 peers minus test firm; FY and 9M prior verified issuer years, no held firms",
                    mapping="keep group 0/1; divide 2/3 by expected CFO after capex, no extension outside support",
                    tests=[
                        "Brier versus sector and V4.1",
                        "growth mean and median absolute errors",
                    ],
                ),
            )
        runs = dispatch(
            out, "leave", knn, jobs, layers=(base, core, cross), version=VERSION
        )
        preds = [a for r in runs.values() if "summary" not in r for a in r["rows"]]
        mapped = [r for r in runs.values() if "summary" in r]
        save(out / "outsiders.csv", preds)
        save(out / "transfers.csv", [a for r in mapped for a in r["rows"]])
        save(out / "expectations.csv", [r["summary"] for r in mapped])
        save(out / "scores.csv", scores43(preds, []))
        sales = []
        for t in ("FY", "9M"):
            test = [a for a in preds if a["task"] == t and a["new_growth"] is not None]
            for key in ("old_growth", "new_growth"):
                err = [abs(a[key] - a["sales_growth"]) for a in test]
                sales.append(
                    dict(
                        task=t, method=key, n=len(err), mae=mean(err), medae=median(err)
                    )
                )
        save(out / "growth-scores.csv", sales)
        val = dict(
            version=VERSION,
            published=now(),
            jobs=len(runs),
            n=len(preds),
            devices=Counter(r["host"] for r in runs.values()),
        )
        atomic_json(out / "published.json", val)
        print(val)


if __name__ == "__main__":
    go(*map(Path, sys.argv[1:]))
