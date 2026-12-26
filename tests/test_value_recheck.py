"""V2.9 仅测增量契约。无供应商连接、无全池模型、无投递。"""

from datetime import datetime
from decimal import Decimal as D

import pytest

from mt1 import value_recheck as study
from mt1.data import atomic_json
from mt1.value_joint_report import split_uncovered
from mt1.value_outlook_report import visible
from mt1.value_panel_inputs import revisions
from mt1.value_recheck_tables import payable, ap_split, kind
from mt1.value_recheck_evidence import claims, lease_roll, endpoints, bridges
from mt1.value_recheck_report import compare_sets


def test_cross_page_other_and_aging():
    pages = {
        "1": "其他应付款列示\n应付货款 300.00 100.00\n（1）应付账款列示\n应付货款 3.00 4.00",
        "2": "应付服务费 2.00 1.00\n应付工程及设备款 2.00 2.00\n其他 1.00 4.00\n合计 8.00 11.00\n其他应付款 100.00 5.00",
    }
    rows = payable(pages, 1)
    assert rows[-1]["page"] == 2 and len(rows) == 5
    parts = ap_split(rows, [8, 11], [])
    assert set(endpoints(parts, [0])) == {(2, 2, 0), (2, 3, 0), (6, 2, 0), (6, 3, 0)}
    assert kind("1年以内（含1年）") == kind("2至3年") == "账龄"
    assert kind("应付其他") == "未明"
    with pytest.raises(ValueError):
        kind("工程及费用款")
    with pytest.raises(ValueError):
        ap_split(rows, [8, 10], [])
    rows = payable({"1": "应付账款列示\n1年以上 9.00 10.00\n合计 9.00 10.00"}, 1)
    parts = ap_split(rows, [9, 10], [dict(raw=["4.00"])])
    assert parts["期末"]["unknown"] == 5 and parts["期初"]["unknown"] == 10


@pytest.mark.parametrize("line", ["其他", "其他 3.00", "其他应付款 2.00 3.00"])
def test_no_blank_substitution(line):
    with pytest.raises(ValueError):
        payable({"1": "应付账款列示\n" + line + "\n合计 0.00 0.00"}, 1)


def test_roll_blank_only_if_closed_and_not_net_increase():
    s = {
        k: dict(raw=[str(v)])
        for k, v in dict(
            start=10,
            remove=2,
            end=8,
            d0=1,
            d1=2,
            charge=2,
            cashdep=2,
            dminus=1,
            net0=9,
            net1=6,
        ).items()
    }
    s["add"] = dict(raw=[])
    assert lease_roll(s)["source_blank"]
    s["add"]["raw"] = ["0.00"]
    assert not lease_roll(s)["source_blank"]
    s["end"]["raw"] = ["11"]
    s["net1"]["raw"] = ["9"]
    with pytest.raises(ValueError):
        lease_roll(s)
    s["add"]["raw"] = ["3"]
    assert lease_roll(s)["gross_increase"] == 3
    s["cashdep"]["raw"] = ["2.01"]
    with pytest.raises(ValueError):
        lease_roll(s)


def test_bridge_debt_paper_once_and_restricted_cash():
    a = dict(
        st_borr=10,
        non_cur_liab_due_1y=8,
        lease_liab=4,
        lt_borr=9,
        bond_payable=4,
        money_cap=7,
        c_cash_equ_end_period=5,
        trad_asset=4,
        lt_eqt_invest=1,
        oth_eq_invest=1,
        ap_project=2,
        minority_int=1,
        shares=9,
    )
    # 到期 8 = 借 1 + 租 2 + 专项 1 + 租回 2 + 息 2。
    v = dict(
        loan=1,
        lease=2,
        lease_all=6,
        lease_tail=4,
        lease_due=-2,
        short=10,
        total=8,
        special_due=1,
        sale_due=2,
        bond_due=2,
        guarantee=2,
        credit=8,
        mortgage=0,
        bond=6,
        face=4,
        bond_less=-2,
        special_less=-1,
        sale_less=-2,
        sale=5,
        special=3,
        purchase=1,
        payable=6,
        current=8,
        vat=2,
        cp=6,
        cash=5,
        hand=1,
        bank=3,
        available=1,
        restricted=2,
        bills=1,
        guarantees=1,
        other=0,
        structured=4,
        debt_capex=2,
    )
    cols = {k: [u, u] for k, u in v.items()}
    cols.update(
        financing=[8, 8],
        roll=[4, 6, 0, 2, 2, 6],
        cp_total=[3, 3, 3, 6],
        cp1=[1, 1, 2],
        cp2=[1, 1, 2],
        cp3=[1, 1, 2],
        current=[8, 2],
    )
    raw = {k: dict(raw=list(map(str, t))) for k, t in cols.items()}
    cells = {p + k: dict(value=u) for k, u in a.items() for p in ("", "opening.")}
    new, old = bridges(dict(cells=cells), dict(lines=raw))
    assert new["debt"] == 46 and new["net_debt"] == 41 and old["debt"] == 40
    raw["restricted"]["raw"][1] = "2.01"
    with pytest.raises(ValueError, match="受限差额"):
        bridges(dict(cells=cells), dict(lines=raw))
    cols["lease_all"][0] = D("6.01")
    with pytest.raises(ValueError, match="租赁"):
        claims(a, cols, 0)


