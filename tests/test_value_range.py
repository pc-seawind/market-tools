"""新增研究边界的离线合成样本。"""

from datetime import date, datetime
from decimal import Decimal
import pytest
from mt1.data import atomic_json
from mt1.value_outlook_report import visible_layers
from mt1.value_panel_inputs import revisions
from mt1.value_range import batch
from mt1.value_range_cost import estimate
from mt1.value_range_debt import OWNER, obligations, terms, coupon
from mt1.value_range_inputs import group_corners, stock_change
from mt1.value_range_matrix import settlement, envelope
from mt1.value_range_tables import parse_rows, nature
from mt1.value_range_report import classification
from mt1.value_range_roll import detail, gross
from mt1.value_recheck_evidence import endpoints
from mt1.value_recheck_tables import ap_split


def test_split():
    rows = parse_rows(
        {
            "4": "应付账款列示\n单位：元\n项目 期末余额 期初余额\n货款 12.00 3.00",
            "5": "2026年半年度报告\n工程及费用 3.00 4.00\n其他 2.00 2.00\n合计 17.00 9.00\n其他应付款 1.00 2.00",
        },
        4,
    )
    p = ap_split(rows, [17, 9], [])
    assert p["期初"]["unknown"] == 6 and p["期末"]["unknown"] == 5
    assert len(list(endpoints(p, [0, 15]))) == 8
    assert group_corners(
        [dict(end_project=e, lease=l1) for _, e, l1 in endpoints(p, [0, 15])]
    ) == [[0, 4], [1, 5], [2, 6], [3, 7]]
    with pytest.raises(ValueError):
        ap_split(rows, [9, 17], [])


@pytest.mark.parametrize(
    "name",
    ["其他", "设备维修款", "工程及设备款", "工程款", "租赁", "1年以内", "材料及其他"],
)
def test_not_long(name):
    assert nature(name, False) not in ("经营", "长期")
    assert nature("工程款", True) == "长期"


def test_explicit_column_residual():
    pages = {"1": "材料款 9.00 5.00\n应付加工费 0.50\n其他 0.00 2.00\n合计 9.50 7.00"}
    loc = [[(1, i)] for i in range(1, 5)]
    rows = detail(pages, loc, [9.50, 7.00])["ap_rows"]
    assert rows[1]["raw"] == ["0.50"] and rows[2]["raw"][0] == "0.00"
    with pytest.raises(ValueError):
        detail({"1": pages["1"].replace("7.00", "7.10")}, loc, [9.5, 7.1])
    with pytest.raises(ValueError):
        parse_rows(
            {"1": "应付账款列示\n单位：元\n项目 期末余额 期初余额\n" + pages["1"]}, 1
        )


def test_lease():
    row = {
        k: dict(raw=v)
        for k, v in zip(
            ("start", "add", "remove", "end"), (["30.00"], [], ["4.00"], ["26.00"])
        )
    }
    assert gross(row)["increase"] == 0
    row["end"]["raw"] = ["27.00"]
    assert "gap" in gross(row)
    row["add"]["raw"] = ["1.00"]
    assert gross(row)["increase"] == 1


@pytest.mark.parametrize(
    "name", ["万华化学集团有限公司", "万华控股", OWNER + "控股股东"]
)
def test_issuer(name):
    with pytest.raises(ValueError):
        list(terms(name + "2026年半年度报告", OWNER))
    assert coupon(
        Decimal("700000000"), Decimal("1.56"), date(2026, 3, 25), date(2026, 10, 1)
    ) == Decimal("5684383.56")


def test_cp():
    book = dict(
        cp=71, long_accrual=2, cp_q4=2, cp_interest=1, notice=dict(total_due=73)
    )
    x = dict(debt=91, money=20, cash=16, nci=1, nonop=2, outside=3)
    limits = {
        k: dict(value=v)
        for k, v in zip(
            ("其他流动负债", "一年内到期的非流动负债", "长期应付款"), (72, 11, 2)
        )
    }
    assert obligations(x, limits, book)["gross"] == [153, 165]
    with pytest.raises(ValueError):
        obligations(x, limits, dict(book, cp=73))
    b = dict(debt=153, balance=100, elapsed=0, reserve=30, nonop=5, nci=2)
    a, z = settlement(b, book, 0.2, 0.9)
    assert a["debt"] - z["debt"] == pytest.approx(73)
    assert a["adjustment"] == pytest.approx(z["adjustment"])
    assert a["funding"] == 0 and z["funding"] > 0
    assert a["adjustment"] == pytest.approx(100 - 30 + 5 - 2 - 153 + (0.3 - 2) * 0.8)


