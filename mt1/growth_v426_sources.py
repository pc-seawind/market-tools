"""V4.26。名单只读行业区间和旧版公司键，采集与名单分开。"""

import csv
from collections import Counter
from pathlib import Path

from .growth_v423_sources import calendar, member
from .growth_v425_sources import DOC as KNOWN, ROOT as ARCH, OLD, PREV, table, read

DOC = KNOWN.parent / "growth-v426"
ROOT = ARCH.parent / DOC.name
SECTORS = ("850854", "851024", "850815", "850823")
BASICS = ("49826eb8b84d85d4a94c11b9fa01dced", "e7b8becd94a24e816e6d21be4e79cc53")
VERSION = "mt1.v4.26.0"


def save(name, rows):
    rows = list(rows)
    target = DOC / (name + ".csv")
    tmp = target.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(target)


def exclude():
    files = [
        OLD / "候选.csv",
        OLD / "版本原值.csv",
        PREV / "名单.csv",
        PREV / "原始版本.csv",
        KNOWN / "名单.csv",
        KNOWN / "原始版本.csv",
    ]
    return {r["code"] for f in files for r in table(f)} | set(
        read(OLD.parent / "growth-v421/输入.json")
    )


def roster():
    used = exclude()
    active = {r["code"] for r in table(PREV / "名单.csv") if not r["reason"]}
    sampled = {
        r["code"]
        for f in [
            OLD / "候选.csv",
            PREV / "原始版本.csv",
            KNOWN / "名单.csv",
            KNOWN / "原始版本.csv",
        ]
        for r in table(f)
    }
    print("旧合格、剩余", len(active), sorted(active - sampled))
    listings = {}
    for key in BASICS:
        data = read(
            Path.home() / ".homespace/cache/market-tools/stock_basic" / (key + ".json")
        )
        for i, line in enumerate(data["data"]["items"], 1):
            r = dict(zip(data["data"]["fields"], line, strict=True))
            listings[r["ts_code"]] = dict(
                name=r["name"],
                list_date=r["list_date"],
                delist_date=r.get("delist_date"),
                basic=data["request_id"],
                basic_row=i,
            )
    raw = ARCH.parent / "value-v2/evidence/raw/2026-12-29"
    for p in [
        *sorted(raw.glob("sw-*.json")),
        *(ROOT / "frame" / (s + ".json") for s in SECTORS),
    ]:
        data = read(p)
        for i, r in enumerate(data["rows"], 1):
            sector = r["l3_code"][:6]
            if sector not in SECTORS:
                continue
            c = r["ts_code"]
            m = dict(
                code=c,
                industry=sector,
                group=r["l3_name"],
                in_date=r["in_date"],
                out_date=r["out_date"],
                request=data["request_id"],
                row=i,
                seen=data["fetched_at"],
                **listings.get(c, dict(list_date=None, delist_date=None)),
            )
            for y in range(2018, 2022):
                cut = calendar(y)
                reason = (
                    "已见"
                    if c in used
                    else "上市日缺"
                    if not m["list_date"]
                    else "未上市"
                    if m["list_date"] > cut
                    else "已退市"
                    if m["delist_date"] and m["delist_date"] <= cut
                    else "区间外"
                    if not member(m, cut)
                    else ""
                )
                yield dict(**m, year=y, cut=cut, reason=reason)


def freeze():
    rows = list(roster())
    save("名单", rows)
    live = [r for r in rows if not r["reason"]]
    print(
        Counter(r["year"] for r in live),
        len({r["code"] for r in live}),
        Counter(r["group"] for r in live if r["year"] == 2021),
    )
    print(Counter(r["reason"] for r in rows))
    print(
        [k for k, n in Counter((r["code"], r["year"]) for r in live).items() if n > 1]
    )
    print(" ".join(sorted({r["code"][:6] + r["name"] for r in live})))
