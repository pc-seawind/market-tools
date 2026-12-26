"""V2.6 合约：期间、单位、可见性、研究与旧池隔离。"""

from datetime import datetime, timedelta

import pytest

from mt1 import value_outlook as batch
from mt1.data import atomic_json
from mt1.value_intrinsic import flow, perpetuity
from mt1.value_outlook_inputs import build_item, eligible, quarter, seller, shares
from mt1.value_outlook_model import assumptions, calculate, calendar, solve
from mt1.value_outlook_report import visible

DAY = "2026-12-25"
CUT = datetime.fromisoformat("2026-12-26T23:08:00+08:00")
LATE = CUT + timedelta(seconds=1)


def report(org="甲", year=2026, seen=CUT, **raw):
    fields = dict(
        org_name=org,
        quarter=f"{year}Q4",
        report_date="20261220",
        create_time=None,
        op_rt=1,
        np=0.3,
        eps=0.2,
    )
    return dict(raw={**fields, **raw}, first_seen_at=seen.isoformat(), source="研报")


def test_one_org_year_no_fill_and_late_versions():
    rows = [
        report(None),
        report("  "),
        report(),
        report("甲 ", report_date="20261221", np=None, op_rt=None),
        report(year=2027),
        report("乙", seen=LATE),
        report("丙", report_date="20261226"),
        report("丁", quarter="2026Q3"),
    ]
    by = seller(rows, DAY, CUT)
    first = by["2026"]
    assert len(first["records"]) == 1 and len(first["records"][0]["versions"]) == 2
    assert first["op_rt"]["n"] == first["np"]["n"] == 0 and first["full"] == []
    assert first["eps"]["median"] == 0.2 and first["eps"]["spread"] is None
    assert by["2027"]["full"] == ["甲"]
    assert by["2027"]["np"]["median"] == 3000
    assert by["2028"]["records"] == []
    assert seller(rows, DAY, LATE)["2026"]["full"] == ["乙"]


def test_spread_duplicate_and_conflict():
    rows = [
        report(),
        report(),
        report("乙", op_rt=3, np=-0.3),
        report("丙"),
        report("丙", op_rt=5),
    ]
    out = seller(rows, DAY, CUT)["2026"]
    assert out["full"] == ["乙", "甲"] and out["records"][0]["conflict"]
    assert out["op_rt"] == dict(n=2, low=10000, median=20000, high=30000, spread=1)
    assert out["np"]["spread"] is None


def test_quarter_header_and_units():
    raw = (
        "2026年第三季度报告\f合并年初到报告期末利润表\n单位：万元 币种：人民币\n"
        "项目 本期发生额 上期发生额\n营业收入    4.35    2.34\n基本每股收益    0.29   0.23"
    )
    out = quarter(raw)["cells"]
    assert out["revenue"]["value"] == 43500 and out["revenue"]["page"] == 2
    assert out["basic_eps"]["value"] == 0.29
    for k, v in [("人民币", "美元"), ("年初到报告期末", ""), ("2026", "2025")]:
        with pytest.raises(ValueError):
            quarter(raw.replace(k, v))


def test_shares_page_not_visible_when_only_index_seen(tmp_path):
    path = tmp_path / "market.json"
    atomic_json(
        path,
        dict(
            fetched_at=LATE.isoformat(),
            rows=[dict(ts_code="A", trade_date="20261225", total_share=2.3456)],
        ),
    )
    book = dict(
        market={DAY: [dict(seen=CUT.isoformat(), missing=[], paths=[str(path)])]}
    )
    assert not shares(book, DAY, CUT, ["A"])
    assert shares(book, DAY, LATE, ["A"])["A"]["shares"] == 23456


