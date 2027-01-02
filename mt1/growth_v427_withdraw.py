"""仅开发期：重组年已结束、但交割尚不可见时，补建可训练的临时标签。"""

from collections import defaultdict
from .growth_v427_clock import events27, ingest, qi, period, signals
from .growth_v427_panel import jobs
from .growth_v427_sources import DOC, table, save


def recover(job, meta, r, day):
    # 在锁参日前截断原行；起点差分仍只读到当时。
    batches = events27(job["rows"], day)
    start = {}
    first = {}
    for d, rows in sorted(batches.items()):
        if d <= meta["cut"]:
            ingest(start, rows, d)
        if d < day:
            ingest(first, rows, d, True)
    q = qi(meta["origin"])
    begin, end = qi(r["start"]), qi(r["end"])
    hist = {j: period(start, j) for j in range(q - 4, q + 1)}
    needed = sorted(
        set(range(begin, end + 1)) | {j - 4 for j in range(begin, end + 1) if j - 4 > q}
    )
    obs = {j: period(first, j) for j in needed}
    y = signals(hist, q, begin, int(r["h"]), obs)
    if y:
        return dict(
            **y,
            maturity=max(obs[j]["at"] for j in needed),
            actual_refs=";".join(obs[j]["refs"] for j in needed),
        )


def main():
    x = {r["id"]: r for r in table(DOC / "可见.csv") if r["role"] == "训练"}
    candidates = defaultdict(list)
    for r in table(DOC / "实绩季.csv"):
        if r["status"] == "重组删失" and r["id"] in x:
            candidates[r["code"]].append(r)
    result = []
    for c, job in jobs():
        for r in candidates[c]:
            a = x[r["id"]]
            public = min(
                e["public_by"]
                for e in job["changes"]
                if int(a["origin"][:4]) - 1 <= int(e["year"]) <= int(r["end"][:4])
            )
            for y in range(2021, 2026):
                day = str(y) + "0101"
                if r["end"] < day < public:
                    label = recover(job, a, r, day)
                    result.append(
                        dict(
                            id=r["id"],
                            h=r["h"],
                            day=day,
                            withdraw=public,
                            status="成熟" if label else "当时未齐",
                            **(label or {}),
                        )
                    )
    save("训练撤回", result)


if __name__ == "__main__":
    main()


def as_of(rows, day, h):
    restored = {
        r["id"]: r
        for r in table(DOC / "训练撤回.csv")
        if r["day"] == day and r["h"] == str(h) and r["status"] == "成熟"
    }
    if not restored:
        return rows, set()
    changed = set()
    inputs = []
    for r in rows:
        if r["id"] in restored and r["h"] == str(h):
            changed.add(r["sector"])
            r = r | restored[r["id"]]
        inputs.append(r)
    return inputs, changed
