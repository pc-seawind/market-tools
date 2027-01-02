"""每股一个披露游标。固定桥年路径前向更新，滚动为另一条路径。无网络、无模型重训练。"""

from collections import defaultdict
from itertools import groupby
import json
import sys

from .data import atomic_json
from .growth_v427_batch import apply_batch
from .growth_v425_sources import lock
from .growth_v427_clock import events27, ingest, qi, qend, period, extrapolate, crossing
from .growth_v427_sources import ROOT, DOC, read, save, table, CUT, OLD, PREV
from .growth_v427_panel import jobs

KEYS = ("s", "op", "net")
METHODS = ("季节", "冻结", "仅替换", "动态")


def amounts(x):
    return [x[k] for k in KEYS]


def totals(path):
    return [sum(row[j] for row in path) for j in range(3)]


def summary(path):
    if len(path) != 16 or any(x is None for x in path):
        return dict(status="缺路径")
    bridge = totals(path[:4])[0]
    s, op, _ = totals(path[-4:])
    cash = totals(path[4:])[2]
    if min(s, bridge) <= 0:
        return dict(status="收入路径非正")
    g = (s / bridge) ** (1 / 3) - 1
    return dict(
        status="有效",
        bridge=bridge,
        sales=s,
        profit=op,
        cash3=cash,
        g3=g,
        decision=int(g >= 0.15 and cash > 0),
    )


def seed(state, day, q, season=False):
    base = int(day[:4]) * 4
    hist = {i: period(state, i) for i in range(q - 5, q + 1)}
    if not hist[q]:
        return []
    projected = extrapolate(hist, q, base + 15, season)
    path = []
    for t in range(base, base + 16):
        v = period(state, t) if t <= q else projected.get(t)
        if not v:
            return []
        path.append(amounts(v))
    return path


def update(book, state, affected):
    base = int(book["start"][:4]) * 4
    obs = {}
    refs = {}
    for q in sorted({q for i in affected for q in (i, i + 1) if base <= q < base + 16}):
        i = q - base
        actual = period(state, q)
        if not actual:
            if i in book["known"]:
                book["inactive"] = "修订后缺版"
                return []
            continue
        obs[i] = amounts(actual)
        refs[i] = actual["refs"]
    changes = apply_batch(book["动态"], book["known"], obs)
    diff = []
    for i, revision, before, actual, delta in changes:
        book["仅替换"][i] = actual
        diff.append(
            dict(
                q=qend(base + i),
                revision=revision,
                pred=before,
                obs=actual,
                innovation=delta,
                refs=refs[i],
            )
        )
    return diff


