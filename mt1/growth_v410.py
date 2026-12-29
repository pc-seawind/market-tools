"""V4.10 独立检验：从已有公开预测取增长，不采用其绝对基数。无新请求、无交易。"""

import sys
from pathlib import Path
from collections import Counter
from statistics import mean, median
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_v216 import dispatch
from .growth_v34 import first
from .growth_v34_bridge import table
from .growth_v48_collect import income48
from .growth_v48 import inventory, near, ramp, channels, quality, worker, write48
from . import growth_v410_worker as challenge

VERSION = "mt1.growth.4.10"


def inputs410(root):
    base = root / "distribution/peers/inputs"
    old = {
        r["ticker"]: float(r["gross"])
        for r in table(root / "forecast/outcomes.csv")
        if r["branch"] == "history" and r["scenario"] == "main"
    }
    for path in sorted(base.glob("*.json")):
        x = read(path)["facts"]
        if not x["points"]:
            continue
        c = x["ticker"]
        if x["points"][0]["held"]:
            doc = income48(root, c, x["points"][0]["group"], True)
            x["hist_m"] = []
            for y in (2023, 2024, 2025):
                a = first(
                    doc["rows"], str(y) + "1231", "20261228", ["revenue", "oper_cost"]
                )
                if a and a[1] > 0:
                    x["hist_m"].append(
                        dict(
                            ticker=c,
                            year=y,
                            source=doc["api"],
                            ann=a[0],
                            seen=doc["fetched_at"],
                            sales=a[1],
                            cost=a[2],
                            margin=1 - a[2] / a[1],
                        )
                    )
            x["inventory_gm"] = old[c]
        yield c, x


def compare410(out):
    for held in (True, False):
        population = [
            r
            for r in out
            if r["held"] == held and r["actual"] is not None and r["covered"]
        ]
        for domain, cases in (
            ("all", population),
            ("before24", [d for d in population if d["year"] < 2024]),
            ("year24", [d for d in population if d["year"] == 2024]),
            ("matched", [d for d in population if d["draws"]]),
            ("two", [d for d in population if d["reports"] == 2]),
        ):
            for topic, methods, ref, denominator in (
                ("sales", ["v41", "level", "point"], "actual", "actual"),
                (
                    "gross",
                    ["gp41", "gp_level", "gp_unchanged", "gp_direct", "gp_movement"],
                    "gross_actual",
                    "actual",
                ),
                ("growth", ["g_point"], "g_actual", None),
            ):
                if domain == "matched":
                    methods += {
                        "sales": ["sales_mean", "sales_med"],
                        "gross": ["gp_mean"],
                        "growth": ["g_mean"],
                    }[topic]
                test = [
                    a
                    for a in cases
                    if a[ref] is not None and all(a[k] is not None for k in methods)
                ]
                if not test:
                    continue

                def scores(k, panel=test, truth=ref, den=denominator):
                    return [(d[k] - d[truth]) / (d[den] if den else 1) for d in panel]

                primary = list(map(abs, scores(methods[0])))
                for method in methods:
                    err = scores(method)
                    ae = list(map(abs, err))
                    change = [v - u for v, u in zip(ae, primary, strict=True)]
                    lout = [
                        mean(part)
                        for field in ("ticker", "year")
                        for m in sorted({p[field] for p in test})
                        if (
                            part := [
                                v
                                for v, d in zip(change, test, strict=True)
                                if d[field] != m
                            ]
                        )
                    ]

                    def avg(k, seq=test):
                        return mean(a[k] for a in seq)

                    matched = domain == "matched"
                    yield dict(
                        held=held,
                        selection=domain,
                        variable=topic,
                        method=method,
                        n=len(test),
                        firms=len({p["ticker"] for p in test}),
                        mae=mean(ae),
                        median=median(ae),
                        bias=mean(err),
                        improved=sum(z < 0 for z in change),
                        delta=mean(change),
                        min_change=min(lout, default=None),
                        max_change=max(lout, default=None),
                        crps=avg("g_crps")
                        if method == "g_mean"
                        else avg("sales_crps")
                        if method == "sales_mean"
                        else None,
                        empirical_p10_p90=mean(
                            d["g_p10"] <= d["g_actual"] <= d["g_p90"] for d in test
                        )
                        if topic == "growth" and matched
                        else None,
                    )


def run(root):
    dest = root / "rebase"
    with lock(dest, blocking=False):
        if (dest / "published.json").exists():
            print(read(dest / "published.json"))
            return
        plan = dest / "registration.json"
        if not plan.exists():
            atomic_json(
                plan,
                dict(
                    version=VERSION,
                    started=now(),
                    study="已见V4.8结果后的解释检验，不称预注册或实时样本外。没有按公司挑算法。",
                    point="前三季+三季度为基数，乘配对报告两年收入比，成本用同期配对收入成本的隐含毛利，另对照原量价成本；无报告只列原模型与经营项。",
                    scenario="同组、同有无预测、非标的、当时双年实绩已见。保留同一公司年的Q4/Q3、增长倍率偏差和毛利偏差。",
                    diagnostic="原始、重置基数、同行误差联动，2024单列仅作时间切片；历史毛利为2023至25最早同口径。",
                ),
            )
        batch = dispatch(
            dest,
            "joint",
            inventory,
            list(inputs410(root)),
            layers=(near, ramp, channels, quality, worker, challenge),
            version=VERSION,
        )
        tables = {
            k: [p for a in batch.values() for p in a[k]]
            for k in ("oos", "paths", "estimates", "requirements", "steady", "medians")
        }
        tables["scores"] = list(compare410(tables["oos"]))
        for name, items in tables.items():
            write48(dest / (name + ".csv"), items)
        receipt = dict(
            version=VERSION,
            at=now(),
            hosts=Counter(r["host"] for r in batch.values()),
            rows={k: len(a) for k, a in tables.items()},
        )
        atomic_json(dest / "published.json", receipt)
        print(receipt)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
