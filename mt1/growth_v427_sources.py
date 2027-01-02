"""V4.27：先冻结行业区间和整股归属。名单步骤不打开财报。"""

import csv
from pathlib import Path

from .growth_v426_sources import (
    BASICS,
    DOC as OLD,
    ROOT as PRIOR,
    PREV,
    KNOWN,
    exclude,
    read,
    table,
)

DOC = OLD.parent / "growth-v427"
ROOT = PRIOR.parent / DOC.name
CUT = "20261229"
GROUP = {
    "850814": "芯片设计",
    "850815": "芯片设计",
    "850952": "汽车",
    "850951": "汽车",
    "850912": "汽车",
    "850913": "汽车",
    "850926": "汽车",
    "850853": "消费电子",
    "850854": "消费电子",
    "851024": "光通信",
    "851025": "光通信",
    "851026": "光通信",
    "851027": "芯片设计",
}
# 窄化综合通信分类，仍是行业代理。按原披露另列证据层。
NARROW = {
    "851024": "002281 300548 300570 300620 300308 300394 300502 600498 688313 000063 300710 002902",
    "851026": "603083 300504 603803 603118",
    "851027": "300183",
}


def save(name, rows):
    rows = list(rows)
    path = DOC / (name + ".csv")
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def intervals():
    listing = {}
    for key in BASICS:
        d = read(
            Path.home() / ".homespace/cache/market-tools/stock_basic" / (key + ".json")
        )
        for i, line in enumerate(d["data"]["items"], 1):
            r = dict(zip(d["data"]["fields"], line, strict=True))
            listing[r["ts_code"]] = dict(
                name=r["name"],
                list_date=r["list_date"],
                delist_date=r.get("delist_date"),
                basic=d["request_id"],
                basic_row=i,
            )
    raw = ROOT.parent / "value-v2/evidence/raw/2026-12-29"
    for p in sorted((ROOT / "frame").glob("*.json")) + sorted(raw.glob("sw-*.json")):
        d = read(p)
        for i, r in enumerate(d["rows"], 1):
            sector = r["l3_code"][:6]
            if sector not in GROUP or sector in (
                "850814",
                "850815",
                "850952",
                "850854",
                "851024",
            ):
                continue
            c = r["ts_code"]
            yield dict(
                code=c,
                industry=sector,
                group=r["l3_name"],
                in_date=r["in_date"],
                out_date=r["out_date"],
                request=d["request_id"],
                row=i,
                seen=d["fetched_at"],
                **listing.get(c, dict(list_date=None, delist_date=None)),
            )
    for d in (PREV, OLD):
        for r in table(d / "名单.csv"):
            if r["year"] == ("2013" if d == PREV else "2018"):
                if r["industry"][:6] in GROUP:
                    yield {
                        k: v[:6] if k == "industry" else v
                        for k, v in r.items()
                        if k not in ("reason", "year", "cut", "ts_code", "layer")
                    }


def roster():
    eight = read(OLD.parent / "growth-v421/输入.json")
    old = exclude() | {r["code"] for r in table(OLD / "名单.csv")}
    cached = {r["code"] for d in (PREV, KNOWN, OLD) for r in table(d / "原始版本.csv")}
    result = []
    for row in intervals():
        c, s = row["code"], row["industry"]
        why = (
            "八股"
            if c in eight
            else "综合分类非指定"
            if s in NARROW and c[:6] not in NARROW[s].split()
            else "上市日缺"
            if not row["list_date"]
            else "无历史交集"
            if max(
                row["in_date"], row["list_date"], "20130101" if c in old else "20210101"
            )
            >= min(
                row["out_date"] or "20260101",
                row["delist_date"] or "20260101",
                "20260101",
            )
            else "已见无主缓存"
            if c in old and c not in cached and s != "851024"
            else ""
        )
        role = "独立" if c not in old else "回放" if int(c[:6]) % 5 == 0 else "训练"
        result.append(dict(**row, sector=GROUP[s], role=role, reason=why))
    return result


if __name__ == "__main__":
    from collections import Counter

    rows = roster()
    save("区间", rows)
    print(Counter((r["role"], r["sector"], r["reason"]) for r in rows))
    print(
        " ".join(
            r["code"] + r.get("name", "")
            for r in rows
            if not r["reason"] and r["role"] == "独立"
        )
    )
