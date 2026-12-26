"""V2.7 的隔离、时点、证据、经营及前向约束；只用本地微型样本。"""

import sqlite3

import pytest

from mt1 import value_panel as panel
from mt1 import value_panel_sources as sources
from mt1.data import atomic_json
from mt1.review_time import instant
from mt1.value_forward import CONTRACT
from mt1.value_intrinsic import perpetuity
from mt1.value_outlook_inputs import eligible, shares
from mt1.value_panel_inputs import accumulated, comparison, revisions, supplement
from mt1.value_panel_model import (
    bridge27,
    capital_cost,
    invert,
    margins,
    schedule,
    stresses,
)
from mt1.value_panel_report import assess, follow, sequence


DAY = "2026-12-25"
AT = "2026-12-27T02:46:00+08:00"


def report(**overrides):
    row = dict(
        org_name="A",
        quarter="2027Q4",
        ts_code="c",
        report_date="20261130",
        create_time="202612010800",
        op_rt=10,
        np=0,
        eps=0.5,
    )
    row.update(overrides)
    return dict(raw=row, currency="CNY", unit="万元/万元/元每股", first_seen_at=AT)


def test_vintage_and_revision():
    first = dict(
        report(op_rt=5, report_date="20261101"),
        first_seen_at="2026-11-10T12:00:00+08:00",
    )
    last = report(create_time="202612010900", op_rt=12)
    group = [
        first,
        report(),
        last,
        report(quarter="2028Q4", op_rt=None, np=None),
        report(org_name=" "),
        dict(last, currency="USD"),
        dict(last, unit="千元"),
        report(report_date="20261226"),
        dict(report(org_name="late"), first_seen_at="2026-12-27T02:46:01+08:00"),
    ]
    book, skipped = revisions(group, DAY, instant(AT))
    assert len(skipped) == 3
    (r,) = book["2027"]["records"]
    assert r["op_rt"] == 120000 and r["np"] == 0
    assert len(r["versions"]) == 3
    assert r["pair_30d"]["changes"] == {"op_rt": 1.4, "eps": 0, "np": None}
    assert r["pair_90d"] is None
    assert book["2028"]["eps"]["n"] == 1 and not book["2028"]["full"]
    assert not book["2026"]["records"]
    earlier, _ = revisions(group, DAY, instant("2026-12-25T16:00:00+08:00"))
    assert earlier["2027"]["op_rt"]["median"] == 50000
    assert not earlier["2028"]["records"]


def test_conflicts_not_spliced_or_backdated():
    book, _ = revisions([report(), report(eps=4)], DAY, instant(AT))
    row = book["2027"]["records"][0]
    assert row["conflict"] and row["eps"] is None and row["pair_30d"] is None
    assert not book["2027"]["full"]


def database(root):
    with sqlite3.connect(root / "forecasts.db") as db:
        db.executescript(
            "CREATE TABLE attempts(day); CREATE TABLE pages(source); CREATE TABLE reports(source, first_seen_at, data);"
        )
    db.close()


def test_archive_first_seen_and_raw(tmp_path):
    database(tmp_path)
    rows = [report()["raw"], report(org_name="")["raw"]]
    atomic_json(tmp_path / "202601.json", dict(fetched_at=AT, rows=rows))
    before = "2026-12-26T00:00:00+08:00"
    atomic_json(tmp_path / "202602.json", dict(fetched_at=before, rows=rows[:1]))
    result = accumulated(tmp_path, tmp_path, {"c"}, instant(AT))["c"]
    assert [r["first_seen_at"] for r in result] == [before, AT]
    assert result[1]["raw"]["org_name"] == ""


def test_history_pagination_gate_and_reuse(tmp_path, monkeypatch):
    database(tmp_path)

    def get(path, endpoint, **args):
        assert endpoint == "report_rc" and args["offset"] == 3000
        data = dict(rows=[{}], has_more=False, fetched_at=AT)
        atomic_json(path, data)
        return data

    monkeypatch.setattr(sources, "fetch", get)
    atomic_json(
        tmp_path / "20261109-20261117-0.json", dict(rows=[{}] * 3000, has_more=False)
    )
    args = tmp_path, "20261109", "20261117", tmp_path
    assert sources.history(*args)["rows"] == 1
    assert sources.history(*args)["reused"]
    with pytest.raises(RuntimeError, match="主链间隔"):
        sources.history(tmp_path, "20261102", "20261104", tmp_path)
    assert len(list(tmp_path.glob("attempt-*.json"))) == 1
    with pytest.raises(ValueError):
        sources.history(tmp_path, "20261210", "20261210", tmp_path)