def test_mixed_order():
    values = [
        dict(value=v, covers=v is not None and v > 1) for v in [2, 5, None, -1, 2]
    ]
    assert envelope(values) == dict(
        smallest=-1, largest=5, covers=3, missing=1, valid=4
    )
    assert envelope([dict(covers=None, reason="缺回报")])["smallest"] is None
    assert stock_change(500, 479, 21) and not stock_change(500, 479)
    assert (
        estimate([dict(code="a", reason="亏损"), dict(code="b")], {}, 2, 3, 0.25)[
            "beta"
        ]
        is None
    )


def test_no_promotion():
    r = [dict(code=c, historical=False, bridge=True) for c in "abc"]
    assert list(classification(r, "a", "ab").values()) == [
        "完整基档",
        "每股条件",
        "仅财务",
    ]
    v = dict(
        epoch="s",
        day="d",
        published_at="2026-12-27T00:00:00+08:00",
        codes=[],
        recheck=dict(codes=["b", "c"], items=dict(b=1, c=3)),
        condition=dict(items=dict(b=2)),
    )
    assert visible_layers(v, "s", "d", "b", "2026-12-26T23:59:59+08:00") == {}
    assert visible_layers(v, "s", "d", "b", v["published_at"]) == dict(
        recheck_research=1, condition_research=2
    )
    assert visible_layers(v, "s", "d", "c", v["published_at"]) == dict(
        recheck_research=3
    )


def test_revision():
    def row(d, x):
        return dict(
            raw=dict(
                org_name="A",
                quarter="2026Q4",
                report_date="20261221",
                op_rt=x,
                np=2,
                eps=3,
                create_time="",
            ),
            first_seen_at=f"2026-12-{d}T01:00:00+08:00",
            currency="CNY",
            unit="万元/万元/元每股",
        )

    def median(records):
        return revisions(
            records, "2026-12-25", datetime.fromisoformat("2026-12-25T09:00:00+08:00")
        )[0]["2026"]["op_rt"]["median"]

    assert median([row(23, 2), row(26, 3)]) == 20000
    assert median([row(23, 2), row(23, 4)]) is None


def test_resume(tmp_path):
    dest = tmp_path / "study"
    a = tmp_path / "origin/intake.json"
    v = tmp_path / "v28"
    atomic_json(dest / "request.json", dict(intake=str(a), peers=str(v)))
    atomic_json(dest / "published.json", dict(published_at="done"))
    assert batch(dest, a, v) == dict(published_at="done")
    with pytest.raises(ValueError):
        batch(dest, a, v / "new")
    with pytest.raises(ValueError):
        batch(v / "study", a, v)


def test_maturity_not_payment():
    page = (
        OWNER
        + "2026 年半年度报告\n短融 042680121 2026-03-24 2026-03-25 2026-12-21 700,000,000.00 1.56"
    )
    (row,) = terms(page, OWNER)
    assert row["days"] == 190 and row["calculated_interest"] == 5684383.56
    assert row["settled"] is None


def test_double_column(tmp_path):
    from mt1.value_range_export import positions

    p = tmp_path / "sheet"
    p.write_text("项目 本年 上年\n  现金 123.00 333.00  应付账款  5.00 7.00\n")
    r = dict(
        line="",
        text=str(p),
        page="1",
        evidence="应付账款  5.00 7.00",
        row="应付账款",
        raw="5.00",
    )
    (entry,) = positions([r])
    assert entry["line"] == 2 and "现金" in entry["physical_line"]


def test_no_averaging_after_relever():
    sample = dict(a=0.8, b=1.5, c=1, d=2)
    group = [
        dict(code=c, de=de, tax=0.25, observed=0.02) for c, de in zip("abc", (0, 1, 0))
    ]
    r = estimate(group, sample, 1, 2, 0.25)
    assert r["n"] == 3 and r["asset"] == pytest.approx(1.5 / 1.75)
    assert r["beta"] == pytest.approx(r["asset"] * 1.375)
