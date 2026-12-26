"""V2.8 不依赖工作站数据或行情服务。"""

from datetime import datetime, timedelta
from test_value_outlook import facts as panel_facts  # noqa: F401
import pytest
from mt1 import value_joint as driver
from mt1.data import atomic_json
from mt1.value_joint_evidence import ambiguous, leverage, roll_forward
from mt1.value_joint_model import weighted, relever, scenario, weakest, calculate
from mt1.value_joint_rank import compare, key
from mt1.value_panel_model import margins
from mt1.value_intrinsic import flow, perpetuity
from mt1.value_outlook_report import visible
from mt1.value_panel_report import follow
from mt1.value_financial_facts import DEBT


@pytest.fixture
def case(panel_facts):  # noqa: F811
    x = panel_facts
    x.update(
        market_equity=120,
        levered=[],
        peer_planned=False,
        windows={},
        risk_sample=dict(peer_beta=1, beta=0.9, short=0.7, peer_roic=None),
    )
    res = calculate(x, flow, perpetuity)
    a = res["extension"]["assumptions"]
    return x, a, res["extension"]["cases"]["基"], res


@pytest.mark.parametrize(
    "input,original",
    [
        ({}, "base"),
        ({"days": 30}, "回款延长30天"),
        ({"loss": 0.01}, "利润率-1pp"),
        ({"extra": 0.01}, "折现+1pp"),
        ({"nonop": True}, "非经营资产不变现"),
    ],
)
def test_degenerate(case, input, original):
    x, a, b, r = case
    s = scenario(x, a, b["path"], **input)
    target = b["comparison"] if original == "base" else b["stress"][original]
    assert s["value"] == pytest.approx(target["value"])
    assert s["bridge"]["adjustment"] == pytest.approx(
        s["bridge"]["balance"]
        - a["reserve"]
        + s["bridge"]["nonop"]
        - x["debt"]
        - x["nci"]
    )


def test_interaction_and_occupancy(case):
    x, a, b, r = case
    base = b["comparison"]["value"]
    single = b["stress"]
    j = r["tests"]["联合"]
    stacked = base + sum(
        single[k]["value"] - base for k in ("回款延长30天", "利润率-1pp", "折现+1pp")
    )
    assert abs(j["value"] - stacked) > 0.001
    assert j["flows"][0]["future"] == pytest.approx(j["flows"][0]["fcff"] * 6 / 92)
    assert j["flows"][-1]["reinvest_rate"] == pytest.approx(
        x["rates"]["rf"] / a["wacc"]
    )
    assert j["dcf"]["roic"] != r["tests"]["回报联动"]["dcf"]["roic"]
    more = scenario(x, a, b["path"], loss=0.01, extra=0.01, days=30, inventory=10)
    assert (j["value"] - more["value"]) * x["shares"] == pytest.approx(
        x["ttm"] * 0.7 * 10 / 365
    )
    assert more["flows"][-1]["fcff"] == j["flows"][-1]["fcff"]
    assert j["flows"][0]["extra_wc"] == j["flows"][-1]["extra_wc"]


def test_missing_bad_cell_and_negative(case):
    x, a, b, r = case
    for args in (dict(wacc=0.02), dict(steady=0.02), dict(loss=1)):
        bad = scenario(x, a, b["path"], **args)
        assert bad["covers"] is None and bad["reason"]
        assert weakest(1, dict(x=bad, y=margins(1, 2)))["value"] is None
    for v in [0, -5]:
        item = weakest(2, dict(z=margins(2, v)))
        assert (
            item["safety"] is None
            and not item["covers"]
            and item["upside"] == v / 2 - 1
        )
    assert key({}, r) is None
    assert key(dict(quality=True, sustained=False), None) is None
    assert r["cost"]["adjusted"]["n"] == 0 and "peer_joint" not in r


def test_capital():
    rates = dict(rf=0.01, erp=0.05)
    no = weighted(rates, 1, 0, 100, None, 0.2)
    assert no["wacc"] == pytest.approx(0.06)
    assert weighted(rates, 1, 1e10, 1, 0.04, 0.25)["wacc"] == pytest.approx(0.03)
    assert weighted(rates, 1, 1e10, 1, 0.04, 0)["wacc"] == pytest.approx(0.04)
    for d, e, t in [(1, 0, 0.2), (-1, 1, 0), (0, 1, 1), (20, 50, -0.1)]:
        with pytest.raises(ValueError):
            weighted(rates, 1, d, e, 0.04, t)
    col = dict.fromkeys(DEBT, 20)
    peer = leverage(dict(col, income_tax=20, total_profit=100), 100, 1.8)
    assert peer["asset"] == pytest.approx(1)
    assert relever([peer] * 2, 0.5, 0.2)["beta"] is None
    assert relever([peer] * 3, 0.5, 0.2)["beta"] == pytest.approx(1.4)
    assert "reason" in leverage(dict(col, income_tax=20, total_profit=-1), 100, 1.8)