def test_note_no_promotion(tmp_path):
    path = tmp_path / "original.json"
    atomic_json(path, {"cells": {}})
    row = dict(
        history=1, bridge=1, conditional_history=1, group="new", evidence=str(path)
    )
    assert not eligible(row)
    with pytest.raises(ValueError, match="条件"):
        supplement(row, {}, tmp_path / "independent.json")


def test_sector_coherence():
    days = list(range(120))
    m = {
        "days": days,
        "samples": {
            c: [(i, i - 10, b * i + 9) for i in days] for b, c in enumerate("abcdef")
        },
    }
    m["samples"]["e"].pop()
    peers = dict(l3_code="L", l3_name="一", peer_codes="abce")
    history = {
        c: dict(
            sw={"l3_code": "L" if c != "d" else "other"},
            periods=[dict(end_date="20251231", ann_date="20260430", roic=12)],
        )
        for c in "abcd"
    }
    r = comparison(m, peers, "a", history)
    assert r["peer_n"] == 2 and r["peer_beta"] is None and r["peer_roic"] is None
    assert r["short_n"] == 60 and r["beta"] == 0
    assert (
        comparison(m, dict(peers, peer_codes="abcef"), "a", history)["peer_beta"] == 2
    )


def sample():
    return dict(
        day=DAY,
        code="000411.SZ",
        interest=110e6,
        profile={},
        cash=900e6,
        money=950e6,
        nonop=80e6,
        debt=4e9,
        nci=50e6,
        equity=5e9,
        shares=560e6,
        rates=dict(rf=0.015, aaa=0.02, erp=0.05),
        history={"capex": 20e6},
        capex=30e6,
        sales=900e6,
        h1_sales=600e6,
        ttm=1200e6,
        price=1,
    )


def test_cp_does_not_double_count():
    x = sample()
    a = dict(tax=0.25, reserve=100e6)
    open_, paid = [bridge27(x, a, 80e6, j) for j in (False, True)]
    for field in ["debt", "balance"]:
        assert open_[field] - paid[field] == pytest.approx(303523479.45)
    assert open_["adjustment"] == pytest.approx(paid["adjustment"])
    p = paid["paper"]
    assert p["q4_coupon"] == pytest.approx(
        3523479.45 + 3e8 * (95 * 0.0139 + 45 * 0.0134 - 206 * 0.0163 - 9 * 0.0139) / 365
    )
    assert paid["net_debt"] == pytest.approx(
        4e9 + p["incremental_net_debt"] - x["cash"] - paid["elapsed"]
    )
    assert p["paid"] == 303523479.45 and open_["paper"]["paid"] is None
    assert capital_cost(x, 1, 0.25)["interest_base"] == 4.6e9


def test_shares_cut_and_dilution(tmp_path):
    x = sample()
    page = tmp_path / "market.json"
    atomic_json(
        page,
        dict(
            fetched_at=AT,
            rows=[dict(trade_date="20261225", ts_code="c", total_share=56000)],
        ),
    )
    book = {"market": {DAY: [dict(missing=[], seen=AT, paths=[str(page)])] * 2}}
    assert not shares(book, DAY, instant("2026-12-25T23:59:00+08:00"), ["c"])
    assert shares(book, DAY, instant(AT), ["c"])["c"]["shares"] == 560e6
    x.update(
        code="c", profile=dict(options=1e6, strike=5, payments=[1e6], asset_swap=1e6)
    )
    a, path, rows = model(x)
    b = bridge27(x, a, 50e6)
    assert b["shares"] == 560e6 and b["paid"] == 1e6 and b["nonop"] == 81e6
    assert b["adjustment"] == pytest.approx(
        x["cash"] + b["elapsed"] - a["reserve"] + 80e6 - 4e9 - 50e6
    )
    d = stresses(x, a, path, rows, b, dict(equity=560e6, value=1))
    assert d["全行权"]["value"] == pytest.approx(565 / 561)


