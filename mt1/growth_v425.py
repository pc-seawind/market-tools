"""V4.25 协调端：分片可见信息、按截点拟合、封存预测、最后揭盲。"""

from collections import defaultdict
import sys
from .growth_v425_sources import (
    ARCHIVE,
    DOC,
    ROOT,
    OLD,
    FREEZE,
    VERSION,
    PREV,
    table,
    read,
    atomic_json,
    save,
    register,
    lock,
    now,
)
from .growth_v425_dispatch import dispatch
from .growth_v424 import by_code, outcome, training, path_table
from .growth_v424_model import Fit
from . import growth_v424_worker, growth_v425_worker
from .growth_v425_model import inputs, labels, enough, eligible, infer, Direct, MODELS
from .growth_v425_report import report

HORIZONS = (1, 3, 5)


def jobs(events):
    versions = by_code(table(DOC / "原始版本.csv"))
    names = by_code(table(DOC / "名单.csv"))
    old = {
        r["code"]
        for r in table(PREV / "名单.csv")
        if r["layer"] == "原库" and not r["reason"]
    }
    for c in sorted(old | set(names)):
        roster = []
        prior = None
        if c in old:
            d = read(ARCHIVE / "pit/results" / (c + ".json"))
            prior = dict(
                code=c,
                first=d["first"],
                origins=[o for o in d["origins"] if o["meta"]["layer"] == "原库"],
            )
        for m in names[c]:
            if m["reason"]:
                continue
            age = (
                int(m["cut"][:4])
                - int(m["list_date"][:4])
                - int(m["cut"][4:] < m["list_date"][4:])
            )
            y = int(m["year"])
            roster.append(
                dict(
                    code=c,
                    year=y,
                    cut=m["cut"],
                    age=age,
                    short=int(age <= 3),
                    group=m["group"],
                    layer="新留出",
                    split="晚" if y >= 2020 else "早",
                    delist=m["delist_date"],
                    name=m["name"],
                )
            )
        yield (
            c,
            dict(
                versions=versions[c],
                prior=prior,
                events=events[c],
                roster=roster,
                freeze=FREEZE,
            ),
        )


def receipt(stage, panels, **extra):
    folder = ROOT / stage
    log = {
        k: [read(p) for p in sorted((folder / k).glob("*.json"))]
        for k in ("hosts", "errors", "runs")
    }
    log["items"] = [
        {
            k: p[k]
            for k in (
                "code",
                "version",
                "host",
                "computed_at",
                "received_at",
                "seconds",
            )
        }
        for p in panels.values()
    ]
    atomic_json(DOC / (stage + "设备.json"), dict(log, **extra))


def pools(panels, events):
    old, blind, values, firsts, signals = [], [], [], [], []
    for c, p in panels.items():
        for y, r in p["first"].items():
            firsts.append(
                dict(code=c, year=y, reason=r["reason"], **(r["value"] or {}))
            )
        for o in p["origins"]:
            m = o["meta"]
            y = m["year"]
            o["id"] = f"{c}:{y}"
            for k in ("z", "a", "b"):
                if o[k]:
                    values.append(dict(code=c, year=y, cut=m["cut"], offset=k, **o[k]))
            if not m["problem"] and not m["missing"]:
                signals.append(
                    dict(id=o["id"], cut=m["cut"], layer=m["layer"], **inputs(o))
                )
            if m["layer"] == "原库":
                o["obs"] = {}
                for t in range(1, 7):
                    obs, path = outcome(m, p["first"], events[c], t)
                    o["obs"][0, t] = dict(obs, path=path)
                old.append(o)
            else:
                blind.append(o)
    save("截面", values)
    save("首报", firsts)
    save("领先输入", signals)
    old.sort(key=lambda o: o["id"])
    return old, blind


def samples(old):
    steps = defaultdict(list)
    for o in old:
        m = o["meta"]
        if m["problem"] or m["missing"]:
            continue
        x = inputs(o)
        for t in range(1, 7):
            obs = o["obs"][0, t]
            path = obs["path"]
            if obs["status"] != "可比" or path[-1]["missing"]:
                continue
            r = dict(
                code=m["code"],
                id=o["id"],
                label=obs["label"],
                x=x,
                y=path[-1],
                s0=o["b"]["s"],
            )
            if t - 1 in HORIZONS:
                r["truth"] = labels(o["a"], o["b"], path)
            steps[t].append(r)
    return steps


