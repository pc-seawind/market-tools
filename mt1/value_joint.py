"""mt1 V2.8｜独立研究入口。在线取证沿用原有队列，此处不连接供应商。"""

import argparse
import json
from pathlib import Path
from . import value_joint_model, value_panel_model
from .data import HERE, atomic_json
from .research_work import read, lock
from .review_time import instant
from .value_daily import ROOT
from .value_joint_evidence import (
    ambiguous,
    supplement,
    extended_sample,
    windows,
    peer_set,
)
from .value_joint_rank import metrics
from .value_note_source import now
from .value_note_versions import as_of
from .value_outlook import compute
from .value_outlook_inputs import eligible, shares, build_item
from .value_panel_inputs import comparison, revisions

VERSION = "mt1.v2.8.0"


def counts(rows):
    return dict(
        n=len(rows),
        **{
            k: sum(bool(r[k]) for r in rows)
            for k in (
                "original",
                "parsed",
                "complete",
                "historical",
                "bridge",
                "conditional_only",
                "pending",
            )
        },
        both=sum(r["historical"] and r["bridge"] for r in rows),
    )


def stages(row):
    return {
        k: row[k]
        for k in (
            "original",
            "parsed",
            "complete",
            "historical",
            "bridge",
            "conditional_only",
            "pending",
        )
    }


def cohort(parent, base, policy, work, note_at, originals):
    rows = read(parent / "cohort.json")
    inputs = {}
    for r in rows:
        c = r["code"]
        r["before"] = stages(r)
        n = as_of(base, "companies/" + c + ".json", note_at)
        r["queue"] = dict(
            original=n["original"],
            parsed=n["parsed"],
            complete=n["complete"],
            historical=bool(n["history"]),
            bridge=bool(n["bridge"]),
            conditional_only=bool(n.get("conditional_history")),
            pending=n["pending"],
        )
        r["queue_at"] = n["at"]
        r["queue_evidence"] = n.get("evidence")
        if c in originals:
            n = read(Path(r["evidence"]))["row"]
        r["basis"] = "V2.7独立" if c in originals else "V2.5"
        r["union"] = dict(
            r["queue"],
            historical=bool(n["history"]),
            bridge=bool(n["bridge"]),
            complete=n["complete"],
        )
        if c in policy["edit"]:
            n = supplement(n, policy["edit"][c], work / "notes" / (c + ".json"))
            r["basis"] = "V2.8独立"
        condition = r["before"]["conditional_only"] or bool(
            n.get("conditional_history")
        )
        gaps = n["gaps"].copy()
        if c in policy["exceptions"]:
            gaps.append(policy["exceptions"][c])
        if n["history"] and r["group"] == "new":
            issue = ambiguous(read(Path(n["evidence"]))["cells"])
            if issue:
                condition = True
                gaps.append(issue)
        if c == "605056.SH":
            gaps.append("咸亨两期工程、设备及费用款未拆，保留R2四角条件")
        can = eligible(n) and not condition
        include = can and (r["included"] or c in policy["new"])
        if include:
            inputs[c] = n
        r.update(
            eligible=can,
            included=include,
            original=n["original"],
            historical=bool(n["history"]) and not condition,
            bridge=bool(n["bridge"]),
            conditional_only=condition,
            parsed=n["parsed"],
            complete=n["complete"],
            pending=n["pending"],
            status="条件历史" if condition else n["status"],
            evidence=n.get("evidence"),
            first_seen_at=n["first_seen_at"],
            gaps=gaps,
            reason=(
                "明确三法研究"
                if include
                else "条件不晋级"
                if condition
                else "待季报、行动或分部补证"
                if can
                else n["status"]
            ),
        )
    return rows, inputs


def clock(parent, note_at, at):
    if not (instant(parent) <= instant(note_at) <= instant(at) <= instant(now())):
        raise ValueError("需母版之后且不晚于真实时钟的证据截点")