def model(x):
    a = dict(
        tax=0.25,
        da_rate=0.03,
        lease_rate=0.01,
        asset_rate=0.2,
        wc_rate=0.1,
        wc=120e6,
        wacc=0.06,
        roic_proxy=0.12,
        reserve=1e6,
    )
    path = dict(
        rows=[
            dict(
                sales=300e6 if not i else 1200e6 + i * 10e6,
                annual=1200e6 + i * 10e6,
                margin=0.1,
            )
            for i in range(6)
        ]
    )
    return a, path, schedule(x, a, path, 0.015, 0.06)


def test_investment_terminal_and_inverse():
    x = sample()
    a, path, rows = model(x)
    assert rows[0]["future"] == pytest.approx(rows[0]["fcff"] * 6 / 92)
    assert rows[4]["target_return"] == 0.09
    assert rows[4]["reinvestment"] == pytest.approx(
        1.5e6 + 0.5 * rows[4]["nopat"] * 0.015 / 0.09
    )
    assert rows[5]["reinvest_rate"] == pytest.approx(0.25)
    b = dict(adjustment=0, shares=x["shares"])

    def solve(price):
        return invert(dict(x, price=price), a, rows, b, 0.06, 0.015, 0.06)

    assert abs(solve(1)["residual"]) < 1e-9
    assert solve(2000)["status"] == "无解"
    assert invert(x, a, rows, b, 0.015, 0.015, 0.06)["status"] == "不适用"
    path["rows"][0]["margin"] = -0.1
    loss = schedule(x, a, path, 0.015, 0.06)[0]
    assert loss["tax"] == 0 and loss["nopat"] < 0


@pytest.mark.parametrize(
    "profit,w,g,roc",
    [
        (0, 0.06, 0.01, 0.04),
        (-1, 0.06, 0, 0.05),
        (1, 0.01, 0.01, 0.05),
        (1, 0.06, 0.02, 0.02),
    ],
)
def test_invalid_terminal(profit, w, g, roc):
    with pytest.raises(ValueError):
        perpetuity(profit, w, g, roc)


def test_safety_is_not_upside():
    assert margins(10, 20) == dict(value=20, safety=0.5, upside=1, covers=True)
    for v in (0, -5):
        assert margins(10, v)["safety"] is None and margins(10, v)["upside"] <= -1
    assert margins(10, None)["covers"] is None
    with pytest.raises(ValueError):
        margins(0, 10)


def test_tier_and_sequence_preserve_missing_and_assignment():
    seller, _ = revisions([report(np=None, op_rt=None)], DAY, instant(AT))
    case = dict(grid=[dict(covers=None)], reason="负利润", reverse=dict(status="无解"))
    r = dict(cases={"基": case}, relative=dict(gaps=["不可比"]))
    r["assessment"] = assess(
        dict(code="Z", price=5, seller=seller, risk_sample={"peer_roic": None}), r
    )
    assert (
        r["assessment"]["evidence"] == "仅EPS" and r["assessment"]["tier"] == "不适用"
    )
    assert r["assessment"]["valid"] == 0
    pop = [
        dict(
            code=c,
            registered_rank=i,
            group="new",
            historical=False,
            bridge=False,
            original=False,
        )
        for i, c in enumerate("ZBA")
    ]
    f = dict(order=list("ABZ"), budget=2, actual=[dict(kind="review")])
    trial = sequence(f, pop, {"Z": r})
    assert trial["order"] == list("ZBA") and trial["control"] == list("AB")
    assert trial["research"] == list("ZB") and trial["actual_new"] == 0
    assert f["order"] == list("ABZ")
    assert sequence(dict(f, budget=0), pop, {})["research"] == []


def test_observe_no_retrofit(tmp_path):
    atomic_json(
        tmp_path / "observation.json",
        dict(
            registered_at="2025-01-01T12:00:00+08:00",
            contract=CONTRACT,
            industry={"c": None},
        ),
    )
    for day in (1, 2):
        atomic_json(
            tmp_path / "sessions" / f"2025-01-0{day}.json",
            dict(date=f"2025-01-0{day}", closes={"c": day}, previous="2025-01-01"),
        )
    with pytest.raises(ValueError):
        follow(tmp_path, "2025-01-01", tmp_path)
    with pytest.raises(ValueError):
        follow(tmp_path, "2099-01-01", tmp_path)
    obs = follow(tmp_path, "2025-01-02", tmp_path)["c"]
    assert obs["anchor_close"] == 2
    assert all(v["net_return"] is None for v in obs["horizons"].values())
    assert follow(tmp_path, "2025-01-02", tmp_path)["c"] == obs
    assert (
        follow(tmp_path, "2025-01-03", tmp_path)["c"]["missing_session"] == "2025-01-03"
    )


