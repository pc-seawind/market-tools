"""V2.9 R2 开发验收：原消费文件与跨时点真实读端。只读，不执行估值。"""

from collections import Counter
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

from mt1.research_work import read
from mt1.value_daily import ROOT
from mt1.value_financial_report import company_line, material
from mt1.value_shadow import company_pack


def prior_fields(pack):
    # 仅忽略此次读取时间和新增的独立证据，旧财务、V2.5、模型项和路由逐项保留。
    row = dict(pack)
    row.pop("recheck_research", None)
    row.pop("research_at")
    row["financial_facts"] = dict(row["financial_facts"])
    row["financial_facts"].pop("research_at")
    return row


def check_prior(view, ready, sample, stamp):
    counts = Counter()
    for row in sample:
        p = company_pack(
            ROOT,
            ready,
            dict(code=row["code"], selection=row["selection"]),
            research_at=stamp,
            outlook=view,
        )
        assert "financial_error" not in p and "note_error" not in p
        counts["packs"] += 1
        counts["models"] += "outlook_research" in p
        counts["evidence"] += "recheck_research" in p
        assert "V2.9" not in company_line(p)
    assert counts == dict(packs=len(sample), models=0, evidence=0)
    facts = material(
        ROOT, view["epoch"], note_at=view["note_at"], outlook=view, research_at=stamp
    )
    assert (
        "note_audit" in facts and "recheck" not in facts and "V2.9" not in facts["text"]
    )
    return counts


