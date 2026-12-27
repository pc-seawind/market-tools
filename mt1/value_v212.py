"""V2.12 事后研究。指定 R2、只读取证包和独立目录；沿用原有 CPU 槽。"""

from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_daily import ROOT
from .value_note_source import now
from .value_outlook import compute
from .value_v211_capital import load_old
from .value_v211_coverage import FOCUS
from .value_v211_model import normalize
from .value_v211_projection import REVISION
from .value_v212_evidence import paper, issuer
from .value_v212_samples import VERSION, risks
from . import value_panel_model, value_joint_model, value_v211_model, value_v212_model


def prior_jobs(v):
    for c in v["recheck"]["base_codes"] + v["condition"]["codes"]:
        conditional = c in v["condition"]["items"]
        if conditional:
            entry = v["condition"]["items"][c]
            source = entry["source"]
            profiles = read(Path(source))["values"]
        else:
            profiles = {c: v["items"][c]}
            source = v["items"][c]["result"]
        for k, row in profiles.items():
            if c in FOCUS:
                # R2 矩阵保存更正后的折现、利润率与支付分支。inputs.main 是更早期的反事实。
                facts = read(Path(row["inputs"]))["facts"]
                x, a = facts["x"], facts["a"]
                sides = row["cases"]
                base = row["tests"]["基档"]
                shift = {i: -row["shift"][i] for i in ("q4", "annual")}
                paths = row["paths"]
                tests = entry["profiles"][k]["tests"]
                rel = row["relative"]
                stress = row["specific"]
                cost = row["assumptions"]
            else:
                x, m, r = load_old(row)
                a = m["assumptions"]
                sides = m["cases"]
                main = sides["基"]
                base = main["dcf"]
                tests = row["tests"] if conditional else r["tests"]
                paths = row["paths"] if conditional else [main["bridge"]]
                if "if_settled" in main:
                    paths.append(main["if_settled"])
                stress = main["path"]["margin_stress"]
                rel = m["relative"]
                shift = (
                    normalize(x)
                    if c in ("000411.SZ", "601579.SH", "002304.SZ")
                    else None
                )
                cost = a
            old = dict(
                source=source,
                inputs=row["inputs"],
                result=row["result"],
                paths=paths,
                scenario=row.get("scenario"),
                wacc=base["wacc"],
                g=base["g"],
                roic=base["roic"],
                value=tests["基档"]["value"],
                tests={i: t["value"] for i, t in tests.items()},
                flows={i: t["flows"] for i, t in sides.items()},
                relative=rel,
                terminal_weight=base["weight"]
                if c in FOCUS
                else base["terminal_weight"],
                terminal_pv=base["terminal_pv"],
                explicit=base["explicit"],
                capital=cost,
            )
            job = dict(
                code=k,
                x=x,
                a=a,
                debt=a["interest_base"],
                old=old,
                stress=stress,
                project=row["project9"] if conditional else x["project_h1"],
                layer="每股条件" if conditional else "完整基档",
            )
            if shift:
                job.update(shift=shift)
            yield job


def build(dest, intake, v):
    raw = read(Path(v["source"]) / "evidence.json")
    archive = Path(v["parent"]).parent
    beta = risks(dest / "beta", archive.parent.parent, v, raw)
    rel = read(Path(v["relative"]))
    jobs = list(prior_jobs(v))
    for entry in read(intake / "intake.json")["issuers"]:
        c = entry["code"]
        out = dest / "papers" / (c + ".json")
        if not out.exists():
            atomic_json(
                out, paper(entry, intake, dest.parent / "extra", raw[c], rel[c])
            )
        p = read(out)
        if p["layer"] == "仅财务":
            continue
        x = issuer(p, raw, v["macro"]["rates"])
        jobs.append(
            dict(
                code=c,
                x=x,
                layer=p["layer"],
                debt=x["debt"],
                bridge=p["bridge"],
                provision=float(p["h1_bridge"]["20260630"]["provision_out"]),
                opening_debt=float(p["h1_bridge"]["20251231"]["book"]["debt"]),
                shift=normalize(x),
                evidence=str(out),
            )
        )
    for job in jobs:
        path = dest / "inputs" / (job["code"] + ".json")
        if path.exists():
            continue
        c = job["x"]["code"]
        risk = {k: t for k, t in beta[c].items() if k not in ("peers", "events")}
        atomic_json(
            path,
            dict(
                facts=dict(job, risk=risk, model_version=VERSION),
                source=str(dest / "beta/results" / (c + ".json")),
                prepared_at=now(),
            ),
        )
    keys = [job["code"] for job in jobs]
    compute(
        dest,
        keys,
        extension=value_panel_model,
        layers=(value_joint_model, value_v211_model, value_v212_model),
    )
    return keys


def batch(dest, intake):
    dest, intake = dest.resolve(), intake.resolve()
    if dest.is_relative_to(ROOT):
        raise ValueError("只写独立目录")
    with lock(dest, blocking=False):
        view = dest / "published.json"
        if view.exists():
            return read(dest / "receipt.json")
        source = read(intake / "intake.json")["source"]
        parent = read(Path(source))
        if parent["version"] != REVISION:
            raise ValueError("需 V2.11 R2")
        path = dest / "manifest.json"
        if not path.exists():
            atomic_json(
                path,
                dict(
                    parent=source,
                    parent_at=parent["published_at"],
                    intake=str(intake),
                    version=VERSION,
                    registered_at=now(),
                    macro=parent["macro"],
                    day=parent["day"],
                    frozen_at=parent["frozen_at"],
                ),
            )
        manifest = read(path)
        if manifest["intake"] != str(intake):
            raise ValueError("不同研究批次需独立目录")
        keys = build(dest, intake, parent)
        from .value_v212_report import publish
        from .value_v212_drivers import run

        run(dest)

        return publish(dest, manifest, parent, keys)


if __name__ == "__main__":
    import sys

    print(batch(Path(sys.argv[1]), Path(sys.argv[2])))
