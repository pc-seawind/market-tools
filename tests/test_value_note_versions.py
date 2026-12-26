"""冻结、失效及补证回放；不访问供应商，不发送消息。"""

from pathlib import Path
from unittest.mock import patch

import pytest

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_financial_report import material, published_note
from mt1.value_note_amend import amend, fill
from mt1.value_note_audit import publish
from mt1.value_note_calculation import CORE
from mt1.value_note_source import Issue, record_error
from mt1.value_note_versions import store
from mt1.value_notes import account, run
from test_value_financial_report import AT, FROZEN, audit as audit


CODE = "920067.BJ"
FILE = CODE + ".json"


@pytest.fixture
def env(tmp_path, audit):
    from datetime import datetime, timedelta
    from itertools import count

    epoch = audit[-1]
    b = tmp_path / "financial" / epoch / "v25"
    row = dict(code=CODE, group="new", routes=["repair"], name="甲", industry="设备")
    cfg = dict(companies=[row], frozen_at=FROZEN, audit_at=AT, audit_path="baseline")
    flags = dict(fcff_inputs=False, forward=False)
    prior = {CODE: dict(before=flags, after=flags, provider={})}
    atomic_json(b / "cohort.json", cfg)
    atomic_json(b / "prior.json", prior)
    atomic_json(b / "registration.json", dict(extra=[]))
    ticks = count(1)

    def clock():
        return (datetime.fromisoformat(AT) + timedelta(seconds=next(ticks))).isoformat()

    with patch("mt1.value_note_audit.now", clock), patch("mt1.value_notes.now", clock):
        yield b, cfg, prior, dict(scope_epoch=epoch, price_asof="20261225")


def test_pending_same_status_error_and_recovered_cuts(tmp_path, env):
    b, cfg, prior, ready = env
    t1 = publish(b, cfg, [], prior)

    def note(t):
        return published_note(tmp_path, ready, CODE, t["at"])

    first = note(t1)
    assert first["status"] == "待检索"
    result = run(b, 60, 0, [])
    assert result["changed"] == [] and result["published_at"] == t1["at"]
    assert not (b / "versions").exists() and note(t1) == first
    record_error(b, CODE, Issue("无权限", "403"), "检索")
    t2 = publish(b, cfg, [], prior)
    assert note(t2)["status"] == "无权限"
    record_error(b, CODE, Issue("无权限", "403"), "检索")
    assert publish(b, cfg, [], prior)["at"] == t2["at"]
    atomic_json(b / "selected" / FILE, dict(ann_date="20260801", source="PDF"))
    waiting = publish(b, cfg, [], prior)
    assert note(waiting)["status"] == "待下载"
    atomic_json(
        b / "ready" / FILE,
        dict(source="PDF", ann_date="20260801", first_seen_at=AT, pdf="one"),
    )
    t3 = publish(b, cfg, [], prior)
    assert note(t3)["status"] == "待解析" and "failure" not in note(t3)
    assert note(t2)["gaps"] == ["403"] and note(t1) == first
    for t in (t1, t2, t3):
        assert material(tmp_path, ready["scope_epoch"], note_at=t["at"])["note_audit"] == t
    assert "note_audit" not in material(tmp_path, ready["scope_epoch"], note_at=FROZEN)
    assert published_note(tmp_path, ready, CODE, FROZEN) is None


def test_identity_restored_then_new_document_never_splices_old(tmp_path, env):
    b, cfg, prior, ready = env
    doc = dict(doc="1", first_seen_at=AT, ann_date="20260819", source="doc1", text="a")
    orig = b / "workpapers" / FILE
    failed = account(CODE, doc, dict(error="身份", host="host", extracted_at=AT), prior[CODE])
    atomic_json(orig, failed)
    t1 = publish(b, cfg, [], prior)["at"]

    def apply(key, kind, cells, **more):
        row = read(b / "companies" / FILE)
        entry = dict(kind=kind, base_at=row["at"], **more)
        change = dict(id=key, items={CODE: entry})

        def compute(dest, todo, *args, **kw):
            selected = dict(more["document"], replaces="1") if kind == "replacement" else doc
            assert todo == [(CODE, selected)]
            atomic_json(
                dest / "extracted" / FILE,
                dict(
                    host="host",
                    extracted_at=AT,
                    main_count=12,
                    note_count=4,
                    cells=cells,
                    conflicts=[],
                ),
            )

        with patch("mt1.value_note_amend.compute", compute):
            result = amend(b, change, [])
        assert result["changed"] == [CODE]
        with patch("mt1.value_note_amend.compute", side_effect=AssertionError):
            assert amend(b, change, [])["changed"] == []
        return result["published_at"]

    t2 = apply("recovered", "identity", {k: dict(value=1) for k in CORE})
    old = published_note(tmp_path, ready, CODE, t2)
    assert old["history"] and old["source"] == "doc1"
    t3 = apply(
        "corrected",
        "replacement",
        {"only_new": dict(value=5)},
        document=dict(doc, doc="2", source="doc2", ann_date="20261226", text="b"),
    )
    latest = published_note(tmp_path, ready, CODE, t3)
    assert latest["source"] == "doc2" and latest["history"] is None and latest["replaces"] == "1"
    assert list(read(Path(latest["evidence"]))["cells"]) == ["only_new"]
    assert published_note(tmp_path, ready, CODE, t1)["status"] == "原件待核"
    assert published_note(tmp_path, ready, CODE, t2) == old
    assert read(orig) == failed
    assert publish(b, cfg, [], prior)["at"] == t3
    assert len(read(b / "versions/companies" / FILE)) == 2
    with pytest.raises(ValueError, match="替代"):
        amend(
            b,
            dict(id="stale", items={CODE: dict(kind="identity", base_at=old["at"])}),
            [],
        )


