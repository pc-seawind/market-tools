"""港股单机构收入原表→同期间经营量。以V4.5分部原口径反推，不用A股误差替代港股误差。"""

import sys
from pathlib import Path
from collections import Counter
from .data import atomic_json
from .growth_v34 import DOC
from .research_work import lock, read
from .growth_v31 import save
from .growth_v34_bridge import table
from .value_note_source import now
from .value_v216 import dispatch
from . import growth_v45_worker as hk

VERSION = "mt1.growth.4.9.hk"


def march49(src, report, q4):
    cur = report["origin"] * 1e6
    next_fy = report["next"] * 1e6
    quarter = cur - 1000 * sum(src["sales_h1"]) - q4
    share = quarter / cur
    return quarter, share, quarter + next_fy * (1 - share)


def jobs49(root):
    notes = read(DOC / "growth-v43/notes-hk.json")
    old = read(root / "divisions/registration.json")["jobs"]
    lookup = {(e["ticker"], e["case"]): e for e in table(root / "divisions/hk.csv")}
    jobs = {}
    labels = []
    for c, k0 in [("01810.HK", "600000_sales"), ("00992.HK", "0_sep")]:
        record = old[c + "-" + k0]
        src = record["source"]
        p = notes[c]
        mi = c == "01810.HK"
        main = lookup[c, k0]
        bases = ["dec"] if mi else ["sep", "jun"]
        branches = (
            ["same", "old_margin", "pass"] if mi else ["sep", "jun", "isg8", "pass"]
        )
        for b in bases:
            q4 = quarter = frac = None
            if mi:
                total = p["next"] * 1e6
            else:
                q4 = 1000 * (
                    sum(src["sales"])
                    if b == "sep"
                    else sum(src["sales_h1"]) - sum(src["sales"])
                )
                quarter, frac, total = march49(src, p, q4)
            for variant in branches:
                stem = {
                    "pass": "pass_through",
                    "jun": "10_jun",
                    "isg8": "isg8",
                    "old_margin": "old_margin",
                }.get(variant, k0)
                orig = old[c + "-" + stem]
                spec = orig["spec"].copy()
                ref = lookup[(c, stem)]
                if mi:
                    asp = 1000 * src["automotive"] / src["autos"]
                    spec["autos"] = (
                        float(ref["driver"]) + (total - float(ref["sales"])) / asp
                    )
                else:
                    spec["conversion"] = (
                        total - float(ref["sales"]) + float(ref["driver"])
                    ) / (src["pool"] * 1000)
                name = "issuer_" + b + "_" + variant
                jobs[c + "-" + name] = dict(orig, scenario=name, spec=spec)
                labels.append(
                    dict(
                        ticker=c,
                        case=name,
                        report=p["date"],
                        q4=q4,
                        mar27=quarter,
                        share=frac,
                        cy27=total,
                        level_delta=total - float(main["sales"]),
                        auto=spec.get("autos"),
                        conversion=spec.get("conversion"),
                    )
                )
    return jobs, labels


def run(root):
    out = root / "hknew"
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        jobs, labels = jobs49(root)
        if not (out / "registration.json").exists():
            atomic_json(
                out / "registration.json",
                dict(at=now(), version=VERSION, jobs=jobs, labels=labels),
            )
        r = read(out / "registration.json")
        results = dispatch(out, "segment", hk, list(r["jobs"].items()), version=VERSION)
        save(out / "anchors.csv", r["labels"])
        for name in ("hk", "hkvalue", "groups"):
            save(out / (name + ".csv"), [a for v in results.values() for a in v[name]])
        receipt = dict(
            at=now(),
            version=VERSION,
            paths=len(jobs),
            devices=Counter(z["host"] for z in results.values()),
        )
        atomic_json(out / "published.json", receipt)
        print(receipt)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
