"""V4.24 只读研究协调端。python3 -m mt1.growth_v424 [register]。"""

from collections import defaultdict
import sys
from .growth_v424_sources import (
    ROOT,
    DOC,
    OLD,
    FREEZE,
    calendar,
    table,
    save,
    register,
    lock,
    read,
)
from .growth_v424_model import (
    BASE,
    LEARN,
    MODELS,
    Fit,
    features,
    legacy,
    predict,
    target,
    bridge,
    summary,
)
from . import growth_v424_worker as worker
from .value_v216 import dispatch
from .data import atomic_json
from .value_note_source import now

WINDOWS = [(s, h) for s in (0, 1) for h in (1, 3, 5)]
VERSION = "mt1.v4.24.0"


def by_code(rows, key="code"):
    grouped = defaultdict(list)
    for r in rows:
        grouped[r[key]].append(r)
    return grouped


def jobs(events):
    versions = by_code(table(DOC / "原始版本.csv"))
    names = by_code(table(DOC / "名单.csv"))
    observe = read(OLD.parent / "growth-v421/输入.json")
    previous = {
        (r["code"], int(r["year"])): r["layer"] for r in table(OLD / "候选.csv")
    }
    for c in sorted(versions):
        roster = []
        for m in names[c]:
            if m["reason"] or m["layer"] not in ("原库", "新增"):
                continue
            y = int(m["year"])
            age = int(m["cut"][:4]) - int(m["list_date"][:4])
            age -= int(m["cut"][4:] < m["list_date"][4:])
            roster.append(
                dict(
                    code=c,
                    year=y,
                    cut=m["cut"],
                    age=age,
                    group=m["group"],
                    layer=m["layer"],
                    split=("新增晚" if y >= 2020 else "新增早")
                    if m["layer"] == "新增"
                    else {"主": "旧主", "退市压力": "旧压力"}.get(
                        previous.get((c, y)), "旧扩窗"
                    ),
                    delist=m["delist_date"],
                )
            )
        if c in observe:
            roster.append(
                dict(code=c, year=2025, cut=FREEZE, layer="观察", split="八股")
            )
        yield (
            c,
            dict(roster=roster, versions=versions[c], events=events[c], freeze=FREEZE),
        )


def outcome(m, first, events, n):
    y = m["year"]
    due = calendar(y + n)
    meta = dict(maturity=due, label=None)
    if m["problem"]:
        return dict(meta, status=m["problem"]), []
    if due > FREEZE:
        return dict(meta, status="未成熟"), []
    if m["delist"] and m["delist"] <= f"{y + n}1231":
        return dict(meta, status="退市删失"), []
    if any(y < int(r["year"]) <= y + n and r["public_by"] <= FREEZE for r in events):
        return dict(meta, status="跨重组"), []
    path = []
    for t in range(y + 1, y + n + 1):
        v = first.get(str(t))
        if not v or not v["value"]:
            return dict(meta, status=f"删失{t}:" + (v["reason"] if v else "无表")), []
        path.append(v["value"])
    return dict(meta, status="可比", label=max([due] + [p["at"] for p in path])), path


def assemble(panels, events):
    cases = []
    all_first = []
    anchors = []
    for c, panel in panels.items():
        for y, d in panel["first"].items():
            all_first.append(
                dict(code=c, year=y, reason=d["reason"], **(d["value"] or {}))
            )
        for o in panel["origins"]:
            m = o["meta"]
            for k in ("z", "a", "b"):
                if o[k]:
                    anchors.append(
                        dict(code=c, year=m["year"], cut=m["cut"], offset=k, **o[k])
                    )
            if m["split"] == "八股":
                continue
            obs = {}
            for skip, h in WINDOWS:
                state, path = outcome(m, panel["first"], events[c], skip + h)
                obs[skip, h] = dict(state, path=path)
            cases.append(dict(o, obs=obs, id=f"{c}:{m['year']}"))
    save("首报", all_first)
    save("可见截面", anchors)
    return cases


def training(cases):
    """每行代表一个真实转移。成熟时间不缩短，不要求下一年度以后存续。"""
    out = []
    for o in cases:
        m = o["meta"]
        obs = o["obs"][0, 1]
        if m["layer"] != "原库" or obs["status"] != "可比" or m["missing"]:
            continue
        y = obs["path"][0]
        if y["missing"]:
            continue
        out.append(
            dict(
                id=o["id"],
                code=m["code"],
                label=obs["label"],
                features=features(o["a"], o["b"], o["z"]),
                target=target(o["b"], y),
            )
        )
    return out


def allowed(train, m):
    return [r for r in train if r["code"] != m["code"] and r["label"] < m["cut"]]


def simulate(o, train):
    m = o["meta"]
    pool = allowed(train, m)
    firms = len({r["code"] for r in pool})
    split = dict(
        code=m["code"],
        year=m["year"],
        cut=m["cut"],
        n=len(pool),
        firms=firms,
        latest=max((r["label"] for r in pool), default=None),
        ids=";".join(r["id"] for r in pool),
    )
    a, b = o["a"], o["b"]
    paths = {model: legacy(a, b, model) for model in BASE}
    if m["missing"]:
        split["limit"] = "起点明细缺:" + m["missing"]
    elif len(pool) < 12 or firms < 6:
        split["limit"] = "训练不足"
    else:
        split["limit"] = ""
        for model in LEARN:
            paths[model] = predict(Fit(pool, model), o["z"], a, b)
        if len(paths["生命周期"]) < 6:
            split["stage_stop"] = len(paths["生命周期"]) + 1
    return dict(split=split, paths=paths)


