"""不依赖实盘、供应商或既有模型的 V2.12 定向回归。"""

from itertools import product
from copy import deepcopy

import pytest

from mt1.data import atomic_json
from mt1.value_v212_evidence import admission, REVIEWS
from mt1.value_v212_model import costs
from mt1.value_v212_revision import gaps, supplement, split_ranks, publish


def scarce(n):
    risk = dict(
        full=dict(beta=0.2, n=187, interval=[0, 0.4]),
        sen=0.25,
        weekly=dict(beta=0.24),
        event_free=dict(beta=0.22),
        stage={},
        windows={},
        industry=dict(reason="不足原三家行业口径", n=n)
        if n < 3
        else dict(n=n, median=0.21, pooled=0.22),
        assets={"原样": [dict(asset=0.2, de=0.15)] * n},
    )
    x = dict(
        market_equity=80,
        interest=0.2,
        rates=dict(rf=0.015, erp=0.05, aaa=0.02, long=0.019),
        risk_sample=dict(peer_roic=None),
    )
    a = dict(tax=0.25, roic_proxy=-0.01)
    return costs(x, 20, a, risk), dict(risk=risk, x=x, a=a)


@pytest.mark.parametrize("n", [1, 2])
def test_missing_peer_cross_product(tmp_path, n):
    curves, job = scarce(n)
    missing = gaps(curves, job)
    expected = set(
        product(
            ("行业", "收缩", "再杠杆·原样"),
            "熊基牛",
            (0, 0.015, 0.019),
            ("联动", "存量", "同行FY25"),
        )
    )
    assert len(missing) == len(expected) == 81
    assert {(t["cost"], t["side"], t["g"], t["rule"]) for t in missing} == expected
    for t in missing:
        assert not t["computed"] and t["sample_n"] == n
        assert (
            t["value"] is t["wacc"] is t["covers"] is t["safety"] is t["upside"] is None
        )
        assert t["roic"] == (-0.01 if t["rule"] == "存量" else None)
    path = tmp_path / "facts"
    atomic_json(path, dict(facts=job))
    p = dict(
        grid=dict(valid=2, missing=1, covers=1),
        sensitivity=curves,
        inputs=str(path),
        missing_reasons={"WACC≤g": 1},
        cases={s: dict(grid=[]) for s in "熊基牛"},
    )
    assert supplement(p, "matrix") == dict(
        planned=84,
        computed=3,
        valid=2,
        computed_missing=1,
        uncomputed=81,
        missing=82,
        covers=1,
    )
    assert p["missing_reasons"] == {"WACC≤g": 1, "无WACC未能计算": 81}
    assert all(
        len(t["uncomputed"]) == 27 and not t["grid"] for t in p["cases"].values()
    )


def test_available_peers_and_narrow_missing():
    curves, job = scarce(3)
    assert gaps(curves, job) == []
    curves["行动日外"] = dict(reason="同窗或可比样本不足")
    (only,) = gaps(curves, job)
    assert (only["side"], only["g"], only["rule"]) == ("基", 0.015, "联动")


def test_admission_depends_on_review_and_restated_scope_not_code_or_sell_side():
    p = dict(
        code="688580.SH",
        driver=dict(fail="回款"),
        bridge={},
        reviewed_at="a",
        cash_reviewed_at="b",
        prior_gate="old",
    )
    evidence = REVIEWS[p["code"]]
    assert admission(p, evidence)["layer"] == "完整基档"
    assert admission(p, (evidence[0], "交付待核"))["layer"] == "每股条件"
    assert admission(dict(p, code="任意代码"), evidence)["layer"] == "完整基档"
    assert admission(dict(p, bridge=dict(restated=True)), evidence)["layer"] == "仅财务"
    assert (
        admission(
            dict(p, sellers={"2026": {"full": ["甲", "乙"]}}), REVIEWS["002531.SZ"]
        )["layer"]
        == "每股条件"
    )