def test_late_disclosure_and_mismatched_price_day(tmp_path):
    paper = tmp_path / "h1.json"
    atomic_json(
        paper, dict(document=dict(first_seen_at=CUT.isoformat(), ann_date="20260811"))
    )
    atomic_json(
        tmp_path / "A.json",
        dict(first_seen_at=LATE.isoformat(), ann_date="20261029", source="三季报"),
    )
    r = dict(price_day="20261225", snapshot=CUT.isoformat())
    args = [
        "A",
        dict(asof=DAY),
        dict(evidence=str(paper)),
        r,
        tmp_path,
        {},
        {},
        {},
        CUT,
        {},
    ]
    with pytest.raises(ValueError, match="原件晚于"):
        build_item(*args)
    r["price_day"] = "20261224"
    with pytest.raises(ValueError, match="相对锚"):
        build_item(*args)


@pytest.fixture
def facts():
    periods = {
        date: dict(revenue=value, grossprofit_margin=30, n_income=8, n_income_attr_p=7)
        for date, value in zip(
            (
                "20231231",
                "20241231",
                "20251231",
                "20250630",
                "20250930",
                "20260630",
                "20260930",
            ),
            (90, 100, 110, 50, 80, 55, 90),
        )
    }
    return dict(
        code="A",
        day=DAY,
        price=12,
        tax=0.2,
        ebit=9,
        sales=90,
        h1_sales=55,
        ttm=120,
        profile=dict(sales=10, cost=5, payments=[5, -2], options=1, strike=8),
        gross_wc=20,
        project_h1=4,
        capex=40,
        shares=10,
        interest=0.3,
        debt=10,
        equity=90,
        productive=60,
        rou=2,
        cash=10,
        money=14,
        nonop=3,
        nci=2,
        basic=0.8,
        diluted=0.64,
        history=dict(ebit=5, da=4, lease=1, capex=5),
        periods=periods,
        rates=dict(rf=0.02, long=0.03, aaa=0.025, erp=0.05, crp=0.01),
        seller=seller([], DAY, CUT),
        relative=dict(
            adapter="一般",
            windows=[dict(parent=7)],
            relative=None,
            gaps=["缺期"],
            peer=dict(n=4, median=20),
            history=dict(n=249, median=15),
        ),
    )


def run(x):
    return calculate(x, flow, perpetuity)


def test_negative_fcff_periods_bridge_and_dilution(facts):
    out = run(facts)
    base = out["cases"]["基"]
    f = base["flows"][0]
    assert f["sales"] == pytest.approx(30 * 90 / 80)
    assert f["annual"] == f["sales"] + 90
    assert f["fcff"] < 0 and f["future"] == pytest.approx(f["fcff"] * 6 / 92)
    assert f["capex"] == pytest.approx(f["sales"])
    b = base["bridge"]
    assert b["excluded"] == 4 and b["paid"] == 3 and b["funding"] > 0
    assert b["adjustment"] == pytest.approx(
        10 + (f["fcff"] - 0.08) * 86 / 92 - 3 - b["reserve"] + 3 - 10 - 2
    )
    eq = base["dcf"]["equity"]
    assert base["dcf"]["value"] == pytest.approx(eq / 10)
    assert base["alternatives"]["exercise"] == pytest.approx((eq + 8) / 11)
    assert base["alternatives"]["eps_ratio_value"] == pytest.approx(eq / 12.5)
    assert out["relative"]["peer"]["value"] == 14 and "history" not in out["relative"]
    assert calendar(DAY)[0] == [6, 371, 737, 1102, 1467, 1832]
    with pytest.raises(ValueError):
        calendar("2026-09-30")
    with pytest.raises(ValueError):
        assumptions(dict(facts, shares=0))


def test_price_not_a_valuation_input_and_steady_state(facts):
    base = run(facts)["cases"]["基"]
    other = run(dict(facts, price=20))["cases"]["基"]
    assert (
        base["dcf"] == other["dcf"]
        and base["reverse"]["margin"] != other["reverse"]["margin"]
    )
    assert abs(base["reverse"]["residual"]) < 1e-10
    assert len(base["grid"]) == 18
    assert base["dcf"]["wacc"] == pytest.approx(0.07 * 0.9 + 0.04 * 0.8 * 0.1)
    last = base["flows"][-1]
    assert last["reinvestment"] == pytest.approx(
        last["nopat"] * base["dcf"]["retained"]
    )
    facts["relative"]["adapter"] = "周期"
    a = assumptions(facts)
    assert a["steady"] == a["wacc"]
    for w, g, r in [(0.05, 0.05, 0.08), (0.05, 0.02, 0.02), (0.05, -0.01, 0.06)]:
        with pytest.raises(ValueError):
            perpetuity(1, w, g, r)
    loss = run(dict(facts, ebit=-9))["cases"]["基"]
    assert "dcf" not in loss and loss["gaps"] and loss["flows"][-1]["op_tax"] == 0


