"""补记：连续标签单行业 vs 同层合并 vs 等行数同层合并，原季岭参数不变。"""

from collections import defaultdict
import numpy as np
from sklearn.linear_model import Ridge
from .growth_v427_sources import ROOT, DOC, save, read, table
from .growth_v427_fit import scale, matrix, BASIC, TARGETS
from .growth_v427_report import index, errors
from .data import atomic_json
from .growth_v427_withdraw import as_of


def fit(tr, te, tag):
    n = len(tr)
    info = dict(
        tag, n=n, firms=len({r["code"] for r in tr}), ids=";".join(r["id"] for r in tr)
    )
    if n < 12 or info["firms"] < 3:
        return info, None
    a, b, param = scale(tr, te, BASIC + ["acc", "dop", "dcfo", "dnet", "mom"])
    model = Ridge(alpha=10).fit(a, matrix(tr, TARGETS[:4]))
    return info, model.predict(b)


def estimate(rows, day, h, changed, previous):
    tr = [
        r
        for r in rows
        if r["role"] == "训练" and r["status"] == "成熟" and r["maturity"] < day
    ]
    te = [r for r in rows if r["role"] != "训练" and r["cut"][:4] == day[:4]]
    # 纠正的两股均属消费电子、原代理层；已成功的证据层与其他行业独立拟合不重跑。
    splits = (
        [
            r
            for r in previous["splits"]
            if r["dated"] or r["model"] == "行业" and r["sector"] not in changed
        ]
        if previous
        else []
    )
    pred = [r for r in previous["pred"] if r["dated"]] if previous else []
    existing = (
        {r["id"]: r for r in previous["pred"] if not r["dated"]} if previous else {}
    )
    for proof in (False,) if previous else (False, True):
        pool = [r for r in tr if not proof or r["proof"] != "行业代理"]
        test = [r for r in te if not proof or r["proof"] != "行业代理"]
        for sector, subset in index(test, lambda r: r["sector"]).items():
            local = [r for r in pool if r["sector"] == sector]
            eq = [pool[i] for i in np.linspace(0, len(pool) - 1, len(local), dtype=int)]
            tag = dict(day=day, h=h, sector=sector, dated=int(proof))
            output = {}
            for model, train in [("行业", local), ("合并", pool), ("等量", eq)]:
                if previous and model == "行业" and sector not in changed:
                    output[model] = matrix(
                        [existing[r["id"]] for r in subset],
                        ["行业" + k for k in TARGETS[:4]],
                    )
                    continue
                meta, scores = fit(train, subset, dict(tag, model=model))
                splits.append(meta)
                if scores is not None:
                    output[model] = scores
            for i, r in enumerate(subset):
                pred.append(
                    dict(
                        tag,
                        role=r["role"],
                        id=r["id"],
                        code=r["code"],
                        status=r["status"],
                        **{k: r[k] for k in TARGETS[:4]},
                        **{
                            m + k: float(arr[i, j])
                            for m, arr in output.items()
                            for j, k in enumerate(TARGETS[:4])
                        },
                    )
                )
    return dict(splits=splits, pred=pred)


def main():
    x = {r["id"]: r for r in table(DOC / "可见.csv")}
    rows = defaultdict(list)
    for r in table(DOC / "实绩季.csv"):
        rows[r["h"]].append(x[r["id"]] | r)
    splits = []
    pred = []
    new = 0
    for h, data in rows.items():
        data.sort(key=lambda r: (r["cut"], r["code"]))
        for year in range(2021, 2026):
            p = ROOT / "sectors" / f"{year}-{h}.json"
            inputs, changed = as_of(data, str(year) + "0101", h)
            old = p
            if changed:
                p = p.with_name("asof-" + p.name)
            if p.exists():
                out = read(p)
            else:
                out = estimate(
                    inputs,
                    str(year) + "0101",
                    h,
                    changed,
                    read(old) if changed and old.exists() else None,
                )
                atomic_json(p, out)
                new += 1
            splits += out["splits"]
            pred += out["pred"]
    save("行业切分", splits)
    save("行业逐季", pred)
    analysis = []
    for keys, part in index(
        pred, lambda r: (r["sector"], r["role"], r["h"], r["dated"])
    ).items():
        sec, role, h, d = keys
        matured = [r for r in part if r["status"] == "成熟"]
        same = [
            r for r in matured if all(m + "dg" in r for m in ("行业", "合并", "等量"))
        ]
        for k in TARGETS[:4]:
            for m in ("行业", "合并", "等量"):
                analysis.append(
                    dict(
                        role=role,
                        sector=sec,
                        h=h,
                        dated=d,
                        metric=k,
                        model=m,
                        total=len(matured),
                        **errors(same, lambda r: r[m + k], lambda r: r["合并" + k], k),
                    )
                )
    save("行业比较", analysis)
    print("新增行业", new, len(pred))


def fill_consumer():
    """揭盲后仅补原实证空格，保留原结果，非盲测。"""
    x = {r["id"]: r for r in table(DOC / "可见.csv")}
    more = {r["code"]: r["clock"] for r in table(DOC / "消费补证.csv")}
    rows = defaultdict(list)
    for r in table(DOC / "实绩季.csv"):
        a = x[r["id"]]
        if a["sector"] == "消费电子" and (
            a["proof"] != "行业代理"
            or (a["code"] in more and a["cut"] >= more[a["code"]])
        ):
            rows[r["h"]].append(a | r)
    preds = []
    train = []
    for h, obs in rows.items():
        for year in range(2021, 2026):
            day = str(year) + "0101"
            inputs, changed = as_of(obs, day, h)
            tr = [
                r
                for r in inputs
                if r["role"] == "训练" and r["status"] == "成熟" and r["maturity"] < day
            ]
            te = [r for r in obs if r["role"] == "独立" and r["cut"][:4] == str(year)]
            if not te:
                continue
            dest = ROOT / "extra" / f"{day}-{h}.json"
            if changed:
                dest = dest.with_name("asof-" + dest.name)
            if not dest.exists():
                meta, scores = fit(tr, te, dict(h=h, day=day))
                result = []
                if scores is not None:
                    for i, r in enumerate(te):
                        result.append(
                            dict(
                                id=r["id"],
                                h=h,
                                day=day,
                                status=r["status"],
                                **{k: r[k] for k in TARGETS[:4]},
                                **{
                                    "industry_" + k: float(scores[i, j])
                                    for j, k in enumerate(TARGETS[:4])
                                },
                            )
                        )
                atomic_json(dest, dict(meta=meta, result=result))
            d = read(dest)
            train.append(d["meta"])
            preds.extend(d["result"])
    save("消费补切分", train)
    save("消费补预测", preds)
    print("消费补证", len(preds))
