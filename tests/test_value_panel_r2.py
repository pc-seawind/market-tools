"""V2.7 R2 的测试只用本地构造样本，不访问行情、供应商和运行库。"""

from copy import deepcopy
from datetime import datetime
import sqlite3

import pytest

from mt1 import value_panel_r2 as r2
from mt1 import value_panel_sources as sources
from mt1.data import atomic_json
from mt1.value_financial_report import company_line
from mt1.value_intrinsic import flow, perpetuity
from mt1.value_outlook_report import visible
from mt1.value_panel_compare import (
    contrast,
    seller_coverage,
    safety_row,
    safety_key,
    ranked,
)
from mt1.value_panel_model import calculate, margins
from mt1.value_panel_report import assess, order_key, describe

STAMP = "2026-12-27T02:46:00+08:00"
DAY = "2026-12-25"


def report(year, org="甲", **kw):
    raw = dict(
        report_date="20261117",
        create_time="20261118",
        org_name=org,
        quarter=f"{year}Q4",
        op_rt=1,
        np=2,
        eps=3,
    )
    return dict(
        first_seen_at=STAMP,
        unit="万元/万元/元每股",
        currency="CNY",
        raw=dict(raw, **kw),
    )


def test_touched_is_not_forecast():
    full = [report(y) for y in range(2026, 2029)]
    pairs = full + [report(y, "乙") for y in range(2026, 2029)]
    rows = {
        "A": pairs,
        "B": full + [report(2027, create_time="20261201", op_rt=None, np=None, eps=0)],
        "C": [report(y, quarter=f"{y}Q3") for y in range(2026, 2029)],
        "D": [
            report(2026, " "),
            dict(report(2027), unit="元"),
            dict(report(2028), currency="USD"),
            report(2029),
        ],
        "E": [*full, report(2026)],
        "F": [report(2028), report(2028, np=8)],
        "G": [dict(report(2027), first_seen_at="2026-12-28T00:00:00+08:00")],
    }
    s = seller_coverage(rows, DAY, datetime.fromisoformat(STAMP))
    assert (
        s["raw_issuers"],
        s["valid_issuers"],
        s["org_years"],
        s["one"],
        s["two"],
    ) == (6, 3, 12, 2, 1)
    assert s["issuers"]["B"]["full_min"] == 0 and s["issuers"]["B"]["org_years"] == 3
    assert s["issuers"]["C"]["annual"] == 0 and s["issuers"]["C"]["raw"] == 3
    assert s["issuers"]["F"]["org_years"] == 0


def test_original_page_quota_and_recovery(tmp_path, monkeypatch):
    # 两个测试日期只在独立临时库内切换；fetch 仅记录参数、生成一行本地测试页。
    db = sqlite3.connect(tmp_path / "forecasts.db")
    db.execute("CREATE TABLE attempts(day)")
    db.close()
    folder = tmp_path / "seller"
    for n in range(3):
        atomic_json(folder / f"attempt-2026-12-27T0{n}.json", {})
    args = folder, "20261109", "20261117"
    page = folder / "20261109-20261117-0.json"
    atomic_json(page, dict(has_more=True, rows=[{}] * 3000))
    before = page.read_bytes()
    cursor = sources.history_cursor(*args)
    assert not cursor["complete"] and cursor["next_offset"] == 3000
    calls = []

    def fetch(path, endpoint, **kw):
        calls.append(kw["offset"])
        data = dict(has_more=False, rows=[{}], fetched_at="2026-12-28T10:00:00+08:00")
        atomic_json(path, data)
        return data

    monkeypatch.setattr(sources, "fetch", fetch)
    monkeypatch.setattr(sources, "now", lambda: STAMP)
    with pytest.raises(RuntimeError, match="额度"):
        sources.history(*args, root=tmp_path)
    assert not calls
    monkeypatch.setattr(sources, "now", lambda: "2026-12-28T10:00:00+08:00")
    atomic_json(tmp_path / "raw/report_rc/next_call.json", sources.time.time() + 61)
    with pytest.raises(RuntimeError, match="间隔"):
        sources.history(*args, root=tmp_path)
    atomic_json(tmp_path / "raw/report_rc/next_call.json", 0)
    assert not sources.history(*args, root=tmp_path)["more"]
    assert sources.history(*args, root=tmp_path)["reused"]
    assert calls == [3000] and page.read_bytes() == before
    assert sources.history_cursor(*args)["complete"]


def test_mixed_corners_preserve_source_and_opening_is_not_sept():
    inp = dict(
        h1_cells={
            "opening.ap_project": {"value": 8485579.86},
            "ap_project": {"value": 5526745.05},
        },
        facts=dict(
            history=dict(
                start_wc=199170300.85,
                end_wc=439543376.96,
                delta_wc=240373076.11,
                fcff=-213699972.19,
            ),
            gross_wc=452314419.83,
        ),
    )
    snapshot = deepcopy(inp)
    rows = list(r2.corners(inp))
    assert [round(r["fcff"], 2) for r in rows] == [
        -213699972.19,
        -216658807,
        -222185552.05,
        -208173227.14,
    ]
    assert [round(r["sept_wc"], 2) for r in rows] == [457841164.88, 452314419.83] * 2
    for x in rows:
        assert x["closing_wc"] - x["opening_wc"] == x["delta_wc"]
    assert inp == snapshot