def test_both_periods():
    assert ambiguous({})
    cells = {
        p + k: dict(row="货款" if k == "ap_operating" else "设备款")
        for p in ("opening.", "")
        for k in ("ap_operating", "ap_project")
    }
    assert ambiguous(cells) is None
    cells["opening.ap_project"]["row"] = "工程、设备及费用款"
    assert ambiguous(cells)
    cells["opening.ap_project"]["row"] = "工程、设备款及其他"
    assert ambiguous(cells)
    with pytest.raises(ValueError):
        roll_forward({}, dict(gross=[1, 0, 2]))


def test_intersect_then_cut_and_ties():
    rows = [
        dict(code=c, rank=i, score=(1,) if i < 3 else None, rankable=i < 3)
        for i, c in enumerate("ZBCA", 1)
    ]
    result = compare(rows, list("TAZCB"), list("XBCAZ"), 3)
    assert result["top"] == list("ZBC") and result["floor"] == 2
    f = result["control"]["formal"]
    assert f["top"] == list("AZC")
    assert [r["tied"] for r in f["rows"]] == [1, 1, None, None]
    assert f["distinct_pairs"] == 0 and result["valid"] == 2


def test_clock_cut_and_reentry(tmp_path):
    t = datetime.fromisoformat("2026-12-27T04:00:00+08:00")
    then = (t - timedelta(seconds=1)).isoformat()
    stamp = t.isoformat()
    with pytest.raises(ValueError):
        driver.clock(stamp, then, stamp)
    with pytest.raises(ValueError):
        driver.clock(then, stamp, "2099-01-01T00:00:00+08:00")
    pub = dict(
        epoch="x", day="day", published_at=stamp, codes=["A"], items={"A": {"v": 3}}
    )
    assert not visible(pub, "x", "day", "A", then)
    assert visible(pub, "x", "day", "A", stamp)["v"] == 3
    assert not visible(pub, "y", "day", "A", stamp)
    dest = tmp_path / "out"
    atomic_json(dest / "published.json", pub)
    atomic_json(dest / "observation.json", dict(registered_at=stamp))
    atomic_json(
        dest / "request.json",
        dict(parent=str(tmp_path / "p"), registry="r", note_at=then, at=stamp),
    )
    assert driver.batch(dest, tmp_path / "p", "r", then, stamp)["reused"]
    with pytest.raises(ValueError):
        driver.batch(dest, tmp_path / "p", "r", then, then)
    with pytest.raises(ValueError):
        follow(dest, "2026-12-27", tmp_path)


def test_unfunded_transition_keeps_grid_and_relative(case):
    x, *_ = case
    x.update(gross_wc=600, productive=2)
    x["history"].update(da=0.25, lease=0.05)
    result = calculate(x, flow, perpetuity)
    base = result["extension"]["cases"]["基"]
    assert "过渡期" in result["reason"] and "tests" not in result
    assert base["reverse"]["status"] == "不适用"
    assert len(base["grid"]) == 36
    assert result["extension"]["relative"]["peer"]["value"] is not None


def test_later_peer_only_column(case):
    from mt1.value_joint_peers import calculate as peer_update

    x, a, b, r = case
    x["saved"] = r["extension"]
    x["peer_planned"] = True
    assert (
        peer_update(x, flow, perpetuity)["parameters"]["再杠杆"]["reason"]
        == "同口径样本不足三家"
    )
    x["levered"] = [dict(beta=1.3, asset=1, de=0.40)] * 3
    later = peer_update(x, flow, perpetuity)
    exp = 1 + (1 - a["tax"]) * a["interest_base"] / x["market_equity"]
    assert later["adjusted"]["beta"] == pytest.approx(exp)
    assert later["peer_joint"]["dcf"]["wacc"] == pytest.approx(
        later["parameters"]["再杠杆"]["wacc"] + 0.01
    )
    assert "extension" not in later and "tests" not in later
