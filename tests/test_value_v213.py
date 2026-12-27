"""隔离：不读真实账户，不把生成的年度结果送入任何登记册。"""

import pytest
from mt1.value_v212_beta import fit, returns
from mt1.value_v213_risk import estimate, peers
from mt1.value_v213_forward import measure, denominators
from mt1.value_v211_forward import record
from mt1.value_v211_model import rate_gap
from mt1.value_joint_model import weighted, relever
from mt1.value_outlook_model import solve
from mt1.value_panel_model import margins
from mt1.value_forward import observe, CONTRACT
from mt1.value_v213_report import classification
from mt1.value_v213_market import collect
from mt1.research_work import read
from mt1.data import atomic_json

START = "2026-12-27T16:30:56.983010+08:00"
CUT = "2027-04-01T16:00:00+08:00"
P = dict(
    profile="x",
    end_date="20261231",
    basis="FY",
    unit="CNY",
    scope="合并",
    metric="revenue",
    point=10,
    values={"基": 10, "熊": 5, "牛": 12},
    low=5,
    high=12,
    method="模型",
)
A = dict(
    P,
    code="x",
    kind="actual",
    id="a",
    announced_at="2027-03-10",
    first_seen_at="2027-03-12T11:00:00+08:00",
    value=8,
    vintage="original",
    locator="合并 p12",
    source="隔离",
)
F = dict(targets=[P, dict(P, basis="Q4")], registered_at=START)


def measured(events, cut=CUT):
    return measure(F, "f", list(events.values()), START, cut)


def test_late_revision():
    e = {}
    record(
        e,
        [
            A,
            A,
            dict(
                A,
                id="b",
                vintage="revision",
                value=0,
                first_seen_at="2027-04-02T12:00:00+08:00",
            ),
        ],
        ["x"],
        CUT,
    )
    assert len(e) == 2
    assert not measured(e, "2027-03-31T23:00:00+08:00")["errors"]
    r = measured(e)
    assert r["errors"][0]["error"] == 2 and r["targets"][1]["state"] == "期末已过缺披露"
    assert measured(e, START)["targets"][0]["state"] == "未到期"
    r = measured(e, "2027-04-02T12:00:00+08:00")
    counts, errors = denominators({"x": r})
    assert counts["已兑现"] == 1 and len(errors) == 2 and errors[1]["mape_n"] == 0
    with pytest.raises(ValueError):
        record(e, [dict(A, value=9)], ["x"], CUT)


@pytest.mark.parametrize(
    "change",
    [
        {"scope": "母公司"},
        {"unit": "千元"},
        {"end_date": "20251231"},
        {"first_seen_at": "2026-12-20T01:00:00+08:00"},
    ],
)
def test_not_matched(change):
    e = {}
    record(e, [dict(A, **change)], ["x"], CUT)
    result = measured(e)
    assert not result["errors"] and len(result["excluded"]) == 1


def test_invalidation():
    e = {}
    record(e, [A, dict(A, id="v2", kind="invalid", reason="口径更正")], ["x"], CUT)
    r = measured(e)
    counts, errors = denominators({"x": r})
    assert counts["失效"] == 1 and not errors and r["errors"][0]["state"] == "失效"


def test_actions_fees_and_halt():
    import datetime as dt

    dates = [
        (dt.date(2026, 12, 28) + dt.timedelta(days=i)).isoformat()
        for i in range(34)
        if i % 7 < 5
    ]
    rows = [
        dict(
            date=d,
            previous=dates[i - 1] if i else "2026-12-25",
            closes={"x": 100 + i, "p": 100},
            factors={"x": 1},
            indices={"000300.SH": 100},
        )
        for i, d in enumerate(dates)
    ]
    proof = dict(
        code="x",
        listing_status="listed",
        actions_status="none_verified",
        suspension_status="none_verified",
        start_date=dates[0],
        end_date=dates[-1],
        checked_at=CUT,
        sources=["隔离"],
    )

    def track():
        return observe(
            "x", START, dates[-1], rows, peers=["p"], peer_since=START, clearance=proof
        )

    r = track()["horizons"]["20d"]
    assert r["net_return"] == pytest.approx(
        1.2 * (1 - CONTRACT["exit_bps"] / 1e4) / (1 + CONTRACT["entry_bps"] / 1e4) - 1
    )
    assert r["peer_group"]["excess"] == pytest.approx(0.2)
    rows[4]["factors"]["x"] = 2
    assert track()["horizons"]["20d"]["net_return"] is None
    rows[4]["factors"]["x"] = 1
    del rows[3]["closes"]["x"]
    assert track()["horizons"]["20d"]["corporate_actions"] == "incomplete_price_window"
    del rows[0]["closes"]["x"]
    assert track()["anchor_date"] == dates[1]
    rows.pop(5)
    assert track()["horizons"]["20d"]["status"] == "session_missing"


