"""不指定高速增长年限的第二条估计：三年同组路径、整块联合误差及留一检验。"""

import sys
from collections import Counter, defaultdict
from math import log
from statistics import median, mean
from pathlib import Path

from .data import atomic_json
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .growth_v411_panel import clean411, annual411
from .growth_v48 import write48
from .research_work import read, lock
from .value_note_source import now
from .value_v216 import dispatch
from . import growth_v412_worker as inv, growth_v414_worker as direct

V = "mt1.growth.4.14"


def blocks414(p, ev):
    for c, h in p.items():
        for y, r in h.items():
            rows = [h.get(u, {}) for u in range(y - 3, y + 4)]
            if (
                r["held"]
                or any(v.get("c", 0) <= 0 for v in rows)
                or not clean411(ev, c, y - 3, y + 3)
            ):
                continue
            normal = 1 - median(v["m"] for v in rows[:3])
            b = dict(
                group=r["group"],
                firm=c,
                year=y,
                label=max(v["at"] for v in rows),
                x=log(r["s"] / h[y - 1]["s"]),
                d=log((1 - r["m"]) / normal),
            )
            for j in (1, 2, 3):
                end = h[y + j]
                b["y" + str(j)] = log(end["s"] / r["s"])
                b["z" + str(j)] = log((1 - end["m"]) / normal)
            yield b


def hk414(rows):
    for i, r in enumerate(rows[:-3]):
        b = dict(firm=r["ticker"], year=r["end"], label=rows[i + 3]["ann"])
        for j in (1, 2, 3):
            f = rows[i + j]
            b["y" + str(j)] = log(float(f["s"]) / float(r["s"]))
            b["z" + str(j)] = float(f["core_rate"]) - float(r["core_rate"])
        yield b


def cases414(c, series, back):
    for y, r in series.items():
        if "pfa" not in r or (c, y, 3, "fit") not in back:
            continue
        history = [series[u] for u in range(y - 3, y)]
        p = dict(
            sales=r["s"],
            margin=r["m"],
            core=r["operating"],
            cash=r.get("cash"),
            g1=r["s"] / series[y - 1]["s"] - 1,
            h=median(v["m"] for v in history[:3]),
            ex=r["ex"],
            variable=r["ex"],
            net=inv.earnings412(r["operating"], 0.2),
            tax=0.2,
            run=r["s"],
            kind="gross",
            kf=r["pfa"] / r["s"],
            kd=r["recv"] / r["s"],
            ki=r["stock"] / r["c"],
        )
        checks = []
        for j in (1, 2, 3):
            f = series[y + j]
            a = dict(
                s=f["s"],
                m=f["m"],
                sales_total=sum(series[y + i]["s"] for i in range(1, j + 1)),
            )
            if "cash" in f:
                a.update(cash=f["cash"])
            if all("cash" in series[y + i] for i in range(1, j + 1)):
                a.update(cumulative=sum(series[y + i]["cash"] for i in range(1, j + 1)))
            for meth in ("fit", "flat"):
                v = back[c, y, j, meth]
                a[meth] = {
                    k: float(v[rk])
                    for k, rk in [
                        ("s", "sales"),
                        ("m", "gm"),
                        ("cash", "cash"),
                        ("cumulative", "cumulative"),
                    ]
                    if v[rk]
                }
            checks.append(a)
        yield dict(plan=p, test=checks, year=y, cut=str(y + 1) + "0630")


def arrange414(root, out):
    p, q = annual411(root)
    ev = defaultdict(list)
    for a in table(DOC / "growth-v40/scope.csv"):
        ev[a["ticker"]].append(int(a["year"]))
    rows = list(blocks414(p, ev))
    write48(out / "training.csv", rows)
    back = {
        (a["ticker"], int(a["year"]), int(a["steps"]), a["method"]): a
        for a in table(root / "check/back.csv")
        if a["method"] in ("fit", "flat")
    }
    plans = read(root / "path/plan.json")["jobs"]
    anchor = {
        a["ticker"]: a
        for a in table(root / "path/annual.csv")
        if a["year"] == "2028" and a["case"] == "link"
    }
    for c in [*p, *[v for v in plans if v not in p]]:
        item = {}
        if c in plans:
            item = dict(
                plan=plans[c],
                linked={
                    k: float(v)
                    for k, v in anchor[c].items()
                    if k
                    in (
                        "s",
                        "m",
                        "k",
                        "cost",
                        "cash",
                        "n",
                        "fixed",
                        "customer",
                        "stock",
                        "unit_k",
                    )
                },
            )
        if c in p:
            group = p[c][2025]["group"]
            training = [r for r in rows if r["group"] == group and r["firm"] != c]
            cases = list(cases414(c, p[c], back))
        else:
            group = "hk-self"
            training = list(
                hk414(
                    [a for a in table(root / "path/hk-annual.csv") if a["ticker"] == c]
                )
            )
            cases = []
        if c not in plans and not any(
            sum(r["label"] <= a["cut"] for r in training) > 2 for a in cases
        ):
            continue
        yield c, dict(group=group, held=c in plans, base=training, cases=cases, **item)


def summarize414(rows):
    for held in (False, True):
        for mode in ("direct", "raw"):
            for j in (1, 2, 3):
                values = [
                    r
                    for r in rows
                    if r["mode"] == mode and r["horizon"] == j and r["held"] == held
                ]
                if not values:
                    continue
                for k in ("s", "m", "cash", "cumulative"):
                    v = [r for r in values if "err_" + k in r]
                    if not v:
                        continue
                    yield dict(
                        held=held,
                        mode=mode,
                        horizon=j,
                        metric=k,
                        n=len(v),
                        firms=len({r["ticker"] for r in v}),
                        origins=";".join(
                            str(y) for y in sorted({r["year"] for r in v})
                        ),
                        **{
                            a: mean(abs(r[a + "_" + k]) for r in v)
                            for a in ("err", "flat", "fit")
                        },
                    )


def run(root):
    out = root / "joint"
    with lock(out, blocking=False):
        done = out / "published.json"
        if done.exists():
            print(read(done))
            return
        plan = out / "design.json"
        if not plan.exists():
            atomic_json(
                plan,
                dict(
                    version=V,
                    at=now(),
                    own="锚定27E，A股只用33家中具备足够年份的同行。2017–22起点，去年至今收入对数增速和成本率相对近3年中位的对数偏离，分别估计1至3年收入累计对数增长和相对同一中位成本率。带截距全组OLS，不平滑、截尾或手配权重。",
                    sample="未来三年必须整块已知，不把盈利与自身增长拆开乱配。整块残差平移，先还原收入、成本率，再逐路径算利润与K、C。年度实际回放排除目标，剔除六处已知边界变化。样本维度不足时不估。",
                    hk="港股仅以自身完整财年经营率改变量及收入倍率按三年原块传递，联想财年与自然年有别，属于压力，不作同行概率。",
                    status="已看过原年度和卖方测试后的探索性追加，不是新独立实盘样本。",
                ),
            )
        res = dispatch(
            out, "paths", inv, list(arrange414(root, out)), layers=(direct,), version=V
        )
        items = {
            k: [v for a in res.values() for v in a[k]]
            for k in ("fit", "blocks", "forecast", "errors", "omit", "funding")
        }
        items["scores"] = list(summarize414(items["errors"]))
        for key, data in items.items():
            write48(out / (key + ".csv"), data)
        info = dict(
            version=V,
            finished=now(),
            counts={k: len(v) for k, v in items.items()},
            hosts=Counter(r["host"] for r in res.values()),
        )
        atomic_json(done, info)
        print(info)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