def test_resume_published_and_guard(tmp_path, monkeypatch):
    d = tmp_path / "study"
    args = (d, tmp_path, tmp_path, tmp_path, "v1", AT)
    monkeypatch.setattr(panel, "compute", lambda *a, **kw: pytest.fail("recomputed"))
    atomic_json(d / "published.json", dict(codes=["c"], published_at="first"))
    assert panel.batch(*args) == dict(reused=True, codes=["c"], published_at="first")
    with pytest.raises(ValueError, match="不同期次"):
        panel.batch(*args[:-1], "other")


def test_subsequent_share_scenarios_do_not_publish_or_double_dilute():
    from mt1.value_panel_appendix import scenarios

    items = {
        c: {"cases": {"基": {"bridge": {"shares": n}, "dcf": {"equity": n * 10}}}}
        for c, n in {
            "300017.SZ": 2476864277,
            "605060.SH": 240582000,
            "300832.SZ": 785718785,
        }.items()
    }
    after = {v["code"]: v for v in scenarios(items).values()}
    assert after["300832.SZ"]["shares"] == 785709197
    assert after["300832.SZ"]["value"] == pytest.approx(
        (7857187850 + 144830000) / 785709197
    )
    assert after["605060.SH"]["shares"] == 240575000
    assert items["605060.SH"]["cases"]["基"]["bridge"]["shares"] == 240582000
    assert after["300017.SZ"]["delta_shares"] == 0


def test_visibility_uses_publication_not_evidence():
    from mt1.value_outlook_report import visible

    pub = dict(
        epoch="test",
        day=DAY,
        published_at=AT,
        codes=["X"],
        items={"X": {"version": "27"}},
    )
    assert visible(pub, "test", DAY, "X", instant("2026-12-27T02:45:59+08:00")) is None
    assert visible(pub, "test", DAY, "X", instant(AT)) == {"version": "27"}
    assert visible(pub, "test", DAY, "Y", instant(AT)) is None
    assert visible(pub, "other", DAY, "X", instant(AT)) is None


def test_partial_batch_keeps_success(tmp_path, monkeypatch):
    from mt1 import value_panel_report
    from mt1.value_outlook import pending

    d = tmp_path / "study"
    atomic_json(d / "manifest.json", dict(codes=["done", "next"]))
    atomic_json(d / "results/done.json", dict(value=9))
    monkeypatch.setattr(panel, "prepare", lambda *args: pytest.fail("re-registered"))

    def compute(dest, codes, *, extension):
        assert pending(dest, codes) == ["next"]
        atomic_json(dest / "results/next.json", dict(value=8))

    monkeypatch.setattr(panel, "compute", compute)
    monkeypatch.setattr(
        value_panel_report, "publish", lambda dest, rec: pending(dest, rec["codes"])
    )
    assert panel.batch(d, tmp_path, tmp_path, tmp_path, "v1", AT) == []


def test_quota_before_new_page(tmp_path, monkeypatch):
    database(tmp_path)
    monkeypatch.setattr(sources, "now", lambda: AT)
    for i in range(3):
        atomic_json(tmp_path / f"attempt-2026-12-27-{i}.json", {})
    with pytest.raises(RuntimeError, match="额度"):
        sources.history(tmp_path, "20261109", "20261117", tmp_path)


def test_document_reentry_no_network(tmp_path, monkeypatch):
    atomic_json(
        tmp_path / "actions.json",
        {"1": {"stage": "仅索引", "day": DAY}, "2": {"stage": "首次实付", "day": DAY}},
    )
    atomic_json(tmp_path / "orgs.json", {})
    atomic_json(tmp_path / "more/1.json", {"first_seen_at": AT})
    monkeypatch.setattr(
        sources.Source, "materialize", lambda *args: pytest.fail("refetched")
    )
    args = tmp_path, tmp_path / "more", tmp_path
    assert sources.documents(*args, ["1"], [], [])["requests"] == 0
    with pytest.raises(ValueError, match="非待核"):
        sources.documents(*args, ["2"], [], [])