def test_no_eps_to_cash_and_single_not_consensus(facts):
    empty = run(facts)
    eps = run(
        dict(facts, seller=seller([report(op_rt=None, np=None, eps=99)], DAY, CUT))
    )
    assert eps["cases"] == empty["cases"] and eps["coverage"] == "仅EPS"
    assert empty["coverage"] == "无卖方"
    rows = [
        report(year=y, op_rt=value)
        for y, value in zip(range(2026, 2029), (0.012, 0.013, 0.014))
    ]
    single = run(dict(facts, seller=seller(rows, DAY, CUT)))
    assert single["coverage"] == "单机构三字段"
    assert single["cases"]["基"]["flows"][0]["annual"] == 120
    assert "非卖方" in single["cases"]["基"]["flows"][3]["basis"]


def test_reverse_interval():
    assert solve(1, 1, 0)["status"] == "多解"
    assert solve(1, 0, 0)["status"] == "无解"
    assert solve(1, 1, 1)["status"] == "无解"
    assert solve(2, 0, 1)["outside"] == 2
    assert solve(1, 0, 1)["margin"] == 1
    with pytest.raises(ValueError):
        solve(float("nan"), 1, 1)


def test_publication_isolation():
    row = dict(history={"fcff": -1}, bridge={"debt": 0}, group="new")
    assert eligible(row)
    for update in (
        dict(group="old"),
        dict(conditional_history=True),
        dict(conflict=True),
        dict(bridge=None),
    ):
        assert not eligible(dict(row, **update))
    projection = dict(
        epoch="e", day=DAY, codes=["A"], published_at=LATE.isoformat(), items={"A": row}
    )
    for e, d, c, t in [
        ("other", DAY, "A", LATE),
        ("e", "2026-12-24", "A", LATE),
        ("e", DAY, "B", LATE),
        ("e", DAY, "A", CUT),
    ]:
        assert visible(projection, e, d, c, t) is None
    assert visible(projection, "e", DAY, "A", LATE) == row


def test_resume_without_recomputing_or_mixing_dates(monkeypatch, tmp_path):
    calls = []

    def fake_shard(base, host, codes, src):
        calls.extend(codes)
        for code in codes:
            atomic_json(base / "results" / (code + ".json"), {"code": code})

    monkeypatch.setattr(batch, "probe", lambda host: dict(eligible=host == "local"))
    monkeypatch.setattr(batch, "shard", fake_shard)
    atomic_json(tmp_path / "results/A.json", dict(code="A"))
    batch.compute(tmp_path, ["A", "B"])
    batch.compute(tmp_path, ["A", "B"])
    assert calls == ["B"]
    t = CUT.isoformat()
    atomic_json(
        tmp_path / "manifest.json",
        dict(
            epoch="e",
            work=str(tmp_path),
            relative=str(tmp_path),
            note_at=t,
            evidence_at=t,
        ),
    )
    atomic_json(
        tmp_path / "published.json",
        dict(batch.read(tmp_path / "manifest.json"), published_at=t, items={}),
    )
    assert batch.batch(tmp_path, "e", t, t, tmp_path, tmp_path)["reused"]
    with pytest.raises(ValueError, match="跨截点"):
        batch.batch(tmp_path, "e", t, LATE.isoformat(), tmp_path, tmp_path)
    with pytest.raises(ValueError, match="生产"):
        batch.batch(batch.ROOT / "unsafe", "e", t, t, tmp_path, tmp_path)


