"""隔离合成：不读本地研究档案，不生成真实观察。"""

from datetime import date, timedelta
from decimal import Decimal
import pytest

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_forward import observe, CSI
from mt1.value_joint_model import weighted
from mt1.value_outlook_model import solve, equity_bridge
from mt1.value_outlook_report import visible_layers
from mt1.value_range_inputs import stock_change
from mt1.value_range_tables import nature, parse_rows
from mt1.value_v211 import batch
from mt1.value_v211_books import amount, numbers, equity_difference
from mt1.value_v211_model import paths_after, rate_gap
from mt1 import value_v211_forward as fw

T0 = "2026-12-27T13:00:00+08:00"
T1 = "2027-02-01T14:00:00+08:00"
T2 = "2027-03-01T14:00:00+08:00"
T3 = "2028-03-01T14:00:00+08:00"


def test_precision_and_blank():
    assert amount({"value": 0}) == 0
    with pytest.raises(ValueError):
        amount(dict(value=None, excluded=False))
    assert amount(dict(value=None, excluded=True)) == 0
    p = numbers("集团 1,234.56 29.00")
    t = numbers("合计 1,234.55 29.00")
    assert equity_difference(p, t, "合并") == [Decimal("-.01"), 0]
    for a, b, scope in [
        (p, t, "母公司"),
        (p, t[:1], "合并"),
        (p, [Decimal("1234.6"), t[1]], "合并"),
    ]:
        with pytest.raises(ValueError):
            equity_difference(a, b, scope)


def test_crosspage_not_operating():
    pages = {
        "1": "应付账款列示\n单位：元\n项目 期末余额 期初余额\n设备款 12.50 11.00",
        "2": "货款及工程款 4.00 3.00\n合计 16.50 14.00",
    }
    assert [x["kind"] for x in parse_rows(pages, 1, True)] == ["长期", "未明", "合计"]
    assert nature("其他", True) == "未明"
    pages["2"] = "其他 4.00\n合计 16.50 14.00"
    with pytest.raises(ValueError):
        parse_rows(pages, 1, True)


def test_issuance_retirement_and_paid_once():
    assert stock_change(100, 95, 5)
    assert not stock_change(95, 95, 5)
    assert not stock_change(100, 105)
    b = equity_bridge(
        dict(
            profile=dict(payments=[3]),
            cash=51,
            money=56,
            nonop=2,
            debt=14,
            nci=-1,
            shares=95,
            interest=0,
        ),
        dict(reserve=8, tax=0.15),
        0,
        0.1,
    )
    assert b["balance"] == 48 and b["adjustment"] == 29
    p = list(
        paths_after(
            dict(
                main={"bridge": b},
                paths=[
                    dict(b, assumed_paid=False),
                    dict(b, assumed_paid=True, balance=38, debt=4),
                ],
            ),
            b,
        )
    )
    assert [r["adjustment"] for r in p] == [29, 29]
    assert [r["surplus"] for r in p] == [40, 30]


def test_low_rates_no_floor_and_no_clipped_solution():
    w = weighted(dict(rf=0.015, erp=0.05), -0.1, 0, 20, None, 0.25)
    assert w["wacc"] == pytest.approx(0.01)
    assert rate_gap(0.01, 0.01, 0.03) == "WACC≤g"
    assert rate_gap(0.02, 0.01, 0.01).startswith("增量回报")
    assert rate_gap(0.02, 0.01, None) == "缺增量回报"
    assert solve(100, 10, 1)["status"] == "无解"
    assert solve(100, 100, 0)["status"] == "多解"
    g = 0.0199999
    assert rate_gap(0.02, g, 0.02) is None
    assert (1 - g / 0.02) / (0.02 - g) == pytest.approx(50)


def event(uid, **kw):
    row = dict(
        code="A",
        id=uid,
        kind="actual",
        source="独立合成",
        locator="p1:2",
        value=105,
        metric="revenue",
        scope="合并",
        unit="CNY",
        end_date="20261231",
        basis="FY",
        announced_at=T1,
        first_seen_at=T2,
        vintage="original",
    )
    return row | kw


def info():
    return dict(
        targets=[
            fw.prediction(
                "模型",
                "a",
                2026,
                "revenue",
                "FY",
                {"低": 90, "基": 100, "高": 110},
                100,
            ),
            fw.prediction("卖方", "样本", 2026, "seller_np", "FY", {"X": 20}, 20),
        ],
        sw="S",
        peers=["B"],
        status="条件",
    )


def test_dual_clocks_late_revision_wrong_period_and_scope():
    events = {}
    cases = [
        event("a"),
        event("b", value=0, vintage="revision", announced_at=T2),
        event("c", scope="母公司"),
        event("d", unit="万元"),
        event("e", basis="Q4"),
        event("f", metric="n_income_attr_p"),
        event("g", end_date="20251231", announced_at=T0),
        event("h", value=19, metric="seller_np", basis_source="合成原报告p2"),
    ]
    fw.record(events, cases, ["A"], T1)
    assert not fw.score(info(), events.values(), T0, T1)["errors"]
    s = fw.score(info(), events.values(), T0, T2)
    assert len(s["excluded"]) == 5 and not s["missing"]
    assert [x["hit"] for x in s["errors"]] == [True, False, False]
    assert s["errors"][1]["ape"] is None
    assert s["errors"][0]["error"] == -5
    assert all(
        r["vintage"] == "revision"
        for r in fw.score(info(), events.values(), T1, T2)["errors"]
    )
    with pytest.raises(ValueError):
        fw.record(events, [event("a", value=99)], ["A"], T3)
    with pytest.raises(ValueError):
        fw.record(events, [event("not-real", announced_at=T0)], ["A"], T3)


