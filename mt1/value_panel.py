"""金融研究 V2.7：只在独立目录登记、计算、供显式回放。"""

import argparse
from collections import Counter
import json
from pathlib import Path

from . import value_panel_model
from .data import atomic_json, HERE
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_note_source import now
from .value_note_versions import as_of
from .value_outlook import compute
from .value_outlook_inputs import eligible, shares, build_item
from .value_panel_inputs import accumulated, comparison, market, revisions, supplement

VERSION = "mt1.v2.7.0"


def prepare(dest, parent, work, registry, note_at, at):
    old = read(parent / "manifest.json")
    parent_time = read(parent / "published.json")["published_at"]
    cut = instant(at)
    if not instant(parent_time) <= instant(note_at) <= cut <= instant(now()):
        raise ValueError("须使用母版之后的实际证据截点")
    base = ROOT / "financial" / old["epoch"] / "v25"
    vintage = as_of(base, "summary.json", note_at)
    if vintage["at"] != note_at:
        raise ValueError("需指定V2.5发布截点")
    source = Path(old["source"])
    e = read(source / "evidence.json")
    receipt = read(source / "receipt.json")
    population = read(parent / "cohort.json")
    pool = {r["code"] for r in population}
    policy = read(registry)
    ready = {}
    for r in population:
        c = r["code"]
        n = as_of(base, f"companies/{c}.json", note_at)
        if c in policy["amend"]:
            n = supplement(n, policy["amend"][c], work / "notes" / (c + ".json"))
        can = eligible(n)
        include = c in old["codes"] or c in policy["new"]
        if include and not can:
            raise ValueError(f"{c} 不满足独立双齐")
        if include:
            ready[c] = n
        r.update(
            original=n.get("original", False),
            parsed=n.get("parsed", False),
            complete=n.get("complete", False),
            historical=bool(n.get("history")),
            bridge=bool(n.get("bridge")),
            pending=n["pending"],
            status=n["status"],
            gaps=n["gaps"],
            included=include,
            eligible=can,
            prior=c in old["codes"],
            conditional_only=bool(n.get("conditional_history")),
            evidence=n.get("evidence"),
            reason=(
                "旧九家"
                if c in old["codes"]
                else "新增"
                if include
                else "专门口径/原样本"
                if r["group"] != "new"
                else "条件历史不晋级"
                if n.get("conditional_history")
                else "待季报全文及经营行动核对"
                if can
                else n["status"]
            ),
        )
    atomic_json(dest / "cohort.json", population)
    raw = accumulated(ROOT / "evidence", work / "seller", pool, cut)
    atomic_json(dest / "seller-rows.json", raw)
    risk_path = work / "risk.json"
    if not risk_path.exists():
        targets = pool.union(*(e[c]["sw"]["peer_codes"] for c in pool))
        atomic_json(
            risk_path,
            market(HERE / ".cron_state/mt1/parallel-panels" / old["day"], targets, cut),
        )
    market_data = read(risk_path)
    capital = shares(read(base.parent / "catalog.json"), old["day"], cut, policy["new"])
    relatives = read(Path(old["relative"]))
    reviews = {}
    for doc, reason in policy["reviews"].items():
        source_doc = read(work / "q3" / (doc + ".json"))
        if instant(source_doc["first_seen_at"]) > cut:
            raise ValueError("补证全文晚于截点")
        reviews[doc] = dict(
            source_doc,
            review=reason,
            same_day=source_doc["ann_date"] == old["day"].replace("-", ""),
        )
    atomic_json(dest / "review.json", reviews)
    for c, n in ready.items():
        path = dest / "inputs" / (c + ".json")
        if path.exists():
            continue
        reports, excluded = revisions(raw.get(c, []), old["day"], cut)
        if c in old["codes"]:
            item = read(parent / "inputs" / (c + ".json"))
            prior = read(parent / "results" / (c + ".json"))
            item["prior"] = dict(
                input=str(parent / "inputs" / path.name),
                result=str(parent / "results" / path.name),
                coverage=prior["coverage"],
                published_at=parent_time,
            )
            item["facts"]["baseline"] = {
                k: v["dcf"] for k, v in prior["cases"].items() if "dcf" in v
            }
        else:
            item = build_item(
                c,
                e[c],
                n,
                relatives[c],
                work / "q3",
                policy["new"][c],
                capital[c],
                reports,
                cut,
                old["macro"]["rates"],
            )
            item["seller_at_freeze"] = revisions(
                raw.get(c, []), old["day"], instant(old["frozen_at"])
            )[0]
            item["announcement_index"] = read(work / "q3" / (c + "-actions.json"))
        item.update(
            reports=reports,
            excluded_reports=excluded,
            evidence_at=at,
            reviewed={k: v for k, v in reviews.items() if v["code"] == c},
        )
        risk = comparison(market_data, e[c]["sw"], c, e)
        item["risk_sample"] = risk
        item["facts"].update(
            model_version=VERSION,
            risk_sample={
                k: v for k, v in risk.items() if k not in ("capital", "peers")
            },
            seller={
                y: {k: v for k, v in record.items() if k != "records"}
                for y, record in reports.items()
            },
        )
        atomic_json(path, item)
    state = HERE / ".cron_state/mt1"
    priority = read(
        state / "research-handoff" / old["epoch"] / "research-priority.json"
    )
    assignment = read(
        state
        / "research-work"
        / old["epoch"]
        / "evening-market-recap-20261225T1830.json"
    )
    actual = [dict(code=i["code"], kind=i["kind"]) for i in assignment["items"]]
    atomic_json(
        dest / "formal.json",
        dict(
            order=priority["order"],
            active_at=priority["published_at"],
            run_id=assignment["run_id"],
            actual=actual,
            assigned_at=assignment["assigned_at"],
            budget=receipt["comparison"]["budget"],
            routes=receipt["route_counts"],
        ),
    )
    counts = {
        k: sum(bool(x[k]) for x in population)
        for k in (
            "original",
            "parsed",
            "complete",
            "historical",
            "bridge",
            "pending",
            "eligible",
            "conditional_only",
        )
    }
    rec = dict(
        version=VERSION,
        epoch=old["epoch"],
        day=old["day"],
        parent=str(parent),
        parent_at=parent_time,
        work=str(work),
        registry=str(registry),
        source=str(source),
        frozen_at=old["frozen_at"],
        evidence_at=at,
        note_at=note_at,
        registered_at=now(),
        codes=list(ready),
        total=len(pool),
        previous=old["codes"],
        macro=old["macro"],
        note_totals=vintage["total"],
        coverage=counts,
        groups=Counter(r["group"] for r in population),
        risk=str(risk_path),
    )
    atomic_json(dest / "manifest.json", rec)
    return rec


def batch(dest, parent, work, registry, note_at, at):
    if dest.resolve().is_relative_to(ROOT):
        raise ValueError("不得写入原数据根")
    with lock(dest, blocking=False):
        key = dict(
            parent=str(parent.resolve()),
            work=str(work.resolve()),
            registry=str(registry.resolve()),
            note_at=note_at,
            at=at,
        )
        path = dest / "request.json"
        if path.exists() and read(path) != key:
            raise ValueError("不同期次请另用独立目录")
        if not path.exists():
            atomic_json(path, key)
        if (dest / "published.json").exists():
            rec = read(dest / "published.json")
            return dict(
                reused=True, published_at=rec["published_at"], codes=rec["codes"]
            )
        manifest = dest / "manifest.json"
        rec = (
            read(manifest)
            if manifest.exists()
            else prepare(dest, parent, work, registry, note_at, at)
        )
        compute(dest, rec["codes"], extension=value_panel_model)
        from .value_panel_report import publish

        return publish(dest, rec)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--parent", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--registry", type=Path, default=HERE / "docs/value-panel-v27.json")
    p.add_argument("--note-at", required=True)
    p.add_argument("--at", required=True)
    print(json.dumps(batch(**vars(p.parse_args())), ensure_ascii=False))