def verify(study, replay):
    view = read(study / "published.json")
    parent = Path(view["parent"])
    old = read(parent / "published.json")
    v28 = Path(old["parent"])
    previous = read(v28 / "published.json")
    initial = parent.parent / "replay"
    receipt = read(replay / "receipt.json")
    recorded = read(initial / "receipt.json")
    assert (
        receipt["not_published"]
        and not view["external_delivery"]
        and not view["actual_new"]
    )
    assert receipt["readers"] == recorded["readers"]
    assert (
        receipt["companies"] == recorded["companies"]
        and len(set(receipt["companies"])) == 37
    )
    assert view["version"] == "mt1.v2.9.1" and old["version"] == "mt1.v2.9.0"
    assert read(study.parent / "reentry.json") == dict(
        reused=True, published_at=view["published_at"]
    )
    assert all(
        view[k] == old[k]
        for k in (
            "items",
            "codes",
            "selection",
            "stages",
            "note_at",
            "evidence_at",
            "frozen_at",
        )
    )
    assert len(previous["items"]) == 25
    for code, row in previous["items"].items():
        for k in ("inputs", "result", "model_version", "evidence_at"):
            assert view["items"][code][k] == row[k]
    assert read(parent / "formal.json") == read(v28 / "formal.json")
    assert not any(
        (study / k).exists()
        for k in ("results", "observation.json", "formal.json", "ranked.json")
    )
    conditions = {r["code"] for r in read(v28 / "ranked.json") if r["conditional_only"]}
    assert len(conditions) == 16 and "605056.SH" in conditions
    assert {
        r["code"] for r in read(parent / "ranked.json") if r["conditional_only"]
    } == conditions
    layer = view["recheck"]
    frozen = read(replay / "company-packs-frozen.json")
    sample = read(replay / "company-packs.json")
    assert frozen == read(initial / "company-packs-frozen.json")
    assert not any("outlook_research" in p or "recheck_research" in p for p in frozen)
    assert [p["code"] for p in sample] == receipt["companies"]
    assert list(map(prior_fields, sample)) == list(
        map(prior_fields, read(initial / "company-packs.json"))
    )
    focus = set(old["selection"]["focus"])
    observed = {p["code"] for p in sample if "recheck_research" in p}
    models = {p["code"] for p in sample if "outlook_research" in p}
    base = {c for c, v in old["items"].items() if "tests" in read(Path(v["result"]))}
    rank = {r["code"] for r in read(parent / "ranked.json") if r["rankable"]}
    assert observed == focus == set(receipt["recheck_codes"]) == set(layer["items"])
    assert (
        models
        == set(old["codes"])
        == set(receipt["outlook_codes"])
        == set(layer["outlook_codes"])
    )
    assert (
        base == set(layer["base_codes"])
        and rank == set(layer["rankable_codes"])
        and rank < base < models
    )
    assert (len(focus), len(models), len(base), len(rank)) == (10, 26, 22, 21)
    assert focus & models == {"601579.SH"} and not conditions & (focus | models)
    tracking = read(replay / "value-tracking.json")["financial_audit"]
    assert tracking["recheck"] == layer
    assert all(tracking[k] == recorded[k] for k in ("pool", "hits", "note_audit"))
    full = (replay / "original-report.md").read_text()
    standalone = (replay / "value-tracking.md").read_text()
    for doc in (full, standalone):
        assert layer["text"] in doc and "分档销售收入" in doc and "分档销量" not in doc
        assert "终止分拆海康机器人" in doc and "非已结算转让" in doc
        assert (
            "基档 15.2040" in doc and "联合 9.6319" in doc and "专项联合 9.5638" in doc
        )
    details = {}
    for pack in sample:
        code = pack["code"]
        assert pack.get("outlook_research") == old["items"].get(code)
        if code not in focus:
            continue
        n = read(parent / "notes" / (code + ".json"))
        item = pack["recheck_research"]
        assert item == layer["items"][code] and item["stage"] == old["stages"][code]
        assert (
            item["reviewed_at"] == n["reviewed_at"]
            and item["evidence_at"] == old["evidence_at"]
        )
        assert item["sources"][0]["source"] == n["document"]["source"]
        assert "rank" not in item and "score" not in item
        text = item["text"]
        for key in ("solved", "review", "reviewed_at", "next_evidence", "evidence_at"):
            assert item[key] and item[key] in text
        assert (
            n["document"]["first_seen_at"] in text and n["document"]["source"] in text
        )
        assert standalone.count(text) == full.count(text) == 1
        matches = [
            i
            for i, t in enumerate(full.splitlines(), 1)
            if t.startswith("**" + code + "｜")
            and text in t
            and company_line(pack) in t
        ]
        assert len(matches) == 1
        if item["stage"] == "历史条件":
            vals = [r["fcff"] for r in n["proof"]["cases"]]
            assert len(vals) == (8 if code == "000729.SZ" else 4)
            assert "history" not in item and item["gaps"] and "仅条件" in text
            assert item["conditional"]["fcff_min"] == min(vals) and item["conditional"][
                "fcff_max"
            ] == max(vals)
            assert f"[{min(vals):,.2f}, {max(vals):,.2f}]" in text
            if code == "000729.SZ":
                assert "单列其他" in text and "新增租赁未拆" in text
        elif item["stage"] == "九月条件":
            assert (
                item["bridge"] == n["bridge"]
                and f"{n['bridge']['net_debt']:,.2f}" in text
            )
            assert "9月" in text and item["gaps"] and "仅条件" in text
        else:
            assert item["history"] == n["history"] and "-11,207,438.47" in text
            assert "工程设备应付" in text and "新增租赁 0.00" in text
        details[code] = dict(
            stage=item["stage"], report_line=matches[0], in_model=code in models
        )
    publish = datetime.fromisoformat(view["published_at"])
    assert (
        view["parent_at"] == old["published_at"]
        and layer["published_at"] == view["published_at"]
    )
    ready = read(Path(receipt["source"]) / "receipt.json")["registered"]
    clock = {view["frozen_at"]: dict(packs=len(frozen), models=0, evidence=0)}
    for t in (
        datetime.fromisoformat(old["published_at"]),
        publish - timedelta(microseconds=1),
    ):
        clock[t.isoformat()] = check_prior(view, ready, sample, t)
    clock[publish.isoformat()] = dict(
        packs=len(sample), models=len(models), evidence=len(observed)
    )
    return dict(
        version=view["version"],
        began_from=view["parent_at"],
        visibility=clock,
        readers=receipt["readers"],
        stages=Counter(r["stage"] for r in details.values()),
        details=details,
        base=len(base),
        rankable=len(rank),
        intersection=sorted(models & focus),
        prior_models=25,
        prior_conditions=len(conditions),
        assigned=read(parent / "formal.json")["actual"],
        frozen_unchanged=True,
        other_fields_unchanged=True,
        not_published=receipt["not_published"],
    )


if __name__ == "__main__":
    print(
        json.dumps(
            verify(Path(sys.argv[1]), Path(sys.argv[2])), ensure_ascii=False, indent=2
        )
    )
