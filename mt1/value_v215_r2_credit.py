"""只补 R1 原每股条件未登记的周频信用点；仅原档经营输入。"""

from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_outlook import compute
from .value_note_source import now
from .value_v213 import table
from .value_v215_annex import details
from .value_range_report import csv_rows
from .value_v214_annex import compressed
from . import (
    value_panel_model,
    value_joint_model,
    value_v211_model,
    value_v212_model,
    value_v213_model,
    value_v215_model,
)

VERSION = "mt1.v2.15.1"
KINDS = ("无盾", "仅AAA")


def pending_axes(rows, original):
    for r in rows:
        if r["key"] in original and r["method"] == "周频" and r["status"] != "上市不足":
            for kind in KINDS:
                if not r[kind]:
                    yield r, kind


def run(root, parent):
    dest = root / "credit"
    with lock(dest, blocking=False):
        axes = table(parent / "supplement/axes.csv")
        original = {
            r["key"]
            for r in table(parent / "annex/capital.csv")
            if r["layer"] == "原每股条件"
        }
        jobs = {}
        for r, kind in pending_axes(axes, original):
            jobs.setdefault(r["key"], []).append((r, kind))
        for key, batch in jobs.items():
            path = dest / "inputs" / (key + ".json")
            if path.exists():
                continue
            base = read(parent / "relever/inputs" / path.name)
            job = base["facts"]
            job.update(tasks={}, model_version=VERSION)
            old = read(Path(base["source"]))["windows"]
            known = {
                str(z["capital"]["wacc"]): f"{period}:{label}"
                for period, group in old.items()
                for label, z in group.items()
                if "wacc" in z["capital"]
            }
            for r, kind in batch:
                w = r["period"]
                ref = old[w]["周频"]
                job["tasks"].setdefault(w, {})["周频·" + kind] = dict(
                    kind=kind,
                    method="周频",
                    fit=ref["capital"],
                    known=known,
                    reference=ref["sides"]["基"],
                )
            atomic_json(path, dict(base, at=now()))
        compute(
            dest,
            list(jobs),
            extension=value_panel_model,
            layers=(
                value_joint_model,
                value_v211_model,
                value_v212_model,
                value_v213_model,
                value_v215_model,
            ),
        )
        cases = {k: read(dest / "results" / (k + ".json")) for k in jobs}
        out = root / "annex"
        out.mkdir(exist_ok=True)
        stress = []
        for row, kind in list(pending_axes(axes, original)):
            key = row["key"]
            period = row["period"]
            name = "周频·" + kind
            case = cases[key]["windows"][period][name]
            rate = case["capital"]
            source = str(dest / "results" / (key + ".json"))
            if "alias" in case:
                source = read(dest / "inputs" / (key + ".json"))["source"]
                slot, tag = case["alias"].split(":")
                case = read(Path(source))["windows"][slot][tag]
            b = case["tests"]["基档"]
            row[kind] = b.get("reason") or ("正值" if b["value"] > 0 else "非正")
            row[kind + "n"] = rate["n"]
            row[kind + "β"] = rate["beta"]
            row[kind + "WACC"] = rate["wacc"]
            row[kind + "V"] = b["value"]
            if row["base"] and b["value"] is not None:
                row[kind + "Δ"] = b["value"] - float(row["base"])
            for label, z in case["tests"].items():
                meta = dict(
                    code=row["code"],
                    key=key,
                    period=period,
                    method="周频",
                    scenario=name,
                    sample=row["status"],
                    price=row["price"],
                    n=row["n"],
                    origin=source,
                    **{
                        k: rate[k]
                        for k in (
                            "beta",
                            "kd",
                            "shield",
                            "debt",
                            "equity_leg",
                            "debt_leg",
                        )
                    },
                )
                stress.append(details(case, meta, label, z))
        csv_rows(out / "axes.csv", axes)
        csv_rows(out / "weekly.csv", stress)
        compressed(out / "weekly.json.gz", cases)
        print(len(cases), len(stress))


if __name__ == "__main__":
    import sys

    run(*map(Path, sys.argv[1:]))
