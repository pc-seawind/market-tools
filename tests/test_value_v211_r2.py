"""隔离构造 R1 错配、迟到的资本切片和一次跨更正的行情。"""

from pathlib import Path

import pytest

from mt1 import value_v211_forward as fw, value_v211_r2 as r2
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_outlook_report import visible_layers
from mt1.value_v211_projection import REVISION, corrected, project_conditions
from mt1.value_v211_coverage import FOCUS, VERSION


T0 = "2026-12-27T13:00:00+08:00"
T1 = "2026-12-27T13:11:00+08:00"
T2 = "2026-12-29T13:00:00+08:00"
T3 = "2026-12-29T14:00:00+08:00"
CHEM = FOCUS[-1]


def combo(study, code, prior):
    key = code + "-1"
    source = study / "cost/results" / (key + ".json")
    scenario = study / "classes" / (code + ".json")
    atomic_json(scenario, dict(values={key: dict(scenario="列示", project9=1, ap9=2)}))
    prior[code] = dict(
        base=dict(smallest=111), version="mt1.v2.10.1", source=str(scenario)
    )
    valid = dict(value=25, safety=0.6, covers=True, upside=1.5, weight=0.9)
    paths = [dict(assumed_paid=p, shares=2, surplus=4 - int(p)) for p in (False, True)]
    tests = {
        "基档": dict(valid, paths=paths, previous=111),
        "联合": valid,
        "专项联合": valid,
        "余现不认已付": dict(valid, value=23.5),
        "余现不认未付": dict(valid, value=23),
    }
    grid = [
        dict(valid, side=0),
        dict(side=1, value=None, covers=None, safety=None, reason="WACC≤g"),
        dict(side=-1, value=0, covers=False, safety=None),
    ]
    atomic_json(
        source,
        dict(
            issuer=code,
            version=VERSION,
            grid=grid,
            tests=tests,
            costs={"个股三窗": dict(wacc=0.03)},
            shift={},
            specific=0,
            effects={},
            relative={},
            host="隔离",
            received_at=T0,
            sides={k: valid for k in "熊基牛"},
        ),
    )
    atomic_json(
        study / "forward/frozen" / (code + ".json"),
        dict(
            retrospective=dict(close=10),
            valuations={key: dict(source=str(source), inputs="旧输入")},
        ),
    )


@pytest.fixture
def study(tmp_path, monkeypatch):
    monkeypatch.setattr(r2, "now", lambda: T2)
    monkeypatch.setattr(fw, "now", lambda: T3)
    s = tmp_path / "study"
    parent = tmp_path / "old.json"
    prior = {"rest": dict(version="原版")}
    for c in FOCUS:
        combo(s, c, prior)
    atomic_json(parent, dict(condition=dict(items=prior)))
    added = [f"新增{i}" for i in range(7)]
    for c in added:
        atomic_json(
            s / "added-cost/results" / (c + ".json"),
            dict(
                version=VERSION,
                code=c,
                tests=dict(issuer=dict(wacc=0.07), industry=dict(wacc=0.06)),
            ),
        )
    atomic_json(
        s / "added-cost/receipt.json", dict(codes=added, basis="合并", published_at=T1)
    )
    reg = s / "forward"
    atomic_json(reg / "measurement.json", {})
    atomic_json(
        reg / "measurements.json",
        dict(items={CHEM: dict(targets=[], status="条件", peers=[], sw=None)}),
    )
    atomic_json(
        s / "published.json",
        dict(
            version=VERSION,
            parent=str(parent),
            registered_at=T0,
            published_at=T0,
            epoch="e",
            day="d",
            text="研究",
            codes=[],
            capital=dict(codes=["既有"], items={"既有": dict(text="原诊断")}),
            condition=dict(
                items={
                    **prior,
                    CHEM: dict(version=VERSION, text="冒名", cash_stress="旧"),
                }
            ),
            recheck=dict(
                codes=[CHEM], items={CHEM: dict(version="前版", cash_stress="旧")}
            ),
            observation=dict(registry=str(reg), items={CHEM: dict(text="观察")}),
        ),
    )
    return s


