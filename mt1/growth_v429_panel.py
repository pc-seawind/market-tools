"""429 新股分片。原428 R2的运行函数按原次序拼包，不执行旧任务。"""

from collections import defaultdict
from .growth_v428_panel import clock, batch, dyn, verdict, worker, dispatch
from .growth_v428_recheck import admissions
from .growth_v429_sources import DOC, ROOT, CUT, save, read, table
from .growth_v429_collect import receipt


def jobs():
    changes, roster, raw = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in table(DOC / "事件.csv"):
        if r["treatment"] == "交割":
            changes[r["ticker"]].append(r)
    for r in table(DOC / "区间.csv"):
        if not r["reason"]:
            roster[r["code"]].append(r)
    for r in table(DOC / "原行.csv"):
        raw[r["ts_code"]].append({k: v for k, v in r.items() if v or k == "clock"})
    for c in sorted(roster):
        yield c, dict(intervals=roster[c], changes=changes[c], freeze=CUT, rows=raw[c])


def main():
    stage = "cohort"
    folder = ROOT / stage
    save(
        "名单请求",
        (receipt(p, read(p)) for p in sorted((ROOT / "frame").glob("*.json"))),
    )
    results = dispatch(
        ROOT,
        stage,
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
        ),
        version="429.1/428.R2",
    )
    save(
        "分片",
        (
            {
                k: r[k]
                for k in (
                    "code",
                    "host",
                    "computed_at",
                    "seconds",
                    "received_at",
                    "version",
                )
            }
            for r in results.values()
        ),
    )
    save("准入", admissions(folder))
    save("批次", (read(p) for p in sorted((folder / "runs").glob("*.json"))))


if __name__ == "__main__":
    main()
