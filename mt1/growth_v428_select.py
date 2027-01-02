"""目录只选文件，不使用可回编的EPS。每股每段选同年最近的最多三连报。"""

from collections import defaultdict
from datetime import date
import json
from .growth_v428_sources import DOC, ROOT, save, read
from .growth_v428_fetch import plan


def select():
    picked = {}
    log = []
    for k, url in plan("catalog"):
        p = ROOT / "free" / k
        meta = read(p.with_suffix(".meta"))
        if meta["rc"]:
            log.append(dict(key=k, error=meta["error"]))
            continue
        data = read(p)
        groups = defaultdict(dict)
        for i, r in enumerate(data["data"], 1):
            day = r["publishDate"][:10].replace("-", "")
            if r["orgCode"] and day[:4] in (
                "2019",
                "2020",
                "2021",
                "2022",
                "2023",
                "2024",
                "2025",
            ):
                groups[r["orgCode"], day[:4]][day] = dict(
                    ann=day,
                    id=r["infoCode"],
                    org=r["orgCode"],
                    broker=r["orgSName"],
                    catalog_row=i,
                )
        options = []
        for (org, y), docs in groups.items():
            for d in [y + "0630", y + "1231"]:
                if d > "20250630" or (k.endswith("2017") and d > "20221231"):
                    continue
                batch = [
                    docs[t]
                    for t in sorted(docs)
                    if 0 <= (date.fromisoformat(d) - date.fromisoformat(t)).days <= 180
                ]
                if len(batch) >= 2:
                    options.append((len(batch[-3:]), d, org, batch[-3:]))
        summary = dict(
            key=k,
            url=url,
            seen=meta["seen"],
            hits=data["hits"],
            rows=len(data["data"]),
            choices=len(options),
        )
        if not options:
            log.append(summary)
        else:
            n, d, org, batch = max(options)
            for r in batch:
                log.append(dict(summary, cut=d, **r))
                picked[r["id"] + ".pdf"] = (
                    "https://pdf.dfcfw.com/pdf/H3_" + r["id"] + "_1.pdf"
                )
    save("研报取样", log)
    (DOC / "补件.json").write_text(json.dumps(picked, indent=2) + "\n")
    print(len(picked))


if __name__ == "__main__":
    select()
