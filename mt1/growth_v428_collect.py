"""限冻结名单。复用427逐页字段、节流和缓存，不调用旧发布。"""

import json
import subprocess
import sys
from .growth_v427_collect import (
    EXTRA,
    FIELDS,
    URL,
    BAL,
    INC,
    paths,
    fetch,
    now,
    lock,
    atomic_json,
)
from .growth_v428_sources import DOC, ROOT, CUT, save, table, read


def pages(online):
    for c in sorted(
        {
            r["code"]
            for r in table(DOC / "区间.csv")
            if r["role"] == "新链" and not r["reason"]
        }
    ):
        for typ in ("1", "4"):
            for api, extra in EXTRA.items():
                old, v = paths(c, typ, api)
                fields = [
                    "ts_code,end_date,report_type,ann_date,f_ann_date",
                    FIELDS[api],
                    extra,
                ]
                if api != "cashflow":
                    fields.append(INC if api == "income" else BAL)
                kw = dict(
                    ts_code=c,
                    report_type=typ,
                    start_date="20110101",
                    end_date=CUT,
                    fields=",".join(fields),
                )
                for i in range(4):
                    if i:
                        kw.update(limit="100", offset=str(100 * i))
                    name = f"{c}-{typ}-{api}"
                    p = old / (name + (f"-{i}" if v >= 426 or i else "") + ".json")
                    if not p.exists():
                        p = ROOT / "source" / f"{name}-{i}.json"
                    if online and not p.exists():
                        try:
                            d = fetch(p, api, **kw)
                        except (RuntimeError, subprocess.TimeoutExpired) as e:
                            atomic_json(
                                ROOT / "errors" / (now() + ".json"),
                                dict(page=p.name, error=type(e).__name__),
                            )
                            raise
                        print(p.name, d["fetched_at"], flush=True)
                    else:
                        d = read(p)
                    yield p, d
                    if not d["has_more"]:
                        break
                else:
                    raise RuntimeError(name + "分页未尽")


def register():
    req, raw = [], []
    for p, d in pages(False):
        api = d["api"]
        req.append(
            dict(
                page=str(p.relative_to(ROOT.parent)),
                request=d["request_id"],
                api=api,
                url=f"https://tushare.pro/document/2?doc_id={URL[api]}",
                params=json.dumps(d["params"]),
                fields=",".join(d["fields"]),
                n=len(d["rows"]),
                more=d["has_more"],
                seen=d["fetched_at"],
            )
        )
        for n, r in enumerate(d["rows"], 1):
            ann = r["ann_date"]
            raw.append(
                dict(
                    ref="N" + str(len(raw) + 2),
                    request=d["request_id"],
                    row=n,
                    api=api,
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
            print(sum(1 for _ in pages(True)))
        elif sys.argv[1] == "register":
            register()
