"""只读跨表损失比较。分母改用当期可以知道的收入基数，不选择模型、不发布。"""

from collections import defaultdict
import csv
import math
from pathlib import Path
from statistics import mean, median
import sys

DOC = Path(__file__).resolve().parents[1] / "docs/growth-v411"


def rows(path):
    with (DOC / (path + ".csv")).open(encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def samples():
    pairs = {(r["ticker"], r["origin"]): r for r in rows("check/pairs")}
    records = defaultdict(dict)
    for m in rows("check/multi"):
        if not m["actual"] or m["steps"] != "2":
            continue
        assert m["known"] <= m["cut"] < m["last"]
        if m["trained"]:
            assert m["trained"] <= m["cut"]
        key = (m["ticker"], m["year"])
        records["sales", key][m["method"]] = float(m["sales"]) - float(m["actual"])
    for m in rows("frontier/valid"):
        key = (m["ticker"], m["origin"])
        original = pairs[key]
        assert m["fit_latest"] <= m["cut"] < m["label"]
        if m["method"] == "annual":
            records["sales", key]["annual"] = float(m["sales"]) - float(
                original["actual2"]
            )
        if m["cash"]:
            target = float(original["cf2"]) * float(original["actual2"])
            records["cash", key][m["method"]] = float(m["cash"]) - target
    for (metric, key), methods in records.items():
        r = pairs[key]
        yield metric, key, methods, r


def rms(err):
    return math.sqrt(mean(e * e for e in err))


def evaluate(block, methods, which, metric, cohort):
    chosen = [
        (key, m, r)
        for kind, key, m, r in block
        if kind == metric and r["held"] == cohort and m.keys() >= set(methods)
    ]
    for method in methods:
        actual = [m[method] / float(r["actual2"]) for key, m, r in chosen]
        comp = [
            (k[0], k[1], m[method] / float(r["base"]), m[methods[0]] / float(r["base"]))
            for k, m, r in chosen
        ]
        z = [p[2] for p in comp]
        by_c = {a[0] for a in comp}
        by_y = {a[1] for a in comp}
        row = dict(
            group=which,
            held=cohort,
            series=metric,
            method=method,
            n=len(z),
            firms=len(by_c),
            origins=";".join(sorted(by_y)),
            base_signed=mean(z),
            base_abs=mean(map(abs, z)),
            base_median_abs=median(map(abs, z)),
            base_rms=rms(z),
            actual_abs=mean(map(abs, actual)),
            ref=methods[0],
            base_rms_gap=rms(z) - rms([p[3] for p in comp]),
        )
        for i, (name, labels) in enumerate((("firm", by_c), ("origin", by_y))):
            if len(labels) < 2:
                continue
            omissions = [[p for p in comp if p[i] != label] for label in sorted(labels)]
            diffs = [rms([p[2] for p in v]) - rms([p[3] for p in v]) for v in omissions]
            row[name + "_min_gap"] = min(diffs)
            row[name + "_max_gap"] = max(diffs)
            row[name + "_balanced_bias"] = mean(
                mean(p[2] for p in comp if p[i] == label) for label in sorted(labels)
            )
        yield row


def comparisons():
    block = list(samples())
    for cohort in ("False", "True"):
        for name, metric, modes in (
            ("all", "sales", ("ratio", "quoted", "flat2", "again")),
            ("paired", "sales", ("ratio", "flat2", "annual")),
            (
                "with_history",
                "sales",
                ("ratio", "flat2", "analog", "median", "balanced"),
            ),
            ("cash", "cash", ("report", "hold", "annual", "no_capital")),
        ):
            yield from evaluate(block, modes, name, metric, cohort)


def test_denominator_and_peers():
    peers = list(comparisons())
    assert len(peers) == 32
    assert {a["n"] for a in peers if a["held"] == "False"} == {26, 78, 82, 86}
    assert {a["n"] for a in peers if a["held"] == "True"} == {4, 11, 13}

    def score(m):
        return next(
            a
            for a in peers
            if a["held"] == "False" and a["group"] == "all" and a["method"] == m
        )

    assert score("flat2")["actual_abs"] < score("ratio")["actual_abs"]
    assert score("flat2")["base_rms"] > score("ratio")["base_rms"]
    assert score("ratio")["base_signed"] > score("flat2")["base_signed"]


if __name__ == "__main__":
    out = list(comparisons())
    csvout = csv.DictWriter(sys.stdout, fieldnames=list(out[0]), lineterminator="\n")
    csvout.writeheader()
    csvout.writerows(out)
