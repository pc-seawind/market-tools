"""单股增量，按427纯函数同包派发。旧留出直接取R2路径，不重跑旧批。"""

import json
from datetime import date, timedelta

if __package__:
    from .growth_v427_clock import (
        calculate as panel27,
        events27,
        ingest,
        period,
        qi,
        qend,
        features,
        outcome27,
    )
    from .growth_v427_dynamic import amounts, totals, advance
else:
    panel27 = calculate  # noqa: F821 - 包前缀是未修改的427 worker

KEYS = ("s", "op", "net")
METHODS = ("季节", "冻结", "仅替换", "动态")


def horizons(end):
    d = date.fromisoformat(end)
    return {
        "18月": str(d.year - 1) + "0630",
        "365日": (d - timedelta(days=365)).strftime("%Y%m%d"),
        "180日": (d - timedelta(days=180)).strftime("%Y%m%d"),
    }


def contract(rows):
    byday = {}
    for r in rows:
        if r.get("contract_liab") not in ("", None):
            byday.setdefault(r["clock"], {})[float(r["contract_liab"])] = r["ref"]
    if byday:
        last = max(byday)
        if len(byday[last]) == 1:
            v, ref = next(iter(byday[last].items()))
            return v / 1e8, ref
    return None, None


def snapshot(batches, day):
    state = {}
    for d in sorted(batches):
        if d > day:
            break
        ingest(state, batches[d], d)
    q = max((i for i in state if period(state, i)), default=-1)
    if q < 0:
        return {}
    hist = {j: period(state, j) for j in range(q - 5, q + 1)}
    x = hist[q]
    f = features(hist, q)
    if not f:
        return {}
    debt, ref = contract(
        r for d in batches if d <= day for r in batches[d] if qi(r["end_date"]) == q
    )
    prior = hist[q - 4]["buy"]
    return dict(
        q=qend(q),
        at=x["at"],
        refs=f["refs"],
        g=f["g"],
        margin=f["op"],
        dm=f["dop"],
        cf=f["net"],
        dc=f["dnet"],
        inv=f["inv"],
        ar=f["ar"],
        receipt=f["receipt"],
        liability=debt / x["s"] if debt is not None else None,
        contract_ref=ref,
        cap_g=x["buy"] / prior - 1 if prior > 0 else None,
    )


def targets(row, first, day, last, paths):
    for tag, stop in [("q", qi(day) + 1), ("rest", last)]:
        start = qi(day) + 1
        row[tag + "_end"] = qend(stop)
        true = [period(first, t) for t in range(start, stop + 1)]
        if all(true):
            row[tag + "_clock"] = max(t["at"] for t in true)
            row[tag + "_refs"] = ";".join(t["refs"] for t in true)
            for k, v in zip(KEYS, totals([amounts(t) for t in true])):
                row[tag + "_" + k] = v
        for m, r in paths.items():
            p = json.loads(r["path"])[start - last - 1 :]
            for k, v in zip(KEYS, totals(p[: stop - start + 1])):
                row[m + "_" + tag + "_" + k] = v


def calculate(item):
    c = item["code"]
    freeze = item["freeze"]
    batches = events27(item["rows"], freeze)
    role = item["intervals"][0]["role"]
    if role == "外链":
        days = sorted(
            {
                d
                for y in range(2013, 2026)
                for d in horizons(str(y + 3) + "1231").values()
                if d <= freeze
            }
        )
        return dict(
            code=c, donors=[dict(code=c, day=d, **snapshot(batches, d)) for d in days]
        )
    first = {}
    for d in sorted(batches):
        ingest(first, batches[d], d, True)
    if "starts" in item:
        starts = item["starts"]
    else:
        panel = panel27(item)["panel"]
        starts = [r for r in panel if r["annual"]]
    ok = {x["cut"] for x in starts if x.get("scale")}
    if "versions" in item:
        versions = item["versions"]
    else:
        ledger = dict(state={}, books=[], versions=[], rolling=[])
        for d in sorted(set(batches) | ok):
            advance(
                c,
                ledger,
                d,
                batches[d],
                d in ok,
                item["changes"],
                item["intervals"][0]["delist_date"],
            )
        versions = ledger["versions"]
    records = []
    audit = []
    for x in starts:
        y = int(x["cut"][:4])
        base = dict(
            id=x["id"],
            code=c,
            role=role,
            origin=x["cut"],
            sector=x.get("sector"),
            short=x.get("short"),
            scale=x.get("scale"),
            start_refs=x.get("year_refs"),
            name=x.get("name"),
        )
        if x["cut"] not in ok:
            audit.append(dict(base, status=x.get("problem") or x["year_problem"]))
            continue
        actual = outcome27(first, [], x, freeze)
        stop = min(
            (
                ch["public_by"]
                for ch in item["changes"]
                if y - 1 <= int(ch["year"]) <= y + 3
            ),
            default=None,
        )
        base.update(actual, withdraw=stop)
        if stop and stop <= freeze and actual["status"] != "未成熟":
            base["status"] = "重组删失"
        audit.append(base)
        for horizon, day in horizons(actual["end"]).items():
            row = dict(base, horizon=horizon, day=day)
            records.append(row)
            if day > freeze:
                row["problem"] = "未到截点"
                continue
            paths = {}
            for r in versions:
                if r["id"] == x["id"] and r["day"] <= day:
                    if r["method"] in METHODS:
                        paths[r["method"]] = r
                    else:
                        row["problem"] = r["status"]
            if "problem" in row or not paths:
                row.setdefault("problem", "未启动")
                continue
            row.update(snapshot(batches, day))
            row.update(
                version=paths["动态"]["day"], problem="", path=paths["动态"]["path"]
            )
            for m, r in paths.items():
                row[m] = r.get("decision")
            dyn = paths["动态"]
            if dyn.get("decision") is None:
                row["problem"] = dyn["status"]
            else:
                row.update(dyn_g=dyn["g3"], dyn_cash=dyn["cash3"] / x["scale"])
            targets(row, first, day, y * 4 + 15, paths)
    return dict(code=c, obs=records, audit=audit)
