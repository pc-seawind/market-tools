"""只在合成研究根做两次续读；原三读端不发起行情、估值、消息或指派。"""

from mt1 import value_daily, value_financial_pool, value_v213_forward as fw
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_financial_report import replay
from test_value_financial_report import DAY, FROZEN, audit as audit
from test_value_note_consumer import LATER, register
from test_value_v213_actions import CLEAR, CUT, NET, NEW, OLD, check, sample


def test_resume_to_three_isolated_readers(audit, tmp_path, monkeypatch):
    _, _, rows, epoch = audit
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
    monkeypatch.setattr(fw, "ROOT", tmp_path)
    monkeypatch.setattr(
        value_financial_pool,
        "company_facts",
        lambda root, ready, code, at: rows[code][
            "before" if at.isoformat() == FROZEN else "after"
        ],
    )
    source = tmp_path / "forward" / epoch / DAY
    atomic_json(
        source / "receipt.json",
        dict(registered=dict(scope_epoch=epoch, price_asof=DAY)),
    )
    atomic_json(source / "coverage.json", dict(status={"A": "hit"}))
    finding = dict(
        routes={"repair": {}}, risk={}, questions=[], valuation={"basis": "合成"}
    )
    atomic_json(source / "value_v2_shadow.json", dict(findings={"A": finding}))
    atomic_json(source / "evidence.json", {})
    register(tmp_path, epoch)
    study = tmp_path / "isolated"
    view = sample(tmp_path)
    view.update(
        day=DAY,
        epoch=epoch,
        version=fw.VERSION,
        note_at=LATER,
        published_at="2026-12-27T21:21:29+08:00",
        text="隔离研究",
        codes=[],
        items={},
        recheck=dict(codes=[], items={}, version=fw.VERSION),
        capital=dict(items={}),
        condition=dict(items={}),
    )
    atomic_json(study / "published.json", view)
    history = study / "forward/history"
    reader = study / "forward/reader"
    later = "2027-04-02T16:00:00+08:00"
    for cut, proofs, chosen, net in [
        (CUT, [NEW, OLD], NEW, None),
        (later, [CLEAR], CLEAR, NET),
    ]:
        monkeypatch.setattr(fw, "now", lambda: cut)
        fw.resume(study, clearances=proofs)
        dest = tmp_path.parent / (tmp_path.name + "-" + chosen["id"])
        receipt = replay(dest, ["A"], outlook=reader)
        assert receipt["not_published"] and receipt["outlook_at"] == cut
        assert receipt["readers"] == [
            "value_shadow.company_pack",
            "action_integration.value_material",
            "action_report.report_sections",
        ]
        assert "observation_research" not in read(dest / "company-packs-frozen.json")[0]
        item = read(dest / "company-packs.json")[0]["observation_research"]
        audit_copy = read(dest / "value-tracking.json")["financial_audit"][
            "observation"
        ]["items"]["A"]
        assert (
            item
            == audit_copy
            == read(reader / "published.json")["observation"]["items"]["A"]
        )
        assert (
            item["asof"] == cut
            and item["text"] in (dest / "original-report.md").read_text()
        )
        check(item["progress"]["market"]["horizons"]["20d"], chosen, net)
    assert read(study / "published.json") == view
    check(
        read(history / (CUT + ".json"))["items"]["A"]["market"]["horizons"]["20d"], NEW
    )