def prepare(dest, parent, registry, work, note_at, at):
    pub = read(parent / "published.json")
    source = Path(pub["parent"])
    prev = read(source / "manifest.json")
    clock(pub["published_at"], note_at, at)
    cut = instant(at)
    base = ROOT / "financial" / pub["epoch"] / "v25"
    vintage = as_of(base, "summary.json", note_at)
    if vintage["at"] != note_at:
        raise ValueError("无此整版")
    policy = read(registry)
    old_policy = read(Path(prev["registry"]))
    pop, inputs = cohort(parent, base, policy, work, note_at, old_policy["amend"])
    additions = inputs.keys() - set(pub["strict_codes"])
    atomic_json(dest / "cohort.json", pop)
    formal = read(parent / "formal.json")
    atomic_json(dest / "formal.json", formal)
    e = read(Path(prev["source"]) / "evidence.json")
    atomic_json(dest / "history.json", metrics(formal["order"], e))
    risk, early = extended_sample(Path(prev["risk"]), work / "early.json", cut)
    raw = read(source / "seller-rows.json")
    relatives = read(Path(read(Path(prev["parent"]) / "manifest.json")["relative"]))
    capital = shares(read(base.parent / "catalog.json"), pub["day"], cut, additions)
    stock = ROOT / "evidence/raw" / pub["day"] / "market.json"
    market = read(stock)
    if instant(market["fetched_at"]) > cut:
        raise ValueError("行情晚于登记")
    quotes = {q["ts_code"]: q for q in market["rows"]}
    windows_by_code = {}
    for c, n in inputs.items():
        name = c + ".json"
        item_path = dest / "prepared" / name
        if item_path.exists():
            windows_by_code[c] = read(item_path)["facts"]["windows"]
            continue
        if c not in additions:
            item = read(source / "inputs" / name)
            result = pub["items"][c]
            item["facts"]["saved"] = {
                k: result[k] for k in ("assumptions", "cases", "relative")
            }
            item["reuse"] = dict(
                published_at=pub["published_at"],
                result=result["received_at"],
                source=str(parent),
            )
        else:
            reports, excluded = revisions(
                raw.get(c, []), pub["day"], instant(pub["evidence_at"])
            )
            q3 = read(work / "quarters" / name)
            if max(instant(q3["at"]), instant(n["at"])) > cut:
                raise ValueError(f"{c} 补证晚于登记")
            q3.pop("document")  # 预提取记录存的是公告ID，报告保留完整原件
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
                prev["macro"]["rates"],
                prepared_quarter=q3,
            )
            sample = comparison(risk, e[c]["sw"], c, e)
            item.update(
                excluded_reports=excluded,
                risk_sample=sample,
                announcement_index=read(work / "q3" / (c + "-actions.json")),
                seller_at_freeze=revisions(
                    raw.get(c, []), pub["day"], instant(pub["frozen_at"])
                )[0],
            )
            item["facts"]["risk_sample"] = {
                k: v for k, v in sample.items() if k not in ("capital", "peers")
            }
        win = windows(risk, early, c, item["risk_sample"])
        windows_by_code[c] = win
        item["facts"].update(
            model_version=VERSION,
            windows=win,
            market_equity=quotes[c]["total_mv"] * 10000,
        )
        atomic_json(item_path, item)
    peer_file = dest / "peer.json"
    if not peer_file.exists():
        atomic_json(peer_file, peer_set(work, windows_by_code, quotes, cut))
    peers = read(peer_file)
    for c in inputs:
        p = dest / "inputs" / (c + ".json")
        if not p.exists():
            item = read(dest / "prepared" / p.name)
            item["facts"]["peer_planned"] = c in peers
            item["facts"]["levered"] = [
                {k: v[k] for k in ("code", "de", "asset", "beta")}
                for v in peers.get(c, [])
                if "asset" in v
            ]
            atomic_json(p, item)
    rec = dict(
        version=VERSION,
        parent=str(parent),
        parent_at=pub["published_at"],
        source=prev["source"],
        epoch=pub["epoch"],
        frozen_at=pub["frozen_at"],
        evidence_at=at,
        note_at=note_at,
        seller_cut=pub["evidence_at"],
        day=pub["day"],
        risk=prev["risk"],
        early=str(work / "early.json"),
        macro=prev["macro"],
        quotes=str(stock),
        quote_seen=market["fetched_at"],
        codes=list(inputs),
        before=pub["strict_codes"],
        old9=pub["previous"],
        new=[c for c in inputs if c in additions],
        registered_at=now(),
        registry=str(registry),
        work=str(work),
        external_delivery=False,
        actual_new=[],
    )
    atomic_json(dest / "manifest.json", rec)
    return rec


def batch(dest, parent, registry, note_at, at):
    from .value_joint_report import publish

    if dest.resolve().is_relative_to(ROOT) or dest.resolve().is_relative_to(
        parent.resolve()
    ):
        raise ValueError("须用独立目录")
    with lock(dest, blocking=False):
        req = dest / "request.json"
        key = dict(parent=str(parent), registry=str(registry), note_at=note_at, at=at)
        if req.exists() and read(req) != key:
            raise ValueError("跨期或不同登记须另用目录")
        if not req.exists():
            atomic_json(req, key)
        if (dest / "published.json").exists():
            return dict(
                reused=True, published_at=read(dest / "published.json")["published_at"]
            )
        manifest = dest / "manifest.json"
        rec = (
            read(manifest)
            if manifest.exists()
            else prepare(dest, parent, registry, dest.parent, note_at, at)
        )
        compute(
            dest, rec["codes"], extension=value_panel_model, layers=(value_joint_model,)
        )
        return publish(dest, rec)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument(
        "--registry", type=Path, default=HERE / "docs/value-joint-v28.json"
    )
    parser.add_argument("--note-at", required=True)
    parser.add_argument("--at", required=True)
    print(json.dumps(batch(**vars(parser.parse_args())), ensure_ascii=False))
