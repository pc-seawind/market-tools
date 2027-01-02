"""RM单核；一个截点、一档一个断点。冷组退化保持显式，绝不从测试调界。"""

from collections import defaultdict
from datetime import date
from math import exp
from statistics import median
import json

import numpy as np
from sklearn.linear_model import Ridge

from .data import atomic_json
from .growth_v427_fit import enough, scale, support, threshold
from .growth_v428_sources import ROOT, DOC, table, read, save
from .growth_v428_revision import revision_features

GROUPS = {
    "B": "scale g margin cf dm dc inv ar dyn_g dyn_cash".split(),
    "C": "donor_cap donor_sales liability receipt".split(),
    "H": ["monthly"],
    "R": "speed breadth dispersion streak".split(),
}
ARMS = "B BC BH BR BCH BCR BHR BCHR".split()
ORIGINAL = ("季节", "仅替换", "动态")
KEYS = ("s", "op", "net")


def enrich(row, donors, months, sellers):
    day = row["day"]
    group = row["sector"]
    chains = [
        r
        for r in donors
        if r["day"] == day and (group == "汽车") == (r["code"] == "600104.SH")
    ]
    row["chain"] = ";".join(d["code"] for d in chains if d.get("g") is not None)
    for k, f in [("cap_g", "donor_cap"), ("g", "donor_sales")]:
        values = [r[k] for r in chains if r.get(k) is not None]
        row[f] = median(values) if values else None
    key = {"汽车": "auto", "光通信": "pc", "面板": "phone", "消费电子": "phone"}.get(
        group, "ic"
    )
    available = [
        r
        for r in months
        if r["series"] == key
        and 0 <= (date.fromisoformat(day) - date.fromisoformat(r["ann"])).days <= 120
    ]
    if available:
        x = max(available, key=lambda x: x["month"])
        row.update(
            series=key,
            month=x["month"],
            monthly=float(x["pct"]) / 100,
            release=x["ann"],
            vintage=x["version"],
        )
    row.update(revision_features(sellers[row["code"]], day, int(day[:4]) + 1))
    row["coverage"] = "".join(
        k for k in "CHR" if any(row.get(f) is not None for f in GROUPS[k])
    )


def load():
    donors, obs, audit = [], [], []
    for stage in ("archive", "new"):
        for r in table(DOC / (stage + "分片.csv")):
            result = read(ROOT / stage / "results" / (r["code"] + ".json"))
            donors.extend(result.get("donors", []))
            obs.extend(result.get("obs", []))
            audit.extend(result.get("audit", []))
    delisted = {
        r["code"]: r["delist_date"] for r in table(DOC / "区间.csv") if r["delist_date"]
    }
    months = list(table(DOC / "月表.csv"))
    sellers = defaultdict(list)
    for r in table(DOC / "修订.csv"):
        if r["scope"] == "历史原件":
            sellers[r["code"]].append(r)
    for row in obs:
        row["delist"] = delisted.get(row["code"])
        if not row["problem"]:
            enrich(row, donors, months, sellers)
        if row.get("hc") is not None:
            row["hc"] = str(row["hc"])
    save("外链", donors)
    save("分母", audit)
    save("时点", obs)
    return obs


def training(obs, horizon, day, task):
    out = []
    for r in obs:
        if (
            r["role"] != "训练"
            or r["horizon"] != horizon
            or r["problem"]
            or r["day"] >= day
        ):
            continue
        if r["withdraw"] and r["withdraw"] <= day:
            continue
        if task == "hc":
            if r.get("hc") is None or r["maturity"] >= day:
                continue
        elif (
            not r.get(task + "_clock")
            or r[task + "_clock"] >= day
            or (r.get("delist") and r["delist"] <= r[task + "_end"])
        ):
            continue
        out.append(r)
    return out


def fit(train, test, cols, task, meta, logs):
    binary = task == "hc"
    usable = [
        k for k in cols if len({r["code"] for r in train if r.get(k) is not None}) >= 3
    ]
    if (
        (binary and not enough(train))
        or len(train) < 12
        or len({r["code"] for r in train}) < 3
    ):
        logs.append(dict(meta, status="训练不足"))
        return [None] * len(test)
    a, b, params = scale(train, test, usable)
    if binary:
        y = [int(t["hc"]) for t in train]
    else:
        y = [[t[task + "_" + k] / t["scale"] for k in KEYS] for t in train]
    model = Ridge(alpha=10).fit(a, y)
    logs.append(
        dict(
            meta,
            status="已拟合",
            used=" ".join(params),
            params=json.dumps(params),
            coef=json.dumps(model.coef_.tolist()),
            intercept=json.dumps(model.intercept_.tolist()),
        )
    )
    pred = model.predict(b)
    return (np.clip(pred, 0, 1) if binary else pred).tolist()


