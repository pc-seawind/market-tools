"""增量核对：按公告关联既有注册表，只追加核查信息，不重算旧模型。"""

import gzip
import json
from decimal import Decimal
from pathlib import Path
from .research_work import lock, read
from .data import atomic_json
from .value_v213 import table
from .value_v214_annex import CONFIG, excerpts, ledger
from .value_note_source import now
from .value_range_report import csv_rows


def matched(cases, periods):
    """沿用历史原值，只引用两个时点均与明列购建一致的原分支。"""
    if not all(
        "购建" in row.get("explicit", {}) and not row["reasons"]
        for row in periods.values()
    ):
        return []
    return [
        dict(index=i, **case)
        for i, case in enumerate(cases)
        if all(
            Decimal(str(case[key])) == Decimal(periods[date]["explicit"]["购建"])
            for date, key in (("20251231", "open_project"), ("20260630", "end_project"))
        )
    ]


def review(root):
    dest = root / "supplement"
    with lock(dest, blocking=False):
        path = dest / "review.json"
        if path.exists():
            return read(path)
        folder = root / "annex"
        docs = read(folder / "documents.json")
        with gzip.open(folder / "lots-evidence.json.gz") as f:
            for lot in json.load(f).values():
                docs.update({k: z["source"] for k, z in lot["sources"].items()})
        docs.update({p.stem: read(p) for p in (root / "raw/documents").glob("*.json")})
        rows = {r["code"]: r for r in table(folder / "finance.csv")}
        names = {r["h1"]: c for c, r in rows.items()}
        items = {}
        for key, case in read(CONFIG / "actions.json").items():
            doc = docs[key]
            c = doc["code"] if "code" in doc else names[doc["source"]]
            entry = dict(case, source=key, lines=excerpts(docs, case["proof"].split()))
            if "changes" in case:
                entry.update(
                    ending=case["start"] + sum(case["changes"]),
                    direct=int(rows[c]["prior_shares"]),
                )
            if "buyback_cumulative" in case:
                first, last = case["buyback_cumulative"]
                entry["increment"] = last - first
            if c in rows:
                old = read(Path(rows[c]["prior_paper"]))["conditional_history"]
                if old:
                    periods = read(root / f"notes/results/{c}.json")["periods"]
                    entry.update(
                        reused=matched(old["cases"], periods),
                        source_paper=rows[c]["prior_paper"],
                    )
            items[c] = entry
        _, req, run = ledger(root)
        csv_rows(dest / "requests.csv", req)
        atomic_json(dest / "ledger.json", run)
        atomic_json(dest / "documents.json", docs)
        record = dict(at=now(), items=items)
        atomic_json(path, record)
        return record


if __name__ == "__main__":
    import sys

    print(review(Path(sys.argv[1]))["at"])