def advance(c, ledger, day, batch, start, changes, delist):
    state = {int(k): v for k, v in ledger["state"].items()}
    affected = ingest(state, batch, day)
    ledger.update(state=state, cursor=day)
    latest = max((q for q in state if period(state, q)), default=-1)
    versions = ledger["versions"]
    if start:
        path = seed(state, day, latest) if latest >= 0 else []
        if not path:
            versions.append(
                dict(id=c + ":" + day, day=day, status="缺初始四季", method="未启动")
            )
        else:
            ledger["books"].append(
                dict(
                    start=day,
                    known=list(range(latest - int(day[:4]) * 4 + 1)),
                    季节=seed(state, day, latest, True),
                    冻结=path,
                    仅替换=path.copy(),
                    动态=path.copy(),
                )
            )
    for book in ledger["books"]:
        if book.get("inactive"):
            continue
        y = int(book["start"][:4])
        base = y * 4
        end = base + 15
        row = dict(
            id=c + ":" + book["start"],
            day=day,
            end=qend(end),
            left=max(0, end - qi(day)),
            source=";".join(str(r["ref"]) for r in batch),
        )
        if delist and delist <= min(day, qend(end)):
            book["inactive"] = "退市"
        elif crossing(changes, y - 2, y + 3, day):
            book["inactive"] = "跨重组"
        diff = (
            []
            if day == book["start"] or book.get("inactive")
            else update(book, state, affected)
        )
        why = (
            "初始"
            if day == book["start"]
            else "修订"
            if any(e["revision"] for e in diff)
            else "新报"
            if diff
            else "无窗内变动"
        )
        if book.get("inactive"):
            versions.append(dict(row, method="失效", status=book["inactive"]))
            continue
        for k in METHODS:
            path = book[k]
            versions.append(
                dict(
                    row,
                    method=k,
                    reason=why,
                    path=json.dumps(path, separators=(",", ":")),
                    surprise=json.dumps(diff, separators=(",", ":"))
                    if k == "动态"
                    else "",
                    **summary(path),
                )
            )
        if len(book["known"]) == 16:
            book["inactive"] = "全部披露"
    if batch and latest >= 0 and ledger["books"] and not (delist and delist <= day):
        path = seed(state, day, latest)
        info = summary(path)
        if crossing(changes, (latest - 5) // 4, latest // 4, day):
            info = dict(status="跨重组")
        ledger["rolling"].append(
            dict(
                code=c,
                day=day,
                origin=qend(latest),
                end=str(int(day[:4]) + 3) + "1231",
                path=json.dumps(path, separators=(",", ":")),
                **info,
            )
        )


def process(path, c, batches, starts, changes, delist):
    ledger = (
        read(path)
        if path.exists()
        else dict(cursor="", state={}, books=[], versions=[], rolling=[])
    )
    new = 0
    for day in sorted(set(starts) | set(batches)):
        if day <= ledger["cursor"]:
            continue
        advance(c, ledger, day, batches.get(day, []), day in starts, changes, delist)
        new += 1
    if new:
        atomic_json(path, ledger)
    return ledger, new


def evaluate(ledger, first):
    for row in ledger["versions"]:
        r = row.copy()
        if r["method"] in METHODS:
            end = qi(r["end"])
            start = max(end - 11, qi(r["day"]) + 1)
            actual = [period(first, i) for i in range(start, end + 1)]
            r["remain"] = len(actual)
            r["outcome"] = (
                "已无完整季"
                if not actual
                else "未到期"
                if r["end"] > CUT
                else "缺版"
                if not all(actual)
                else "到期"
            )
            if actual and all(actual):
                path = json.loads(r["path"])
                for k, v, a in zip(
                    KEYS,
                    totals(path[-len(actual) :]),
                    totals([amounts(x) for x in actual]),
                ):
                    r["remain_" + k] = v
                    r["actual_" + k] = a
        yield r


def load_a(c):
    rows = []
    for typ in ("1", "4"):
        for api in ("income", "cashflow", "balancesheet"):
            page = PREV.name + "/source/" + c + "-" + typ + "-" + api + ".json"
            d = read(ROOT.parent / page)
            for i, r in enumerate(d["rows"], 1):
                clock = (
                    max(r["ann_date"], r["f_ann_date"] or "") if r["ann_date"] else ""
                )
                rows.append(
                    dict(
                        r,
                        clock=clock,
                        ref=page + ":" + str(i),
                        request=d["request_id"],
                        unit="CNY元",
                    )
                )
    return rows


def initial():
    starts = defaultdict(list)
    for r in table(DOC / "实绩年.csv"):
        starts[r["code"]].append(r["id"].split(":")[1])
    live = {r["code"] for r in table(OLD / "八股.csv") if not r["code"].endswith(".HK")}
    versions = []
    rolling = []
    live_versions = []
    originals = []
    count = 0

    def consume(c, rows, changes, delist, origins, current):
        nonlocal count
        batches = events27(rows, CUT)
        ledger, added = process(
            ROOT / ("journals" if current else "journals-r2") / (c + ".json"),
            c,
            batches,
            origins,
            changes,
            delist,
        )
        count += added
        if current:
            live_versions.extend(ledger["versions"])
        else:
            first = {}
            for d in sorted(batches):
                ingest(first, batches[d], d, True)
            versions.extend(evaluate(ledger, first))
        rolling.extend(r for r in ledger["rolling"] if current or r["day"] < "20260101")

    for c, job in jobs():
        if job["intervals"][0]["role"] != "训练":
            consume(
                c,
                job["rows"],
                job["changes"],
                job["intervals"][0]["delist_date"],
                starts[c],
                False,
            )
    for c in sorted(live):
        rows = load_a(c)
        originals.extend(rows)
        consume(c, rows, [], "", ["20260630"], True)
    save("动态", versions)
    save("换终点", rolling)
    save("六股续读", live_versions)
    save("六股原行", originals)
    print("增量时点", count, "固定", len(versions), "滚动", len(rolling))


def resume(path):
    """只接受显式新增事件。旧业务日志作为起点，后续独立续读，不覆盖冻结表。"""
    c = path.stem
    allowed = {r["code"] for r in table(OLD / "八股.csv")}
    if c not in allowed:
        raise ValueError("续读限八股")
    raw = read(path)
    if c.endswith(".HK"):
        from .growth_v427_hk import append_hk

        return append_hk(c, raw)
    p = ROOT / "live" / (c + ".json")
    if not p.exists():
        atomic_json(p, read(ROOT / "journals" / (c + ".json")))
    ledger = read(p)
    new = 0
    seen = set(ledger.get("received", []))
    for day, items in groupby(raw, key=lambda r: r["day"]):
        batch = []
        for item in items:
            if item["id"] not in seen:
                batch.append(item)
                seen.add(item["id"])
        if not batch:
            continue
        rows = [r for item in batch for r in item["rows"]]
        if (
            day <= ledger["cursor"]
            or any(not (b["rows"] or b.get("changes")) for b in batch)
            or any(
                r["ts_code"] != c
                or r["clock"] != day
                or not r["ann_date"]
                or max(r["end_date"], r["ann_date"], r["f_ann_date"] or "") > day
                or r["end_date"][4:] not in ("0331", "0630", "0930", "1231")
                or r["report_type"] not in ("1", "4")
                for r in rows
            )
        ):
            raise ValueError("按实际可见日合并同日事件；迟到件用实际到达日")
        ledger.setdefault("changes", []).extend(
            ch for b in batch for ch in b.get("changes", [])
        )
        advance(c, ledger, day, rows, False, ledger["changes"], "")
        ledger.setdefault("received", []).extend(b["id"] for b in batch)
        ledger.setdefault("events", []).extend(batch)
        atomic_json(p, ledger)
        new += 1
    print(c, p, new, ledger["cursor"])


if __name__ == "__main__":
    from pathlib import Path

    with lock(ROOT / "journals", blocking=False):
        if len(sys.argv) > 1:
            resume(Path(sys.argv[1]))
        else:
            initial()
