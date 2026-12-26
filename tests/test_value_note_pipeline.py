import io
from time import monotonic
from unittest.mock import patch

import pytest

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_note_calculation import CORE, calculate
from mt1.value_note_compute import collect
from mt1.value_note_source import Issue, Pause, Source, acquire, select
from mt1.value_note_worker import identity
from mt1.value_notes import account, supplement

CODE = "900012.SH"
NOW = "2026-12-26T14:00:00+08:00"


def listing(title="2026年半年度报告", day="08-27", doc=222, code=CODE):
    return dict(
        secCode=code[:6],
        announcementTitle=title,
        announcementTime=1,
        adjunctUrl=f"finalpage/2026-{day}/{doc}.PDF",
    )


def test_issuer_version_and_notice():
    versions = [
        listing(),
        listing("2026年半年度报告（修订版）", "09-12", 223),
        listing("2026年半年度报告摘要", "09-13", 300),
        listing("2026年半年度报告", "12-13", 300, "888888.SZ"),
    ]
    doc = select(CODE, versions)
    assert doc["doc"] == "223" and len(doc["versions"]) == 2
    with pytest.raises(Issue, match="更正晚"):
        select(CODE, versions + [listing("关于2026年半年度报告的更正公告", "10-01")])
    with pytest.raises(Issue, match="未检出"):
        select(CODE, [listing("2026年半年度报告（英文版）"), listing("2025年半年度报告")])
    assert identity("2026年半年度报告摘要 公司代码：900012", CODE)
    assert identity("2026年半年度报告 公司代码：900013", CODE)
    assert not identity("2026年半年度报告 公司代码：900012", CODE)


def test_request_rate_limit_across_slices(tmp_path):
    answer = io.BytesIO(b"")
    answer.code = 403
    path = tmp_path / "missing.pdf"
    with patch("mt1.value_note_source.urlopen", return_value=answer) as http:
        with pytest.raises(Issue) as failure:
            Source(tmp_path, 100, 1).request("https://example.test", path)
        assert failure.value.kind == "无权限"
        with pytest.raises(Pause):
            Source(tmp_path, 100, 2).request("https://example.test", path)
        assert http.call_count == 1 and not path.exists()


def test_reenter_after_page_and_raw_download(tmp_path, monkeypatch):
    atomic_json(tmp_path / "queue.json", [CODE])
    atomic_json(tmp_path / "orgs.json", {CODE[:6]: "org"})
    pages = [
        dict(announcements=[listing()], totalAnnouncement=2, hasMore=True),
        dict(announcements=[listing("2026年半年度报告摘要")], totalAnnouncement=2, hasMore=False),
    ]
    calls = []

    def request(self, url, target, params=None):
        calls.append((url, params))
        if len(calls) == 2:
            raise Pause
        if params:
            atomic_json(target, dict(response=pages[params["pageNum"] - 1]))
        else:
            target.parent.mkdir()
            target.write_bytes(b"%PDF-")
            raise Pause

    monkeypatch.setattr(Source, "request", request)
    acquire(tmp_path, 60, 2)
    acquire(tmp_path, 60, 2)
    assert len(calls) == 4 and [q["pageNum"] for _, q in calls if q] == [1, 2, 2]
    with patch("mt1.value_note_source.convert", side_effect=lambda d: dict(d, text="local")):
        acquire(tmp_path, 60, 1)
        acquire(tmp_path, 60, 1)
    assert len(calls) == 4
    assert read(tmp_path / "ready" / (CODE + ".json"))["first_seen_at"] is None


def test_date_recovery_and_single_decode(tmp_path, monkeypatch):
    atomic_json(tmp_path / "queue.json", [CODE])
    atomic_json(tmp_path / "selected" / (CODE + ".json"), select(CODE, [listing()]))
    target = tmp_path / "blocked" / (CODE + ".json")
    with patch.object(Source, "materialize", side_effect=Issue("网络失败", "read timed out")) as get:
        acquire(tmp_path, 100, 2)
        acquire(tmp_path, 100, 2)
        assert get.call_count == 1
    atomic_json(target, dict(read(target), at="2000-01-01T00:00:00+08:00"))
    with patch.object(Source, "materialize", return_value=dict(text="a.txt")) as get:
        acquire(tmp_path, 100, 1)
        assert get.call_count == 1
    assert len(list((tmp_path / "errors" / CODE).glob("*.json"))) == 1


def extracted():
    return dict(cells={k: dict(value=1) for k in CORE}, conflicts=[], extracted_at=NOW)


def test_unsupported_blank_or_contradiction_does_not_make_fcff():
    t = extracted()
    cells = t["cells"]
    cells["contract_assets"]["value"] = None
    assert calculate(t)["history"] is None
    cells["contract_assets"]["excluded"] = "分类合计勾平"
    h = calculate(t)["history"]
    cells["contract_assets"] = dict(value=0)
    assert calculate(t)["history"] == h
    cells["ap_total"] = dict(value=9)
    assert calculate(t)["history"] is None


