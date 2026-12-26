"""只读验收：真实消费者、指派、迟见边界、独立格及保护名单。"""

from collections import Counter
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from mt1.value_daily import ROOT
from mt1.value_financial_report import material
from mt1.value_outlook_report import visible_layers
from mt1.value_shadow import company_pack
from mt1.research_work import read


def verify(study):
    view = read(study / "published.json")
    replay = study.parent / "replay"
    rec = read(replay / "receipt.json")
    meta = read(study / "manifest.json")
    summaries = view["summary"]
    parent = read(Path(meta["parent"]) / "published.json")
    assert all(
        view[key] == parent[key]
        for key in (
            "selection",
            "items",
            "codes",
            "stages",
            "note_at",
            "frozen_at",
            "actual_new",
            "seller_cut",
            "seller_rows",
        )
    )
    assert rec["not_published"] and not view["external_delivery"]
    assert summaries["actual"] == read(Path(meta["model"]) / "formal.json")["actual"]
    assert not set(summaries["matrices"]) & set(view["codes"])
    assert set(summaries["scope"]) & set(summaries["old_conditions"]) == set(
        summaries["protected"]
    )
    assert (
        len(summaries["old_conditions"]) == 16
        and len(summaries["protected"]) == 5
        and len(summaries["scope"]) == 97
    )
    assert len(summaries["earlier"]) == 7
    assert sum(view["recheck"]["items"][c]["cases"] for c in summaries["earlier"]) == 32
    assert not set(summaries["protected"]) & set(summaries["historical_added"])
    for g in ("450", "431"):
        assert sum(summaries["partitions"][g].values()) == int(g)
        before = summaries["before"][g]
        after = summaries["after"][g]
        for key in (
            "study",
            "base",
            "rankable",
            "pressure",
            "pending",
            "bridge",
            "conditional_only",
        ):
            assert before[key] == after[key]
        assert before["historical"] + 2 == after["historical"]
    codes = rec["companies"]
    assert len(set(codes)) == len(codes) == len(view["replay_codes"])
    packs = read(replay / "company-packs.json")
    pre = read(replay / "company-packs-frozen.json")
    outputs = [
        (replay / f).read_text() for f in ("value-tracking.md", "original-report.md")
    ]
    stamp = datetime.fromisoformat(view["published_at"]) - timedelta(microseconds=1)
    counts = Counter()
    for previous, pack in zip(pre, packs, strict=True):
        c = pack["code"]
        assert previous["code"] == c and not visible_layers(
            view, view["epoch"], view["day"], c, stamp
        )
        for layer, source in [("outlook", view)] + [
            (key, view[key]) for key in ("recheck", "condition", "capital")
        ]:
            k = layer + "_research"
            assert k not in previous and ((k in pack) == (c in source["codes"]))
            if k in pack:
                assert pack[k] == source["items"][c]
                assert all(pack[k]["text"] in body for body in outputs), (c, layer)
                counts[layer] += 1
    assert counts == dict(outlook=26, capital=5, recheck=100, condition=8)
    ready = read(Path(rec["source"]) / "receipt.json")["registered"]
    for pack in packs:
        if pack["code"] in {"000858.SZ", "002415.SZ", "601579.SH"}:
            early = company_pack(
                ROOT,
                ready,
                dict(code=pack["code"], selection=pack["selection"]),
                research_at=stamp,
                outlook=view,
            )
            assert not any(
                k in early
                for k in (
                    "financial_error",
                    "note_error",
                    "condition_research",
                    "recheck_research",
                    "outlook_research",
                    "capital_research",
                )
            )
    audit = material(
        ROOT, view["epoch"], note_at=view["note_at"], outlook=view, research_at=stamp
    )
    assert "note_audit" in audit and not (
        {"recheck", "condition", "outlook", "capital"} & audit.keys()
    )
    return dict(
        not_published=True,
        before_us=stamp.isoformat(),
        readers=rec["readers"],
        companies=len(codes),
        layers=counts,
        actual=summaries["actual"],
    )


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), ensure_ascii=False))
