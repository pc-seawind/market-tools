"""只分发独立的逐股纯函数；汇总在协调机。"""

from collections import defaultdict

from .growth_v428_panel import clock, batch, dyn, verdict, worker, dispatch
from .growth_v430_sources import DOC, ROOT, YEARS, CUT, table, read, codes, save
from . import growth_v430_worker as study


def jobs():
    roster, changes, raw = defaultdict(list), defaultdict(list), defaultdict(list)
    windows = {w["day"]: w for w in read(ROOT / "cache.json")["windows"]}
    keep = set(codes())
    for r in table(DOC / "区间.csv"):
        if r["code"] in keep:
            roster[r["code"]].append(dict(r, role="训练", group=r["sector"]))
    for r in table(DOC / "交割.csv"):
        changes[r["ticker"]].append(r)
    for r in table(DOC / "原行.csv"):
        raw[r["ts_code"]].append({k: v for k, v in r.items() if v or k == "clock"})
    for c in sorted(keep):
        yield (
            c,
            dict(
                intervals=roster[c],
                changes=changes[c],
                rows=raw[c],
                years=YEARS,
                freeze=CUT,
                windows=windows,
            ),
        )


def execute():
    folder = ROOT / "cohort"
    results = dispatch(
        ROOT,
        "cohort",
        clock,
        jobs(),
        layers=(
            batch,
            dyn.amounts,
            dyn.totals,
            dyn.summary,
            dyn.seed,
            dyn.update,
            dyn.advance,
            verdict,
            worker,
            study,
        ),
        version="430.1/428.R2",
    )
    save(
        "分片",
        (
            {
                k: v[k]
                for k in (
                    "code",
                    "host",
                    "computed_at",
                    "seconds",
                    "received_at",
                    "version",
                )
            }
            for v in results.values()
        ),
    )
    hosts = []
    for p in sorted((folder / "hosts").glob("*.json")):
        for h, data in read(p).items():
            locks = data.pop("leases", "").splitlines()
            hosts.append(
                dict(
                    at=p.stem,
                    device=h,
                    **data,
                    visible_locks=len(locks),
                    busy=any(".mt1-v25-cpu.lock" in s for s in locks),
                )
            )
    save("设备", hosts)
    save("批次", (read(p) for p in sorted((folder / "runs").glob("*.json"))))
    save("分母", (x for d in results.values() for x in d["ledger"]))
    save(
        "首报质量", (dict(code=c, **x) for c, d in results.items() for x in d["annual"])
    )
    save("动态基线", (x["base"] for d in results.values() for x in d["results"]))
    save(
        "时点质量",
        (
            dict(id=x["base"]["id"], **x["quality"])
            for d in results.values()
            for x in d["results"]
        ),
    )
    save(
        "无价预测",
        (
            dict(id=x["base"]["id"], day=x["base"]["day"], **q)
            for d in results.values()
            for x in d["results"]
            for q in x["path"]
        ),
    )


if __name__ == "__main__":
    execute()