def test_unknown_clock_and_superseded_disclosure():
    doc = dict(ann_date="20260827", first_seen_at=None)
    assert account(CODE, doc, extracted(), None)["history"] is None
    doc["first_seen_at"] = NOW
    other = dict(provider={"x": dict(ann="20260928", value=100)})
    assert account(CODE, doc, extracted(), other)["history"] is None
    assert account(CODE, doc, extracted(), None)["history"]


def test_registered_items_are_not_reparsed(tmp_path):
    atomic_json(tmp_path / "ready" / (CODE + ".json"), dict(text="unused"))
    atomic_json(tmp_path / "extracted" / (CODE + ".json"), extracted())
    dest = tmp_path / "workpapers" / (CODE + ".json")
    atomic_json(dest, dict(verified_at=NOW))
    with patch("mt1.value_note_compute.run", side_effect=AssertionError):
        collect(tmp_path, [CODE], monotonic() + 60, [])
        supplement(tmp_path, [CODE], {})
    assert read(dest) == dict(verified_at=NOW)


def test_bridge_scope_exclusions_and_no_double_count():
    from mt1.value_note_calculation import BRIDGE

    t = extracted()
    c = t["cells"]
    c.update({k: dict(value=2) for k in BRIDGE})
    c.update(
        money_cap=dict(value=20),
        c_cash_equ_end_period=dict(value=18),
        noncash_purchase=dict(value=7),
        rou_accrued=dict(value=4),
    )
    c["excluded_cash.1"] = dict(value=2)
    result = calculate(t)
    assert result["history"]["fcff_after_bills"] == result["history"]["fcff"] - 7
    assert result["history"]["alternative_rou"] == result["history"]["fcff"] + 3
    assert result["bridge"]["net_debt"] == 10 - 18  # 租赁到期额2已在一年内到期里
    assert result["bridge"]["shares"] is None and result["bridge"]["excess_cash"] is None
    c["current_other"] = dict(value=10)
    assert calculate(t)["bridge"] is None
    assert calculate(t)["history"] == result["history"]


def test_dedup_across_routes_and_control(tmp_path):
    from mt1.value_note_audit import publish
    from mt1.value_notes import run
    import csv

    rows = [
        dict(group=g, code=str(i), name=g, industry="行业", routes=["a", "b"])
        for i, g in enumerate(("financial", "known", "heldout", "new"))
    ]
    cfg = dict(companies=rows, frozen_at=NOW, audit_at=NOW, audit_path="previous")
    flags = dict(fcff_inputs=False, forward=False)
    prior = {r["code"]: dict(before=flags, after=flags) for r in rows}
    summary = publish(tmp_path, cfg, ["x"], prior)
    assert summary["total"]["total"] == summary["routes"]["a"]["total"] == 4
    assert summary["groups"]["outside"]["total"] == 1 and summary["pending"] == 3
    with (tmp_path / "companies.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 4
    assert read(tmp_path / "companies/0.json")["status"] == "金融不适用"
    atomic_json(tmp_path / "cohort.json", cfg)
    atomic_json(tmp_path / "registration.json", dict(extra=["x"]))
    atomic_json(tmp_path / "prior.json", prior)
    with patch("mt1.value_notes.acquire", side_effect=AssertionError):
        result = run(tmp_path, 60, 0, [])
    assert result["requests"] == 0 and result["pending"] == 3


def test_crash_recovers_partial_remote_rows(tmp_path):
    import subprocess
    import json
    from mt1.value_note_compute import compute

    source = tmp_path / "t.txt"
    source.write_text("文本")
    done = json.dumps(dict(host="node", code="a", cells={})).encode() + b"\n"
    error = subprocess.CalledProcessError(1, "job", output=done + b'{"code":', stderr=b"failure")
    with (
        patch("mt1.value_note_compute.resources", return_value=dict(eligible=True)),
        patch("mt1.value_note_compute.run", side_effect=error),
    ):
        compute(tmp_path, [("a", dict(text=source)), ("b", dict(text=source))], monotonic() + 60, [])
    assert read(tmp_path / "extracted/a.json")["host"] == "node"
    assert not (tmp_path / "extracted/b.json").exists()


def test_multiple_tickers_and_illustrated_cover():
    assert not identity('2026 年半年度报告全文\n股票代码    900012   01234', CODE)
    assert not identity('二〇二六年半年度报告\n股票代码：900012', CODE)
    illustrated = '1\f本半年度报告\n证券代码 900012\n报告期 指 2026年1月1日至2026年6月30日'
    assert identity(illustrated, CODE)
    assert not identity(illustrated+'\n（一）合并资产负债表', CODE)
    assert identity(illustrated.replace('2026','2025')+'\n合并资产负债表', CODE)
