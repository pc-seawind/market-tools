"""V2.8 R2 读端投影，不取数、不运行切片。"""

import csv
from datetime import datetime, timedelta

import pytest

from mt1 import value_joint_r2, value_joint_report
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_joint_rank import compare
from mt1.value_joint_report import split_uncovered
from mt1.value_outlook_report import visible


def test_split_missing_and_conditional_not_combined():
    rows = [
        dict(code=f"{bucket}{i}", bucket=bucket)
        for bucket, n in [("未覆盖机会", 390), ("条件历史", 16), ("其他口径", 4)]
        for i in range(n)
    ]
    marked = [r["code"] for r in rows[:103] + rows[390:398]]
    view = split_uncovered(rows, marked)
    assert (view["marked"], view["population"]) == (111, 406)
    groups = view["groups"]
    assert groups["未覆盖机会"] == dict(population=390, marked=103, codes=marked[:103])
    assert groups["条件历史"] == dict(population=16, marked=8, codes=marked[103:])


def test_ties_cross_budget_and_exclude_missing_before_delta():
    rows = [
        dict(code=c, rank=i, score=s, rankable=s is not None)
        for i, (c, s) in enumerate(zip("ZBCX", [(2,), (2,), (1,), None]), 1)
    ]
    view = compare(rows, list("XCZB"), list("XCBZ"), 1)
    assert view["top"] == ["Z"]  # 同分越过边缘仍只占预算一席
    z, b, c, x = view["control"]["formal"]["rows"]
    assert (z["position"], b["position"], c["position"], x["position"]) == (1, 2, 3, 4)
    assert (z["tied"], b["tied"], c["tied"]) == (1, 1, 3)
    assert (z["delta"], b["delta"], c["delta"]) == (1, 2, -2)
    assert x["prior"] == 1 and x["prior_rank"] is x["tied"] is x["delta"] is None
    assert view["control"]["formal"]["distinct_pairs"] == 2


def csv_rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def test_reader_keeps_values_and_blanks_unranked(tmp_path, monkeypatch):
    parent, dest = tmp_path / "r1", tmp_path / "r2"
    stamp = datetime.now().astimezone() - timedelta(seconds=2)
    old = dict(
        version="mt1.v2.8.0",
        codes=["A", "B"],
        day="2026-12-25",
        epoch="e",
        registered_at=stamp.isoformat(),
        note_at=stamp.isoformat(),
        evidence_at=stamp.isoformat(),
    )
    atomic_json(parent / "manifest.json", old)
    obs = parent / "observation.json"
    atomic_json(obs, dict(anchor_date=None))
    atomic_json(
        parent / "published.json",
        dict(old, hosts={}, observation=str(obs), published_at=stamp.isoformat()),
    )
    rows = [
        dict(
            rank=i,
            registered_rank=i,
            code=c,
            name=c,
            industry="业",
            group="new",
            routes=[],
            historical=True,
            bridge=True,
            evidence="doc",
            bucket=b,
            reason="明确三法研究",
            gaps=[],
            included=c in old["codes"],
            score=None,
            rankable=False,
        )
        for i, (c, b) in enumerate(
            zip("ABXY", ("不适用", "证据不足", "条件历史", "未覆盖机会")), 1
        )
    ]
    group = compare(rows, list("XBAY"), list("AYBX"), 2)
    for side in group["control"].values():
        for r in side["rows"]:
            r.pop("prior_rank")
            r["delta"] = r["prior"] - r["position"]  # 原版错值
    atomic_json(parent / "ranked.json", rows)
    atomic_json(parent / "comparison.json", {"450": group})
    atomic_json(parent / "formal.json", dict(order=list("XBAY")))
    atomic_json(parent / "history.json", {c: dict(quality=True) for c in "AB"})
    atomic_json(parent / "uncovered.json", ["Y", "X"])
    atomic_json(
        parent / "coverage.json",
        {
            "431": dict(current=dict(n=4)),
            "扩展研究": dict(
                study=2, dcf=1, rankable=0, pressure={"联合": dict(covered=0, valid=1)}
            ),
        },
    )
    for c in old["codes"]:
        atomic_json(
            parent / "inputs" / (c + ".json"),
            dict(
                facts=dict(
                    saved=dict(cases={"基": {}}), price=2, profile=dict(fail="证伪")
                )
            ),
        )
    atomic_json(parent / "results/A.json", dict(reason="过渡期购建不可分配"))
    val = dict(value=-1, covers=False, safety=None, upside=-1.5)
    gap = dict(value=None, covers=None, safety=None, upside=None, reason="稳态利润非正")
    atomic_json(
        parent / "results/B.json",
        dict(
            tests={
                "基档": val,
                "单压": val,
                "联合": val,
                "专项": gap,
                "专项联合": gap,
                "全压下沿": dict(gap, reason="必需格缺失"),
            }
        ),
    )
    monkeypatch.setattr(value_joint_report, "describe", lambda *args: [args[-1]])
    out = value_joint_r2.correct(dest, parent)
    view = read(dest / "published.json")
    assert "未覆盖机会 1/1，条件历史 1/1" in view["text"]
    assert read(dest / "uncovered.json") == ["Y", "X"]
    assert read(dest / "uncovered_groups.json") == view["uncovered_groups"]
    assert view["observation"] == str(obs) and not (dest / "observation.json").exists()
    assert visible(view, "e", old["day"], "B", stamp) is None
    b = visible(view, "e", old["day"], "B", out["published_at"])
    assert b["rank"] is None and b["queue_position"] == 2
    assert "联合 -1.0000" in b["text"] and "专项联合：稳态利润非正" in b["reason"]
    pop = csv_rows(dest / "population.csv")
    for i, c in enumerate(old["codes"]):
        item = view["items"][c]
        assert pop[i]["量值名次"] == "" and pop[i]["全池队列位置"] == str(i + 1)
        assert (
            item["reason"] == pop[i]["原因"]
            and item["reason"] in (dest / "report.md").read_text()
        )
        assert item["gaps"] and "明确三法研究" not in item["text"]
    assert all(
        r["可比变动"] == r["量值名次"] == "" for r in csv_rows(dest / "changes.csv")
    )
    assert value_joint_r2.correct(dest, parent) == dict(
        reused=True, published_at=out["published_at"]
    )
    with pytest.raises(ValueError, match="跨版"):
        value_joint_r2.correct(dest, tmp_path / "other")
    with pytest.raises(ValueError, match="独立"):
        value_joint_r2.correct(parent / "correction", parent)


def test_future_parent(tmp_path):
    parent = tmp_path / "old"
    atomic_json(
        parent / "published.json", dict(published_at="2099-01-01T00:00:00+08:00")
    )
    with pytest.raises(ValueError, match="晚于"):
        value_joint_r2.correct(tmp_path / "new", parent)
