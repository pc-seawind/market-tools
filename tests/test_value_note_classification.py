"""同份应付原件：旧明细追加分类与新解析须给出相同的历史判定。"""

import csv
from pathlib import Path
from unittest.mock import patch

import pytest

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_financial_report import company_line, published_note
from mt1.value_note_amend import amend, classify_payables
from mt1.value_note_audit import publish
from mt1.value_note_calculation import BRIDGE, CORE, calculate
from mt1.value_note_tables import extract_payables
from mt1.value_notes import account

CODE = "999999.SH"
AT = "2026-08-29T12:00:00+08:00"
TABLE = """七、合并财务报表项目注释
应付账款列示
单位：元
项目                期末余额                 期初余额
货款                   50.00                    43.00
服务费                  8.00                    10.00
设备款                 10.00                     5.00
其他                    2.00                     1.00
合计                   70.00                    59.00
"""


def papers(text=TABLE, end=70, opening=59):
    cells = {k: dict(value=1) for k in (*CORE, *BRIDGE)}
    cells.update(
        acct_payable=dict(value=end),
        money_cap=dict(value=1),
        excluded_total=dict(value=0),
        n_cashflow_act=dict(value=1),
    )
    cells["opening.acct_payable"] = dict(value=opening)
    cells.update(extract_payables(text, cells)["cells"])
    fresh = calculate(dict(cells=cells, conflicts=[]))
    legacy = {k: v for k, v in cells.items() if not k.endswith(("ap_other", "ap_known_operating"))}
    doc = dict(doc="123", ann_date="20260829", source="report", first_seen_at=AT)
    old = account(
        CODE,
        doc,
        dict(host="first", main_count=5, note_count=6, extracted_at=AT, cells=legacy, conflicts=[]),
        None,
    )
    return old, fresh


@pytest.mark.parametrize("label", ["其他", "其它"])
def test_classification_only_keeps_raw_history_and_bridge(label):
    old, fresh = papers(TABLE.replace("其他", label))
    assert old["history"] and old["bridge"]
    with patch("mt1.value_note_amend.calculate", side_effect=AssertionError):
        new = classify_payables(old, "original")
    assert new["conflicts"] == fresh["conflicts"] and len(new["conflicts"]) == 2
    assert new["history"] is fresh["history"] is None
    assert new["conditional_history"] == old["history"]
    assert new["bridge"] == fresh["bridge"] == old["bridge"]
    assert new["raw"] == old["raw"] and new["extracted_at"] == AT
    assert all(new["cells"][k] == v for k, v in old["cells"].items())
    for p in ("", "opening."):
        assert new["cells"][p + "ap_other"] == old["cells"][p + "ap_operating"]["components"][-1]
        assert (
            new["cells"][p + "ap_known_operating"]["components"]
            == old["cells"][p + "ap_operating"]["components"][:-1]
        )
    with pytest.raises(ValueError):
        classify_payables(new, "already_corrected")


@pytest.mark.parametrize("label", ["材料款及其他", "服务费及其他"])
def test_mixed_label_is_not_an_independently_quantified_other(label):
    old, fresh = papers(TABLE.replace("其他", label))
    assert fresh["history"] == old["history"] and not fresh["conflicts"]
    with pytest.raises(ValueError):
        classify_payables(old, "mixed")


def test_explicit_zero_both_periods_or_only_one_period_nonzero():
    text = TABLE.replace("2.00 ", "0.00 ").replace("70.00", "68.00")
    old, fresh = papers(text.replace("1.00", "0.00").replace("59.00", "58.00"), end=68, opening=58)
    assert fresh["history"] == old["history"] and old["history"]
    with pytest.raises(ValueError):
        classify_payables(old, "zero")
    old, fresh = papers(text, end=68)
    new = classify_payables(old, "only_opening")
    assert new["cells"]["ap_other"]["value"] == 0
    assert new["conflicts"] == fresh["conflicts"]
    assert len(new["conflicts"]) == 1 and new["conflicts"][0].startswith("opening.")


def test_explicit_change_archives_and_replays_without_reextracting(tmp_path):
    b = tmp_path / "financial/epoch/v25"
    ready = dict(scope_epoch="epoch", price_asof="20261225")
    row = dict(code=CODE, group="new", routes=["one", "two"], name="甲", industry="样本行业")
    cfg = dict(companies=[row], frozen_at="2026-12-25T16:00:00+08:00", audit_at=AT, audit_path="old")
    flags = dict(fcff_inputs=False, forward=False)
    prior = {CODE: dict(before=flags, after=flags)}
    orig = b / "workpapers" / (CODE + ".json")
    old, _ = papers()
    for name, value in [("registration", dict(extra=[])), ("cohort", cfg), ("prior", prior)]:
        atomic_json(b / (name + ".json"), value)
    atomic_json(orig, old)
    t1 = publish(b, cfg, [], prior)
    before = published_note(tmp_path, ready, CODE, t1["at"])
    assert before["history"] and t1["new_history_and_bridge"] == 1
    entry = dict(kind="classify_payables", base_at=before["at"])
    change = dict(id="revision", items={CODE: entry})
    with patch("mt1.value_note_amend.compute", side_effect=AssertionError):
        with pytest.raises(ValueError, match="不重复补应付"):
            amend(b, dict(id="wrong", items={CODE: dict(entry, kind="payables")}), [])
        with (
            patch("mt1.value_note_amend.publish", side_effect=InterruptedError),
            pytest.raises(InterruptedError),
        ):
            amend(b, change, [])
        assert read(b / "summary.json") == t1
        with patch("mt1.value_note_amend.classify_payables", side_effect=AssertionError):
            assert amend(b, change, [])["changed"] == [CODE]
            assert amend(b, change, [])["changed"] == []
    t2 = read(b / "summary.json")
    assert publish(b, cfg, [], prior) == t2
    assert t2["new_history_and_bridge"] == t2["new_industries"]["history"] == 0
    for group in [t2["total"], t2["groups"]["new"], *t2["routes"].values()]:
        assert group["history"] == group["history_and_bridge"] == 0
        assert group["conditional_history"] == group["bridge"] == group["proxy"] == 1
    assert read(orig) == old and published_note(tmp_path, ready, CODE, t1["at"]) == before
    now = published_note(tmp_path, ready, CODE, t2["at"])
    assert now["history"] is None and now["status"] == "冲突待核" and now["proxy"] == 0
    assert now["bridge"] == before["bridge"] and now["conditional_history"] == before["history"]
    assert read(Path(now["evidence"]))["classification"]["previous_evidence"] == str(orig)
    text = company_line(dict(note_research=now))
    assert "仅条件试算" in text and "债减现等" in text and "半年累计历史FCFF" not in text
    assert "仅条件试算" not in company_line(dict(note_research=before))
    with (b / "companies.csv").open(encoding="utf-8-sig") as f:
        (line,) = csv.DictReader(f)
        assert (
            line["历史FCFF元"] == "" and float(line["条件FCFF元（不计核算历史）"]) == old["history"]["fcff"]
        )
    with (b / "groups.csv").open(encoding="utf-8-sig") as f:
        industry = next(x for x in csv.DictReader(f) if x["名称"] == "样本行业")
        assert industry["核算历史"] == "0" and industry["原历史转条件"] == "1"
    assert CODE not in (b / "history.csv").read_text()