def train_at(cut, trans, steps):
    plans = []
    for t in range(7):
        pool = eligible(steps[t] if t else trans, cut)
        meta = dict(
            cut=cut,
            t=t,
            n=len(pool),
            firms=len({r["code"] for r in pool}),
            latest=max((r["label"] for r in pool), default=None),
            ids=";".join(r["id"] for r in pool),
        )
        fit = None
        if enough(pool):
            if t:
                fit = Direct(pool)
                meta.update(scale=fit.scale, params=fit.params)
            else:
                fit = Fit(pool, "近邻")
                meta.update(params=fit.params)
        plans.append((meta, fit))
    return plans


def project(old, blind):
    trans = training(old)
    steps = samples(old)
    save(
        "训练转移",
        (
            dict(id=r["id"], t=t, label=r["label"], **r.get("truth", {}))
            for t, rows in [(0, trans), *steps.items()]
            for r in rows
        ),
    )
    groups = defaultdict(list)
    for o in blind:
        if not o["meta"]["problem"]:
            groups[o["meta"]["cut"]].append(o)
    added = 0
    splits = []
    for cut, items in sorted(groups.items()):
        index = ROOT / "split" / (cut + ".json")
        pending = [
            o for o in items if not (ROOT / "fits" / (o["id"] + ".json")).exists()
        ]
        if pending:
            plans = train_at(cut, trans, steps)
            atomic_json(index, [r for r, _ in plans])
            for o in pending:
                d = infer(o, plans[0][1], [fit for _, fit in plans[1:]])
                atomic_json(
                    ROOT / "fits" / (o["id"] + ".json"),
                    dict(d, at=now(), version=VERSION),
                )
                added += 1
        splits.extend(read(index))
        for o in items:
            o["fit"] = read(ROOT / "fits" / (o["id"] + ".json"))
    save("训练切分", splits)
    return added


def evaluate(blind, panels, events):
    manifest, detail, annual, pending, probs = [], [], [], [], []
    for o in blind:
        m = o["meta"]
        c = m["code"]
        fit = o.get("fit", {})
        predictions = fit.get("paths", {})
        truth = []
        for t in range(1, 7):
            state, path = outcome(m, panels[c]["first"], events[c], t)
            if path:
                truth = path
            if t - 1 not in HORIZONS:
                continue
            h = t - 1
            ready = {k: v[:t] for k, v in predictions.items() if len(v) >= t}
            base = dict(
                m,
                h=h,
                first=m["year"] + 2,
                end=m["year"] + t,
                **state,
                common=int(len(ready) == len(MODELS) and bool(path)),
            )
            issue = m["problem"] or (
                ("明细缺:" + m["missing"])
                if m["missing"]
                else "训练不足"
                if len(ready) < len(MODELS)
                else ""
            )
            manifest.append(dict(base, models=";".join(ready), issue=issue))
            if path:
                actual = labels(o["a"], o["b"], path)
                for p in fit["probs"]:
                    if p["h"] == h:
                        probs.append(
                            dict(
                                base,
                                **{"a_" + k: v for k, v in actual.items()},
                                **{"prob": p},
                            )
                        )
            for model, v in ready.items():
                guess = labels(o["a"], o["b"], v)
                if not path:
                    pending.append(dict(base, model=model, **guess))
                    continue
                row = dict(base, model=model, s0=o["b"]["s"])
                for k, value in actual.items():
                    row["a_" + k], row["p_" + k] = value, guess[k]
                row["loss"] = (
                    sum(abs(guess[k] - actual[k]) for k in ("s", "op", "cash"))
                    / row["s0"]
                    / 3
                )
                detail.append(row)
        if predictions:
            annual.extend(path_table(o, dict(predictions, 实绩=truth)))
    save("进出", manifest)
    save("逐笔", detail)
    save("年度路径", annual)
    save("未到期及删失", pending)
    save(
        "经验频率",
        ({**{k: v for k, v in r.items() if k != "prob"}, **r["prob"]} for r in probs),
    )
    report(manifest, detail, probs)


def main():
    with lock(ROOT, blocking=False):
        if sys.argv[1:] == ["register"]:
            register()
            return
        events = by_code(
            table(OLD.parent / "growth-v40/scope.csv")
            + table(OLD / "边界.csv")
            + table(DOC / "边界.csv"),
            "ticker",
        )
        panels = dispatch(
            ROOT,
            "pit",
            growth_v424_worker,
            jobs(events),
            layers=(growth_v425_worker,),
            version=VERSION,
        )
        old, blind = pools(panels, events)
        n = project(old, blind)
        receipt("pit", panels, at=now(), new_fits=n, origins=len(blind))
        print("新预测", n, flush=True)
        if sys.argv[1:] != ["predict"]:
            evaluate(blind, panels, events)


if __name__ == "__main__":
    main()
