"""开发侧独立复算。只共用样本键、可见原行指针和近邻成员，不调用预测或统计函数。"""

import math
from statistics import fmean


def invested(r):
    return r["assets"] - r["bank"] - r["ap"]


def working(r):
    return r["ar"] + r["inv"] + r["pre"] - r["ap"]


def after_tax(x):
    return 0.8 * x if x > 0 else x


def step(prev, neighbors):
    # 从同行原值重新组合；不用训练转移率、预测收入、预测现金或中间桥。
    rate = math.prod(y["s"] / b["s"] for b, y in neighbors) ** (1 / len(neighbors))
    s = prev["s"] * rate

    def ratio(key):
        return fmean(y[key] / y["s"] for b, y in neighbors)

    margin = ratio("op")
    nop = after_tax(s * (margin + ratio("fin")))
    adjustment = fmean(
        (y["cfo"] + working(y) - working(b) - after_tax(y["op"] + y["fin"])) / y["s"]
        for b, y in neighbors
    )
    y = {k: s * ratio(k) for k in ("assets", "bank", "ap", "inv", "ar", "pre", "buy")}
    y.update(s=s, op=s * margin, cfo=nop + working(prev) - working(y) + s * adjustment)
    y.update(economic=nop + invested(prev) - invested(y))
    return y


def measure(seq):
    # 完整窗：第一行是桥年，资金头寸从下一年起算。
    sales = seq[-1]["s"]
    high = sales >= seq[0]["s"] * (1.15**3)
    persist = all(after_tax(y["op"]) > 0.1 * invested(b) for b, y in zip(seq, seq[1:]))
    values = [y["cfo"] - y["buy"] for y in seq[1:]]
    return dict(
        s=sales,
        op=seq[-1]["op"],
        cash=values[-1],
        cum=sum(values),
        high=int(high),
        joint=int(high and persist and sum(values) > 0),
        positive=int(sum(values) > 0),
        persist=int(persist),
        funded=int(all(sum(values[:i]) >= 0 for i in range(1, 4))),
    )


def calculate(x, flow=None, perpetuity=None):
    results = []
    for case in x["cases"]:
        b = case["origin"]
        pred = []
        for ids in case["ids"]:
            pred.append(step(pred[-1] if pred else b, [x["pairs"][k] for k in ids]))
        p = measure(pred)
        a = measure(case["actual"])
        err = sum(abs(p[k] - a[k]) for k in ("s", "op", "cash")) / (3 * b["s"])
        results.append(
            dict(year=case["year"], group=case["group"], p=p, a=a, loss=err, steps=pred)
        )
    return dict(code=x["code"], rows=results)


def audit():
    from collections import defaultdict
    from .growth_v424_sources import ROOT, DOC, table, save, lock, read
    from .value_v216 import dispatch
    from .growth_v424_worker import REQUIRED, DETAIL
    from .data import atomic_json
    from . import growth_v424_audit as worker

    raw = {i["id"]: i for i in table(DOC / "原始版本.csv")}

    def point(row):
        mapping = dict(i.split(":", 1) for i in row["refs"].split(";"))
        return {
            k: float(raw[mapping[k]][field]) * 1e-8
            for k, field in (REQUIRED | DETAIL).items()
            if k in mapping
        }

    anchors = {
        (i["code"], int(i["year"])): point(i)
        for i in table(DOC / "可见截面.csv")
        if i["offset"] == "b"
    }
    realized = {
        (i["code"], int(i["year"])): point(i)
        for i in table(DOC / "首报.csv")
        if not i["reason"]
    }

    def cell(i):
        return i["code"], int(i["year"])

    def chosen(i):
        return (
            i["split"] == "新增晚"
            and i["window"] == "完整"
            and i["h"] == "3"
            and i["model"] == "近邻"
        )

    checks = {
        cell(i): i for i in table(DOC / "逐笔.csv") if chosen(i) and i["paired"] == "1"
    }
    pred = {
        (i["code"], int(i["year"]), int(i["t"])): i
        for i in table(DOC / "年度路径.csv")
        if i["model"] == "近邻" and cell(i) in checks
    }
    jobs = defaultdict(list)
    for (c, y), r in checks.items():
        ids = [pred[c, y, t]["neighbors"].split(";") for t in range(1, 5)]
        jobs[c].append(
            dict(
                group=r["group"],
                year=y,
                origin=anchors[c, y],
                ids=ids,
                actual=[realized[c, y + t] for t in range(1, 5)],
            )
        )

    def inputs():
        for c, items in jobs.items():
            pairs = {}
            for item in items:
                for group in item["ids"]:
                    for ident in group:
                        name, y = ident.split(":")
                        pairs[ident] = (
                            anchors[name, int(y)],
                            realized[name, int(y) + 1],
                        )
            yield c, dict(cases=items, pairs=pairs)

    with lock(ROOT, blocking=False):
        results = dispatch(ROOT, "audit", worker, inputs(), version="424.audit.1")
        lines = []
        pieces = defaultdict(list)
        for c, d in results.items():
            for r in d["rows"]:
                y = r["year"]
                original = checks[c, y]
                for side in ("a", "p"):
                    for k, v in r[side].items():
                        assert math.isclose(
                            v, float(original[side + "_" + k]), abs_tol=1e-8
                        ), (c, y, side, k)
                assert math.isclose(r["loss"], float(original["loss"]), abs_tol=1e-9)
                pieces[r["group"]].append(r)
                for t, p in enumerate(r["steps"], 1):
                    delta = p["cfo"] - p["buy"] - float(pred[c, y, t]["cash"])
                    assert abs(delta) < 1e-7
                    assert abs(p["economic"] - float(pred[c, y, t]["economic"])) < 1e-7
                    lines.append(
                        dict(
                            code=c,
                            year=y,
                            group=r["group"],
                            t=t,
                            host=d["host"],
                            cash=p["cfo"] - p["buy"],
                            delta=delta,
                            loss=r["loss"],
                            **p,
                        )
                    )
        save("独算逐年", lines)
        summaries = []
        for group, rows in pieces.items():
            orig = next(
                i
                for i in table(DOC / "同池.csv")
                if chosen(i) and i["band"] == "group:" + group
            )
            assert len(rows) == int(orig["n"])
            loss = fmean(r["loss"] for r in rows)
            assert abs(loss - float(orig["loss_mae"])) < 1e-9
            sums = dict(group=group, n=len(rows), loss=loss)
            for k in ("s", "op", "cash"):
                mae = fmean(abs(r["a"][k] - r["p"][k]) for r in rows)
                assert math.isclose(mae, float(orig[k + "_mae"]), abs_tol=1e-8)
                sums[k + "_mae"] = mae
            for k in ("high", "persist", "positive", "joint", "funded"):
                for v in ("tp", "fp", "fn", "tn"):
                    sums[k + "_" + v] = sum(
                        ("t" if r["a"][k] == r["p"][k] else "f")
                        + ("p" if r["p"][k] else "n")
                        == v
                        for r in rows
                    )
            summaries.append(sums)
        assert len(pieces) >= 2
        save("独算汇总", summaries)
        base = ROOT / "audit"
        atomic_json(
            DOC / "独算设备.json",
            {
                k: [read(p) for p in sorted((base / k).glob("*.json"))]
                for k in ("hosts", "errors", "runs")
            },
        )