def test_paid_financial_asset_is_not_free_cash(facts):
    base = run(facts)["cases"]["基"]
    facts["profile"].update(payments=[5, -2, 4], asset_swap=4)
    case = run(facts)["cases"]["基"]
    assert case["bridge"]["balance"] == pytest.approx(base["bridge"]["balance"] - 4)
    assert case["bridge"]["paid"] == 7 and case["bridge"]["nonop"] == 7
    assert case["dcf"]["value"] == pytest.approx(base["dcf"]["value"])
    grid = case["action_cases"]
    assert len(grid) == 6
    for i, r in enumerate(grid):
        assert r["value"] == pytest.approx(
            base["dcf"]["value"] - 4 * (1 - r["recovery"]) / 10
        )
        assert r["nonop"] == pytest.approx(3 - r["redeemed"] + 4 * r["recovery"])
        assert abs(r["reverse"]["residual"]) < 1e-9
        if i >= 3:
            assert r["value"] == grid[i - 3]["value"]
            assert r["surplus"] - r["funding"] == pytest.approx(
                grid[i - 3]["surplus"] - grid[i - 3]["funding"] + 4
            )


def test_offer_separate_from_exercise_and_expansion(facts):
    before = run(facts)["cases"]["基"]
    facts["profile"]["offer"] = dict(
        date="2027-04-30", gross=13, shares=4, working=3, projects=[["test", 10.47, 10]]
    )
    case = run(facts)["cases"]["基"]
    for k in ("flows", "bridge", "dcf", "reverse", "alternatives"):
        assert case[k] == before[k]
    w = case["dcf"]["wacc"]
    assert len(case["action_cases"]) == 6
    for z in case["action_cases"]:
        assert z["shares"] == 10 + z["new_shares"] and z["shares"] in (12, 14)
        assert z["proceeds_pv"] == pytest.approx(13 / (1 + w) ** (126 / 365))
        assert sum(z["extra"]) + sum(z["overlap"]) == pytest.approx(z["budget"])
        assert z["extra_pv"] == pytest.approx(
            sum(a / (1 + w) ** (d / 365) for a, d in zip(z["extra"], (371, 737)))
        )
        assert z["value"] == pytest.approx(
            (before["dcf"]["equity"] + z["proceeds_pv"] - z["extra_pv"]) / z["shares"]
        )
        assert abs(z["reverse"]["residual"]) < 1e-9
    matched, full = case["action_cases"][0::2][:2]
    assert matched["extra_pv"] < full["extra_pv"] and full["budget"] == 10


def test_no_perpetuity_still_has_treasury_reverse(facts):
    facts["ebit"] = -9
    before = run(facts)["cases"]["基"]
    facts["profile"].update(treasury=1, payments=[5, -2, 1.5])
    after = run(facts)["cases"]["基"]
    assert "dcf" not in after and after["bridge"]["shares"] == 10
    assert after["reverse"]["intercept"] == pytest.approx(
        before["reverse"]["intercept"] - 0.15
    )
    assert after["reverse"]["margin"] > before["reverse"]["margin"]
    (row,) = after["action_cases"]
    assert row["shares"] == 9 and "value" not in row
    assert row["reverse"]["check"] == pytest.approx(facts["price"])


def test_incremental_index_deficit_id_dedupe_and_clocks(tmp_path):
    from mt1.value_outlook_actions import index

    def page(name, ids, search, stamp):
        data = [
            dict(
                announcementId=k,
                secCode="000001",
                adjunctUrl="finalpage/2026-11-11/" + k + ".PDF",
                announcementTitle="回购",
            )
            for k in ids
        ]
        atomic_json(
            tmp_path / (name + ".json"),
            dict(
                response=dict(totalAnnouncement=2, announcements=data),
                request=dict(
                    received_at=stamp.isoformat(),
                    params=dict(
                        stock="000001,x", seDate="2026-10-01~" + DAY, searchkey=search
                    ),
                ),
            ),
        )

    page("a", ["a"], "", CUT)
    page("b", ["b", "a"], "季度", LATE)
    old, group = index(tmp_path, ["a", "b"], DAY, CUT)
    assert list(old) == ["a"] and group[0]["unique"] == 1
    now, group = index(tmp_path, ["b", "a"], DAY, LATE)
    assert group[0]["recovered"] == ["b"] and group[0]["unique"] == 2
    assert now["a"]["index_seen"] == CUT.isoformat() and len(now["a"]["pages"]) == 2