def estimate(train, test, meta, out):
    task = meta["task"]
    binary = task == "hc"
    codes = sorted({r["code"] for r in train})
    folds = {c: i % 3 for i, c in enumerate(codes)}
    clock = "maturity" if binary else task + "_clock"
    for r in train:
        out["切分"].append(
            dict(meta, id=r["id"], mature=r[clock], fold=folds[r["code"]])
        )
    for arm in ARMS:
        spec = dict(meta, arm=arm)
        cols = [k for name in arm for k in GROUPS[name]]
        scores = fit(train, test, cols, task, dict(spec, fold="全"), out["参数"])
        used = out["参数"][-1].get("used", "").split()
        if binary:
            pred = {}
            for i in range(3):
                a = [r for r in train if folds[r["code"]] != i]
                b = [r for r in train if folds[r["code"]] == i]
                if not b:
                    continue
                p = fit(a, b, cols, task, dict(spec, fold=i), out["参数"])
                for r, v in zip(b, p):
                    pred[r["id"]] = v
                    out["折外"].append(
                        dict(spec, id=r["id"], fold=i, score=v, hc=r["hc"])
                    )
            y = [int(r["hc"]) for r in train]
            info = threshold(y, [pred[r["id"]] for r in train])
            prior = sum(y) / len(y) if y else None
            out["阈值"].append(
                dict(spec, **support(train), **info, prior=prior, used=" ".join(used))
            )
        for r, score in zip(test, scores):
            item = out["逐笔"][r["id"], arm]
            item[task + "_active"] = "".join(
                g for g in arm if set(GROUPS[g]) & set(used)
            )
            if binary:
                item.update(status=info["status"], score=score, prior=prior)
                if "limit" in info and score is not None:
                    item["boundary"] = int(score > info["limit"])
                    if info["status"] == "正式":
                        item.update(
                            call=item["boundary"],
                            prob=1
                            / (1 + exp(-info["intercept"] - info["slope"] * score)),
                        )
            elif score is not None:
                for k, s in zip(KEYS, score):
                    item[task + "_" + k] = s * r["scale"]


def calculate(obs, horizon, day):
    test = [
        r
        for r in obs
        if r["role"] != "训练"
        and r["day"] == day
        and r["horizon"] == horizon
        and not r["problem"]
    ]
    out = defaultdict(list)
    out["逐笔"] = {}
    for r in test:
        base = {
            k: r.get(k)
            for k in (
                "id",
                "code",
                "role",
                "sector",
                "short",
                "day",
                "horizon",
                "coverage",
                "hc",
                "end",
            )
        }
        base["outcome"] = r["status"]
        for m in ORIGINAL:
            x = dict(base, arm=m, status="路径", call=r[m])
            for task in ("q", "rest"):
                for k in KEYS:
                    key = task + "_" + k
                    x[key] = r[m + "_" + key]
            out["逐笔"][r["id"], m] = x
        for arm in ARMS:
            out["逐笔"][r["id"], arm] = dict(base, arm=arm)
    for task in ["hc", "q", "rest"]:
        meta = dict(horizon=horizon, day=day, task=task)
        estimate(training(obs, horizon, day, task), test, meta, out)
    out["逐笔"] = list(out["逐笔"].values())
    return out


def main():
    obs = load()
    result = defaultdict(list)
    for h, d in sorted(
        {
            (r["horizon"], r["day"])
            for r in obs
            if r["role"] != "训练" and not r["problem"] and r["origin"] <= "20220630"
        }
    ):
        p = ROOT / "fits" / (h + d + ".json")
        if not p.exists():
            atomic_json(p, calculate(obs, h, d))
        for key, rows in read(p).items():
            result[key].extend(rows)
    for k, v in result.items():
        save(k, v)
    print({k: len(v) for k, v in result.items()})
