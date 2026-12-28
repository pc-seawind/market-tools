"""只读研究：python -m mt1.growth_v30 <独立目录>。不读写生产观察和排序。"""

import csv
import math
import sys
from collections import Counter
from pathlib import Path

from . import growth_v30_worker as worker
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_v216 import dispatch

VERSION = "mt1.v3.0.0"
INPUT = Path(__file__).resolve().parents[1] / "docs/growth-v30/inputs.json"
RATES = [0.08, 0.10, 0.12]


def cases(firm):
    # 各项是实验坐标，不是行业预测，更不是概率。
    ref = {
        "scope": "all",
        "q4": 1.0,
        "q1": -0.025,
        "level": -0.20,
        "pass": 0.5,
        "stock": 1.0,
        "delay": 0,
        "mcu": 0.0,
        "demand": 0.1,
        "supply": 0.2,
        "fade": 1.0,
    }
    out = {}

    def add(key, **delta):
        out[key] = {**ref, **delta}

    add("stress")
    add("flat", level=0.0, q1=0.0)
    add("down40", level=-0.4)
    add("up20", level=0.2, q1=0.025)
    add("unmoved", level=0.0, q1=0.0, demand=0.0)
    add("destock", stock=0.7)
    add("stockup", stock=1.3)
    add("late30", delay=30.0)
    add("no_fade", fade=0.0)
    add("half_fade", fade=0.5)
    add("prior_season", q4=firm["fy25"][3] / firm["fy25"][2])
    add("weak", level=-0.4, demand=-0.1, delay=30.0, **{"pass": 0.0})
    add("supply", demand=0.25, supply=0.05)
    kinds = {v[-1] for v in firm["products"].values()}
    if "mcu" in kinds:
        add("mcu10", mcu=0.1)
        add("mcu20", mcu=0.2)
    if "nand" in kinds:
        add("nand_only", scope="nand")
    for level in [-40, -30, -20, -10, 0, 10, 20]:
        for units in [0, 10, 20]:
            for passthrough in [0, 50, 100]:
                add(
                    f"grid_{level}_{units}_{passthrough}",
                    level=level / 100,
                    q1=math.copysign(0.025, level) if level else 0.0,
                    demand=units / 100,
                    **{"pass": passthrough / 100},
                )
    return out


def expected(rows, probabilities):
    """仅在调用者另有联合概率时计算；同一 FY26 基准，按路径加权而非先平均驱动。"""
    if (
        not rows
        or set(rows) != set(probabilities)
        or any(not math.isfinite(p) or p < 0 for p in probabilities.values())
        or not math.isclose(sum(probabilities.values()), 1, rel_tol=0, abs_tol=1e-10)
    ):
        raise ValueError("必须给出同一组路径的有效联合概率")
    if len({(r["ticker"], r["fy26"], r["ebit26"]) for r in rows.values()}) != 1:
        raise ValueError("基准或公司不一致")
    estimate = {
        key: sum(probabilities[k] * r["periods"][1][key] for k, r in rows.items())
        for key in ("revenue", "ebit", "fcff")
    }

    ref = next(iter(rows.values()))
    estimate["sales_growth"] = estimate["revenue"] / ref["fy26"] - 1
    estimate["ebit_growth"] = (
        estimate["ebit"] / ref["ebit26"] - 1 if ref["ebit26"] > 0 else None
    )
    return estimate


def threshold(a, b, target):
    if a == b or not min(a, b) <= target <= max(a, b):
        return None
    return (target - a) / (b - a)


def write(dest, rows):
    with dest.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summarize(root, paths, full):
    rows, prods, tests = [], [], []
    for ticker, labels in paths.items():
        for label, identifier in labels.items():
            r = full[identifier]
            keys = dict(ticker=ticker, case=label)
            for a in r["periods"]:
                rows.append(
                    dict(**keys, **{k: v for k, v in a.items() if k != "parts"})
                )
                for product, part in a["parts"].items():
                    prods.append(dict(**keys, year=a["year"], product=product, **part))
            a = r["periods"][1]
            for val in r["values"]:
                tests.append(
                    dict(
                        **keys,
                        **r["scenario"],
                        sales26=r["fy26"],
                        ebit26=r["ebit26"],
                        sales27=a["revenue"],
                        ebit27=a["ebit"],
                        fcff27=a["fcff"],
                        sales_growth=r["sales_growth"],
                        ebit_growth=r["ebit_growth"],
                        stock_months=r["stock_months"],
                        **{k: v for k, v in val.items() if k not in ("book", "core")},
                        **{
                            f"{key}_{k}": v
                            for key in ("book", "core")
                            for k, v in val[key].items()
                        },
                    )
                )
    for name, data in [("annual", rows), ("products", prods), ("scenarios", tests)]:
        write(root / (name + ".csv"), data)


def main(root):
    with lock(root, blocking=False):
        pub = root / "published.json"
        if pub.exists():
            print("已复用", read(pub)["published_at"])
            return
        plan = root / "plan.json"
        if not plan.exists():
            jobs = {}
            paths = {}
            for ticker, firm in read(INPUT).items():
                paths[ticker] = {}
                for label, scenario in cases(firm).items():
                    key = ticker + "-" + label
                    same = next(
                        (
                            k
                            for k, v in jobs.items()
                            if v["ticker"] == ticker and v["scenario"] == scenario
                        ),
                        None,
                    )
                    if not same:
                        jobs[key] = dict(
                            ticker=ticker, firm=firm, scenario=scenario, rates=RATES
                        )
                    paths[ticker][label] = same or key
            atomic_json(
                plan, dict(registered_at=now(), version=VERSION, jobs=jobs, paths=paths)
            )
        saved = read(plan)
        full = dispatch(
            root, "paths", worker, list(saved["jobs"].items()), version=saved["version"]
        )
        summarize(root, saved["paths"], full)
        atomic_json(
            pub,
            dict(
                version=saved["version"],
                published_at=now(),
                registered_at=saved["registered_at"],
                hosts=Counter(r["host"] for r in full.values()),
                unique_paths=len(full),
                aliases=sum(map(len, saved["paths"].values())) - len(full),
                external_delivery=False,
            ),
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