def project(cases, train):
    """先独立保存预测，未到期和后来退市也照做，不给模型传未来列。"""
    count = 0
    for o in cases:
        m = o["meta"]
        if m["problem"]:
            continue
        f = ROOT / "fits" / (o["id"] + ".json")
        if not f.exists():
            data = simulate({k: o[k] for k in ("meta", "z", "a", "b")}, train)
            atomic_json(f, dict(data, version=VERSION, at=now()))
            count += 1
        o["fit"] = read(f)
    return count


def path_table(o, paths):
    m = o["meta"]
    for model, path in paths.items():
        cum = gap = 0
        a, b = o["a"], o["b"]
        for t, y in enumerate(path, 1):
            g = y["s"] / b["s"] - 1
            cum += y["cash"]
            gap = max(gap, -cum)
            yield dict(
                code=m["code"],
                year=m["year"],
                model=model,
                t=t,
                fy=m["year"] + t,
                yoy=g,
                change=g - (b["s"] / a["s"] - 1),
                cum=cum,
                peak_gap=gap,
                **bridge(b, y),
                **y,
            )
            a, b = b, y


def grade(m, a, b, path, pred, skip):
    truth = summary(a, b, path, skip)
    guess = summary(a, b, pred, skip)
    row = dict(m, s0=b["s"])
    for k, v in truth.items():
        row["a_" + k] = v
        row["p_" + k] = guess[k]
    errors = [abs(truth[k] - guess[k]) / b["s"] for k in ("s", "op", "cash")]
    row["loss"] = sum(errors) / 3
    return row


def evaluate(cases):
    manifest, detail, paths, roll, predictions = [], [], [], [], []
    for o in cases:
        m = o["meta"]
        projections = {}
        if "fit" in o:
            fit = o["fit"]
            roll.append(fit["split"])
            projections = fit["paths"]
            paths.extend(path_table(o, projections))
            actual = []
            for n in range(1, 7):
                if o["obs"][0, 1]["status"] != "可比":
                    break
                # 只展示已有完整窗口所用的实际值，1/3/5和桥覆盖步长1..6
                window = next(v for (s, h), v in o["obs"].items() if s + h == n)
                if not window["path"]:
                    break
                actual = window["path"]
            paths.extend(path_table(o, {"实绩": actual}))
        for (skip, h), obs in o["obs"].items():
            n = h + skip
            ready = [k for k, v in projections.items() if len(v) >= n]
            paired = len(ready) == len(MODELS) and obs["status"] == "可比"
            meta = dict(
                m,
                window="完整" if skip else "年报",
                h=h,
                first=m["year"] + 1 + skip,
                end=m["year"] + n,
                label=obs["label"],
                paired=int(paired),
            )
            reason = ""
            if not m["problem"] and len(ready) < len(MODELS):
                reason = fit["split"]["limit"] or "阶段无同类"
            manifest.append(
                dict(
                    meta,
                    status=obs["status"],
                    maturity=obs["maturity"],
                    models=";".join(ready),
                    train_issue=reason,
                )
            )
            for model in ready:
                if obs["status"] != "可比":
                    predictions.append(
                        dict(
                            code=m["code"],
                            year=m["year"],
                            window=meta["window"],
                            h=h,
                            model=model,
                            status=obs["status"],
                            **summary(o["a"], o["b"], projections[model][:n], skip),
                        )
                    )
                    continue
                r = grade(
                    dict(meta, model=model),
                    o["a"],
                    o["b"],
                    obs["path"],
                    projections[model][:n],
                    skip,
                )
                detail.append(r)
    save("训练切分", roll)
    save("年度路径", paths)
    save("进出", manifest)
    save("逐笔", detail)
    save("待揭晓与删失预测", predictions)
    return manifest, detail


def main():
    from .growth_v424_report import report
    from .growth_v424_eight import current

    with lock(ROOT, blocking=False):
        events = by_code(
            table(OLD.parent / "growth-v40/scope.csv") + table(OLD / "边界.csv"),
            "ticker",
        )
        panels = dispatch(ROOT, "pit", worker, jobs(events), version=VERSION)
        cases = assemble(panels, events)
        train = training(cases)
        save(
            "训练转移",
            (
                dict(
                    id=r["id"], label=r["label"], stage=r["features"][0], **r["target"]
                )
                for r in train
            ),
        )
        new = project(cases, train)
        manifest, detail = evaluate(cases)
        report(cases, manifest, detail)
        current(panels)
        base = ROOT / "pit"
        receipt = {
            k: [read(p) for p in sorted((base / k).glob("*.json"))]
            for k in ("hosts", "errors", "runs")
        }
        receipt["items"] = [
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
        receipt["coordinator"] = dict(
            at=now(), new_fits=new, origins=len(cases), transitions=len(train)
        )
        atomic_json(DOC / "设备.json", receipt)
        print(receipt["coordinator"])


if __name__ == "__main__":
    if sys.argv[1:] == ["register"]:
        with lock(ROOT, blocking=False):
            register()
    else:
        main()
