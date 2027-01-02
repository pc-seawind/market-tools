"""单独揭盲：封存预测 + 初报。无训练或网络调用。"""

from .growth_v424 import outcome
from .growth_v425_sources import lock, now, atomic_json
from .growth_v426_sources import ROOT, DOC, table, read, save
from .growth_v426_panel import hist, origins, events, flags, AMT, H
from .growth_v426_report import summarize
from .growth_v426_shadow import diagnostics

BASE = ("外推", "422P", "近邻A", "BTOLA")
ML = ("RFA", "GBA")
FULL = BASE + ("近邻X", "BTOLX") + ML + ("RFX", "GBX")
OLD = BASE + ML


def point(path):
    start, end = path[0], path[-1]
    return dict(
        **{k: end[k] for k in AMT},
        **{k + "_bridge": start[k] for k in AMT},
        implied=(end["s"] / start["s"]) ** (1 / (len(path) - 1)) - 1,
        cum=sum(r["cash"] for r in path[1:]),
    )


def baseline_notes():
    return {
        (r["pool"], r["cut"], int(r["t"]) - 1, r["task"]): r
        for r in table(DOC / "阈值.csv")
        if r["algorithm"] == "RF"
    }


def actual_for(path, b, t):
    if not path:
        return {}
    out = {k: path[-1][k] for k in AMT}
    out["yoy"] = path[-1]["s"] / (path[-2]["s"] if t > 1 else b["s"]) - 1
    if t - 1 in H:
        out["g"] = (path[-1]["s"] / path[0]["s"]) ** (1 / (t - 1)) - 1
    return out


