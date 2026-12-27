"""只读本地授权行情。缺行情不补发服务商请求，不外推满窗。"""

from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_v213 import assemble
from .value_v213_market import cache, calendar
from .value_outlook import compute
from . import value_v212_beta, value_v213_risk
from .value_v214_notes import VERSION


def supplement(dest, parent, codes):
    with lock(dest, blocking=False):
        if not (dest / "plan.json").exists():
            p = read(parent / "plan.json")
            selected = [
                c for c in codes if not (parent / "risk/results" / f"{c}.json").exists()
            ]
            atomic_json(
                dest / "plan.json",
                dict(
                    version=VERSION,
                    policy=p["policy"],
                    s=p["s"],
                    market=p["market"],
                    order=selected,
                    registered=now(),
                    parent=str(parent),
                ),
            )
        p = read(dest / "plan.json")
        if not (dest / "cache.json").exists():
            cache(dest, p)
        if not (dest / "calendar.json").exists():
            calendar(dest, p)
        cal = read(dest / "calendar.json")
        market = {d: r for d, r in p["market"].items() if d not in cal["excluded"]}
        old = read(Path(p["s"]) / "beta/panel.json")
        for c in p["order"]:
            path = dest / "inputs" / f"{c}.json"
            if path.exists():
                continue
            obj = assemble(dest, c, market, old, False, set())
            obj["facts"]["model_version"] = VERSION
            atomic_json(path, obj)
        compute(dest, p["order"], extension=value_v212_beta, layers=(value_v213_risk,))


if __name__ == "__main__":
    import sys

    supplement(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:])
