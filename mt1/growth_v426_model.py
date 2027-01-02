"""固定训练层：只接收成熟记录。预测层不接收实绩。"""

import json
import math
import joblib
import numpy as np
from sklearn.ensemble import (
    GradientBoostingRegressor,
    GradientBoostingClassifier,
    RandomForestRegressor,
    RandomForestClassifier,
)
from sklearn.linear_model import QuantileRegressor, LogisticRegression

from .growth_v424_model import Fit, legacy, predict as recurse
from .growth_v425_model import Direct, estimate, eligible, enough, inputs, hinge
from .growth_v425_sources import atomic_json, now
from .growth_v426_panel import training_sets, TASKS, H, calendar
from .growth_v426_sources import ROOT, ARCH, read, save, VERSION

TREES = ("RF", "GB")
TAU = (0.1, 0.5, 0.9)
CUTS = [calendar(y) for y in range(2018, 2022)]


def tree(method, classification=False):
    if method == "RF":
        ctor = RandomForestClassifier if classification else RandomForestRegressor
        return ctor(
            n_estimators=64,
            max_features=0.5,
            min_samples_leaf=4,
            random_state=426,
            n_jobs=1,
        )
    ctor = GradientBoostingClassifier if classification else GradientBoostingRegressor
    return ctor(
        n_estimators=40,
        max_depth=2,
        learning_rate=0.05,
        min_samples_leaf=4,
        random_state=426,
    )


def matrix(pre, rows):
    return np.arcsinh(
        [list(pre.transform(hinge(r["x"], pre.scale)).values()) for r in rows]
    )


def support(rows, k):
    pos = [r for r in rows if r["truth"][k]]
    neg = [r for r in rows if not r["truth"][k]]
    return dict(
        pos=len(pos),
        neg=len(neg),
        pos_firms=len({r["code"] for r in pos}),
        neg_firms=len({r["code"] for r in neg}),
    )


def class_ok(s):
    return min(s["pos"], s["neg"]) >= 3 and min(s["pos_firms"], s["neg_firms"]) >= 2


def fold_ids(rows):
    ix = {code: i % 3 for i, code in enumerate(sorted({r["code"] for r in rows}))}
    return [ix[r["code"]] for r in rows]


