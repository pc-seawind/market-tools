"""只取冻结公司，限速沿原门控；成功页复用，未尽页报错。"""

import json
import subprocess
import sys
from .growth_v429_sources import ROOT, DOC, CUT, read, table, save
from .growth_v427_collect import (
    EXTRA,
    FIELDS,
    INC,
    BAL,
    URL,
    lock,
    fetch,
    atomic_json,
    now,
)


def codes():
    return sorted({r["code"] for r in table(DOC / "区间.csv") if not r["reason"]})


def financial():
    for c in codes():
        for typ in ("1", "4"):
            for api, extra in EXTRA.items():
                fields = [
                    "ts_code,end_date,report_type,ann_date,f_ann_date",
                    FIELDS[api],
                    extra,
                ]
                if api != "cashflow":
                    fields.append(INC if api == "income" else BAL)
                yield (
                    f"{c}-{typ}-{api}",
                    api,
                    dict(
                        ts_code=c,
                        report_type=typ,
                        start_date="20110101",
                        end_date=CUT,
                        fields=",".join(fields),
                    ),
                )


def pages(plan, online):
    for name, api, kw in plan:
        offset = 0
        for i in range(4):
            p = ROOT / "source" / f"{name}-{i}.json"
            if i:
                kw.update(offset=str(offset), limit="1000")
            if online and not p.exists():
                try:
                    d = fetch(p, api, **kw)
                except (RuntimeError, subprocess.TimeoutExpired) as e:
                    atomic_json(
                        ROOT / "errors" / (now() + ".json"),
                        dict(page=p.name, error=type(e).__name__),
                    )
                    raise
                print(p.name, len(d["rows"]), d["fetched_at"], flush=True)
            else:
                d = read(p)
            yield p, d
            if not d["has_more"]:
                break
            offset += len(d["rows"])
        else:
            raise RuntimeError("超页 " + name)


def receipt(p, d):
    return dict(
        page=str(p.relative_to(ROOT.parent)),
        request=d["request_id"],
        api=d["api"],
        url="https://api.tushare.pro",
        params=json.dumps(d["params"]),
        fields=",".join(d["fields"]),
        n=len(d["rows"]),
        more=d["has_more"],
        seen=d["fetched_at"],
    )


def register():
    req, raw = [], []
    for p, d in pages(financial(), False):
        req.append(
            dict(
                receipt(p, d),
                doc="https://tushare.pro/document/2?doc_id=" + str(URL[d["api"]]),
            )
        )
        for n, r in enumerate(d["rows"], 1):
            ann = r["ann_date"]
            raw.append(
                dict(
                    ref="W" + str(len(raw) + 2),
                    request=d["request_id"],
                    row=n,
                    api=d["api"],
                    clock=max(ann, r["f_ann_date"] or ann) if ann else "",
                    unit="CNY元",
                    **r,
                )
            )
    save("请求", req)
    save("原行", raw)
    print(len(req), len(raw))


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        if sys.argv[1] == "collect":
            print(sum(1 for _ in pages(financial(), True)))
        elif sys.argv[1] == "register":
            register()
