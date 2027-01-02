"""429 身份登记：不接触新公司经营和行情。"""

import csv
from collections import defaultdict
from pathlib import Path

from .growth_v428_sources import (
    BASICS,
    DOC as PRE,
    ROOT as PRIOR,
    CUT as CUT,
    read,
    table,
)
from .growth_v427_clock import visible

DOC = PRE.parent / "growth-v429"
ROOT = PRIOR.parent / DOC.name
FRAME = "850812 850832 850861 850702 850841 857371 857372 857373".split()


def save(name, rows):
    rows = list(rows)
    p = DOC / (name + ".csv")
    with p.with_suffix(".tmp").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)
    p.with_suffix(".tmp").replace(p)


def previously():
    known = defaultdict(set)
    for v, names in enumerate(
        ["候选 版本原值 行业区间", *["名单 原始版本"] * 3, "区间 原行", "区间 原行"],
        423,
    ):
        for name in names.split():
            for r in table(PRE.parent / f"growth-v{v}/{name}.csv"):
                known[r.get("code") or r["ts_code"]].add(str(v))
    for c in read(PRE.parent / "growth-v421/输入.json"):
        known[c].add("八股")
    return known


def listings():
    listed = {}
    for key in BASICS:
        d = read(
            Path.home() / ".homespace/cache/market-tools/stock_basic" / (key + ".json")
        )
        for n, line in enumerate(d["data"]["items"], 1):
            r = dict(zip(d["data"]["fields"], line, strict=True))
            listed[r["ts_code"]] = dict(
                name=r["name"],
                list_date=r["list_date"],
                delist_date=r.get("delist_date"),
                control=r.get("act_name"),
                basic=d["request_id"],
                basic_row=n,
            )
    return listed


def roster(known):
    listed = listings()
    base = PRIOR.parent / "value-v2/evidence/raw/2026-12-29"
    for p in [
        *sorted(base.glob("sw-*.json")),
        *(ROOT / "frame" / (x + ".json") for x in FRAME),
    ]:
        d = read(p)
        for n, r in enumerate(d["rows"], 1):
            s, c = r["l3_code"][:6], r["ts_code"]
            if s not in FRAME:
                continue
            b = listed.get(c, {})
            x = dict(
                code=c,
                industry=s,
                group=r["l3_name"],
                sector=r["l3_name"],
                in_date=r["in_date"],
                out_date=r["out_date"],
                role="429独立",
                request=d["request_id"],
                row=n,
                seen=d["fetched_at"],
                **b,
            )
            cuts = [
                str(y) + "0630"
                for y in (2021, 2022)
                if b and visible(x, str(y) + "0630")
            ]
            yield dict(
                x,
                prior=";".join(sorted(known.get(c, ()))),
                cuts=";".join(cuts),
                reason="已见"
                if c in known
                else "缺上市"
                if not b
                else "无主窗"
                if not cuts
                else "",
            )


if __name__ == "__main__":
    known = previously()
    save(
        "历版排除",
        (dict(code=c, versions=";".join(sorted(v))) for c, v in sorted(known.items())),
    )
    save("区间", roster(known))
