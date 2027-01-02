"""开发期独算：从来源页直接取值，不调生产截面、动态或预测器。"""

from collections import defaultdict, Counter
from math import isclose
import csv
import json

from .growth_v427_sources import ROOT, DOC, read, save, table


def values(rows, y, q, d, first=False):
    suffix = ("0331", "0630", "0930", "1231")[q - 1]
    found = []
    sources = []
    for k in ("revenue", "operate_profit", "n_cashflow_act", "c_pay_acq_const_fiolta"):
        raw = []
        for line, page, n in rows[str(y) + suffix]:
            if first and str(line["report_type"]) != "1":
                continue
            if not line["ann_date"] or line.get(k) is None:
                continue
            day = max(line["ann_date"], line["f_ann_date"] or "")
            if day <= d:
                raw.append((day, line[k], page + ":" + str(n)))
        if not raw:
            return None
        day = (min if first else max)(p[0] for p in raw)
        options = {v: ref for t, v, ref in raw if t == day}
        if len(options) != 1:
            return None
        value, ref = next(iter(options.items()))
        found.append(float(value) / 1e8)
        sources.append(ref)
    return (found[0], found[1], found[2] - found[3]), ",".join(dict.fromkeys(sources))


def check(a, b, k):
    if not isclose(float(a), float(b), rel_tol=1e-8, abs_tol=1e-7):
        raise ArithmeticError((k, a, b))


def quarter(rows, t, d):
    y, j = divmod(t, 4)
    x = values(rows, y, j + 1, d)
    if x and not j:
        return x[0]
    prev = values(rows, y, j, d) if j else None
    if x and prev:
        return [a - b for a, b in zip(x[0], prev[0])]


def winner(path):
    g = (sum(v[0] for v in path[12:]) / sum(v[0] for v in path[:4])) ** (1 / 3) - 1
    return int(g >= 0.15 and sum(v[2] for v in path[4:]) > 0)


def main():
    x = {r["id"]: r for r in table(DOC / "可见.csv") if r["role"] != "训练"}
    y = {
        r["id"]: r
        for r in table(DOC / "实绩年.csv")
        if r["status"] == "成熟" and r["id"] in x
    }
    files = defaultdict(list)
    for p in table(DOC / "请求.csv"):
        if p["api"] != "balancesheet":
            files[json.loads(p["params"])["ts_code"]].append(p["page"])
    books = defaultdict(list)
    with (DOC / "动态.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["id"] in y and r["method"] == "动态" and r["status"] == "有效":
                books[r["id"]].append(r)
    audit = []
    for k, z in y.items():
        meta = x[k]
        day = meta["cut"]
        yr = int(day[:4])
        rows = defaultdict(list)
        for page in files[meta["code"]]:
            for n, r in enumerate(read(ROOT.parent / page)["rows"], 1):
                rows[r["end_date"]].append((r, page, n))
        actual = [values(rows, yr + i, 4, "20261229", True) for i in range(4)]
        g = (actual[-1][0][0] / actual[0][0][0]) ** (1 / 3) - 1
        cash = sum(a[0][2] for a in actual[1:])
        check(g, z["g3"], k)
        check(cash, z["cash3"], k)
        truth = int(g >= 0.15 and cash > 0)
        check(truth, z["hc"], k)
        case = dict(
            id=k,
            sector=meta["sector"],
            role=meta["role"],
            g=g,
            cash=cash,
            hc=truth,
            annual_pages=";".join(a[1] for a in actual),
        )
        audit.append(case)
        if meta["origin"] != str(yr) + "0331" or not books[k]:
            continue
        t = yr * 4
        hist = {i: quarter(rows, i, day) for i in range(t - 5, t + 1)}
        change = hist[t][0] / hist[t - 4][0] - 1
        prev = hist[t - 1][0] / hist[t - 5][0] - 1 if hist[t - 5] else change
        delta = change - prev
        check(change, meta["g"], k)
        if meta["acc"]:
            check(delta, meta["acc"], k)
        growth = max(-0.5, min(0.5, change + 0.5 * delta))
        for j in range(1, 16):
            decay = 2 ** (-((j - 1) // 4))
            prior = hist[t + j - 4]
            sales = prior[0] * (1 + growth * decay)
            hist[t + j] = [sales] + [
                sales
                * (
                    prior[a] / prior[0]
                    + decay
                    * (hist[t][a] / hist[t][0] - hist[t - 4][a] / hist[t - 4][0])
                    / 2
                )
                for a in (1, 2)
            ]
        estimates = [hist[i] for i in range(t, t + 16)]
        initial = winner(estimates)
        check(initial, books[k][0]["decision"], k)
        case.update(
            yoy=change,
            acc=delta if meta["acc"] else None,
            decision=initial,
            classification=("TN", "FP", "FN", "TP")[truth * 2 + initial],
            q1_refs=values(rows, yr, 1, day)[1],
        )
        obs = next((r for r in books[k] if r["reason"] == "新报"), None)
        if not obs:
            continue
        d = obs["day"]
        b = quarter(rows, t + 1, d)
        if not b or quarter(rows, t, d) != hist[t]:
            continue
        surprises = [a - b for a, b in zip(b, estimates[1])]
        estimates[1] = b
        for j in range(2, 16):
            estimates[j] = [
                v + u * 2 ** (-1 - (j - 2) // 4)
                for v, u in zip(estimates[j], surprises)
            ]
        for a, b in zip(estimates, json.loads(obs["path"])):
            for v, w in zip(a, b):
                check(v, w, k)
        check(winner(estimates), obs["decision"], k)
        case.update(
            update=d,
            q2_refs=values(rows, yr, 2, d)[1],
            surprise=surprises,
            updated=winner(estimates),
        )
    save("独算", audit)
    print(
        "年核",
        len(audit),
        "更新核",
        Counter(
            (r["role"], r["sector"], r["classification"])
            for r in audit
            if "update" in r
        ),
    )
