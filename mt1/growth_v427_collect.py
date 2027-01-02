"""仅 collect 显式补页。原门控，失败留页号并停止。"""

import json
import subprocess
import sys

from .growth_v425_sources import (
    FIELDS,
    EXTRA,
    INC,
    BAL,
    URL,
    atomic_json,
    fetch,
    lock,
    now,
)
from .growth_v427_sources import ROOT, DOC, CUT, read, save, table


def codes():
    return sorted({r["code"] for r in table(DOC / "区间.csv") if not r["reason"]})


def paths(c, t, a):
    name = f"{c}-{t}-{a}"
    for v in (426, 424, 425):
        base = ROOT.parent / f"growth-v{v}" / "source"
        p = base / (name + ("-0" if v == 426 else "") + ".json")
        if p.exists() and FIELDS[a].split(",")[0] in read(p)["fields"]:
            return base, v
    return ROOT / "source", 427


def pages(online):
    for c in codes():
        for typ in ("1", "4"):
            for a in EXTRA:
                base, v = paths(c, typ, a)
                fields = [
                    "ts_code,end_date,report_type,ann_date,f_ann_date",
                    FIELDS[a],
                    EXTRA[a],
                ]
                if a != "cashflow":
                    fields.append(INC if a == "income" else BAL)
                params = dict(
                    ts_code=c,
                    report_type=typ,
                    start_date="20110101",
                    end_date=CUT,
                    fields=",".join(fields),
                )
                for i in range(4):
                    suffix = f"-{i}" if v >= 426 or i else ""
                    p = base / f"{c}-{typ}-{a}{suffix}.json"
                    if i:
                        params.update(limit="100", offset=str(100 * i))
                    if not p.exists() and online:
                        p = ROOT / "source" / f"{c}-{typ}-{a}-{i}.json"
                        try:
                            doc = fetch(p, a, **params)
                        except (RuntimeError, subprocess.TimeoutExpired) as e:
                            atomic_json(
                                ROOT / "errors" / (now() + ".json"),
                                dict(
                                    page=p.name, error=type(e).__name__, params=params
                                ),
                            )
                            raise
                        print(p.name, doc["fetched_at"], flush=True)
                    else:
                        doc = read(p)
                    yield p, doc
                    if not doc["has_more"]:
                        break
                else:
                    raise RuntimeError("分页超限 " + c)


def register():
    requests = []
    versions = []
    for p, d in pages(False):
        a = d["api"]
        requests.append(
            dict(
                page=str(p.relative_to(ROOT.parent)),
                request=d["request_id"],
                api=a,
                url=f"https://tushare.pro/document/2?doc_id={URL[a]}",
                params=json.dumps(d["params"]),
                fields=",".join(d["fields"]),
                n=len(d["rows"]),
                more=d["has_more"],
                seen=d["fetched_at"],
            )
        )
        for n, r in enumerate(d["rows"], 1):
            ann = r["ann_date"]
            clock = max(ann, r["f_ann_date"] or ann) if ann else ""
            versions.append(
                dict(
                    ref=len(versions) + 2,
                    request=d["request_id"],
                    row=n,
                    api=a,
                    clock=clock,
                    unit="CNY元",
                    **r,
                )
            )
    save("请求", requests)
    save("原行", versions)
    print(len(requests), len(versions))


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        if sys.argv[1] == "collect":
            print(sum(1 for _ in pages(True)))
        elif sys.argv[1] == "register":
            register()
