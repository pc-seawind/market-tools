"""V2.10 R2 开发验算；仅消费留档，重放三个只读入口，不调用估值模型。"""

import csv
from datetime import datetime, timedelta
from decimal import Decimal as D
import json
from pathlib import Path
import sys

from mt1.action_integration import value_material
from mt1.action_report import report_sections
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_daily import ROOT
from mt1.value_financial_report import company_line
from mt1.value_range_inputs import BUSINESS, segment
from mt1.value_range_r2 import SHANTUI, WANHUA, HONGXUN, CHANGES
from mt1.value_shadow import company_pack
from test_value_range_hand import equal, present, shares


def shantui(study, parent, values):
    # 同一表头算法读原件：另外五个既有输入必须不变，不重跑它们。
    for c in BUSINESS:
        ck = read(parent / "checks" / (c + ".json"))
        p = segment(c, read(parent / "notes" / (c + ".json")), ck["action"])
        old = ck["base"]["facts"]["profile"]
        assert p == (dict(old, yoy_pct=22.03) if c == SHANTUI else old)
    sales, cost, prior = map(D, ("6259965627.02", "4665556540.88", "5129971745.56"))
    group = D("8277512734.75")
    yoy = (100 * (sales / prior - 1)).quantize(D(".01"))
    assert yoy == D("22.03")
    tilt = (1 + yoy / 100) * D("7003573272.33") / group
    gap = (1 - cost / sales - D("0.224184")) / (1 - sales / group)
    effects = []
    for k in (1, 2, 3, 3, 3, 3):
        weight = sales * tilt**k / (sales * tilt**k + group - sales)
        effects.append(float((weight - sales / group) * gap))
    hand = shares(study, SHANTUI)
    for key, u in values.items():
        x = read(Path(u["inputs"]))["facts"]["issuer"]
        old = read(parent / "models/inputs" / (key + ".json"))["facts"]["issuer"]
        assert x == dict(
            old,
            model_version="mt1.v2.10.1",
            profile=dict(old["profile"], yoy_pct=22.03),
        )
        result = read(Path(u["result"]))
        base = result["extension"]["cases"]["基"]
        for case in result["extension"]["cases"].values():
            equal(case["path"]["tilt"], tilt, 1e-12)
            for row, effect in zip(case["path"]["rows"], effects, strict=True):
                equal(row["mix_effect"], effect, 1e-12)
        assert (u["grid"]["valid"], u["grid"]["covers"]) == (108, 108)
        a = dict(u["assumptions"], shares=1500142612)
        for label, joint in (("专项", False), ("专项联合", True)):
            rows = result["tests"][label]["flows"]
            for z, r in zip(rows, base["flows"], strict=True):
                equal(z["margin"], r["margin"] - (0.222681 - 0.205260))
            bridge = (
                x["cash"]
                + (rows[0]["fcff"] - x["interest"] * (1 - a["tax"]) / 3) * 86 / 92
                - a["reserve"]
                + x["nonop"]
                - x["nci"]
                - x["debt"]
            )
            if joint:
                bridge -= x["ttm"] * 30 / 365
            value = present(
                rows,
                a,
                a["wacc"] + (0.01 if joint else 0),
                0.015497,
                a["steady"],
                bridge,
            )[0]
            equal(value, u["tests"][label]["value"])
            hand[key][label] = value
    return dict(tilt=float(tilt), mix_effect=effects, dcf=hand)


def wanhua(before, after):
    due = D("708107726.03")
    n = 3130471626
    receipt = {}
    for key, u in after.items():
        old = before[key]
        assert old == dict(u, tests=old["tests"])
        assert {k: v for k, v in old["tests"].items() if k != "不认剩余现等"} == {
            k: v for k, v in u["tests"].items() if "assumed_paid" not in v
        }
        assert "不认剩余现等" not in u["tests"]
        left, right = u["paths"]
        for field in ("debt", "balance", "surplus"):
            equal(left[field] - right[field], due, 0.0001)
        equal(left["adjustment"], right["adjustment"], 0.0001)
        cells = []
        for paid, p in enumerate((left, right)):
            assert p["shares"] == n and p["assumed_paid"] is bool(paid)
            surplus = D("34353447347.36") - paid * due
            equal(p["balance"] - p["reserve"], surplus, 0.005)
            # 从企业价值、不加回现金的权益桥复算，不从压力结果反推。
            value = (u["cases"]["基"]["ev"] + p["nonop"] - p["nci"] - p["debt"]) / n
            cell = u["tests"]["不认剩余现等·假设" + ("已付" if paid else "未付")]
            equal(value, cell["value"])
            equal(cell["safety"], 1 - 66.65 / value)
            assert cell["covers"] and cell["assumed_paid"] is bool(paid)
            cells.append(value)
        equal(cells[0], old["tests"]["不认剩余现等"]["value"])
        equal(cells[1] - cells[0], due / n)
        receipt[key] = cells
    assert len(receipt) == 3
    return receipt