def test_archive_once_after_interrupted_head_commit(tmp_path):
    name = "companies/" + FILE
    one, two = dict(at=FROZEN), dict(at=AT)
    atomic_json(tmp_path / name, one)
    atomic_json(tmp_path / "versions" / name, [one])
    store(tmp_path, name, one, two)
    assert read(tmp_path / "versions" / name) == [one]
    assert read(tmp_path / name) == two


def test_targeted_worker_gap_and_checkpoint_resume(env):
    import subprocess
    from mt1.value_note_compute import RUNNER

    b, cfg, prior, ready = env
    text = b / "report.txt"
    text.write_text(
        "七、合并财务报表项目注释\n应付账款列示\n单位：元\n项目  期末余额  期初余额\n"
        "货款  1.00  1.00\n合计  1.00  1.00\n"
    )
    doc = dict(first_seen_at=AT, ann_date="20260801", source="one", text=str(text))
    cells = {k: dict(value=1, evidence=k) for k in CORE if not k.endswith("ap_project")}
    old = account(
        CODE,
        doc,
        dict(
            host="local",
            extracted_at=AT,
            conflicts=[],
            cells=cells,
            main_count=1,
            note_count=1,
        ),
        prior[CODE],
    )
    atomic_json(b / "workpapers" / FILE, old)
    publish(b, cfg, [], prior)
    row = read(b / "companies" / FILE)
    change = dict(id="gap", items={CODE: dict(kind="payables", base_at=row["at"])})

    def local(host, args, data, seconds):
        return subprocess.run(
            ["python3", "-I", "-c", RUNNER],
            input=data,
            check=True,
            capture_output=True,
            timeout=seconds,
        ).stdout

    with (
        patch("mt1.value_note_compute.resources", return_value=dict(eligible=True)),
        patch("mt1.value_note_compute.run", local),
        patch("mt1.value_note_amend.publish", side_effect=InterruptedError),
        pytest.raises(InterruptedError),
    ):
        amend(b, change, [])
    assert read(b / "companies" / FILE) == row
    with patch("mt1.value_note_compute.run", side_effect=AssertionError):
        result = amend(b, change, [])
    assert result["changed"] == [CODE]
    new = read(b / "companies" / FILE)
    assert new["history"] and read(Path(new["evidence"]))["cells"]["ap_project"]["excluded"]


def test_unknown_other_blocks_only_history_and_debt_gap_does_not_recalculate():
    old = dict(
        cells={k: dict(value=1) for k in CORE},
        note_count=2,
        conflicts=[],
        verified_at=AT,
        history=None,
        bridge=dict(shares=None),
        code=CODE,
    )
    delta = dict(
        cells={"ap_other": dict(value=5), "acct_payable": dict(value=100)},
        host="other",
        extracted_at=AT,
        conflicts=[],
    )
    new = fill(old, "payables", delta)
    assert new["history"] is None and "性质未明" in new["conflicts"][0]
    assert new["cells"]["acct_payable"]["value"] == 1
    assert new["bridge"] == old["bridge"] and "ap_other" not in old["cells"]
    old["history"] = dict(fcff=99)
    with patch("mt1.value_note_amend.calculate", side_effect=AssertionError):
        out = fill(
            old,
            "debt_purchase",
            dict(delta, cells=dict(noncash_debt_purchase=dict(value=8))),
        )
        assert out["history"] == old["history"]