def test_fy_dedupe_cut_and_empty_field():
    when = "2026-12-27T02:46:00+08:00"

    def record(year, day, first=when, eps=1):
        return dict(
            first_seen_at=first,
            currency="CNY",
            unit="万元/万元/元每股",
            raw=dict(
                org_name="甲",
                quarter=year + "Q4",
                create_time="",
                report_date=day,
                np=3,
                op_rt=5,
                eps=eps,
            ),
        )

    rows = [
        record("2026", "20261201"),
        record("2026", "20261202", eps=None),
        record("2027", "20261201"),
        record("2028", "20261201", "2026-12-27T02:46:01+08:00"),
    ]
    f, _ = revisions(rows, "2026-12-25", datetime.fromisoformat(when))
    assert f["2026"]["full"] == [] and f["2026"]["np"]["n"] == 1
    assert f["2027"]["full"] == ["甲"] and f["2027"]["op_rt"]["median"] == 50000
    assert not f["2028"]["records"]


def test_no_recompute_when_done_and_other_version(tmp_path):
    hand = tmp_path / "intake.json"
    atomic_json(hand, dict(parent=str(tmp_path / "p" / "v" / "study")))
    dest = tmp_path / "out/study"
    atomic_json(dest / "published.json", dict(published_at="T"))
    atomic_json(
        dest / "request.json",
        dict(
            version=study.VERSION,
            parent=str(tmp_path / "p" / "v" / "study"),
            intake=str(hand),
        ),
    )
    assert study.batch(dest, hand) == dict(reused=True, published_at="T")
    atomic_json(hand, dict(parent=str(tmp_path / "p/v/another")))
    with pytest.raises(ValueError, match="不同版本"):
        study.batch(dest, hand)


def test_interrupted_resume_no_completed_job(tmp_path, monkeypatch):
    from mt1 import value_outlook as engine

    atomic_json(tmp_path / "results/A.json", dict(code="A"))
    assert engine.pending(tmp_path, ["A", "B"]) == ["B"]
    monkeypatch.setattr(engine, "probe", lambda h: pytest.fail(h))
    engine.compute(tmp_path, ["A"])


def test_unchanged_rotation_and_no_fake_rank():
    old = {
        c: dict(
            code=c,
            rankable=i == 0,
            score=[1] if not i else None,
            queue_position=i + 1,
            rotation_position=i + 1,
            included=i == 0,
            rank=1 if not i else None,
            bucket="未覆盖机会" if i else "可比较",
        )
        for i, c in enumerate("abc")
    }
    rows = [dict(v) for v in old.values()]
    formal = dict(order=list("abc"), budget=1)
    assert not compare_sets(rows, old, formal, list("abc"), {})
    rows[1].update(included=True, score=[2], rankable=True, bucket="可比较")
    result = compare_sets(
        rows, old, formal, list("abc"), dict(a=dict(tests={}), b=dict(tests={}))
    )
    changes = result["450"]["control"]["v28r2"]["rows"]
    assert all(row["delta"] is None for row in changes if row["code"] != "a")
    assert rows[2]["rank"] is None and rows[2]["rotation_position"] == 3
    assert split_uncovered(rows, ["c"])["population"] == 1


def test_clock_version():
    p = dict(
        epoch="epoch",
        day="2026-12-25",
        codes=["a"],
        published_at="2026-12-27T05:00:01+08:00",
        items={"a": dict(version=study.VERSION)},
    )
    assert visible(p, p["epoch"], p["day"], "a", "2026-12-27T05:00:00+08:00") is None
    assert visible(p, p["epoch"], p["day"], "a", p["published_at"]) == p["items"]["a"]
    assert visible(p, "old", p["day"], "a", p["published_at"]) is None


def test_ledger_keeps_legacy_other_out_of_operating_and_preserves_blanks():
    from mt1.value_recheck_ledger import status

    split = {"期初": {"unknown": 1}, "期末": {"unknown": 0}}
    assert "仅原稿" in status("opening.ap_operating", {"value": 123}, split)
    assert "下限" in status("opening.ap_project", {"value": 0}, split)
    assert status("ap_project", {"value": 0}, split) == "原件取数"
    assert "未赋值" in status("treasury_share", {"value": None}, split)
    assert "未报零" in status(
        "bond_payable", {"value": None, "excluded": "勾稽"}, split
    )
    assert status("rou_net", {"value": 0, "derived": True}, split) == "勾稽解出"
