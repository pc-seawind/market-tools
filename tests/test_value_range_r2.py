"""V2.10 R2 离线回归：只辨语义列、分支与增量边界。"""


import pytest

from mt1.data import atomic_json
from mt1.value_range_inputs import index_limit, segment_fields
from mt1.value_range_matrix import cash_stress, settlement
from mt1.value_range_r2 import VERSION, batch, revise_cash


def fields(line, *headers):
    return segment_fields(dict(evidence=line), [dict(evidence=t) for t in headers])


def test_header_units_split_across_lines():
    column = " " * 30
    assert fields(
        "机械    1,234.00  780.00  36.79   -2.40  12.55",
        column + "营业收入          营业成本",
        "项目   营业收入   营业成本   毛利率" + " " * 8 + "比上年同          比上年同",
        column + "期增减           期增减",
        column + " （%）           （%）",
    ) == dict(sales=1234, cost=780, yoy_pct=-2.4)


def test_inline_percent_and_growth_order():
    assert (
        fields(
            "制造 100.00 60.00 40.00% 2.12% 0.00%",
            "项目 营业收入 营业成本 毛利率 营业成本比上年同期增减 营业收入比上年同期增减",
        )["yoy_pct"]
        == 0
    )
    assert fields(
        "产品 100.00 60.00% 110.00 80.00% -9.09%",
        "金额 占营业收入比重 金额 占营业收入比重 同比增减",
    ) == dict(sales=100, yoy_pct=-9.09)


@pytest.mark.parametrize(
    "text,header",
    [
        ("制造 100.00 60.00", "项目 营业收入 营业成本"),
        ("制造 100.00 60.00 120.00 62.00", "项目 营业收入 营业成本 营业收入 营业成本"),
        (
            "制造 100.00 60.00 40.00% 4.00%",
            "营业收入 营业成本 毛利率 营业成本比上年同期增减",
        ),
        (
            "制造 100.00 60.00 40.00% 4.00",
            "营业收入 营业成本 毛利率 营业收入比上年同期增减",
        ),
    ],
)
def test_no_sales_growth(text, header):
    assert fields(text, header) == dict(sales=100, cost=60)


def test_cp_stress_is_branch_specific_no_double_count():
    b = dict(debt=150, balance=120, reserve=20, elapsed=0, nonop=5, nci=2, shares=10)
    paths = settlement(
        b, dict(cp=71, cp_interest=1, cp_q4=2, notice=dict(total_due=73)), 0.2, 0.9
    )
    assert paths[0]["adjustment"] == pytest.approx(paths[1]["adjustment"])
    base = dict(value=20)
    grid = dict(valid=108, missing=0)
    row = dict(
        price=15,
        paths=paths[::-1],
        grid=grid,
        tests={"基档": base, "不认剩余现等": dict(value=10)},
    )
    revise_cash(dict(values=dict(one=row)))
    t = row["tests"]
    assert t["基档"] == base and row["grid"] == grid and "不认剩余现等" not in t
    a, b = (t["不认剩余现等·假设" + k] for k in ("未付", "已付"))
    assert b["value"] - a["value"] == pytest.approx(7.3)
    assert (
        not a["covers"]
        and b["covers"]
        and b["safety"] == pytest.approx(1 - 15 / b["value"])
    )
    assert list(cash_stress(15, 20, [dict(shares=5, surplus=9)])) == ["不认剩余现等"]


def test_index_keeps_clock_and_unread_page(tmp_path):
    path = tmp_path / "index.json"
    atomic_json(
        path,
        dict(
            request=dict(
                url="local",
                params=dict(seDate="起~止", pageNum=1, pageSize=30),
                received_at="取回时间",
            ),
            response=dict(totalAnnouncement=32, announcements=[{}] * 30, hasMore=True),
        ),
    )
    limit = index_limit(dict(index=str(path), code="A"), "研究截止")
    assert (limit["seen"], limit["remaining"]) == (30, 2)
    assert all(
        x in limit["text"]
        for x in ("30/32", "余 2 条未核", "第 2 页", "取回时间", "研究截止", "未穷尽")
    )


def test_parent_not_overwritten_and_published_reused(tmp_path):
    source = tmp_path / "old"
    new = tmp_path / "new"
    with pytest.raises(ValueError):
        batch(source, source / "v2")
    atomic_json(
        new / "manifest.json", dict(version=VERSION, parent=str(source.resolve()))
    )
    atomic_json(new / "published.json", dict(published_at="第一次"))
    assert batch(source, new) == dict(published_at="第一次")
    with pytest.raises(ValueError):
        batch(tmp_path / "different", new)