def reveal():
    registered = {
        r["id"]: read(ROOT / "predictions" / (r["id"] + ".json"))
        for r in table(DOC / "预测封存.csv")
    }
    panels = {
        c: read(ROOT / "pit/results" / (c + ".json"))
        for c in sorted({r["code"] for r in table(DOC / "名单.csv") if not r["reason"]})
    }
    changes = events()
    manifest, details, annual, quant, classes, miss = [], [], [], [], [], []
    notes = baseline_notes()
    for seen, source in [(False, panels), (True, hist())]:
        for o in origins(source):
            ident, m = o["id"], o["meta"]
            if seen and ident not in registered:
                continue
            c, y = m["code"], m["year"]
            split = "已见" if seen else "晚" if y >= 2020 else "早"
            meta = dict(
                id=ident, code=c, year=y, cut=m["cut"], split=split, group=m["group"]
            )
            d = (
                registered[ident]
                if not m["problem"]
                else dict(paths={}, classes=[], dist=[])
            )
            b = o["b"]
            scale = b["s"] if b else None
            models = OLD if seen else FULL
            pools = ("A",) if seen else ("A", "X")
            paths = {
                k: [{v: r[v] for v in AMT} for r in p] for k, p in d["paths"].items()
            }
            for r in d["dist"]:
                k, t = r["target"], r["t"]
                if k not in AMT:
                    continue
                for method in ("RF", "GB"):
                    p = paths.setdefault(method + r["pool"], [])
                    if len(p) < t:
                        p.append({})
                    p[t - 1][k] = r[method] * scale
            for t in range(1, 5 if seen else 7):
                state, path = outcome(m, source[c]["first"], changes[c], t)
                measured = actual_for(path, b, t)
                step = dict(meta, t=t, fy=y + t, s0=scale, **state)
                for name, p in paths.items():
                    if len(p) >= t:
                        rec = dict(step, model=name, **p[t - 1])
                        rec["yoy"] = rec["s"] / (p[t - 2]["s"] if t > 1 else b["s"]) - 1
                        for k in (*AMT, "yoy"):
                            rec["a_" + k] = measured.get(k)
                        if name.startswith(("近邻", "BTOL")):
                            rec["neighbors"] = d["paths"][name][t - 1]["neighbors"]
                        annual.append(rec)
                for r in d["dist"]:
                    if r["t"] != t:
                        continue
                    k = r["target"]
                    mul = scale if k in AMT else 1
                    values = {
                        key: v * mul
                        for key, v in r.items()
                        if key not in ("pool", "target", "t", "crossed")
                    }
                    quant.append(
                        dict(
                            step,
                            target=k,
                            pool=r["pool"],
                            actual=measured.get(k),
                            crossed=r["crossed"],
                            **values,
                        )
                    )
                h = t - 1
                if h not in H or (seen and h != 3):
                    continue
                base = dict(meta, h=h)
                ready = [k for k, p in paths.items() if len(p) >= t]
                row = dict(
                    m,
                    id=ident,
                    h=h,
                    first=y + 2,
                    end=y + t,
                    models=";".join(ready),
                    **state,
                )
                row["split"] = split
                row["point_common"] = int(bool(path) and set(models) <= set(ready))
                manifest.append(row)
                if not path:
                    continue
                outcomes = flags(o["a"], b, path)
                truth = point(path)
                direct = {
                    (r["pool"], method): r[method]
                    for r in d["dist"]
                    if r["t"] == t and r["target"] == "g"
                    for method in ("RF", "GB")
                }
                guesses = {}
                for model in ready:
                    amounts = point(paths[model][:t])
                    if model.startswith(("RF", "GB")):
                        amounts["direct"] = direct[model[-1], model[:2]]
                    else:
                        guesses[model] = flags(o["a"], b, d["paths"][model][:t])
                    details.append(
                        dict(
                            base,
                            model=model,
                            s0=scale,
                            common=row["point_common"],
                            **amounts,
                            **{"a_" + k: v for k, v in truth.items()},
                        )
                    )
                estimates = {
                    (r["model"], r["task"]): r for r in d["classes"] if r["h"] == h
                }
                for k, a in outcomes.items():
                    lines = [
                        dict(
                            base,
                            task=k,
                            model=name,
                            actual=a,
                            decision=g[k],
                            status="点路径",
                        )
                        for name, g in guesses.items()
                    ]
                    for pool in pools:
                        note = notes[pool, m["cut"], h, k]
                        if note["rate"]:
                            lines.append(
                                dict(
                                    base,
                                    task=k,
                                    model="率" + pool,
                                    actual=a,
                                    decision=None,
                                    p=float(note["rate"]),
                                    status="训练率",
                                )
                            )
                        for alg in ("RF", "GB"):
                            r = estimates.get((alg + pool, k))
                            if r:
                                lines.append(dict(base, actual=a, **r))
                    decisions = {
                        r["model"]: r["decision"]
                        for r in lines
                        if r["decision"] is not None
                    }
                    common = int(set(models) <= decisions.keys())
                    prob = int(
                        all(
                            (a + p, k) in estimates for a in ("RF", "GB") for p in pools
                        )
                    )
                    for line in lines:
                        classes.append(dict(line, common=common, prob_common=prob))
                    if k == "hc":
                        row["hc_common"] = common
                    if h == 3 and k in ("hc", "high", "stall"):
                        for model in ("BTOLA", "RFA", "RFX"):
                            if model not in decisions or decisions[model] == a:
                                continue
                            p = point(paths[model][:t])
                            z = estimates.get((model, k), {})
                            miss.append(
                                dict(
                                    base,
                                    task=k,
                                    model=model,
                                    side="FN" if a else "FP",
                                    common=common,
                                    actual_high=outcomes["high"],
                                    actual_cash=outcomes["positive"],
                                    a_growth=truth["implied"],
                                    a_cum=truth["cum"],
                                    a_op=truth["op"],
                                    a_bridge=truth["s_bridge"],
                                    growth=p["implied"],
                                    cum=p["cum"],
                                    op=p["op"],
                                    bridge=p["s_bridge"],
                                    p=z.get("p"),
                                    direct=direct.get((model[-1], model[:2])),
                                    stage=m["stage"],
                                    low=m["low"],
                                    jump=m["jump"],
                                )
                            )
    for name, data in [
        ("进出", manifest),
        ("点估逐笔", details),
        ("逐年", annual),
        ("分位逐笔", quant),
        ("分类逐笔", classes),
        ("误判", miss),
    ]:
        save(name, data)
    summarize(classes, details, quant, manifest)
    diagnostics(classes, details, FULL, OLD)
    atomic_json(
        ROOT / "runs" / (now() + "-eval.json"),
        dict(
            at=now(), origins=len(registered), classes=len(classes), points=len(details)
        ),
    )


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        reveal()
