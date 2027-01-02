"""港股独立币种/财年。只接收公告明确的单季数，或有前序原值的累计量。"""

import re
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
    if (
        row["unit"] != UNITS[c]
        or row["basis"] not in ("Q", "YTD")
        or row["day"] < qend(row["i"])
    ):
        raise ValueError("币种、期间或现金累计口径不符")
    book["events"].append(row)
    e = {v["i"]: v for v in book["events"]}
    obs = {i: hk_quarter(e, c, i) for i in e}
    i = max(e)
    x = obs[i]
    off = int(c == "00992.HK")
    base = ((i - off) // 4) * 4 + off
    data = dict(
        code=c,
        **row,
        fq=(row["i"] - off) % 4 + 1,
        fy_end=qend((row["i"] - off) // 4 * 4 + off + 3),
        end=qend(base + 15),
    )
    if not x or not obs[row["i"]]:
        data.update(status="缺累计前序")
    else:
        data.update(q_cfo=obs[row["i"]]["cfo"], q_net=obs[row["i"]]["net"])
        path = extrapolate(obs, i, base + 15) if obs.get(i - 4) else {}
        if path and all(obs.get(t) for t in range(base, i + 1)) and base + 15 in path:
            current = [
                amounts(obs[t] if t <= i else path[t]) for t in range(base, base + 16)
            ]
            data.update(
                rolling=summary(current),
                yoy=x["s"] / obs[i - 4]["s"] - 1,
                margin=x["op"] / x["s"],
            )
            # 维护固定年度起点及后续版本，不用新终点替代上期路径。
            book["fixed"].setdefault(
                str(base),
                dict(base=base, path=current, known=list(range(i - base + 1))),
            )
        for b, f in book["fixed"].items():
            t = int(b)
            if not t <= row["i"] < t + 16:
                continue
            surprises = []
            for target in (row["i"], row["i"] + 1):
                if not obs.get(target) or target >= t + 16:
                    continue
                j = target - t
                actual = amounts(obs[target])
                before = f["path"][j]
                if before == actual:
                    continue
                delta = [a - z for a, z in zip(actual, before)]
                surprises.append(
                    dict(
                        period=qend(target),
                        expected=before,
                        observed=actual,
                        delta=delta,
                    )
                )
                f["path"][j] = actual
                if j not in f["known"]:
                    f["known"].append(j)
                for u in range(j + 1, 16):
                    if u not in f["known"]:
                        f["path"][u] = [
                            a + 0.5 ** (1 + (u - j - 1) // 4) * d
                            for a, d in zip(f["path"][u], delta)
                        ]
            book["versions"].append(
                dict(
                    code=c,
                    day=row["day"],
                    end=qend(t + 15),
                    surprise=surprises,
                    path=f["path"].copy(),
                    **summary(f["path"]),
                )
            )
    book["rows"].append(data)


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
    for row in batch:
        if any(e["id"] == row["id"] for e in book["events"]):
            continue
        if book["events"] and book["events"][-1]["day"] > row["day"]:
            raise ValueError("不能回写已发布版本")
        advance_hk(book, c, row)
        new += 1
        atomic_json(p, book)
    print(c, p, new)
    return book


if __name__ == "__main__":
    books = [append_hk(c, inputs(c), True) for c in UNITS]
    save("港股原钟", [r for v in books for r in v["rows"]])
    save("港股路径", [r for v in books for r in v["versions"]])