def threshold(scores, truth):
    neg = sorted(
        (float(p) for p, y in zip(scores, truth, strict=True) if not y), reverse=True
    )
    return neg[len(neg) // 10]


def calibrate(scores, y):
    if sum(y) < 8 or len(y) - sum(y) < 15:
        return dict(status="校准正负不足")
    lr = LogisticRegression(C=1, solver="lbfgs", random_state=426).fit(
        np.asarray(scores)[:, None], y
    )
    b, w = float(lr.intercept_[0]), float(lr.coef_[0, 0])
    if w <= 0:
        return dict(status="斜率非正", slope=w, intercept=b)
    # 严格单调，原分数定界以免浮点重算令并列跨界。
    q = threshold(scores, y)
    return dict(
        status="有阈值",
        slope=w,
        intercept=b,
        raw_cut=q,
        cutoff=logistic(b + w * q),
        oof_fp=sum(int(p > q and not a) for p, a in zip(scores, y)),
        oof_tp=sum(int(p > q and a) for p, a in zip(scores, y)),
    )


def logistic(z):
    return 1 / (1 + math.exp(-z))


def models(rows, pre, meta):
    x = matrix(pre, rows)
    regress = {}
    for k in rows[0]["targets"]:
        y = np.array([r["targets"][k] for r in rows])
        y = transform(k, y)
        regress[k] = dict(
            avg=float(y.mean()),
            emp=np.quantile(y, TAU).tolist(),
            qr=[
                QuantileRegressor(quantile=t, alpha=0.01, solver="highs").fit(x, y)
                for t in TAU
            ],
            **{m: tree(m).fit(x, y) for m in TREES},
        )
    classifiers = {}
    notes = []
    oof = []
    if "g" not in regress:
        return regress, classifiers, notes, oof
    folds = fold_ids(rows)
    splits = []
    for f in range(3):
        fit = [r for r, i in zip(rows, folds) if i != f]
        idx = [j for j, i in enumerate(folds) if i == f]
        if enough(fit):
            scaler = Direct(fit)
            splits.append(
                (fit, idx, matrix(scaler, fit), matrix(scaler, [rows[j] for j in idx]))
            )
    for k in TASKS:
        y = [r["truth"][k] for r in rows]
        s = support(rows, k)
        classifiers[k] = {"rate": sum(y) / len(y)}
        for m in TREES:
            d = dict(**meta, task=k, algorithm=m, **s, rate=sum(y) / len(y))
            notes.append(d)
            if not class_ok(s):
                d.update(status="单类或稀有")
                continue
            model = tree(m, True).fit(x, y)
            classifiers[k][m] = (model, d)
            if len(splits) < 3 or not all(class_ok(support(a, k)) for a, *_ in splits):
                d.update(status="折内不足")
                continue
            scores = np.empty(len(y))
            for fit, idx, xx, test in splits:
                inner = tree(m, True).fit(xx, [r["truth"][k] for r in fit])
                scores[idx] = inner.predict_proba(test)[:, 1]
            d.update(calibrate(scores, y))
            oof.extend(
                dict(
                    **meta,
                    task=k,
                    algorithm=m,
                    id=r["id"],
                    fold=f,
                    actual=a,
                    score=float(p),
                )
                for r, f, a, p in zip(rows, folds, y, scores)
            )
    return regress, classifiers, notes, oof


def transform(k, y):
    if k == "s":
        return np.log(y)
    if k in ("yoy", "g"):
        return np.log1p(y)
    return y


def undo(k, x):
    if k == "s":
        return math.exp(x)
    if k in ("yoy", "g"):
        return math.expm1(x)
    return float(x)


def checkpoint(pool, cut, t):
    return ROOT / "models" / f"{pool}-{cut}-{t}.joblib"


def train_one(rows, pool, cut, t):
    tag = dict(pool=pool, cut=cut, t=t)
    data = dict(
        **tag,
        n=len(rows),
        firms=len({r["code"] for r in rows}),
        latest=max((r["label"] for r in rows), default=None),
        ids=";".join(r["id"] for r in rows),
        fit_at=now(),
    )
    pre = None
    reg, cls, notes, oof = {}, {}, [], []
    if enough(rows):
        pre = Direct(rows) if t else Fit(rows, "近邻")
        data["params"] = json.dumps(pre.params, ensure_ascii=False)
        if t:
            data["scale"] = json.dumps(pre.scale)
            reg, cls, notes, oof = models(rows, pre, tag)
    elif t - 1 in H:
        notes = [
            dict(**tag, algorithm=m, task=k, **support(rows, k), status="训练不足")
            for k in TASKS
            for m in TREES
        ]
    return dict(meta=data, pre=pre, reg=reg, cls=cls, notes=notes, oof=oof)


def train():
    datasets = training_sets()
    save(
        "训练标签",
        (
            dict(
                pool=p,
                t=t,
                id=r["id"],
                label=r["label"],
                **r.get("targets", {}),
                **{k: r["truth"][k] for k in TASKS if "truth" in r},
            )
            for p, steps in datasets.items()
            for t, rows in steps.items()
            for r in rows
        ),
    )
    plans, notes, scores = [], [], []
    added = 0
    (ROOT / "models").mkdir(parents=True, exist_ok=True)
    for cut in CUTS:
        for pool in ("A", "X"):
            for t in range(7):
                dest = checkpoint(pool, cut, t)
                if dest.exists():
                    d = joblib.load(dest)
                else:
                    d = train_one(eligible(datasets[pool][t], cut), pool, cut, t)
                    tmp = dest.with_suffix(".tmp")
                    joblib.dump(d, tmp, compress=1)
                    tmp.replace(dest)
                    added += 1
                plans.append(d["meta"])
                notes.extend(d["notes"])
                scores.extend(d["oof"])
            print(cut, pool, added, flush=True)
    save("训练切分", plans)
    save("阈值", notes)
    save("折外", scores)
    atomic_json(
        ROOT / "runs" / (now() + "-train.json"),
        dict(new=added, total=len(plans), at=now()),
    )


def distribution(k, reg, x):
    out = {m: [undo(k, y) for y in reg[m].predict(x)] for m in TREES}
    q = np.stack([r.predict(x) for r in reg["qr"]], axis=1)
    for i, a in enumerate(q):
        yield dict(
            target=k,
            **{m: out[m][i] for m in TREES},
            avg=undo(k, reg["avg"]),
            **{"q" + str(u): undo(k, v) for u, v in zip((10, 50, 90), sorted(a))},
            **{"e" + str(u): undo(k, v) for u, v in zip((10, 50, 90), reg["emp"])},
            crossed=int(not a[0] <= a[1] <= a[2]),
        )


def score(notes, raw):
    if notes["status"] != "有阈值":
        return dict(p=raw, decision=None)
    return dict(
        p=logistic(notes["slope"] * raw + notes["intercept"]),
        decision=int(raw > notes["raw_cut"]),
    )


def apply_fit(items, pool, cut, results):
    # 已见组只用A。旧法的点预测直接读425断点，绝不再跑一次。
    ready = [o for o in items if not o["b"]["missing"]]
    new = [o for o in ready if o["kind"] == "独立"]
    old = joblib.load(checkpoint(pool, cut, 0))["pre"]
    if old:
        for o in new:
            results[o["id"]]["paths"]["近邻" + pool] = recurse(
                old, o["z"], o["a"], o["b"]
            )
    if not ready:
        return
    feats = [dict(x=inputs(o)) for o in ready]
    for t in range(1, 7):
        d = joblib.load(checkpoint(pool, cut, t))
        pre = d["pre"]
        if not pre:
            continue
        x = matrix(pre, feats)
        for o, r in zip(ready, feats):
            if o["kind"] == "独立":
                peers = dict(pre.select(r["x"]))["BTOL"]
                path = results[o["id"]]["paths"].setdefault("BTOL" + pool, [])
                path.append(estimate(o["b"], peers))
        for k, reg in d["reg"].items():
            for o, record in zip(ready, distribution(k, reg, x), strict=True):
                results[o["id"]]["dist"].append(dict(pool=pool, t=t, **record))
        for k, cls in d["cls"].items():
            for m in TREES:
                if m not in cls:
                    continue
                fitted, notes = cls[m]
                for o, p in zip(ready, fitted.predict_proba(x)[:, 1]):
                    results[o["id"]]["classes"].append(
                        dict(
                            pool=pool,
                            h=t - 1,
                            task=k,
                            model=m + pool,
                            rate=cls["rate"],
                            raw=float(p),
                            status=notes["status"],
                            **score(notes, float(p)),
                        )
                    )


def predict():
    rows = read(ROOT / "visible.json")
    new = 0
    receipt = []
    for cut in CUTS:
        items = [o for o in rows if o["meta"]["cut"] == cut]
        jobs = {o["id"]: ROOT / "predictions" / (o["id"] + ".json") for o in items}
        todo = [o for o in items if not jobs[o["id"]].exists()]
        results = {}
        for o in todo:
            if o["kind"] == "已见":
                old = read(ARCH / "fits" / (o["id"] + ".json"))["paths"]
                paths = {
                    k + ("A" if k in ("BTOL", "近邻") else ""): old[k]
                    for k in ("外推", "422P", "近邻", "BTOL")
                }
            else:
                paths = {m: legacy(o["a"], o["b"], m) for m in ("外推", "422P")}
            results[o["id"]] = dict(
                paths=paths,
                dist=[],
                classes=[],
                kind=o["kind"],
                id=o["id"],
                cut=cut,
                version=VERSION,
            )
        if todo:
            apply_fit(todo, "A", cut, results)
            apply_fit([o for o in todo if o["kind"] == "独立"], "X", cut, results)
        for key, d in results.items():
            atomic_json(jobs[key], dict(d, at=now()))
            new += 1
        for key, path in jobs.items():
            d = read(path)
            receipt.append(
                dict(
                    id=key,
                    cut=cut,
                    kind=d["kind"],
                    at=d["at"],
                    classes=len(d["classes"]),
                    distributions=len(d["dist"]),
                    **{k: len(v) for k, v in d["paths"].items()},
                )
            )
        print(cut, new, flush=True)
    save("预测封存", receipt)
    atomic_json(
        ROOT / "runs" / (now() + "-predict.json"),
        dict(new=new, total=len(receipt), at=now()),
    )
