"""427受管拟合。年度与季度时钟分开，不接受测试标签作为特征。"""

from collections import defaultdict
from math import floor
import json
import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.ensemble import RandomForestClassifier
from .growth_v427_sources import ROOT, DOC, read, save, table
from .data import atomic_json
from .growth_v427_withdraw import as_of

BASIC = (
    "log_s g op cfo net buy rd inv ar turn low turnprofit receipt age fv invest".split()
)
YEAR = BASIC + ["annual_g", "annual_margin", "annual_net"]
EXTRA = [
    k + str(h) for h in (1, 2, 4) for k in ("dg", "dm", "cf", "cash", "persistent")
]
MATCH = "log_s g acc op net buy rd inv ar turn receipt top5".split()
OLD_MATCH = "log_s annual_g annual_margin annual_net".split()
TARGETS = (
    "dg dm cf cash accel leap stall convert persistent sustained_g sustained_cf".split()
)


def matrix(rows, cols):
    return np.array(
        [
            [float(r[k]) if r.get(k) not in (None, "") else np.nan for k in cols]
            for r in rows
        ]
    )


def scale(train, test, cols, *, missing=False):
    a, b = matrix(train, cols), matrix(test, cols)
    keep = ~np.isnan(a).all(axis=0)
    med = np.nanmedian(a[:, keep], axis=0)
    raw = a[:, keep]
    fill = np.where(np.isnan(raw), med, raw)
    center = fill.mean(axis=0)
    sd = fill.std(axis=0)
    use = sd > 1e-12

    def transform(v):
        if not missing:
            v = np.where(np.isnan(v), med, v)
        return (v[:, use] - center[use]) / sd[use]

    params = {
        k: [float(m), float(x), float(s)]
        for k, m, x, s, t in zip(np.array(cols)[keep], med, center, sd, use)
        if t
    }
    return transform(raw), transform(b[:, keep]), params


def support(rows):
    return dict(
        n=len(rows),
        firms=len({r["code"] for r in rows}),
        **{
            name: sum(r["hc"] == str(i) for r in rows)
            for i, name in enumerate(("neg", "pos"))
        },
        **{
            name: len({r["code"] for r in rows if r["hc"] == str(i)})
            for i, name in enumerate(("neg_firms", "pos_firms"))
        },
    )


def enough(rows):
    s = support(rows)
    return (
        s["n"] >= 12
        and s["firms"] >= 6
        and min(s["neg"], s["pos"]) >= 3
        and min(s["pos_firms"], s["neg_firms"]) >= 2
    )


def neighbors(train, test, old=False):
    cols = OLD_MATCH if old else MATCH
    a, b, param = scale(train, test, cols, missing=True)
    for j, row in enumerate(test):
        delta = a - b[j]
        count = np.isfinite(delta).sum(axis=1)
        dist = np.nansum(delta**2, axis=1) / np.maximum(1, count)
        if not old:
            dist += np.array([float(x["stage"] != row["stage"]) for x in train]) / (
                count + 1
            )
        used = {row["code"]}
        selected = []
        for i in np.argsort(dist, kind="stable"):
            other = train[i]
            if other["code"] in used or count[i] < (3 if old else 5):
                continue
            used.add(other["code"])
            dims = {
                k: round(float(d), 5) for k, d in zip(param, delta[i]) if np.isfinite(d)
            }
            selected.append(
                dict(
                    id=row["id"],
                    neighbor=other["id"],
                    distance=float(np.sqrt(dist[i])),
                    old=int(old),
                    dimensions=int(count[i]),
                    z_diffs=json.dumps(dims),
                    same_stage=int(row["stage"] == other["stage"]),
                    maturity=other["maturity"],
                    hc=int(other["hc"]),
                    cash=other["trail"],
                    g3=other["g3"],
                    sector=other["sector"],
                    proof=other["proof"],
                )
            )
            if len(selected) == 7:
                break
        yield (
            (
                sum(x["hc"] for x in selected) / len(selected)
                if len(selected) >= 5
                else None
            ),
            selected,
        )


def learn(train, test, algorithm, log):
    if not enough(train):
        return [None] * len(test)
    if algorithm in ("轨迹", "近邻代理"):
        result = []
        for score, rows in neighbors(train, test, algorithm == "近邻代理"):
            if log is not None:
                log.extend(rows)
            result.append(score)
        return result
    cols = YEAR + (EXTRA if algorithm == "加速" else [])
    a, b, _ = scale(train, test, cols)
    y = np.array([int(r["hc"]) for r in train])
    model = (
        RandomForestClassifier(
            n_estimators=64,
            min_samples_leaf=4,
            max_features=0.5,
            random_state=426,
            n_jobs=1,
        )
        if algorithm == "森林"
        else Ridge(alpha=10)
    )
    model.fit(a, y)
    pred = model.predict_proba(b)[:, 1] if algorithm == "森林" else model.predict(b)
    return np.clip(pred, 0, 1).tolist()


def predict(train, test, full, links=None):
    result = {
        "基础": learn(train, test, "基础", links),
        "加速": learn(train, test, "加速", links),
    }
    if full:
        for k in ("轨迹", "近邻代理", "森林"):
            result[k] = learn(train, test, k, links)
        for k, base in [("全模型", "加速"), ("去加速", "基础")]:
            result[k] = [
                (x + y) / 2 if x is not None and y is not None else None
                for x, y in zip(result[base], result["轨迹"])
            ]
    return result


