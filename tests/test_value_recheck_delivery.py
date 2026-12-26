"""仅作开发验收，读取隔离回执；不连供应商、不进入研究运行链。"""

from collections import Counter
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

from mt1.research_work import read
from mt1.value_outlook_report import visible


def by_code(rows):
    return {r["code"]: r for r in rows}


def other(pack):
    item = dict(pack)
    for k in ("outlook_research", "research_at"):
        item.pop(k, None)
    item["financial_facts"] = dict(item["financial_facts"])
    item["financial_facts"].pop("research_at")
    return item


def verify(study):
    info = read(study / "published.json")
    parent = Path(info["parent"])
    prev = read(parent / "published.json")
    replay = study.parent / "replay"
    rec = read(replay / "receipt.json")
    assert (
        rec["not_published"]
        and not info["external_delivery"]
        and not info["actual_new"]
    )
    assert info["version"] == "mt1.v2.9.0" and prev["version"] == "mt1.v2.8.1"
    assert (
        info["frozen_at"] == prev["frozen_at"]
        and info["seller_cut"] == prev["seller_cut"]
    )
    assert read(study.parent / "reentry.json") == dict(
        reused=True, published_at=info["published_at"]
    )
    assert (parent / "formal.json").read_bytes() == (study / "formal.json").read_bytes()
    assert not (study / "observation.json").exists()
    old = by_code(read(parent / "ranked.json"))
    new = by_code(read(study / "ranked.json"))
    assert old.keys() == new.keys() and len(new) == 450
    assert len(prev["codes"]) == 25 and set(info["codes"]) - set(prev["codes"]) == {
        "601579.SH"
    }
    for c, r in prev["items"].items():
        assert all(
            info["items"][c][k] == r[k]
            for k in ("model_version", "inputs", "result", "evidence_at")
        )
        assert not (study / "results" / (c + ".json")).exists()
    for c, r in old.items():
        assert new[c]["rotation_position"] == r["rotation_position"]
        assert new[c]["registered_position"] == r["registered_position"]
        if c != "601579.SH":
            assert new[c]["score"] == r["score"]
        if r["conditional_only"]:
            assert (
                new[c]["conditional_only"]
                and not new[c]["historical"]
                and c not in info["codes"]
            )
        if not new[c]["rankable"]:
            assert new[c]["rank"] is None
    assert sum(r["conditional_only"] for r in old.values()) == 16
    checks = read(study / "coverage.json")
    assert checks["increment"]["both"] == ["002415.SZ", "600309.SH", "601579.SH"]
    assert (
        checks["increment"]["base"] == checks["increment"]["rankable"] == ["601579.SH"]
    )
    assert (
        checks["before"]["450"]["base"] == 21 and checks["after"]["450"]["base"] == 22
    )
    assert checks["current_groups"]["groups"]["未覆盖机会"]["marked"] == 102
    assert (
        checks["current_groups"]["groups"]["条件历史"]
        == checks["prior_groups"]["groups"]["条件历史"]
    )
    oldvalid = sorted((r["rank"], c) for c, r in old.items() if r["rankable"])
    assert [c for k, c in oldvalid] == sorted(
        (c for k, c in oldvalid), key=lambda c: new[c]["rank"]
    )
    for g in read(study / "comparison.json").values():
        for r in g["control"]["v28r2"]["rows"]:
            if old[r["code"]]["rank"] is None:
                assert r["prior_rank"] is r["delta"] is None
    times = [
        info["frozen_at"],
        prev["published_at"],
        info["evidence_at"],
        info["registered_at"],
        (
            datetime.fromisoformat(info["published_at"]) - timedelta(microseconds=1)
        ).isoformat(),
        info["published_at"],
    ]
    vis = {
        t: sum(visible(info, info["epoch"], info["day"], c, t) is not None for c in new)
        for t in times
    }
    assert list(vis.values()) == [0, 0, 0, 0, 0, 26]
    before = by_code(read(replay / "company-packs-frozen.json"))
    after = by_code(read(replay / "company-packs.json"))
    assert before.keys() == after.keys() == set(rec["companies"])
    report = (replay / "original-report.md").read_text()
    assert info["text"] in report
    for c, item in after.items():
        assert "outlook_research" not in before[c]
        assert item.get("outlook_research") == info["items"].get(c)
        if c in info["items"]:
            assert item["outlook_research"]["text"] in report
    old_before = by_code(read(parent.parent / "replay/company-packs-frozen.json"))
    old_after = by_code(read(parent.parent / "replay/company-packs.json"))
    for c in old_before.keys() & before.keys():
        assert before[c] == old_before[c]
        assert other(after[c]) == other(old_after[c])
    for c in info["selection"]["focus"]:
        f = c + ".json"
        paper = read(study / "notes" / f)
        assert (
            paper["scope"] == "合并"
            and paper["period"] == "20260630"
            and paper["opening_period"] == "20251231"
        )
        assert (
            paper["document"]["first_seen_at"]
            <= paper["reviewed_at"]
            <= info["evidence_at"]
        )
        assert Path(paper["document"]["pdf"]).is_file()
        assert (study / "papers" / (c + ".md")).is_file()
        proof = paper["proof"]
        txt = Path(paper["document"]["text"]).read_text().split("\f")
        for row in [*proof["ap_rows"], *proof["lines"].values()]:
            assert row["evidence"] == txt[row["page"] - 1].splitlines()[row["line"] - 1]
        data = read(study / "checks" / f)
        for y, orgs in data["full"].items():
            assert len(orgs) == len(set(orgs)) >= 2
            for r in data["reports"][y]["records"]:
                for row in r["versions"]:
                    assert row["raw"]["quarter"] == y + "Q4"
                    assert datetime.fromisoformat(
                        row["first_seen_at"]
                    ) <= datetime.fromisoformat(info["seller_cut"])
        if not paper["resolved"]:
            assert not paper["history"] and len(proof["cases"]) in (4, 8)
        elif c != "601579.SH":
            assert c not in info["codes"] and new[c]["rank"] is None
            for k in data["jobs"]:
                result = read(study / "conditional" / k / "results" / f)
                assert "联合" in result["tests"]
    work = study.parent
    ledger = work / "ledger"
    meta = read(ledger / "receipt.json")
    assert meta["source_at"] == info["published_at"] and not meta["external_delivery"]
    with (ledger / "fields.csv").open(encoding="utf-8-sig", newline="") as fp:
        fields = list(csv.DictReader(fp))
    assert len(fields) == meta["fields"] and {r["代码"] for r in fields} == set(
        info["stages"]
    )
    assert all(r["首见"] and r["URL或本地来源"] for r in fields)
    assert len([r for r in fields if r["范围"] == "直接股本"]) == 10
    assert len({r["字段"] for r in fields if r["范围"] == "经营及行动"}) == 11
    assert {r["代码"] for r in fields if r["范围"] == "合并三季报"} == set(
        checks["increment"]["both"]
    )
    report = (ledger / "report.md").read_text()
    assert "分档销量结构" not in report and "终止分拆海康机器人" in report
    requests = list(
        map(json.loads, (work / "q3/requests.jsonl").read_text().splitlines())
    )
    assert all(
        (
            datetime.fromisoformat(b["at"]) - datetime.fromisoformat(a["at"])
        ).total_seconds()
        >= 4.99
        for a, b in zip(requests, requests[1:])
    )
    hosts = {}
    for label, paths in [
        ("提取", (work / "extract/results").glob("*.json")),
        ("新增", (study / "results").glob("*.json")),
        ("独立条件", (study / "conditional").glob("*/results/*.json")),
    ]:
        rows = list(map(read, paths))
        hosts[label] = dict(
            count=Counter(r["host"] for r in rows),
            seconds=sum(r["seconds"] for r in rows),
        )
    return dict(
        visibility=vis,
        ledger_fields=len(fields),
        common_packs=len(before.keys() & old_before.keys()),
        not_published=rec["not_published"],
        readers=rec["readers"],
        total_packs=len(before),
        prior_results=25,
        queue_unchanged=True,
        hosts=hosts,
        http=Counter(r["http"] for r in requests),
        pdfs=sum(r["target"].endswith(".pdf") for r in requests),
        elapsed=sum(r["elapsed"] for r in requests),
        first=requests[0]["at"],
        last=requests[-1]["received_at"],
    )


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), ensure_ascii=False, indent=2))
