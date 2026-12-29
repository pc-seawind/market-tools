"""增长连续性、增量资本效率、先验和现金检验。使用同一批已购建资产、应收和库存口径。"""

import sys
from collections import defaultdict, Counter
from pathlib import Path
from statistics import median, mean
from .growth_v411_panel import annual411, clean411
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .growth_v48 import write48
from .research_work import lock, read
from .value_note_source import now
from .data import atomic_json
from .value_v216 import dispatch
from . import (
    growth_v411_fit as fit,
    growth_v412_worker as assets,
    growth_v413_worker as engine,
)

VERSION = "mt1.growth.4.13"
INTENSITIES = ("kf", "kd", "ki")


def ratios413(b, s, c):
    return dict(kf=b["pfa"] / s, kd=b["recv"] / s, ki=b["stock"] / c)


def anchors413(p, q, events):
    for c, a in p.items():
        for y in range(2019, 2027):
            prior = [a.get(yr, {}) for yr in range(y - 3, y)]
            sep = q[c].get(str(y) + "0930", {})
            jun = q[c].get(str(y) + "0630", {})
            if "pfa" not in sep or "c" not in jun or not clean411(events, c, y - 3, y):
                continue
            s = 4 * (sep["s"] - jun["s"])
            costs = 4 * (sep["c"] - jun["c"])
            if s <= 0 or costs <= 0:
                continue
            start = dict(
                ticker=c,
                origin=y,
                group=sep["group"],
                held=sep["held"],
                at=max(sep["at"], jun["at"]),
                annual_q3=s,
                annual_q3_cost=costs,
                m9=sep["m"],
                ex=sep.get("ex"),
                **ratios413(sep, s, costs),
            )
            if all("pfa" in r for r in prior):
                history = [ratios413(r, r["s"], r["c"]) for r in prior]
                start.update(
                    at=max([start["at"]] + [r["at"] for r in prior]),
                    h=median(r["m"] for r in prior),
                )
                for k in INTENSITIES:
                    start["med_" + k] = median(r[k] for r in history)
                    start["dev_" + k] = start[k] - start["med_" + k]
            if start["at"] <= str(y) + "1228":
                yield start


def k_train413(anchors, p, events):
    for r in anchors:
        if "h" not in r or r["held"]:
            continue
        c = r["ticker"]
        y = r["origin"]
        for j in [1, 2, 3]:
            target = p[c].get(y + j)
            if not target or "pfa" not in target or not clean411(events, c, y, y + j):
                continue
            km = ratios413(target, target["s"], target["c"])
            yield dict(
                **r,
                horizon=j,
                label=target["at"],
                **{"next_" + k: km[k] - r["med_" + k] for k in INTENSITIES},
            )


def pair_test413(root, anchors, p, events):
    lookup = {(a["ticker"], a["origin"]): a for a in anchors}
    for r in table(root / "check/pairs.csv"):
        if not r["last1"] or not r["last2"]:
            continue
        c = r["ticker"]
        y = int(r["origin"])
        vals = {
            k: float(r[k]) for k in "p1 p2 m1 m2 g1 actual1 actual2 gm1 gm2".split()
        }
        a = lookup.get((c, y))
        prev = [p[c].get(u, {}) for u in range(y - 3, y)]
        if all("m" in v and v["at"] <= r["cut"] for v in prev) and clean411(
            events, c, y - 3, y
        ):
            vals["mref"] = median(v["m"] for v in prev)
        if "cash" in p[c][y + 2]:
            vals["cash"] = p[c][y + 2]["cash"]
        if "operating" in p[c][y + 2]:
            vals["op"] = p[c][y + 2]["operating"]
        if all("pfa" in p[c][j] for j in (y + 1, y + 2)):
            vals["dk"] = sum(p[c][y + 2][k] - p[c][y + 1][k] for k in ("wc", "pfa"))
        yield dict(
            ticker=c,
            origin=y,
            group=r["group"],
            held=r["held"] == "True",
            cut=r["cut"],
            known=r["known"],
            label=max(r["last2"], r["last1"]),
            a=a,
            **vals,
        )


def trails413(p, events):
    for c, series in p.items():
        for year, r in series.items():
            if (
                year - 1 not in series
                or r["held"]
                or not clean411(events, c, year - 1, year)
            ):
                continue
            seq = []
            for u in range(year, 2026):
                if u not in series or not clean411(events, c, year - 1, u):
                    break
                seq.append(series[u]["s"] / series[u - 1]["s"] - 1)
            yield dict(firm=c, year=year, group=r["group"], seq=seq)


