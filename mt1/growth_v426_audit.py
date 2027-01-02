"""开发复核，不进入训练、预测或评价调用链。独立走树、线性分位和交集混淆。"""

import json
import math
import struct
from .growth_v426_sources import ROOT, DOC, save, table, read
from .growth_v426_panel import receipt, events
from .growth_v425_audit import extra
from .growth_v425_report import groups
from .growth_v425_dispatch import dispatch
from .growth_v424 import by_code
from . import growth_v426_rebuild as worker
from .data import atomic_json
from .research_work import lock


def main_set():
    return {
        r["id"]: r
        for r in table(DOC / "进出.csv")
        if r["split"] == "晚" and r["h"] == "3" and r["point_common"] == "1"
    }


def jobs():
    raw = by_code(table(DOC / "原始版本.csv"))
    cases = by_code(main_set().values())
    for c, rows in cases.items():
        yield (
            c,
            dict(
                rows=raw[c],
                cases=[
                    dict(
                        id=r["id"],
                        group=r["group"],
                        year=int(r["year"]),
                        cut=r["cut"],
                    )
                    for r in rows
                ],
            ),
        )


def forest(model):
    trees = []
    for estimator in model.estimators_:
        t = estimator.tree_
        trees.append(
            list(
                zip(
                    t.children_left.tolist(),
                    t.children_right.tolist(),
                    t.feature.tolist(),
                    t.threshold.tolist(),
                    t.value[:, 0, -1].tolist(),
                )
            )
        )
    return trees


def export():
    import joblib
    from .growth_v426_model import checkpoint

    for cut in ("20210630", "20220630"):
        for t in range(1, 5):
            path = DOC / f"RFX-{cut}-{t}.json"
            if path.exists():
                continue
            fit = joblib.load(checkpoint("X", cut, t))
            regs = {
                k: dict(
                    q=[[float(m.intercept_), *m.coef_.tolist()] for m in r["qr"]],
                    trees=forest(r["RF"]),
                )
                for k, r in fit["reg"].items()
            }
            cls = (
                {k: forest(fit["cls"][k]["RF"][0]) for k in ("hc", "stall")}
                if t == 4
                else {}
            )
            atomic_json(path, dict(regs=regs, cls=cls))


def walk(trees, x):
    # sklearn 树分裂使用float32输入；按树序求叶节点均值，不调用模型。
    data = struct.unpack(f"{len(x)}f", struct.pack(f"{len(x)}f", *x))
    values = []
    for nodes in trees:
        i = 0
        while nodes[i][0] != -1:
            left, right, j, threshold, _ = nodes[i]
            i = left if data[j] <= threshold else right
        values.append(nodes[i][-1])
    return sum(values) / len(values)


def values(k, b, x, reg):
    def decode(v):
        if k == "s":
            return b * math.exp(v)
        if k in ("yoy", "g"):
            return math.expm1(v)
        return b * v

    qr = sorted(
        decode(c[0] + math.fsum(a * v for a, v in zip(c[1:], x, strict=True)))
        for c in reg["q"]
    )
    return dict(
        RF=decode(walk(reg["trees"], x)), **dict(zip(("q10", "q50", "q90"), qr))
    )