def test_contrast_filters_before_cut_and_keeps_reviews():
    f = dict(order=list("ABCDEF"), budget=2, actual=[dict(kind="review", code="B")])
    order = list("FAEDBC")
    g = contrast(f, order, set("BCD"), {c: {} for c in "BCD"})
    assert g["control"] == list("BC") and g["research"] == list("DB")
    assert g["entered"] == ["D"] and g["exited"] == ["C"] and g["overlap"] == ["B"]
    assert not g["actual_new"] and f["order"] == list("ABCDEF")
    assert [(r["formal"], r["research"]) for r in g["rows"]] == [(1, 2), (2, 3), (3, 1)]


def example():
    data = {k: dict(n=0, spread=None) for k in ("op_rt", "np", "eps")}
    return dict(
        code="Z",
        day=DAY,
        price=0.01,
        sales=900,
        h1_sales=600,
        ttm=1200,
        productive=400,
        rou=10,
        project_h1=5,
        gross_wc=150,
        capex=30,
        tax=0.2,
        ebit=90,
        interest=0,
        money=500,
        cash=500,
        debt=0,
        nonop=20,
        nci=0,
        equity=1000,
        shares=100,
        rates=dict(rf=0.015, erp=0.05, aaa=0.02, long=0.02),
        history=dict(da=30, lease=1, capex=20, ebit=60),
        relative=dict(
            adapter="一般",
            windows=[dict(parent=1)],
            relative=None,
            gaps=[],
            peer=dict(n=0),
            history=dict(n=0),
        ),
        seller={str(y): dict(data, full=[]) for y in range(2026, 2029)},
        periods={
            k: dict(revenue=value, grossprofit_margin=10)
            for k, value in zip(
                ("20231231", "20241231", "20251231", "20250930", "20260930"),
                (1050, 1100, 1200, 900, 900),
            )
        },
        profile=dict(sales=300, segment="甲", page=1, business="乙", fail="丙"),
        risk_sample=dict(peer_beta=None, peer_n=2, beta=1.2, short=0.9, peer_roic=0.09),
    )


@pytest.mark.parametrize(
    "key,label", [("peer_beta", "同业"), ("short", "个股60"), ("beta", "个股120")]
)
def test_grid_missing_dimension_and_visibility(key, label):
    x = example()
    x["risk_sample"].update(peer_beta=0.8, peer_n=5)
    x["risk_sample"][key] = None
    if key == "peer_beta":
        x["risk_sample"]["peer_n"] = 2
    r = calculate(x, flow, perpetuity)
    a = r["assessment"] = assess(x, r)
    for case in r["cases"].values():
        grid = case["grid"]
        assert (
            len(grid)
            == len({(t["discount"], t["g"], t["return_basis"]) for t in grid})
            == 36
        )
        lost = [g for g in grid if g["discount"] == label]
        assert len(lost) == 9 and all(g["covers"] is None and g["reason"] for g in lost)
    assert (
        a["valid"] == a["covered"] == 27 and a["invalid"] == 9 and not a["all_covered"]
    )
    assert order_key(dict(code="Z", registered_rank=1), {"Z": r})[0] != 0
    if key == "peer_beta":
        assert "同业风险样本不足" in "；".join(a["missing"]) and "β=1" in a["tier"]
        text, _ = describe(
            dict(
                facts=x,
                risk_sample=dict(x["risk_sample"], industry="测试", capital=[]),
                document=dict(source="a"),
                q3=dict(document=dict(source="b")),
                reviewed={},
            ),
            r,
            "例",
        )
        view = dict(
            epoch="e",
            day=DAY,
            codes=["Z"],
            published_at=STAMP,
            items={"Z": dict(text=text)},
        )
        assert visible(view, "e", DAY, "Z", "2026-12-27T02:45:59+08:00") is None
        line = company_line({"outlook_research": visible(view, "e", DAY, "Z", STAMP)})
        assert "β=1" in line and "27/36" in line and "不适用 9" in line


def test_magnitude_ties_gaps_and_no_false_floor():
    x = example()
    r = calculate(x, flow, perpetuity)
    r["assessment"] = assess(x, r)
    a = r["assessment"]
    a["stress"]["车载降价5%等额侵蚀EBIT"] = margins(0.01, 0.008)
    z = safety_row(r, 1)
    assert z["operating"] < 0 < z["common"] and z["stress_cross"]
    old = safety_key(z, "base")
    for change in [
        dict(base=0.0001),
        dict(spread=0.5),
        dict(stress_cross=False),
        dict(missing=z["missing"] + ["缺项"]),
    ]:
        assert safety_key(dict(z, **change), "base") != old
    other = dict(z, code="A", registered_rank=8)
    rank = ranked([other, z], "base")
    assert rank["Z"]["position"] == rank["A"]["tied_rank"] == 1
    assert list(ranked([other, dict(z, base=0.0001)], "base")) == ["A", "Z"]
    a["stress"]["利润率-1pp"] = margins(0.01, 0)
    absent = safety_row(r, 1)
    assert absent["common"] is None and absent["operating"] is None
    assert not ranked([absent], "operating")


def test_resume_is_read_only(tmp_path, monkeypatch):
    parent = tmp_path / "r1/study"
    dest = tmp_path / "r2/study"
    atomic_json(dest / "manifest.json", dict(parent=str(parent)))
    atomic_json(dest / "published.json", dict(published_at=STAMP))
    monkeypatch.setattr(r2, "compute", lambda *a, **kw: pytest.fail("重算"))
    assert r2.batch(dest, parent) == dict(reused=True, published_at=STAMP)
    with pytest.raises(ValueError):
        r2.batch(parent, parent)