def threshold(y, raw):
    if len(raw) != len(y) or None in raw:
        return dict(status="缺折外")
    neg = sorted((s for t, s in zip(y, raw) if not t), reverse=True)
    if len(neg) < 15 or sum(y) < 8:
        return dict(status="正负支持不足")
    limit = neg[floor(0.10 * len(neg))]
    fit = LogisticRegression(C=1).fit(np.asarray(raw)[:, None], y)
    slope = float(fit.coef_[0, 0])
    return dict(
        status="正式" if slope > 0 else "非正斜率",
        limit=limit,
        slope=slope,
        intercept=float(fit.intercept_[0]),
        shadow_fp=sum(x > limit for x in neg),
    )


def partition(train, test, key, full, output):
    folds = {c: i % 3 for i, c in enumerate(sorted({r["code"] for r in train}))}
    stats = support(train)
    stats.update(
        key=key,
        ids=";".join(r["id"] for r in train),
        max_date=max((r["maturity"] for r in train), default=""),
    )
    if train:
        stats["params"] = json.dumps(scale(train, test, YEAR + EXTRA)[2])
    output["切分"].append(stats)
    labels = []
    oof = defaultdict(list)
    for fold in range(3):
        sub = [r for r in train if folds[r["code"]] != fold]
        val = [r for r in train if folds[r["code"]] == fold]
        if not val:
            continue
        scores = predict(sub, val, full)
        for j, r in enumerate(val):
            labels.append(int(r["hc"]))
            output["折外"].append(
                dict(
                    key=key,
                    id=r["id"],
                    fold=fold,
                    y=r["hc"],
                    **{k: v[j] for k, v in scores.items()},
                )
            )
        for k, v in scores.items():
            oof[k].extend(v)
    for method, scores in predict(train, test, full, output["邻居"]).items():
        rule = threshold(labels, oof[method])
        rate = sum(labels) / len(labels) if labels else None
        name = method if full else key.split(":")[1] + method
        output["阈值"].append(dict(key=key, model=name, rate=rate, **rule))
        for r, x in zip(test, scores):
            status = rule["status"] if x is not None else "无法拟合或邻居不足"
            shadow = (
                int(x > rule["limit"]) if "limit" in rule and x is not None else None
            )
            prob = None
            if status == "正式":
                prob = float(1 / (1 + np.exp(-(rule["slope"] * x + rule["intercept"]))))
            output["年预测"].append(
                dict(
                    id=r["id"],
                    model=name,
                    key=key,
                    score=x,
                    prob=prob,
                    rate=rate,
                    status=status,
                    decision=shadow if status == "正式" else None,
                    shadow=shadow,
                )
            )


def annual(rows, day, out):
    train = [
        r
        for r in rows
        if r["role"] == "训练" and r["status"] == "成熟" and r["maturity"] < day
    ]
    test = [r for r in rows if r["role"] != "训练" and r["cut"] == day]
    partition(train, test, day + ":合并", True, out)
    for sector in sorted({r["sector"] for r in test}):
        pool = [r for r in train if r["sector"] == sector]
        val = [r for r in test if r["sector"] == sector]
        partition(pool, val, day + ":行业:" + sector, False, out)
        equal = [train[i] for i in np.linspace(0, len(train) - 1, len(pool), dtype=int)]
        partition(equal, val, day + ":等量:" + sector, False, out)
        confirmed = [r for r in val if r["proof"] != "行业代理"]
        if confirmed:
            partition(
                [r for r in pool if r["proof"] != "行业代理"],
                confirmed,
                day + ":实证:" + sector,
                False,
                out,
            )


def quarterly(rows, day, h, out):
    # 此处不接收近端未来实绩作自变量；当年首日前拟合，一个年度固定参数。
    tr = [
        r
        for r in rows
        if r["role"] == "训练"
        and r["h"] == str(h)
        and r["status"] == "成熟"
        and r["maturity"] < day
    ]
    te = [
        r
        for r in rows
        if r["role"] != "训练" and r["h"] == str(h) and r["cut"][:4] == day[:4]
    ]
    key = day + ":季:" + str(h)
    a, b, param = scale(tr, te, BASIC + ["acc", "dop", "dcfo", "dnet", "mom"])
    fit = Ridge(alpha=10).fit(a, matrix(tr, TARGETS))
    out["季切分"].append(
        dict(
            key=key,
            params=json.dumps(param),
            n=len(tr),
            firms=len({r["code"] for r in tr}),
            ids=";".join(r["id"] for r in tr),
            max_date=max(r["maturity"] for r in tr),
        )
    )
    for r, x in zip(te, fit.predict(b)):
        out["季预测"].append(
            dict(
                id=r["id"],
                key=key,
                h=h,
                **{
                    k: float(v if i < 4 else np.clip(v, 0, 1))
                    for i, (k, v) in enumerate(zip(TARGETS, x))
                },
            )
        )


def main():
    x = {r["id"]: r for r in table(DOC / "可见.csv") if not r["problem"]}
    # 年表 g3 / cash3，季表 dg / dm / cf / cash 均不在 BASIC 中。
    year = sorted(
        [x[r["id"]] | r for r in table(DOC / "实绩年.csv")],
        key=lambda r: (r["cut"], r["code"]),
    )
    near = [x[r["id"]] | r for r in table(DOC / "实绩季.csv")]
    result = defaultdict(list)
    new = 0
    for y in range(2021, 2026):
        for h in (0, 1, 2, 4):
            p = ROOT / "fits" / f"{y}-{h}.json"
            inputs, changed = as_of(near, str(y) + "0101", h)
            if changed:
                p = p.with_name("asof-" + p.name)
            if p.exists():
                out = read(p)
            else:
                out = defaultdict(list)
                if h:
                    quarterly(inputs, str(y) + "0101", h, out)
                else:
                    annual(year, str(y) + "0630", out)
                atomic_json(p, out)
                new += 1
            for k, rows in out.items():
                result[k].extend(rows)
    for k, v in result.items():
        save(k, v)
    print("新增", new, "表", {k: len(v) for k, v in result.items()}, flush=True)
