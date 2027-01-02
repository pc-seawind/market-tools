"""协调端只读425断点；新公司、旧公司新增起点由CPU分片生成。"""

from collections import defaultdict
from . import growth_v424_worker, growth_v425_worker
from .growth_v424 import by_code, outcome, training
from .growth_v423_sources import member, calendar
from .growth_v425_dispatch import dispatch
from .growth_v425_model import inputs, labels
from .growth_v425_sources import FREEZE, atomic_json
from .growth_v426_sources import (
    DOC,
    ROOT,
    ARCH,
    OLD,
    PREV,
    KNOWN,
    VERSION,
    save,
    read,
    table,
)

H = (1, 3, 5)
TASKS = (
    "hc",
    "high",
    "sustain",
    "leap",
    "persist",
    "positive",
    "funded",
    "joint",
    "stall",
)
AMT = ("s", "op", "cash")


def flags(a, b, path):
    summary = labels(a, b, path)
    start, end = path[0], path[-1]
    summary["leap"] = int(
        end["op"] > 0 and end["op"] / end["s"] - start["op"] / start["s"] >= 0.05
    )
    return {k: summary[k] for k in TASKS}


def events(old=False):
    paths = [OLD.parent / "growth-v40/scope.csv", OLD / "边界.csv", KNOWN / "边界.csv"]
    if not old:
        paths.append(DOC / "边界.csv")
    return by_code([r for p in paths for r in table(p)], "ticker")


def meta(m, layer):
    cut = m["cut"]
    age = int(cut[:4]) - int(m["list_date"][:4]) - int(cut[4:] < m["list_date"][4:])
    return dict(
        code=m["code"],
        name=m["name"],
        year=int(m["year"]),
        cut=cut,
        layer=layer,
        age=age,
        short=int(age <= 3),
        group=m["group"],
        delist=m["delist_date"],
        out_date=m["out_date"],
    )


def jobs(extend):
    years, version = defaultdict(list), defaultdict(list)
    changes = events(extend)
    if extend:
        known = history_codes()
        for r in table(OLD / "行业区间.csv"):
            c = r["ts_code"]
            if member(r, calendar(2012)) and c in known:
                years[c].append(
                    meta(dict(r, code=c, year=2012, cut=calendar(2012)), "X12")
                )
        for d in (PREV, KNOWN):
            for r in table(d / "原始版本.csv"):
                if r["code"] in years and r["year"] in ("2011", "2012"):
                    version[r["code"]].append(
                        dict.fromkeys(growth_v425_worker.EXTRA25, "") | r
                    )
    else:
        for m in table(DOC / "名单.csv"):
            if not m["reason"]:
                years[m["code"]].append(meta(m, "独立"))
        version = by_code(table(DOC / "原始版本.csv"))
    for c in sorted(years):
        yield (
            c,
            dict(
                versions=version[c],
                prior=None,
                events=changes[c],
                roster=years[c],
                freeze=FREEZE,
            ),
        )


def history_codes():
    return {
        r["code"]
        for r in table(PREV / "名单.csv")
        if r["layer"] == "原库" and not r["reason"]
    } | {r["code"] for r in table(KNOWN / "名单.csv")}


def receipt(stage, panels):
    folder = ROOT / stage
    log = {
        key: [read(p) for p in sorted((folder / key).glob("*.json"))]
        for key in ("hosts", "errors", "runs")
    }
    log["items"] = [
        {
            k: r[k]
            for k in (
                "code",
                "version",
                "host",
                "computed_at",
                "received_at",
                "seconds",
            )
        }
        for r in panels.values()
    ]
    atomic_json(DOC / (stage + "设备.json"), log)


def shard(extend):
    stage = "fy12" if extend else "pit"
    result = dispatch(
        ROOT,
        stage,
        growth_v424_worker,
        jobs(extend),
        layers=(growth_v425_worker,),
        version=VERSION,
    )
    receipt(stage, result)
    return result


def hist():
    return {
        c: read(ARCH / "pit/results" / (c + ".json")) for c in sorted(history_codes())
    }


def origins(panels):
    for c, panel in panels.items():
        for o in panel["origins"]:
            yield dict(o, id=f"{c}:{o['meta']['year']}")


def training_sets():
    panels = hist()
    changes = events(True)
    earlier = {p.stem: read(p) for p in sorted((ROOT / "fy12/results").glob("*.json"))}
    rows = defaultdict(lambda: defaultdict(list))
    # FY12 的终点从425同股首报取，不从此次补的两年原点倒推。
    for o in sorted([*origins(panels), *origins(earlier)], key=lambda o: o["id"]):
        m = o["meta"]
        if m["problem"] or m["missing"]:
            continue
        c = m["code"]
        x = inputs(o)
        for t in range(1, 7):
            state, path = outcome(m, panels[c]["first"], changes[c], t)
            if not path or path[-1]["missing"]:
                continue
            y = path[-1]
            s0 = o["b"]["s"]
            raw = {k: y[k] / s0 for k in AMT}
            raw["yoy"] = y["s"] / (path[-2]["s"] if t > 1 else s0) - 1
            result = {}
            if t - 1 in H:
                raw["g"] = (y["s"] / path[0]["s"]) ** (1 / (t - 1)) - 1
                result = labels(o["a"], o["b"], path) | flags(o["a"], o["b"], path)
            item = dict(
                code=c, id=o["id"], label=state["label"], x=x, y=y, s0=s0, targets=raw
            )
            if result:
                item["truth"] = result
            for pool in ("A", "X") if m["layer"] == "原库" else ("X",):
                rows[pool][t].append(item)
                if t == 1:
                    src = dict(
                        o,
                        meta=dict(m, layer="原库"),
                        obs={(0, 1): dict(state, path=path)},
                    )
                    rows[pool][0].extend(training([src]))
    return rows


def visible(panels):
    # 留出推断不接收首报、退出或事件日期；425已揭盲仅回放原95点。
    old = {
        r["code"] + ":" + r["year"]
        for r in table(KNOWN / "逐笔.csv")
        if r["model"] == "BTOL"
        and r["split"] == "晚"
        and r["h"] == "3"
        and r["common"] == "1"
    }
    for kind, source in [("独立", panels), ("已见", hist())]:
        for o in origins(source):
            m = o["meta"]
            if kind == "已见" and o["id"] not in old:
                continue
            if not m["problem"]:
                yield dict(
                    o,
                    meta={k: m[k] for k in ("cut", "group", "code", "year")},
                    kind=kind,
                )


def materialize():
    panels = shard(False)
    save(
        "截面",
        (
            dict(id=o["id"], cut=o["meta"]["cut"], offset=k, **o[k])
            for o in origins(panels)
            for k in ("z", "a", "b")
            if o[k]
        ),
    )
    save(
        "首报",
        (
            dict(code=c, year=y, reason=r["reason"], **(r["value"] or {}))
            for c, d in panels.items()
            for y, r in d["first"].items()
        ),
    )
    atomic_json(ROOT / "visible.json", list(visible(panels)))


if __name__ == "__main__":
    import sys
    from .research_work import lock

    with lock(ROOT / "panels", blocking=False):
        if sys.argv[1:] == ["extend"]:
            add = shard(True)
            save(
                "补原点",
                (
                    dict(o["meta"], id=o["id"], offset=k, **(o[k] or {}))
                    for o in origins(add)
                    for k in ("a", "b")
                ),
            )
        elif sys.argv[1:] == ["pit"]:
            materialize()
        else:
            raise SystemExit("extend | pit")
