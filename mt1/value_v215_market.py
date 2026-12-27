"""12/24 以前仅补原四家缺段；不触动公共行情和旧风险结果。"""

from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_v213_market import collect
from .value_v213 import assemble, table
from .value_outlook import compute
from . import value_v212_beta, value_v213_risk
from .value_v213_market import page
from .value_note_source import now

VERSION = "mt1.v2.15.0"


def supplement(root, intake):
    target = root / "risk"
    with lock(target, blocking=False):
        if not (root / "plan.json").exists():
            entry = read(intake / "intake.json")
            src = Path(entry["prior_r1"]) / "cache"
            p = read(src / "plan.json")
            cal = read(src / "calendar.json")
            codes = [
                r["code"]
                for r in table(intake / "capital-22.csv")
                if r["window"] == "缓存短段待补"
            ]
            cal["missing"] = [q for q in cal["missing"] if q["code"] in codes]
            atomic_json(root / "calendar.json", cal)
            for c in codes:
                atomic_json(
                    root / "cache" / (c + ".json"), read(src / "cache" / (c + ".json"))
                )
            atomic_json(
                root / "plan.json",
                dict(
                    p,
                    version=VERSION,
                    source_cache=str(src),
                    order=codes,
                    codes=codes,
                    registered=now(),
                ),
            )
        collect(root, read(root / "calendar.json")["missing"], 7)
        plan = read(root / "plan.json")
        cal = read(root / "calendar.json")
        pending = {q["code"] for q in cal["missing"] if not page(root, q).exists()}
        market = {d: r for d, r in plan["market"].items() if d not in cal["excluded"]}
        old = read(Path(plan["s"]) / "beta/panel.json")
        expected = {(q["code"], q["api"]) for q in cal["missing"]}
        todo = [c for c in plan["order"] if c not in pending]
        for c in todo:
            path = target / "inputs" / (c + ".json")
            if not path.exists():
                row = assemble(root, c, market, old, True, expected)
                row["facts"]["model_version"] = VERSION
                atomic_json(path, row)
        compute(target, todo, extension=value_v212_beta, layers=(value_v213_risk,))
        if pending:
            raise RuntimeError(f"缺页 {pending}；见 requests")
        orders = []
        for c in read(root / "plan.json")["codes"]:
            missing = read(target / "results" / (c + ".json"))["missing"]
            if missing:
                orders.append(
                    dict(code=c, api="suspend_d", start=min(missing), end=max(missing))
                )
        if orders:
            collect(root, orders, len(orders))


if __name__ == "__main__":
    import sys

    supplement(*map(Path, sys.argv[1:]))