def test_cumulative_resolution_by_event_only():
    from mt1.value_outlook_actions import resolve, apply

    rows = {
        k: dict(stock="a", title="回购", day="2026-12-20", doc=k)
        for k in ("first", "last", "plan", "other")
    }
    facts = dict(
        first=dict(asof="20261202", paid=3, inventory=150),
        last=dict(asof="20261218", paid=17, inventory=869),
        plan=dict(stage="预案"),
        other=dict(asof="20261219", paid=6),
    )
    resolve(rows, facts, [["回购A", "last", "first", "plan"], ["回购B", "other"]])
    assert rows["first"]["superseded_by"] == "last" and not rows["first"]["recognized"]
    item = dict(facts=dict(profile={}), actions=[])
    apply(item, rows, [dict(doc=k) for k in rows])
    assert item["facts"]["profile"]["payments"] == [17, 6]
    assert item["facts"]["profile"]["treasury"] == 869


def test_late_pdf_same_day_and_unknown_keep_open(tmp_path):
    from mt1.value_outlook_actions import ledger

    x = dict(
        announcementId="x",
        secCode="000001",
        adjunctUrl="finalpage/2026-12-01/x.PDF",
        announcementTitle="其他",
    )
    atomic_json(
        tmp_path / "idx.json",
        dict(
            response=dict(
                totalAnnouncement=2,
                announcements=[
                    x,
                    dict(
                        x, announcementId="y", adjunctUrl="finalpage/2026-12-25/y.PDF"
                    ),
                ],
            ),
            request=dict(
                received_at=CUT.isoformat(),
                params=dict(stock="000001,x", seDate="2026-10-01~" + DAY, searchkey=""),
            ),
        ),
    )
    old = {"000001.SZ": dict(actions=[], q3=dict(document=dict(doc="q")))}
    config = dict(indexes=["idx"], reviewed={}, groups=[])
    rows, _, docs = ledger(old, tmp_path, tmp_path, config, DAY, CUT)
    assert not docs and rows["x"]["topic"] == "未识别材料" and rows["x"]["pending"]
    assert rows["y"]["stage"] == "价格同日或以后"
    atomic_json(
        tmp_path / "x.json",
        dict(doc="x", first_seen_at=LATE.isoformat(), ann_date="20261201"),
    )
    config["reviewed"]["x"] = dict(stage="签约")
    with pytest.raises(ValueError, match="晚于"):
        ledger(old, tmp_path, tmp_path, config, DAY, CUT)
    assert ledger(old, tmp_path, tmp_path, config, DAY, LATE)[0]["x"]["stage"] == "签约"
    old["000001.SZ"]["actions"].append(dict(doc="x"))
    with pytest.raises(ValueError, match="禁止重复记账"):
        ledger(old, tmp_path, tmp_path, config, DAY, LATE)


def test_revision_only_recomputes_changed_stocks(tmp_path, monkeypatch):
    from mt1 import value_outlook_actions as actions

    calls = []

    def prepare(dest, parent, supplement, registry, key):
        m = dict(key, updated=["A", "B"])
        atomic_json(dest / "manifest.json", m)
        return m

    def publish(dest, m):
        atomic_json(dest / "published.json", dict(m, items={}))
        return m

    monkeypatch.setattr(actions, "prepare", prepare)
    monkeypatch.setattr(actions, "publish", publish)
    monkeypatch.setattr(actions, "compute", lambda dest, codes: calls.extend(codes))
    args = (tmp_path / "study", tmp_path / "old", tmp_path, tmp_path / "reg")
    actions.revise(*args, CUT.isoformat())
    assert actions.revise(*args, CUT.isoformat())["reused"] and calls == ["A", "B"]
    with pytest.raises(ValueError, match="跨截点"):
        actions.revise(*args, LATE.isoformat())
    with pytest.raises(ValueError, match="上版"):
        actions.revise(args[1], *args[1:], CUT.isoformat())