def test_np_not_parent_and_revision_not_an_extra_sample():
    old = info()
    old["targets"][1]["metric"] = "n_income_attr_p"
    points = fw.measurement_points(old)
    assert old["targets"][1]["metric"] == "n_income_attr_p"
    assert points[1]["metric"] == "seller_np"
    events = {}
    fw.record(
        events,
        [
            event("parent", metric="n_income_attr_p"),
            event("old", vintage="revision", value=80),
            event("new", vintage="revision", value=101, announced_at=T2),
        ],
        ["A"],
        T3,
    )
    assert not fw.score(info(), events.values(), T0, T2)["errors"]
    result = fw.score(info(), events.values(), T0, T3)
    assert [r["id"] for r in result["excluded"]] == ["parent"]
    assert [r["latest"] for r in result["errors"]] == [False, True]
    groups = list(fw.statistics({"A": result}))
    latest = next(r for r in groups if r["vintage"] == "revision")
    assert latest["mae"] == latest["companies"] == latest["forecasts"] == 1
    assert sum(r["missing"] for r in groups if r["vintage"] == "original") == 2


def sessions():
    d = date(2026, 12, 27)
    for i in range(275):
        prev = d
        d += timedelta(days=1)
        while d.weekday() > 4:
            d += timedelta(days=1)
        yield dict(
            date=str(d),
            previous=str(prev),
            closes={"B": 8, **({"A": (8 if i == 4 else 10 + i)} if i else {})},
            factors={"A": 1 if i < 40 else 2},
            indices={CSI: 3000, "S": 100},
        )


def test_interrupted_sessions_do_not_skip_holes():
    data = list(sessions())
    missing = observe("A", T0, data[-1]["date"], data[:7] + data[8:])
    assert missing["missing_session"] == data[7]["date"]
    assert missing["horizons"]["20d"]["status"] == "session_missing"
    del data[10]["closes"]["A"]
    del data[21]["indices"][CSI]
    del data[21]["closes"]["B"]
    del data[41]["closes"]["A"]
    h = observe("A", T0, data[-1]["date"], data, peers=["B"])["horizons"]
    assert (
        h["20d"]["max_drawdown"] is None and h["20d"]["price_excess"]["csi300"] is None
    )
    assert h["20d"]["peer_group"]["excess"] is None
    assert h["40d"]["status"] == "end_price_missing"


def test_resume_frozen_observations(tmp_path, monkeypatch):
    f = tmp_path / "forward"
    folder = tmp_path / "sessions"
    projection = dict(
        version=fw.VERSION,
        epoch="e",
        day="2026-12-25",
        published_at=T0,
        codes=[],
        observation={"items": {"A": {"text": "观察"}}},
    )
    intake = tmp_path.parent / "intake" / "no-read.json"
    atomic_json(
        tmp_path / "manifest.json", dict(version=fw.VERSION, intake=str(intake))
    )
    atomic_json(tmp_path / "published.json", projection)
    assert batch(tmp_path, intake) == projection
    atomic_json(f / "frozen/A.json", info())
    data = list(sessions())
    for row in data:
        atomic_json(folder / (row["date"] + ".json"), row)
    monkeypatch.setattr(fw, "now", lambda: T3)
    entries = [
        event("a"),
        dict(
            code="A",
            id="b",
            kind="invalid",
            reason="分派",
            source="合成",
            first_seen_at=T2,
            announced_at=T1,
        ),
    ]
    s = fw.progress(tmp_path, entries, folder)
    assert fw.progress(tmp_path, entries, folder) == s
    assert s["anchors"] == s["errors"] == s["invalid"] == 1 and s["targets"] == 2
    assert len(read(f / "events.json")) == 2
    assert read(tmp_path / "published.json") == projection
    row = read(f / "progress.json")["items"]["A"]["market"]
    assert row["missing_before_anchor"] == [data[0]["date"]]
    assert row["anchor_close"] == 11
    h = row["horizons"]
    assert all(
        t["status"] == "observed_raw" and t["net_return"] is None for t in h.values()
    )
    assert h["20d"]["max_drawdown"] == pytest.approx(8 / 13 - 1)
    assert h["20d"]["peer_group"]["excess"] == pytest.approx(31 / 11 - 1)
    assert h["20d"]["price_excess"]["csi300"] == pytest.approx(31 / 11 - 1)
    assert h["60d"]["corporate_actions"] == "adjustment_changed"
    assert h["6m"]["end"] == "2027-06-29" and h["12m"]["end"] == "2027-12-29"
    view = read(f / "reader/published.json")
    assert not visible_layers(view, "e", projection["day"], "A", T2)
    assert "observation_research" in visible_layers(
        view, "e", projection["day"], "A", T3
    )