def before(out, view, at, ready, rows):
    out.mkdir()
    tracking = value_material(
        out, note_at=view["note_at"], outlook=view, research_at=at.isoformat()
    )
    packs = [
        company_pack(
            ROOT,
            ready,
            dict(code=row["code"], selection=row["selection"]),
            research_at=at,
            outlook=view,
        )
        for row in rows
    ]
    atomic_json(out / "company-packs.json", packs)
    section, empty = out / "companies.md", out / "empty.md"
    section.write_text("\n\n".join(company_line(p) for p in packs))
    empty.write_text("")
    (out / "original-report.md").write_text(
        report_sections(empty, empty, section, tracking=tracking)
    )


def check(out, view):
    texts = [
        (out / name).read_text() for name in ("value-tracking.md", "original-report.md")
    ]
    audit = read(out / "value-tracking.json")["financial_audit"]
    assert "note_audit" in audit
    for pack in read(out / "company-packs.json"):
        c = pack["code"]
        assert not {"financial_error", "note_error"} & pack.keys()
        for k in ("condition", "recheck", "capital", "outlook"):
            items = (
                {} if view is None else (view if k == "outlook" else view[k])["items"]
            )
            name = k + "_research"
            if c in items:
                assert pack[name] == items[c] == audit[k]["items"][c]
                assert all(items[c]["text"] in text for text in texts)
            else:
                assert name not in pack
    if view is None:
        assert not {"condition", "recheck", "capital", "outlook"} & audit.keys()
    for keyword in (
        "主机收入同比 22.03%",
        "157.886235",
        "158.112433",
        "30/32",
        "同窗第 2 页",
    ):
        assert all(
            (keyword in text) == bool(view and "revised_codes" in view)
            for text in texts
        ), keyword


def verify(study, out):
    study = study.resolve()
    view = read(study / "published.json")
    parent = Path(view["parent"])
    old = read(parent / "published.json")
    delta = read(study / "delta.json")
    assert view["version"] == "mt1.v2.10.1" and old["version"] == "mt1.v2.10.0"
    for k in (
        "summary",
        "selection",
        "codes",
        "items",
        "stages",
        "capital",
        "actual_new",
        "note_at",
        "replay_codes",
        "frozen_at",
        "evidence_at",
        "seller_cut",
        "seller_rows",
    ):
        assert old[k] == view[k], k
    for k in ("condition", "recheck"):
        assert old[k]["codes"] == view[k]["codes"]
        assert {
            c for c, r in view[k]["items"].items() if r != old[k]["items"][c]
        } == set(CHANGES)
    model = Path(read(study / "manifest.json")["model"])
    assert view["summary"]["actual"] == read(model / "formal.json")["actual"]
    assert not set(view["codes"]) & set(view["condition"]["codes"])
    assert not view["external_delivery"]
    assert (delta["combos"], delta["valid"], delta["invalid"]) == (19, 1462, 590)
    assert (
        set(delta["shards"])
        == {p.stem for p in (study / "models/results").glob("*.json")}
        == {SHANTUI + "-0-0", SHANTUI + "-1-0"}
    )
    with (study / "register.csv").open(encoding="utf-8-sig") as fp:
        register = {r["code"]: r for r in csv.DictReader(fp)}
    assert list(register) == view["replay_codes"] and len(register) == 125
    for c in CHANGES:
        assert (
            view["condition"]["items"][c]["text"]
            in Path(register[c]["pack"]).with_suffix(".md").read_text()
        )

    def values(root, c):
        return read(root / "matrix" / (c + ".json"))["values"]

    hand = shantui(study, parent, values(study, SHANTUI))
    stress = wanhua(values(parent, WANHUA), values(study, WANHUA))
    assert values(study, HONGXUN) == values(parent, HONGXUN)
    assert view["recheck"]["items"][HONGXUN]["index_limit"]["remaining"] == 2
    replay = study.parent / "replay"
    rec = read(replay / "receipt.json")
    assert rec["not_published"] and rec["outlook_at"] == view["published_at"]
    ready = read(Path(rec["source"]) / "receipt.json")["registered"]
    packs = read(replay / "company-packs.json")
    assert {p["code"] for p in packs} == {*CHANGES, "000858.SZ", "601579.SH"}
    at = datetime.fromisoformat(view["published_at"]) - timedelta(microseconds=1)
    out.mkdir(parents=True)
    for label, projection in [("old", old), ("early", view)]:
        before(out / label, projection, at, ready, packs)
    check(out / "old", old)
    check(out / "early", None)
    check(replay, view)
    return dict(
        hand=hand,
        stress=stress,
        readers=rec["readers"],
        not_published=True,
        before=at.isoformat(),
        after=view["published_at"],
        old=old["published_at"],
        companies=rec["companies"],
        actual=view["summary"]["actual"],
        shards=delta["shards"],
    )


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1]), Path(sys.argv[2])), ensure_ascii=False))