def test_paired():
    days = ["20260105", "20260106", "20260107", "20260108", "20260109"]
    tape = {d: dict(vol=2, close=10, pre=10, pct=0, factor=1) for d in days}
    tape[days[1]].update(close=5, factor=2)
    tape[days[2]]["vol"] = 0
    series, events, gaps = returns(days, tape, dict.fromkeys(days, 1))
    assert series[days[1]][1:3] == (0, -50) and len(events) == 1 and len(gaps) == 2
    assert estimate(series, days[1:], set(), True)["daily"]["n"] == 2
    g = peers(
        dict(selected=["x", "y"], universe=2, members=["x"], near=[], groups={}),
        {"x": dict(windows={"5Y": dict(required=10, daily=dict(n=5, beta=3))})},
        "5Y",
    )
    assert g["incomplete"] == ["x"] and g["not_sampled"] == ["y"] and not g["industry"]


def test_capital_bounds():
    assert fit([(1, -10), (2, -20), (3, -30)])["beta"] == -10
    w = weighted(dict(rf=0.01, erp=0.05), -10, 0, 10, None, 0)["wacc"]
    assert w < 0 and rate_gap(w, 0.01, w) == "WACC≤g" and rate_gap(0.02, 0.02, 0.03)
    assert rate_gap(0.02, 0.01, 0.01) and not rate_gap(0.02, 0.01, 0.02)
    assert margins(7, -1)["safety"] is None and solve(5, 8, 1)["status"] == "无解"
    assert relever([dict(asset=1, de=1)] * 3, 1, 0.25)["beta"] == 1.75


def test_existing_page_not_repeated(tmp_path, monkeypatch):
    import sys
    import types

    monkeypatch.setitem(
        sys.modules, "requests", types.SimpleNamespace(Session=lambda: object())
    )
    atomic_json(tmp_path / "pages/x-daily.json", dict(rows=1))
    collect(tmp_path, [dict(code="x", api="daily")], 2)
    assert read(tmp_path / "pages/x-daily.json")["rows"] == 1


@pytest.mark.parametrize("layer,protected", [("每股条件", "False"), ("仅财务", "True")])
def test_conditions_not_ranked(layer, protected):
    assert classification(dict(current=layer, protected=protected), {"x": 1}) == layer


def test_known_event_not_a_new_invalidation():
    e = {}
    record(
        e,
        [dict(A, kind="invalid", reason="既有信息", announced_at="2026-12-25")],
        ["x"],
        CUT,
    )
    r = measured(e)
    assert (
        r["excluded"]
        and not r["invalid"]
        and r["targets"][0]["state"] == "期末已过缺披露"
    )


def test_resume_keeps_first_seen_anchor_and_revisions(tmp_path, monkeypatch):
    from mt1 import value_v213_forward as fw

    monkeypatch.setattr(fw, "now", lambda: CUT)
    folder = tmp_path / "progress"
    source = tmp_path / "frozen.json"
    atomic_json(source, dict(F, peers=[], sw=""))
    view = dict(
        observation_start=START,
        observation=dict(items=dict(x=dict(source=str(source)))),
    )
    tape = tmp_path / "cache"
    d = "2026-12-28"
    first = dict(
        date=d,
        previous="2026-12-25",
        closes={"x": 100},
        factors={"x": 1},
        indices={"000300.SH": 100},
    )
    atomic_json(tape / (d + ".json"), first)
    one = fw.snapshot(view, folder, [A], tape)
    tape2 = tmp_path / "rolled"
    atomic_json(tape2 / "2026-12-29.json", dict(first, date="2026-12-29", previous=d))
    two = fw.snapshot(
        view, folder, [A, dict(A, id="late", vintage="revision", value=13)], tape2
    )
    assert one["summary"]["events"] == 1 and two["summary"]["events"] == 2
    assert two["items"]["x"]["market"]["anchor_date"] == d
    assert two["items"]["x"]["targets"][0]["events"] == ["a", "late"]
    assert fw.snapshot(view, folder, [], tape2) == two