def test_current_fields_not_prior_in_both_writers(study):
    v = read(study / "published.json")
    previous = read(Path(v["parent"]))["condition"]["items"]
    v["condition"]["items"] = previous
    project_conditions(study, study, v, previous, VERSION, T0)
    assert v["condition"]["items"][CHEM]["base"]["smallest"] == 25
    dest = r2.publish(study)
    v = read(dest / "published.json")
    focus = v["condition"]["focus"]
    assert focus["cells"] == 9 and focus["missing_reasons"] == {"WACC≤g": 3}
    row = v["condition"]["items"][CHEM]
    assert row["base"]["smallest"] == 25 and row["previous"]["base"]["smallest"] == 111
    assert row["sensitivity"] == dict(
        valid=2, missing=1, covers=1, smallest=0, largest=25
    )
    assert row["version"] == REVISION and row["model_version"] == VERSION
    assert row["profiles"] == read(Path(row["source"]))["values"]
    assert "旧输入" not in str(row["profiles"])
    assert v["condition"]["items"]["rest"] == dict(version="原版")
    assert row["cash_stress"] == v["recheck"]["items"][CHEM]["cash_stress"]
    assert v["recheck"]["items"][CHEM]["previous"]["cash_stress"] == "旧"
    b = row["cash_stress"][CHEM + "-1"]
    assert b["不认剩余现等·假设未付"]["value"] == 23
    assert b["不认剩余现等·假设已付"]["value"] == 23.5
    cap = v["capital"]
    assert cap["diagnostic_codes"] == ["既有"] and len(cap["codes"]) == 8
    for c in cap["added_codes"]:
        assert not visible_layers(v, "e", "d", c, T1)
        item = visible_layers(v, "e", "d", c, T2)["capital_research"]
        assert item["source_at"] == T1 and item["published_at"] == T2
        assert item["tests"]["issuer"]["wacc"] == 0.07 and "base" not in item


def test_forward_never_resets_or_resurrects_r1(study, tmp_path):
    before = read(study / "published.json")
    sessions = tmp_path / "sessions"
    atomic_json(
        sessions / "2026-12-28.json",
        dict(date="2026-12-28", previous="2026-12-25", closes={CHEM: 13}),
    )
    dest = corrected(study)
    event = dict(
        id="a",
        kind="invalid",
        code=CHEM,
        reason="合成",
        source="合成",
        announced_at=T1,
        first_seen_at=T1,
    )
    summary = fw.progress(study, [event], sessions)
    snapshot = read(dest / "published.json")
    assert (
        summary["anchors"] == 1
        and summary["invalid"] == 1
        and summary["visible_at"] == T0
    )
    assert fw.progress(dest, [event], sessions) == summary
    assert r2.batch(study)["published_at"] == T2
    reader = read(dest / "forward/reader/published.json")
    assert reader["parent_at"] == T2 and reader["published_at"] == T3
    assert reader["observation_start"] == T0
    assert (
        reader["condition"] == snapshot["condition"]
        and reader["capital"] == snapshot["capital"]
    )
    assert reader["observation"]["items"][CHEM]["text"].count("截至") == 1
    assert not visible_layers(reader, "e", "d", CHEM, T2)
    assert (
        visible_layers(reader, "e", "d", CHEM, T3)["condition_research"]["base"][
            "smallest"
        ]
        == 25
    )
    assert not (dest / "forward/measurements.json").exists()
    assert not (study / "forward/reader").exists()
    assert (
        read(study / "published.json") == before
        and read(dest / "published.json") == snapshot
    )


def test_resume_before_publication(study):
    file = study / "added-cost/results/新增6.json"
    row = read(file)
    file.unlink()
    dest = corrected(study)
    with pytest.raises(FileNotFoundError):
        r2.publish(study)
    assert not (dest / "published.json").exists()
    request = read(dest / "manifest.json")
    atomic_json(file, row)
    assert r2.publish(study) == dest
    assert read(dest / "manifest.json") == request
    assert len(read(dest / "published.json")["capital"]["added_codes"]) == 7
