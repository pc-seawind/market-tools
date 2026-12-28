"""隔离经营推演/增长分布与滚动检验，不接正式链。"""

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

from . import growth_v31_worker as worker
from .growth_v31_data import HELD, batches
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_v216 import dispatch

VERSION = "mt1.growth.3.3.0"
DOC = Path(__file__).resolve().parents[1] / "docs/growth-v31"


def save(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def metrics(rows):
    a = [r for r in rows if r["actual"] is not None]
    stats = dict(attempted=len(rows), evaluated=len(a))
    for model in ["pred", "p50", "past", "zero"]:
        err = [abs(r["actual"] - r[model]) for r in a]
        stats[model] = dict(
            mae=mean(err),
            medae=median(err),
            bias=mean(r[model] - r["actual"] for r in a),
        )
    stats.update(
        brier=mean((r["p_up"] - (r["actual"] > 0)) ** 2 for r in a),
        hit=mean(r["p10"] <= r["actual"] <= r["p90"] for r in a),
        positive_rate=mean(r["actual"] > 0 for r in a),
        joint_brier=mean((r["positive_joint"] - r["joint_actual"]) ** 2 for r in a),
    )
    for k in ["cash", "profit"]:
        stats[k + "_mae"] = mean(abs(r[k] - r[k + "_actual"]) for r in a)
        stats[k + "_unchanged_mae"] = mean(
            abs(r[k + "_previous"] - r[k + "_actual"]) for r in a
        )
    return stats


def summary(root, panel, full):
    cases = []
    back = []
    fore = []
    peers = []
    for job in full.values():
        if "cases" in job:
            cases.extend(dict(ticker=job["code"], **v) for v in job["cases"])
            continue
        for pred in job["predictions"]:
            r = dict(pred)
            code = r["ticker"]
            yr = r["year"]
            base = panel[code]["years"][str(yr)]
            s = base["sales"]
            r.update(
                sales_base=s,
                profit_previous=base["profit"] / s,
                cash_previous=(base["cfo"] - base["capex"]) / s,
            )
            if yr == 2026:
                for ticker, year, g, profit, cash in r.pop("peers"):
                    peers.append(
                        dict(
                            ticker=code,
                            analog=ticker,
                            year=year,
                            weight=1 / r["neighbors"],
                            growth=g,
                            profit=profit * s,
                            cash=cash * s,
                        )
                    )
                fore.append(
                    dict(
                        name=HELD[code],
                        **r,
                        sales_next=s * (1 + r["pred"]),
                        profit_next=s * r["profit"],
                        cash_next=s * r["cash"],
                    )
                )
            else:
                nxt = panel[code]["years"].get(str(yr + 1))
                r.update(
                    zero=0.0,
                    actual=None,
                    cash_actual=None,
                    profit_actual=None,
                    joint_actual=None,
                )
                if nxt:
                    cash = nxt["cfo"] - nxt["capex"]
                    r.update(
                        actual=nxt["sales"] / s - 1,
                        cash_actual=cash / s,
                        profit_actual=nxt["profit"] / s,
                        joint_actual=int(
                            nxt["sales"] > s
                            and nxt["profit"] > base["profit"]
                            and cash > 0
                        ),
                    )
                back.append(r)
    save(root / "scenarios.csv", cases)
    save(root / "neighbors.csv", peers)
    save(root / "forward.csv", fore)
    save(root / "backtest.csv", back)
    groups = {"all": back, "holdings": [r for r in back if r["ticker"] in HELD]}
    for y in [2024, 2025]:
        groups[str(y)] = [r for r in back if r["year"] == y]
    atomic_json(root / "metrics.json", {k: metrics(rows) for k, rows in groups.items()})


def main(input_dir, root):
    with lock(root, blocking=False):
        pub = root / "published.json"
        if pub.exists():
            print("reused", read(pub)["published_at"])
            return
        start = root / "registration.json"
        if not start.exists():
            atomic_json(
                start,
                dict(
                    started=now(),
                    version=VERSION,
                    cutoff="20261228",
                    test_origins=[2024, 2025],
                    inputs=str(input_dir),
                    reference=str(DOC),
                    method="empirical rank distance / ceil(sqrt(n)), next September YTD, six A shares excluded from training",
                ),
            )
        registration = read(start)
        with gzip.open(Path(registration["inputs"]) / "panel.json.gz", "rt") as f:
            panel = json.load(f)
        jobs = list(read(DOC / "inputs.json").items()) + list(batches(panel))
        full = dispatch(root, "jobs", worker, jobs, version=VERSION)
        summary(root, panel, full)
        atomic_json(
            pub,
            dict(
                **registration,
                published_at=now(),
                hosts=Counter(r["host"] for r in full.values()),
                external_delivery=False,
                work=[
                    {
                        k: r[k]
                        for k in [
                            "code",
                            "host",
                            "seconds",
                            "received_at",
                            "computed_at",
                        ]
                    }
                    for r in full.values()
                ],
            ),
        )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
