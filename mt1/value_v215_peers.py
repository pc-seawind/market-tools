"""沿原同业名册预登记，缺风险的三个行业仅加对应业务比较组。"""

from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_v213 import table, risk
from .value_v213_market import cache, calendar, collect
from .value_v215_market import VERSION

# 事前固定：铜冶炼、品牌服装、航天设备（非纯电源）各三家
ADD = {
    "000737.SZ": ["000630.SZ", "000878.SZ", "600362.SH"],
    "600630.SH": ["600398.SH", "002029.SZ", "002154.SZ"],
    "688818.SH": ["600879.SH", "601698.SH", "600118.SH"],
}


def register(dest, intake):
    m = read(intake / "intake.json")
    v = Path(m["prior_r1"]).parent / "value-eb76/v213"
    rel = v.parents[1] / "value-f559/research/companies.json"
    universe = read(rel)
    p = read(v / "plan.json")
    rows = table(intake / "capital-22.csv")
    peers = {}
    for r in rows:
        c = r["code"]
        a = universe[c]
        peer = [
            k
            for k in a["peer_codes"]
            if k != c
            and k in universe
            and (v / "risk/results" / (k + ".json")).exists()
        ]
        peers[c] = dict(
            industry=a["industry"],
            cycle=a["adapter"],
            examples=a.get("peer_examples"),
            members=ADD.get(c, peer),
            universe=len(a["peer_codes"]),
        )
    order = [k for s in ADD.values() for k in s]
    plan = dict(
        version=VERSION,
        registered=now(),
        parent=str(v),
        relative=str(rel),
        s=p["s"],
        market=p["market"],
        order=order,
        codes=order,
        peers=peers,
        policy="原行业同业序∩已登记风险和市值；原无样本三行业按主营固定，非同质。3/5年各自完整同窗；逐家按原合并有息债、9M税和12/25市值去杠杆，原三家门槛。",
    )
    atomic_json(dest / "plan.json", plan)
    return plan


def run(dest, intake):
    with lock(dest, blocking=False):
        p = (
            read(dest / "plan.json")
            if (dest / "plan.json").exists()
            else register(dest, intake)
        )
        if not (dest / "cache.json").exists():
            cache(dest, p)
        if not (dest / "calendar.json").exists():
            calendar(dest, p)
        collect(dest, read(dest / "calendar.json")["missing"], 18)
        if pending := risk(dest, dest / "risk"):
            raise RuntimeError(f"比较组待续 {pending}")


if __name__ == "__main__":
    import sys

    run(*map(Path, sys.argv[1:]))