def test_new_issuer_never_inherits_prior_valuation():
    def scope(order):
        rows = [
            dict(code=c, prior=i, position=i, tied=i, prior_rank=i, delta=0)
            for i, c in enumerate(order, 1)
        ]
        return dict(order=order, control=dict(r2=dict(rows=rows)))

    comp = {"全可比": scope(["new", "old"]), "交集": scope(["old"])}
    out = split_ranks(
        deepcopy(comp), dict(old=dict(rank=2)), dict(r2=dict(new=438, old=2))
    )
    row = out["全可比"]["control"]["r2"]["rows"][0]
    assert row["original_queue_position"] == 438 and row["queue_delta"] == 0
    assert row["prior_valuation_rank"] is row["valuation_delta"] is None
    assert "prior_rank" not in row and "delta" not in row
    common = out["交集"]["control"]["r2"]["rows"][0]
    assert common["prior_valuation_rank"] == 1 and common["valuation_delta"] == 0


def test_reentry_does_not_touch_archives(tmp_path):
    dest = tmp_path / "projection"
    atomic_json(dest / "published.json", dict(done=True))
    atomic_json(dest / "receipt.json", dict(published_at="first"))
    assert publish(tmp_path / "unavailable", dest) == dict(published_at="first")
    with pytest.raises(ValueError, match="独立"):
        publish(dest, dest / "bad")


def test_native_loop_never_prices_missing_wacc(monkeypatch):
    from mt1 import value_v212_model as model

    curves, job = scarce(2)
    job["x"].update(code="demo", price=10)
    job["a"].update(
        margin=0.1,
        wc=1,
        wc_rate=0.1,
        asset_rate=0.1,
        da_rate=0.1,
        lease_rate=0.1,
        reserve=0,
    )
    job.update(
        code="demo",
        debt=20,
        stress=0.03,
        old=dict(value=1, roic=0.04, tests={}, relative={}),
    )

    def stub(job, wacc, *args, **kwargs):
        assert wacc is not None
        return dict(value=None, reason="已算无解")

    monkeypatch.setattr(model, "cell", stub)
    monkeypatch.setattr(model, "pressure", lambda *args: {})
    result = model.calculate(job, None, None)
    assert result["uncomputed"] == gaps(curves, job)
    assert {t["cost"] for t in result["grid"]}.isdisjoint(
        {"行业", "收缩", "再杠杆·原样"}
    )
    assert len(result["uncomputed"]) == 81 and result["grid"]


def test_revision_keeps_origin_and_isolates_late_events(tmp_path, monkeypatch):
    from mt1 import value_v212_forward as fw
    from mt1.research_work import read

    origin, revision = tmp_path / "old", tmp_path / "r2"
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    dates = [f"2026-12-27T16:00:0{i}+08:00" for i in range(6)]
    obs = fw.freeze(
        origin,
        [dict(code="x", current="仅财务", profiles=[])],
        {},
        {"x": dict(sw="sw", peers=[], source="prior")},
    )
    old = dict(
        version=fw.VERSION,
        published_at=dates[0],
        observation_start=dates[0],
        observation=obs,
    )
    atomic_json(origin / "published.json", old)
    clock = iter([dates[1], dates[3], dates[4], dates[5]])
    monkeypatch.setattr(fw, "now", lambda: next(clock))
    fw.progress(origin, session_dir=sessions)
    before = read(origin / "forward/progress.json")
    rev = deepcopy(old)
    rev.update(version=fw.REVISION, published_at=dates[2])
    rev["observation"].update(
        inherited_progress=str(origin / "forward/progress.json"),
        registry=str(revision / "forward"),
    )
    atomic_json(revision / "published.json", rev)
    with monkeypatch.context() as m:
        m.setattr(fw, "score", lambda *args: pytest.fail("无增量不重刷"))
        assert fw.progress(revision, session_dir=sessions)["invalid"] == 0
    event = dict(
        id="later",
        code="x",
        kind="invalid",
        reason="更正",
        announced_at=dates[3],
        first_seen_at=dates[5],
        source="test",
    )
    assert fw.progress(revision, [event], sessions)["invalid"] == 0
    summary = fw.progress(revision, [event], sessions)
    assert summary["invalid"] == 1 and summary["visible_at"] == dates[0]
    assert (
        read(origin / "forward/progress.json") == before
        and not (origin / "forward/events.json").exists()
    )
    assert read(revision / "published.json") == rev
