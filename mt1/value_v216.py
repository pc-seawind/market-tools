"""#3595 独立研究协调端；只接受已有登记，不调用市场或执行 API。"""

import sys
from pathlib import Path
from collections import Counter
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_outlook import compute
from .value_v213 import table
from .value_v214_projection import archived
from .value_v215_r2_register import ACTION
from .value_v215_evidence import directory, merge_record
from . import value_v216_finance

VERSION = "mt1.v2.16.0"
TC, ZJ = "000419.SZ", "600210.SH"


def dispatch(root, stage, worker, jobs, *, layers=(), version=VERSION):
    base = root / stage
    started = now()
    with lock(base, blocking=False):
        codes = []
        for key, facts in jobs:
            codes.append(key)
            p = base / "inputs" / (key + ".json")
            if not p.exists():
                atomic_json(
                    p,
                    dict(at=now(), facts=dict(facts, code=key, model_version=version)),
                )
        compute(base, codes, extension=worker, layers=layers)
        results = {c: read(base / "results" / (c + ".json")) for c in codes}
        counts = Counter(r["host"] for r in results.values())
        atomic_json(
            base / "runs" / (started + ".json"),
            dict(
                started=started,
                finished=now(),
                results=counts,
                new=sum(r["received_at"] >= started for r in results.values()),
            ),
        )
        print(stage, counts)
        return results


def finance(root, data):
    stage = root / "finance"
    prior = data / "value-a0d6"
    last = data / "value-a0d6-r2"
    gate = data / "value-v2/financial/user-reset-20260911T120928Z/v25"
    old = data / "value-9101-r2/annex"
    intake = Path(read(last / "actions-plan.json")["archives"][0]).parents[1]
    reg = stage / "registry.json"
    if not reg.exists():
        papers = archived(old, "audit")
        later = archived(last / "annex", "statements")["docs"]
        batch = {r["code"]: r for r in table(old / "finance.csv")}
        records, docs = directory(intake, prior, [*batch, TC, ZJ])
        for p in (last / "source/documents").glob("*.json"):
            merge_record(records, read(p))
        for c in (TC, ZJ):
            for p in (data / "value-9101/raw").glob(c + "-2026-*.json"):
                records[c].update(read(p))
        for c, r in batch.items():
            h = read(gate / "workpapers" / (c + ".json"))
            a = papers[c]
            q = a["q3"] or later.get(c)
            r.update(
                h=h["cells"],
                document=h["document"],
                scope=h["scope"],
                unit=h["unit"],
                currency=h["currency"],
                q=q,
                notes=a["notes"],
                conflicts=h["conflicts"],
                added_actions=[
                    x for x in records[c].values() if ACTION.search(x["title"])
                ],
            )
        atomic_json(reg, batch)
        atomic_json(stage / "assets-index.json", {c: records[c] for c in [TC, ZJ]})
    batch = read(reg)

    def jobs():
        for c, r in batch.items():
            q = r["q"]
            sources = [r["document"], *r["added_actions"]]
            if q:
                sources.append(q["source"])
            texts = {
                v["doc"]: Path(v["text"]).read_text() for v in sources if v.get("text")
            }
            yield (
                c,
                dict(
                    texts=texts,
                    h=r["h"],
                    q=q,
                    direct=r["prior_shares"] or None,
                    ap=r["notes"]["periods"],
                    due=r["notes"]["tables"]
                    .get("一年内到期的非流动负债", {})
                    .get("items", []),
                ),
            )

    dispatch(root, "finance", value_v216_finance, jobs())


def leases(root, data):
    from . import value_v216_leases

    def jobs():
        for c, x in read(root / "finance/registry.json").items():
            q = x["q"]
            docs = {"H": (x["document"], x["h"])}
            if q:
                docs["Q"] = (q["source"], q["cells"])
            yield (
                c,
                dict(
                    docs={
                        k: dict(
                            doc=d["doc"],
                            cells=v,
                            text=Path(d["text"]).read_text() if "text" in d else None,
                        )
                        for k, (d, v) in docs.items()
                    }
                ),
            )

    dispatch(root, "leases", value_v216_leases, jobs())


def run(root, stage):
    from .value_daily import ROOT

    if root.resolve().is_relative_to(ROOT):
        raise ValueError("须独立研究目录")
    with lock(root, blocking=False):
        if (root / "annex/research.json").exists():
            return
        path = root / "manifest.json"
        if not path.exists():
            atomic_json(
                path,
                dict(
                    start=now(),
                    version=VERSION,
                    base="074f5cc4f18d9322b79a59c03f2063f57569db4c",
                    gate=read(
                        root.parent
                        / "value-v2/financial/user-reset-20260911T120928Z/v25/rate.json"
                    ),
                    requests=0,
                ),
            )
        (root / "annex").mkdir(exist_ok=True)
        from .value_v216_assets import assets, joint
        from .value_v216_capital import capital

        steps = {
            "finance": finance,
            "assets": assets,
            "capital": capital,
            "joint": joint,
            "leases": leases,
        }
        steps[stage](root, root.parent)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
