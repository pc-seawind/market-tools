"""430 先登记身份；不读取留出财报、行情。"""

import csv
from collections import defaultdict

from .growth_v429_sources import (
    DOC as OLD,
    ROOT as ARCHIVE,
    CUT as CUT,
    read,
    table,
    listings,
    visible,
)
from .growth_v427_collect import fetch, lock

DOC = OLD.parent / "growth-v430"
ROOT = ARCHIVE.parent / DOC.name
FRAME = "850782 850781 850784 857321 850731".split()
YEARS = (2017, 2018, 2021, 2022, 2023)


def save(name, data):
    rows = list(data)
    path = DOC / (name + ".csv")
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def frames():
    for x in FRAME:
        p = ROOT / "frame" / (x + ".json")
        if not p.exists():
            fetch(
                p,
                "index_member_all",
                is_new="N",
                l3_code=x + ".SI",
                fields="ts_code,l3_code,l3_name,in_date,out_date",
            )
        yield p


def register():
    known = defaultdict(set)
    for r in table(OLD / "历版排除.csv"):
        known[r["code"]].update(r["versions"].split(";"))
    for r in table(OLD / "区间.csv"):
        known[r["code"]].add("429")
    save(
        "排除",
        (dict(code=c, versions=";".join(sorted(v))) for c, v in sorted(known.items())),
    )
    listed = listings()
    base = ARCHIVE.parent / "value-v2/evidence/raw/2026-12-29"
    rows = []
    for p in [*sorted(base.glob("sw-*.json")), *frames()]:
        d = read(p)
        if p.parent != base and d["has_more"]:
            raise ValueError(p)
        for i, r in enumerate(d["rows"], 1):
            if r["l3_code"][:6] not in FRAME:
                continue
            c = r["ts_code"]
            b = listed.get(c)
            x = dict(
                code=c,
                industry=r["l3_code"],
                sector=r["l3_name"],
                in_date=r["in_date"],
                out_date=r["out_date"],
                request=d["request_id"],
                row=i,
                file=str(p.relative_to(ROOT.parent)),
                seen=d["fetched_at"],
                **(b or {}),
            )
            cuts = [str(y) for y in YEARS[:-1] if b and visible(x, str(y) + "0630")]
            rows.append(
                dict(
                    x,
                    cuts=";".join(cuts),
                    reason="已见"
                    if c in known
                    else "缺上市"
                    if not b
                    else "无主窗"
                    if not cuts
                    else "",
                )
            )
    save("区间", rows)


def codes():
    return sorted({r["code"] for r in table(DOC / "区间.csv") if not r["reason"]})


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        register()
        print(len(codes()))
