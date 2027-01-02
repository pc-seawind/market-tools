"""港股独立币种/财年。只接收公告明确的单季数，或有前序原值的累计量。"""

import re
from itertools import groupby
from .growth_v427_batch import apply_batch
from .growth_v427_clock import extrapolate, qend
from .growth_v427_sources import ROOT, OLD, table, save, read
from .growth_v427_dynamic import amounts, summary
from .data import atomic_json

UNITS = {"01810.HK": "CNY", "00992.HK": "USD"}


def revenue(c, i):
    y, q = divmod(i, 4)
    mi = c == "01810.HK"
    data = ROOT.parent
    if i == 8106:
        p = data / "growth-v31/hk" / ("mi26.txt" if mi else "ln26.txt")
    elif (mi and q == 3) or (not mi and q == 0):
        key = y % 100 - int(not mi)
        p = (
            data
            / ("growth-v411/hk" if key < 25 else "growth-v31/hk")
            / (("mi" if mi else "ln") + str(key) + ".txt")
        )
    else:
        p = (
            data
            / "growth-v420/r2"
            / (c[:5] + "-" + str(y + (q == 3)) + ("05", "08", "11", "02")[q] + ".txt")
        )
    for n, line in enumerate(p.read_text().splitlines(), 1):
        match = re.match(r"^Revenue\s+(\d+,\d{3}(?:\.\d+)?)\s", line.strip(), re.I)
        if match:
            return float(match[1].replace(",", "")) / 100, n
    raise ValueError(p)


def inputs(c):
    for r in table(OLD.parent / "growth-v420/r2/港股季度.csv"):
        if r["code"] != c:
            continue
        i = int(r["i"])
        s, n = revenue(c, i)
        yield dict(
            id=r["ann"],
            day=r["ann"],
            i=i,
            unit=UNITS[c],
            url=r["url"],
            lines=r["lines"],
            revenue_line=n,
            s=s,
            op=float(r["op"]) / 1e8,
            cfo=float(r["raw_cfo"]) / 1e8,
            buy=float(r["raw_capex"]) / 1e8,
            basis="Q" if c == "01810.HK" else "YTD",
            change=r["break_before"],
        )


def hk_quarter(events, c, q):
    row = events[q]
    x = {k: row[k] for k in ("s", "op", "cfo", "buy")}
    if row["basis"] == "YTD" and q % 4 != int(c == "00992.HK"):
        if q - 1 not in events or events[q - 1]["basis"] != "YTD":
            return None
        for k in ("cfo", "buy"):
            x[k] -= events[q - 1][k]
    x.update(net=x["cfo"] - x["buy"], refs=row["id"])
    return x


def advance_hk(book, c, row):
    advance_day(book, c, [row])


def advance_day(book, c, rows):
    day = rows[0]["day"]
    for row in rows:
        if (
            row["unit"] != UNITS[c]
            or row["basis"] not in ("Q", "YTD")
            or day < qend(row["i"])
        ):
            raise ValueError("币种、期间或现金累计口径不符")
    if len({r["i"] for r in rows}) != len(rows):
        raise ValueError("同日同季须先合并为一份有效口径")
    rows = sorted(rows, key=lambda r: r["i"])
    book["events"].extend(rows)
    e = {v["i"]: v for v in book["events"]}
    obs = {i: hk_quarter(e, c, i) for i in e}
    i = max(e)
    x = obs[i]
    off = int(c == "00992.HK")
    base = (i - off) // 4 * 4 + off
    rolling = {}
    if x and obs.get(i - 4) and all(obs.get(t) for t in range(base, i + 1)):
        path = extrapolate(obs, i, base + 15)
        if base + 15 in path:
            current = [
                amounts(obs[t] if t <= i else path[t]) for t in range(base, base + 16)
            ]
            rolling = dict(
                rolling=summary(current),
                yoy=x["s"] / obs[i - 4]["s"] - 1,
                margin=x["op"] / x["s"],
            )
            book["fixed"].setdefault(
                str(base),
                dict(base=base, path=current, known=list(range(i - base + 1))),
            )
    due = set()
    for row in rows:
        q = row["i"]
        data = dict(
            code=c,
            **row,
            fq=(q - off) % 4 + 1,
            fy_end=qend((q - off) // 4 * 4 + off + 3),
            end=qend(base + 15),
        )
        if obs[q]:
            data.update(q_cfo=obs[q]["cfo"], q_net=obs[q]["net"], **rolling)
        else:
            data.update(status="缺累计前序")
        book["rows"].append(data)
        due.add(q)
        if q + 1 in e and (q + 1) % 4 != off and e[q + 1]["basis"] == "YTD":
            due.add(q + 1)
    for b, f in book["fixed"].items():
        t = int(b)
        actual = {q - t: amounts(obs[q]) for q in due if t <= q < t + 16 and obs[q]}
        if not actual:
            continue
        changes = apply_batch(f["path"], f["known"], actual)
        surprises = [
            dict(period=qend(t + j), expected=before, observed=value, delta=delta)
            for j, _, before, value, delta in changes
        ]
        book["versions"].append(
            dict(
                code=c,
                day=day,
                end=qend(t + 15),
                surprise=surprises,
                path=f["path"].copy(),
                **summary(f["path"]),
            )
        )


def append_hk(c, batch, initial=False):
    p = ROOT / ("journals" if initial else "live") / (c + ".json")
    base = ROOT / "journals" / p.name
    book = (
        read(p)
        if p.exists()
        else dict(events=[], fixed={}, versions=[], rows=[])
        if initial
        else read(base)
    )
    new = 0
    seen = {r["id"] for r in book["events"]}
    for day, items in groupby(batch, key=lambda r: r["day"]):
        rows = []
        for r in items:
            if r["id"] not in seen:
                rows.append(r)
                seen.add(r["id"])
        if not rows:
            continue
        if book["events"] and book["events"][-1]["day"] >= day:
            raise ValueError("同日须一次提交，迟到件使用实际到达日")
        advance_day(book, c, rows)
        new += len(rows)
        atomic_json(p, book)
    print(c, p, new)
    return book


if __name__ == "__main__":
    books = [append_hk(c, inputs(c), True) for c in UNITS]
    save("港股原钟", [r for v in books for r in v["rows"]])
    save("港股路径", [r for v in books for r in v["versions"]])