def schedule413(root, out):
    p, q = annual411(root)
    events = defaultdict(list)
    for v in table(DOC / "growth-v40/scope.csv"):
        events[v["ticker"]].append(int(v["year"]))
    anchors = list(anchors413(p, q, events))
    tests = list(pair_test413(root, anchors, p, events))
    transitions = list(k_train413(anchors, p, events))
    trails = list(trails413(p, events))
    write48(out / "september.csv", anchors)
    write48(out / "k-train.csv", transitions)
    x = read(root / "path/plan.json")["jobs"]
    for c, series in p.items():
        group = series[2025]["group"]
        members = [
            r
            for r in tests
            if r["group"] == group and (r["ticker"] == c or not r["held"])
        ]
        if c not in x and not any(r["ticker"] == c for r in members):
            continue
        current = {}
        if c in x:
            current = dict(
                target=x[c],
                a=next(r for r in anchors if r["origin"] == 2026 and r["ticker"] == c),
                trails=[v for v in trails if v["group"] == group],
                seq=read(root / "path/jobs/results" / (c + ".json"))["annual"],
            )
        yield (
            c,
            dict(
                group=group,
                training=[
                    r for r in transitions if r["group"] == group and r["ticker"] != c
                ],
                labels=read(root / "check/panel/inputs" / (c + ".json"))["facts"][
                    "training"
                ],
                pairs=members,
                **current,
            ),
        )


def scores413(rows):
    for held in (False, True):
        sub = [r for r in rows if r["held"] == held]
        for field in ("sales", "margin", "op", "k", "cash"):
            pool = {
                (r["ticker"], r["origin"]): r
                for r in sub
                if r["method"] == "report" and field + "_err" in r
            }
            for mode in sorted({r["method"] for r in sub}):
                if mode == "no_capital" and field not in ("k", "cash"):
                    continue
                a = [
                    v
                    for v in sub
                    if v["method"] == mode
                    and field + "_err" in v
                    and (v["ticker"], v["origin"]) in pool
                ]
                if not a:
                    continue

                def err(r, kind=field):
                    return abs(r[kind + "_err"])

                delta = [err(v) - err(pool[v["ticker"], v["origin"]]) for v in a]
                rec = dict(
                    held=held,
                    metric=field,
                    method=mode,
                    n=len(delta),
                    issuers=len({v["ticker"] for v in a}),
                    mae=mean(map(err, a)),
                    baseline=mean(map(err, a)) - mean(delta),
                    diff=mean(delta),
                    better=sum(d < 0 for d in delta),
                )
                for key in ["ticker", "origin"]:
                    d = [
                        mean(u for v, u in zip(a, delta) if v[key] != k)
                        for k in {v[key] for v in a}
                        if any(v[key] != k for v in a)
                    ]
                    if d:
                        rec[key + "_min"] = min(d)
                        rec[key + "_max"] = max(d)
                yield rec


def run(root):
    out = root / "frontier"
    with lock(out, blocking=False):
        done = out / "published.json"
        if done.exists():
            print(read(done))
            return
        if not (out / "registered.json").exists():
            atomic_json(
                out / "registered.json",
                dict(
                    at=now(),
                    version=VERSION,
                    train="6家均不进标定，同一被测公司从同行时间序列整体剔除，业绩日不晚于当年截点",
                    idea="分别检验第二年卖方增速、毛利变化及经营现金。资本强度用9月底/当季年化为起点，前三财年中位为偏离零点，逐期限独立估计。仅影响增量投入，绝不重算整个存量释放。",
                    support="相同门槛及相同持有年数下，排除已知并表跨年，单列可观察、末端缺年及最高连续长度；非事件概率。",
                ),
            )
        r = dispatch(
            out,
            "work",
            fit,
            list(schedule413(root, out)),
            layers=(assets, engine),
            version=VERSION,
        )
        rows = {
            k: [v for a in r.values() for v in a[k]]
            for k in (
                "valid",
                "efficiency",
                "history",
                "runs",
                "projections",
                "comp",
                "component",
                "boundary",
                "strength",
            )
        }
        rows["scores"] = list(scores413(rows["valid"]))
        for k, v in rows.items():
            write48(out / (k + ".csv"), v)
        result = dict(
            version=VERSION,
            at=now(),
            counts={k: len(v) for k, v in rows.items()},
            hosts=Counter(v["host"] for v in r.values()),
        )
        atomic_json(done, result)
        print(result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
