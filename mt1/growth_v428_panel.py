"""各股时点拆分、协调端单写、断点重入。"""

from collections import defaultdict
import sys

from . import (
    growth_v427_clock as clock,
    growth_v427_batch as batch,
    growth_v427_dynamic as dyn,
    growth_v428_worker as worker,
    growth_v428_verdict as verdict,
)
from .growth_v425_dispatch import dispatch
from .growth_v426_panel import events
from .growth_v428_sources import DOC, ROOT, CUT, LAST, R2, save, read, table


def jobs(new):
    changes = events()
    for r in table(R2 / "交割.csv"):
        changes[r["ticker"]].append(r)
    roster = defaultdict(list)
    raw = defaultdict(list)
    for x in table(DOC / "区间.csv"):
        if not x["reason"] and (x["role"] == "新链") == new:
            roster[x["code"]].append(x)
    for r in table((DOC if new else R2) / "原行.csv"):
        raw[r["ts_code"]].append(
            {k: v for k, v in r.items() if v != "" or k == "clock"}
        )
    for c, a in sorted(roster.items()):
        item = dict(intervals=a, changes=changes[c], freeze=CUT, rows=raw[c])
        if not new and a[0]["role"] != "外链":
            item["starts"] = [
                r
                for r in read(LAST / "pit/results" / (c + ".json"))["panel"]
                if r["annual"]
            ]
            if a[0]["role"] != "训练":
                v = read(LAST / "journals-r2" / (c + ".json"))["versions"]
                item["versions"] = [
                    {k: x for k, x in r.items() if k != "surprise"}
                    for r in v
                    if r["method"] != "冻结"
                ]
        yield c, item


def main(new):
    stage = "new" if new else "archive"
    items = dispatch(
        ROOT,
        stage,
        clock,
        jobs(new),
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
        version="428.1",
    )
    save(
        stage + "分片",
        (
            dict(
                code=c,
                **{
                    k: d[k]
                    for k in (
                        "host",
                        "computed_at",
                        "seconds",
                        "received_at",
                        "version",
                    )
                },
            )
            for c, d in items.items()
        ),
    )
    for typ in ["hosts", "runs", "errors"]:
        entries = []
        for p in sorted((ROOT / stage / typ).glob("*.json")):
            data = read(p)
            if typ == "hosts":
                entries.extend(dict(at=p.stem, device=k, **v) for k, v in data.items())
            else:
                entries.append(dict(file=p.stem, **data))
        if entries:
            save(stage + typ, entries)


if __name__ == "__main__":
    main({"archive": False, "new": True}[sys.argv[1]])
