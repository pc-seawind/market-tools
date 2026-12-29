"""承接V4.2，不为港股无标签样本套用A股事件概率。"""

import sys
from collections import Counter
from pathlib import Path
from .growth_v34 import DOC
from .growth_v31 import save
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_v216 import dispatch
from . import growth_v45_worker as worker

VERSION = "mt1.growth.4.5"


def inputs45():
    drivers = read(DOC / "growth-v37/drivers.json")
    old = read(DOC / "growth-v40/inputs.json")
    detail = read(DOC / "growth-v34/assumptions.json")
    sources = read(DOC / "growth-v43/hk.json")
    jobs = {}
    for t, data in sources.items():
        base = drivers[t]["reprice"]
        if t == "01810.HK":
            specs = {
                str(count) + "_" + mode: dict(
                    base, autos=count, cost_rule=mode, old_mix=False
                )
                for count in (403900, 500000, 600000, 700000)
                for mode in ("sales", "fixed", "proportional")
            }
            for key in ("hold", "weak", "squeeze"):
                specs[key] = dict(drivers[t][key], cost_rule="sales", old_mix=False)
            specs["old_margin"] = dict(specs["600000_sales"], old_mix=True)
            specs["pass_through"] = dict(specs["600000_sales"], price=base["inflation"])
            specs["pass_mix"] = dict(specs["pass_through"], old_mix=True)
            specs["q3"] = dict(specs["403900_sales"], market=0, price=0, inflation=0)
        else:
            specs = {
                f"{100 * a:g}" + "_" + mode: dict(base, conversion=a, cost_rule=mode)
                for a in (0, 0.05, 0.1, 0.125, 0.2)
                for mode in ("sep", "jun", "last")
            }
            for key in ("hold", "squeeze"):
                specs[key] = dict(drivers[t][key], cost_rule="sep")
            specs["q3"] = dict(specs["0_sep"], pc=0, price=0, inflation=0)
            specs["pass_through"] = dict(specs["10_sep"], price=base["inflation"])
            for pct in (2, 4, 6, 8):
                specs["isg" + str(pct)] = dict(
                    specs["10_sep"], cost_rule="input", isg_margin=pct / 100
                )
        for name, s in specs.items():
            jobs[t + "-" + name] = dict(
                ticker=t,
                source=data,
                spec=s,
                scenario=name,
                f=old[t]["f"],
                depr_rate=detail[t]["firm"]["da_rate"],
                old_core=old[t]["cases"]["reprice"]["core"],
            )
    return jobs


def run(out):
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        if not (out / "registration.json").exists():
            jobs = inputs45()
            atomic_json(
                out / "registration.json",
                dict(
                    at=now(),
                    version=VERSION,
                    pricing="20261229",
                    period="2027自然年度，9月底静态桥，分部利润的持续性与摊薄分开",
                    jobs=jobs,
                ),
            )
        jobs = read(out / "registration.json")["jobs"]
        results = dispatch(out, "segments", worker, list(jobs.items()), version=VERSION)
        for name in ("hk", "groups", "hkvalue"):
            save(out / (name + ".csv"), [a for r in results.values() for a in r[name]])
        payload = dict(
            at=now(),
            version=VERSION,
            paths=len(jobs),
            devices=Counter(r["host"] for r in results.values()),
        )
        atomic_json(out / "published.json", payload)
        print(payload)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
