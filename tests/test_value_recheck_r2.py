"""只测隔离读端，不运行模型或供应商。"""

from datetime import datetime, timedelta

import pytest

from mt1 import value_daily, value_financial_pool
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_financial_report import company_line, material, replay
from mt1.value_outlook_report import visible
from mt1.value_shadow import company_pack
from test_value_financial_report import DAY, FROZEN, audit as audit
from test_value_note_consumer import LATER, register

RELEASE = "2026-12-27T06:00:00+08:00"


def projection(epoch):
    # A 仅补证；B 仅模型；C 两者；D 都没有。
    return dict(
        day=DAY,
        epoch=epoch,
        note_at=LATER,
        published_at=RELEASE,
        text="研究概览",
        codes=["B", "C"],
        items={c: dict(note_at=LATER, version="model", text=c + "估值") for c in "BC"},
        recheck=dict(
            version="v2.9.1",
            codes=["A", "C"],
            text="补证概览",
            items={
                c: dict(note_at=LATER, version="v2.9.1", text=c + "补证") for c in "AC"
            },
        ),
    )


def test_real_company_and_financial_readers(audit, tmp_path, monkeypatch):
    _, prior, rows, epoch = audit
    source = tmp_path / "forward" / epoch / DAY
    scope = tmp_path / "scope.json"
    atomic_json(
        scope,
        dict(
            scope_epoch=epoch,
            reset_at="2026-01-01T00:00:00Z",
            active_candidates=[],
            confirmed_holdings=[],
        ),
    )
    monkeypatch.setenv("MT1_TRACKING_SCOPE", str(scope))
    monkeypatch.setattr(value_daily, "ROOT", tmp_path)
    monkeypatch.setattr(
        value_financial_pool,
        "company_facts",
        lambda root, ready, code, at: rows[code][
            "before" if at.isoformat() == FROZEN else "after"
        ],
    )
    ready = dict(scope_epoch=epoch, price_asof=DAY)
    atomic_json(source / "receipt.json", dict(registered=ready))
    atomic_json(source / "coverage.json", dict(status=dict.fromkeys("ABCD", "hit")))
    finding = dict(
        routes={"repair": {}}, risk={}, questions=[], valuation={"basis": "旧口径"}
    )
    atomic_json(
        source / "value_v2_shadow.json", dict(findings=dict.fromkeys("ABCD", finding))
    )
    atomic_json(source / "evidence.json", {})
    _, old = register(tmp_path, epoch)
    view = projection(epoch)
    item = dict(code="A", selection=dict(cohort=str(source), status="hit"))
    tick = datetime.fromisoformat(RELEASE)
    for p, at in [
        (view, datetime.fromisoformat(LATER)),
        (view, tick - timedelta(microseconds=1)),
        (dict(view, epoch="other"), tick),
        (dict(view, day="2026-12-24"), tick),
    ]:
        pack = company_pack(tmp_path, ready, item, research_at=at, outlook=p)
        assert "recheck_research" not in pack and "A补证" not in company_line(pack)
        audit_at = material(tmp_path, epoch, note_at=LATER, outlook=p, research_at=at)
        assert "recheck" not in audit_at and "补证概览" not in audit_at["text"]
    assert visible(view, epoch, DAY, "A", tick) is None
    outlook = tmp_path / "projection"
    atomic_json(outlook / "published.json", view)
    dest = tmp_path.parent / (tmp_path.name + "-replay")
    receipt = replay(dest, list("ABCD"), outlook=outlook)
    assert receipt["not_published"] and receipt["recheck_codes"] == ["A", "C"]
    assert receipt["outlook_codes"] == ["B", "C"]
    packs = read(dest / "company-packs.json")
    assert [p["code"] for p in packs if "recheck_research" in p] == ["A", "C"]
    assert [p["code"] for p in packs if "outlook_research" in p] == ["B", "C"]
    assert packs[0]["note_research"]["history"] == old["history"]
    assert all(
        "recheck_research" not in p for p in read(dest / "company-packs-frozen.json")
    )
    financial = read(dest / "value-tracking.json")["financial_audit"]
    assert (
        financial["pool"] == prior["pool"] and financial["recheck"] == view["recheck"]
    )
    for f in ("original-report.md", "value-tracking.md"):
        text = (dest / f).read_text()
        assert (
            "补证概览" in text
            and "A补证" in text
            and "C补证" in text
            and "C估值" in text
        )
    assert "C补证" in company_line(packs[2]) and "C估值" in company_line(packs[2])
    assert "recheck" not in material(tmp_path, epoch, note_at=LATER)


def test_conditional_lease_and_both_endpoints_only():
    from mt1.value_recheck_r2 import condition

    proof = dict(
        cases=[
            dict(lease=rent, fcff=start - end - rent)
            for rent in [0, 9]
            for start in [0, 2]
            for end in [0, 3]
        ],
        ap_rows=[dict(kind="未明")],
        breakdown={
            k: dict(project_min=0, project_max=u, unknown=u)
            for k, u in (("期初", 2), ("期末", 3))
        },
    )
    gap, bounds, text = condition(proof)
    assert "单列其他" in gap and "租赁未拆" in gap
    assert bounds == dict(fcff_min=-12, fcff_max=2, count=8, lease_choices=[0, 9])
    assert "期初未明 2.00" in text and "期末未明 3.00" in text and "仅条件" in text
    proof["ap_rows"] = [dict(kind="账龄")]
    proof["cases"] = [dict(lease=0, fcff=0)]
    gap, bounds, text = condition(proof)
    assert "账龄" in gap and "租赁" not in gap and "[0.00, 0.00]" in text


def test_recheck_cannot_write_parent_or_replace_version(tmp_path):
    from mt1.value_recheck_r2 import correct, VERSION

    parent = tmp_path / "old"
    dest = tmp_path / "new"
    with pytest.raises(ValueError, match="隔离"):
        correct(parent / "inside", parent)
    atomic_json(parent / "published.json", dict(version="mt1.v2.8.1"))
    with pytest.raises(ValueError, match="R1"):
        correct(dest, parent)
    atomic_json(
        dest / "published.json",
        dict(version=VERSION, parent=str(parent), published_at=RELEASE),
    )
    assert correct(dest, parent) == dict(reused=True, published_at=RELEASE)
    with pytest.raises(ValueError, match="跨版"):
        correct(dest, tmp_path / "different")
