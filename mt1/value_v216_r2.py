"""#3595 R2：只读 R1 成果和原窗，不创建新的模型或观察。"""

from collections import Counter, defaultdict
from pathlib import Path
import sys

from . import value_v216_cycle, value_v216_r2_delta as delta
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_range_report import csv_rows
from .value_v213 import table
from .value_v214_projection import archived
from .value_v216 import dispatch

VERSION = "mt1.v2.16.1"


def jobs(folder, windows, paths):
    registry = archived(folder, "context")
    grouped = defaultdict(list)
    for r in windows:
        grouped[r["key"]].append(r)
    by_slot = defaultdict(list)
    for label, rows in paths.items():
        for i, r in enumerate(rows, 2):
            by_slot[r.get("key", r["code"]), r["slot"]].append(
                dict(r, table=label, r1_row=i)
            )
    for key, group in grouped.items():
        v = registry[key]
        saved = read(Path(v["source"]))
        source = None
        for row in group:
            slot = row["slot"]
            period = slot[:2] if slot[:2] in saved["windows"] else "上市以来"
            w = saved["windows"][period][slot[2:]]
            short = row["status"] == "上市不足"
            rows = by_slot[key, slot]
            job = dict(
                key=key,
                slot=slot,
                rows=rows,
                shares=v["shares"],
                short=short,
                scope=period + slot[2:] + ("区间参考" if short else ""),
                source=v["source"],
                input=v["input"],
                capital=w["capital"],
                base=w["sides"]["基"],
                joint=w["tests"]["联合"],
            )
            if any(r["scenario"] for r in rows):
                if source is None:
                    f = read(Path(v["input"]))["facts"]
                    source = delta.margin_source(
                        f, f["a"] if "a" in f else saved["assumptions"]
                    )
                flows = job["base"]["flows"]
                job.update(
                    origin=dict(source, span=[flows[0]["year"], None]),
                    last=flows[-1],
                    tests={
                        r["stress"]: w["tests"][r["stress"]]
                        for r in rows
                        if r["scenario"]
                    },
                )
            yield key + "-" + slot, job


def counts(rows):
    return dict(
        status=Counter(x["status"] for x in rows),
        covers=sum(x["covers"] == "True" for x in rows),
        flips=sum(x["flip"] == "True" for x in rows),
        reversed=Counter(x["reverse"] for x in rows if x["reverse"]),
    )


def collect(dest, results, windows, paths):
    changes = []
    before = {k: counts(v) for k, v in paths.items()}
    for i, r in enumerate(windows, 2):
        k = r["key"] + "-" + r["slot"]
        item = results[k]
        del r["equity"]
        r.update(item["window"], r1_row=i)
        for out in item["paths"]:
            name, number = out.pop("table"), out["r1_row"]
            rows = paths[name]
            if out["resolution"] in ("同向只计一次", "反向替换"):
                diff = dict(
                    out,
                    table=name,
                    key=r["key"],
                    host=item["host"],
                    computed_at=item["computed_at"],
                )
                for field in (
                    "status",
                    "change",
                    "value",
                    "covers",
                    "flip",
                    "terminal_pv",
                    "ev",
                    "headroom",
                    "check",
                ):
                    diff["r1_" + field] = rows[number - 2][field]
                changes.append(diff)
            rows[number - 2] = out
    csv_rows(dest / "windows.csv", windows)
    csv_rows(dest / "changes.csv", changes)
    summary = {}
    for name, rows in paths.items():
        path = dest / (name + ".csv")
        csv_rows(path, rows)
        summary[name] = dict(
            before=before[name],
            after=counts(table(path)),
            routing=Counter(r["resolution"] for r in rows),
        )
    return summary


def run(root):
    if root.name != "value-82e7-r2":
        raise ValueError("须用独立 R2 目录")
    folder = root.parent / "value-82e7/annex"
    dest = root / "annex"
    with lock(dest, blocking=False):
        record = dest / "revision.json"
        if record.exists():
            return read(record)
        start = now()
        windows = table(folder / "windows.csv")
        paths = {s: table(folder / (s + ".csv")) for s in ("cycle", "low")}
        results = dispatch(
            root,
            "delta",
            value_v216_cycle,
            jobs(folder, windows, paths),
            layers=(delta,),
            version=VERSION,
        )
        summary = collect(dest, results, windows, paths)
        info = dict(
            version=VERSION,
            parent=str(folder),
            start=start,
            finished=now(),
            requests=0,
            models=0,
            windows=len(windows),
            **summary,
        )
        atomic_json(record, info)
        return info


if __name__ == "__main__":
    from .value_v216_forward import publish

    root = Path(sys.argv[1])
    result = run(root)
    print(publish(root, sys.argv[2], revision=True) if len(sys.argv) > 2 else result)
