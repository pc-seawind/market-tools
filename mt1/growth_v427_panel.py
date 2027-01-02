"""协调端发布公司分片。"""

from collections import defaultdict
from . import growth_v427_clock
from .growth_v425_dispatch import dispatch
from .growth_v426_panel import events
from .growth_v427_sources import ROOT, DOC, table, save, CUT


def group(name, key="code"):
    out = defaultdict(list)
    for r in table(DOC / (name + ".csv")):
        out[r[key]].append(r)
    return out


def jobs():
    changes = events()
    for r in table(DOC / "交割.csv"):
        changes[r["ticker"]].append(r)
    data = group("原行", "ts_code")
    for c, rows in sorted(group("区间").items()):
        eligible = [r for r in rows if not r["reason"]]
        if eligible:
            yield (
                c,
                dict(rows=data[c], intervals=eligible, changes=changes[c], freeze=CUT),
            )


def main():
    data = dispatch(ROOT, "pit", growth_v427_clock, jobs(), version="427.clock.1")
    evidence = group("业务")
    for c, d in data.items():
        for r in d["panel"]:
            if not r["problem"]:
                r.update(proof="行业代理")
                for e in sorted(evidence[c], key=lambda x: x["clock"]):
                    if e["clock"] <= r["cut"]:
                        r.update(
                            proof=e["scope"],
                            line=e["link"],
                            evidence=e["clock"],
                            top5=e["top5"],
                            cert=e["cert"],
                        )
    for name, key in [
        ("可见", "panel"),
        ("实绩季", "near"),
        ("实绩年", "annual"),
        ("时钟", "clocks"),
    ]:
        save(name, (dict(r, code=c) for c, d in data.items() for r in d[key]))
    save(
        "公司回执",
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
            for c, d in data.items()
        ),
    )


if __name__ == "__main__":
    main()
