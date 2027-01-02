"""428 先以旧身份和行业区间封组，不读新报表。"""

import csv
from pathlib import Path
from .growth_v427_sources import (
    BASICS,
    CUT as CUT,
    DOC as R2,
    ROOT as LAST,
    OLD,
    read,
    table,
    exclude,
)

DOC = R2.parent / "growth-v428"
ROOT = LAST.parent / DOC.name
NEW = {
    "850831": "面板",
    "850813": "半导体材料",
    "850816": "晶圆制造",
    "850817": "封测",
    "850818": "半导体设备",
}
DONORS = {"000063.SZ", "002241.SZ", "600104.SH", "601231.SH"}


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


def roster():
    old = list(table(R2 / "区间.csv"))
    known = exclude() | {r["code"] for r in old}
    for name in ["名单", "原始版本"]:
        known.update(r["code"] for r in table(OLD / (name + ".csv")))
    for x in old:
        if not x["reason"]:
            yield dict(
                x,
                role="外链"
                if x["code"] in DONORS
                else "427留出"
                if x["role"] == "独立"
                else x["role"],
            )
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
                basic=d["request_id"],
                basic_row=n,
            )
    for p in sorted(
        (LAST.parent / "value-v2/evidence/raw/2026-12-29").glob("sw-*.json")
    ):
        d = read(p)
        for n, r in enumerate(d["rows"], 1):
            s = r["l3_code"][:6]
            if s not in NEW:
                continue
            c = r["ts_code"]
            b = listed.get(c, {})
            reason = (
                "已见"
                if c in known
                else "缺上市"
                if not b.get("list_date")
                else "非主窗"
                if not any(
                    max(b["list_date"], r["in_date"])
                    <= t
                    < min(b["delist_date"] or "9999", r["out_date"] or "9999")
                    for t in ("20210630", "20220630")
                )
                else ""
            )
            yield dict(
                code=c,
                industry=s,
                group=r["l3_name"],
                sector=NEW[s],
                in_date=r["in_date"],
                out_date=r["out_date"],
                request=d["request_id"],
                row=n,
                seen=d["fetched_at"],
                role="新链",
                reason=reason,
                **b,
            )


if __name__ == "__main__":
    from collections import Counter

    rows = list(roster())
    save("区间", rows)
    print(Counter((r["role"], r["sector"], r["reason"]) for r in rows))