def independently():
    plans = {
        (r["cut"], int(r["t"])): r
        for r in table(DOC / "训练切分.csv")
        if r["pool"] == "X"
    }
    raw = [
        case
        for c in sorted({r["code"] for r in main_set().values()})
        for case in read(ROOT / "audit/results" / (c + ".json"))["cases"]
    ]
    expected = main_set()
    assert len(raw) == len(expected)
    # 分片交回 a、b 与逐年实绩。前史有同日冲突时整年不可用，不能只舍弃冲突列。
    changes = events()
    versions = by_code(table(DOC / "原始版本.csv"))
    for o in raw:
        m = expected[o["id"]]
        c, year = m["code"], int(m["year"])
        z = worker.source(versions[c], year - 2, o["cut"])
        if any(
            int(e["year"]) == year - 1 and e["public_by"] <= o["cut"]
            for e in changes[c]
        ):
            z = None
        o["x"] = worker.basis(z, o["a"], o["b"])
        stages = ("技术验证", "商业化初期", "规模扩张", "成熟", "衰退")
        assert o["x"]["B" + str(19 + stages.index(m["stage"]))] == 1, o["id"]
    qtable = {
        (r["id"], int(r["t"]), r["target"]): r
        for r in table(DOC / "分位逐笔.csv")
        if r["pool"] == "X" and r["split"] == "晚"
    }
    scored = {
        (r["id"], r["task"]): r
        for r in table(DOC / "分类逐笔.csv")
        if r["model"] == "RFX" and r["h"] == "3"
    }
    folded = groups(
        [
            r
            for r in table(DOC / "折外.csv")
            if r["pool"] == "X" and r["algorithm"] == "RF" and r["t"] == "4"
        ],
        "cut",
        "task",
    )
    annual, cls = [], []
    for (cut,), rows in groups(raw, "cut").items():
        for t in range(1, 5):
            trees = read(DOC / f"RFX-{cut}-{t}.json")
            plan = plans[cut, t]
            params = json.loads(plan["params"])
            for o in rows:
                ident = o["id"]
                a, b = o["a"], o["b"]
                f = extra(a, b, o["x"], json.loads(plan["scale"]))
                x = [
                    math.asinh(((f[k] if f[k] is not None else fill) - mu) / sd)
                    for k, (fill, mu, sd) in params.items()
                ]
                actual = o["actual"][t - 1]
                for k, reg in trees["regs"].items():
                    vals = values(k, b["s"], x, reg)
                    orig = qtable[ident, t, k]
                    errors = {
                        key: abs(val - float(orig[key])) for key, val in vals.items()
                    }
                    assert max(errors.values()) < 1e-6, (ident, t, k, errors)
                    if k == "yoy":
                        act = (
                            actual["s"] / (o["actual"][t - 2]["s"] if t > 1 else b["s"])
                            - 1
                        )
                    elif k == "g":
                        act = (actual["s"] / o["actual"][0]["s"]) ** (1 / (t - 1)) - 1
                    else:
                        act = actual[k]
                    assert abs(act - float(orig["actual"])) < 1e-7
                    annual.append(
                        dict(
                            id=ident,
                            group=o["group"],
                            t=t,
                            target=k,
                            actual=act,
                            max_error=max(errors.values()),
                            **vals,
                        )
                    )
                for k, model in trees["cls"].items():
                    score = walk(model, x)
                    orig = scored[ident, k]
                    assert (
                        int(orig["actual"]) == o[k]
                        and abs(score - float(orig["raw"])) < 1e-10
                    )
                    neg = sorted(
                        float(r["score"]) for r in folded[cut, k] if r["actual"] == "0"
                    )
                    limit = neg[-1 - len(neg) // 10]
                    cls.append(
                        dict(
                            id=ident,
                            group=o["group"],
                            task=k,
                            actual=o[k],
                            score=score,
                            limit=limit,
                            pred=int(score > limit),
                        )
                    )
    save("独算逐年", annual)
    save("独算逐笔", cls)
    comparison = {
        (r["band"], r["task"]): r
        for r in table(DOC / "影子识别.csv")
        if r["split"] == "晚" and r["model"] == "RFX" and r["h"] == "3"
    }
    summary = []
    for (k,), rows in groups(cls, "task").items():
        for group, sample in [(("交集",), rows), *groups(rows, "group").items()]:
            ref = comparison[group[0], k]
            vals = {}
            for name in ("tp", "fp", "fn", "tn"):
                n = sum(
                    ("t" if r["actual"] == r["pred"] else "f")
                    + ("p" if r["pred"] else "n")
                    == name
                    for r in sample
                )
                assert n == int(ref[name]), (group, k, name, n, ref[name])
                vals[name] = n
            summary.append(dict(group=group[0], task=k, n=len(sample), **vals))
    save("独算汇总", summary)


if __name__ == "__main__":
    import sys

    with lock(ROOT, blocking=False):
        if sys.argv[1:] == ["raw"]:
            data = dispatch(ROOT, "audit", worker, jobs(), version="426.audit.2")
            receipt("audit", data)
        else:
            raise SystemExit("raw；独立走树用 mt1.growth_v426_run verify")
