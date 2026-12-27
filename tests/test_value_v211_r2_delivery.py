"""V2.11.1 离线交付复查。只比对已发布字段和回放，不调用估值器。

PYTHONPATH=. python3 tests/test_value_v211_r2_delivery.py STUDY REPLAY LATEST OUT
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import inspect
from pathlib import Path
import sys

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_note_source import now
from mt1.value_outlook import HOSTS, pending, probe, shard
from mt1.value_v211_projection import REVISION
from mt1.value_v211_coverage import FOCUS


def calculate(job, flow, perpetuity):
    """只带数字列的独立读端验算；不传工作树、行情或财务原件。"""
    from math import isclose

    if "capital" in job:
        for test in job["capital"].values():
            if not isclose(test["wacc"], test["equity_leg"] + test["debt_leg"]):
                raise ValueError("资本两腿与读数不符")
        return dict(code=job["code"], capital=len(job["capital"]))
    price = job["price"]
    missing = {}
    for row in job["grid"] + job["tests"]:
        value, safety, upside, covers, reason = row
        if value is None:
            if not reason or (safety, upside, covers) != (None, None, None):
                raise ValueError("缺格被填入数值")
            missing[reason] = missing.get(reason, 0) + 1
        elif (
            covers != (value >= price)
            or not isclose(upside, value / price - 1, abs_tol=1e-12)
            or (value <= 0 and safety is not None)
            or (value > 0 and not isclose(safety, 1 - price / value, abs_tol=1e-12))
        ):
            raise ValueError("覆盖、安全边际或上行读数不符")
    if missing != job["reasons"]:
        raise ValueError("原因计数不符")
    return dict(
        code=job["code"],
        grid=len(job["grid"]),
        tests=len(job["tests"]),
        missing=missing,
    )


def distribute(out, jobs):
    todo = pending(out, jobs)
    if todo:
        with ThreadPoolExecutor(len(HOSTS)) as pool:
            states = dict(zip(HOSTS, pool.map(probe, HOSTS)))
            atomic_json(out / "hosts" / (now() + ".json"), states)
            hosts = [h for h in HOSTS if states[h]["eligible"]]
            source = "flow=perpetuity=None\n" + inspect.getsource(calculate)
            for code in todo:
                atomic_json(
                    out / "inputs" / (code + ".json"),
                    dict(facts=dict(code=code, model_version=REVISION, **jobs[code])),
                )
            runs = [
                pool.submit(shard, out, h, todo[i :: len(hosts)], source)
                for i, h in enumerate(hosts)
            ]
            for future in runs:
                future.result()
    if left := pending(out, jobs):
        raise RuntimeError(f"读端复核未完成 {left}")
    rows = [read(out / "results" / (key + ".json")) for key in jobs]
    return dict(
        hosts=dict(Counter(r["host"] for r in rows)),
        seconds=sum(r["seconds"] for r in rows),
        grid=sum(r.get("grid", 0) for r in rows),
        tests=sum(r.get("tests", 0) for r in rows),
        capital=sum(r.get("capital", 0) for r in rows),
    )


def compact(rows):
    return [
        [r.get(k) for k in ("value", "safety", "upside", "covers", "reason")]
        for r in rows
    ]


def counts(rows):
    values = [r["value"] for r in rows if r["value"] is not None]
    return dict(
        valid=len(values),
        missing=len(rows) - len(values),
        covers=sum(r["covers"] is True for r in rows),
        smallest=min(values),
        largest=max(values),
    )


def matrices(view, r1, study, jobs):
    section = view["condition"]
    assert len(section["codes"]) == 8 and section["codes"] == r1["condition"]["codes"]
    for code in set(section["codes"]) - set(FOCUS):
        assert section["items"][code] == r1["condition"]["items"][code]
    codes = {}
    all_cells = []
    old = read(Path(r1["parent"]))["condition"]["items"]
    for c in FOCUS:
        x = section["items"][c]
        assert x["previous"] == old[c]
        assert x["version"] == REVISION and x["published_at"] == view["published_at"]
        assert x["source"] != old[c]["source"]
        matrix = read(Path(x["source"]))
        assert matrix["values"] == x["profiles"]
        frozen = read(study / "forward/frozen" / (c + ".json"))
        assert frozen["valuations"].keys() == x["profiles"].keys()
        bases = []
        cells = []
        for key, row in x["profiles"].items():
            raw = read(study / "cost/results" / (key + ".json"))
            assert row["result"] == frozen["valuations"][key]["source"]
            assert row["inputs"] == str(study / "cost/inputs" / (key + ".json"))
            assert row["price"] == frozen["retrospective"]["close"]
            tests = raw["tests"]
            assert row["tests"] == tests and row["paths"] == tests["基档"]["paths"]
            assert frozen["valuations"][key]["tests"] == {
                k: t["value"] for k, t in tests.items()
            }
            assert row["assumptions"]["wacc"] == tests["基档"]["wacc"]
            assert f"{tests['基档']['value']:.4f}" in x["text"]
            bases.append(tests["基档"])
            grid = raw["grid"]
            assert len(grid) == 108 and counts(grid) == row["grid"]
            for i, label in enumerate(("熊", "基", "牛"), -1):
                case = row["cases"][label]
                assert case["grid"] == [r for r in grid if r["side"] == i]
                assert all(case[k] == v for k, v in raw["sides"][label].items())
            if c == "600309.SH":
                cash = x["cash_stress"]
                assert (
                    view["recheck"]["items"][c]["cash_stress"]
                    == cash
                    == matrix["cash_stress"]
                )
                for path in row["paths"]:
                    paid = path["assumed_paid"]
                    tag = "已付" if paid else "未付"
                    b = cash[key]["不认剩余现等·假设" + tag]
                    assert b["assumed_paid"] is paid and b["surplus"] == path["surplus"]
                    assert b["shares"] == path["shares"]
                    for k in ("value", "safety", "covers", "upside"):
                        assert b[k] == tests["余现不认" + tag][k]
                    assert f"{b['value']:.6f}" in x["text"]
                assert {p["assumed_paid"] for p in row["paths"]} == {False, True}
            jobs[key] = dict(
                price=row["price"],
                tests=compact(row["tests"].values()),
                grid=compact(grid),
                reasons=row["missing_reasons"],
            )
            cells.extend(grid)
        assert counts(bases) == matrix["base"] == x["base"]
        assert counts(cells) == matrix["sensitivity"] == x["sensitivity"]
        assert (
            Counter(r["reason"] for r in cells if r["value"] is None)
            == x["missing_reasons"]
        )
        codes[c] = {
            k: x[k] for k in ("source", "base", "sensitivity", "missing_reasons")
        }
        all_cells.extend(cells)
    focus = section["focus"]
    assert counts(all_cells) == focus["sensitivity"]
    assert len(all_cells) == focus["cells"] == 972 and len(jobs) == 9
    assert focus["missing_reasons"] == {"缺增量回报": 240, "WACC≤g": 36}
    assert [counts(all_cells)[k] for k in ("valid", "missing", "covers")] == [
        696,
        276,
        628,
    ]
    return codes


def capitals(view, r1, study, jobs):
    cap = view["capital"]
    receipt = read(study / "added-cost/receipt.json")
    orig = r1["capital"]
    assert cap["diagnostic_codes"] == orig["codes"] and len(orig["codes"]) == 30
    for code in orig["codes"]:
        assert cap["items"][code] == orig["items"][code]
    assert cap["added_codes"] == receipt["codes"] == r1["v211"]["bridges"]
    assert len(set(cap["codes"])) == len(cap["items"]) == 37
    for c in receipt["codes"]:
        row = cap["items"][c]
        file = study / "added-cost/results" / (c + ".json")
        assert row["source"] == str(file) and row["period"] == "20260630"
        assert (
            row["source_at"]
            == receipt["published_at"]
            < row["published_at"]
            == view["published_at"]
        )
        assert row["model_version"] == receipt["version"] and row["version"] == REVISION
        assert all(row[k] == v for k, v in read(file).items() if k != "version")
        assert "非完整每股" in row["text"] and "base" not in row
        assert c not in view["codes"] and c not in view["condition"]["items"]
        obs = view["observation"]["items"][c]
        assert obs["status"] == "缺估值" and not read(Path(obs["source"]))["valuations"]
        jobs[c] = dict(capital=row["tests"])
    return cap["added_codes"]


def consumer(view, folder, out):
    from test_value_v211_delivery import readers

    receipt = read(folder / "receipt.json")
    audit = read(folder / "value-tracking.json")["financial_audit"]
    texts = [
        (folder / file).read_text()
        for file in ("original-report.md", "value-tracking.md")
    ]
    expected = set(
        view["condition"]["codes"]
        + view["capital"]["added_codes"]
        + ["601579.SH", "000425.SZ", "000028.SZ"]
    )
    packs = read(folder / "company-packs.json")
    assert {p["code"] for p in packs} == set(receipt["companies"]) == expected
    assert len(packs) == len(expected) == 18
    layers = Counter()
    for section in ("condition", "capital", "observation", "recheck", "outlook"):
        rows = (view if section == "outlook" else view[section])["items"]
        assert audit[section]["items"] == rows
        for pack in packs:
            c = pack["code"]
            assert pack.get(section + "_research") == rows.get(c)
            if c in rows:
                assert all(rows[c]["text"] in t for t in texts)
                layers[section] += 1
    out.mkdir(exist_ok=True)
    check = out / "clock.json"
    if not check.exists():
        atomic_json(check, readers(Path(view["parent"]).parent, folder, out, view))
    clock = read(check)
    assert clock["visible"] == receipt["outlook_at"] == view["published_at"]
    return dict(clock, matched=dict(layers))


def verify(dest, replay, latest, out):
    view = read(dest / "published.json")
    study = Path(view["parent"]).parent
    r1 = read(study / "published.json")
    reader = read(dest / "forward/reader/published.json")
    assert view["version"] == reader["version"] == REVISION
    for child, base in ((reader, view), (view, r1)):
        assert child["parent_at"] == base["published_at"] < child["published_at"]
        assert child["parent_registered_at"] == base["registered_at"]
    assert (
        view["observation_start"] == reader["observation_start"] == r1["published_at"]
    )
    assert view["observation"]["items"] == r1["observation"]["items"]
    summary = reader["observation"]["summary"]
    assert summary["visible_at"] == r1["published_at"]
    assert summary["targets_path"] == str(study / "forward/measurements.json")
    for key in ("v211", "summary", "codes", "items", "selection", "stages"):
        assert r1[key] == view[key] == reader[key]
    for key in ("condition", "capital", "recheck"):
        assert (
            view[key] == reader[key]
            and reader[key]["published_at"] == view["published_at"]
        )
    jobs = {}
    cases = matrices(view, r1, study, jobs)
    added = capitals(view, r1, study, jobs)
    checks = distribute(out / "cpu", jobs)
    result = dict(
        version=REVISION,
        cases=cases,
        added=added,
        sets=view["v211"]["sets"],
        published=consumer(view, replay, out / "published"),
        resumed=consumer(reader, latest, out / "resumed"),
        observations={
            k: summary[k]
            for k in (
                "visible_at",
                "asof",
                "counts",
                "targets",
                "anchors",
                "errors",
                "invalid",
                "horizons",
            )
        },
        checks=checks,
        requests=0,
        model_runs=0,
        external_delivery=False,
    )
    atomic_json(out / "receipt.json", result)
    print(checks, result["resumed"]["matched"])


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:]))
