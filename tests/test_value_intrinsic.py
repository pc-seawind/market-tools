"""独立复核：手算输入用百万元，日期差及桥接不调用模型辅助函数。"""

import json
from datetime import datetime
from pathlib import Path

import pytest
from pytest import approx

from mt1 import value_intrinsic as m
from mt1.value_intrinsic_data import B, T
from mt1.value_growth_pool import CUT

AT = datetime.fromisoformat("2026-12-26T17:41:00+08:00")
CACHE = json.loads(
    (Path(__file__).parents[1] / "docs/value-growth-sample.json").read_text()
)


def result(code, at=AT):
    data = CACHE[code]
    pack = dict(
        code=code,
        growth_research=dict(data, gaps=[], seen={"quote": data["quote_seen"]}),
    )
    return m.build(
        pack,
        at,
        dict(seen=data["quote_seen"], shares=data["cases"]["基"]["path"][0]["shares"]),
    )


def test_expansion():
    a = result(T)
    # 中报工程设备扣除后核心WC增加94.41350101
    op = 67.17103510 + 4.61077911 - 0.34887335 - 2.38618265 - 0.93649390 - 0.07724006
    cf = (
        op * (1 - 4.54663943 / 66.41344101)
        + 73.18045627
        - 418.59147196
        - 25.51293781
        - 94.41350101
    )
    assert a["half"]["fcff"] / 1e6 == approx(cf)
    f = a["cases"]["基"]["scenarios"][1]
    assert f["stub"] == approx(f["q4"]["fcff"] * 6 / 92)
    assert f["rows"][0]["dps_cap"] == 0
    assert f["bridge"]["excluded"] == approx(7307415.72)
    assert f["bridge"]["funding"] == approx(5895756.19)
    debt = 76.65026473 + 351.27454241 + 99.09004222 + 92.73056484 + 40.26718691
    wd = debt / (debt + 88.60 * 181.09 + 69.54092203)
    w = 0.066897 * (1 - wd) + 0.019553 * (1 - 20.64314469 / 145.19980869) * wd
    v = f["grid"][1]
    assert v["wacc"] == approx(w)
    tv = 383.113635 * 1.015497 * (1 - 0.015497 / 0.10944276052) / (w - 0.015497)
    ev = (
        -6.596005 / (1 + w) ** (6 / 365)
        - 273.800328 / (1 + w) ** (371 / 365)
        - 194.796383 / (1 + w) ** (737 / 365)
        - 65.630321 / (1 + w) ** (1102 / 365)
        + 126.392648 / (1 + w) ** (1467 / 365)
        + (328.865076 + tv) / (1 + w) ** (1832 / 365)
    )
    assert v["ev"] / 1e6 == approx(ev)
    assert v["terminal_weight"] > 1
    assert v["per_share"] == approx(
        (ev + 100.26728501 - debt - 5.89575619 - 69.54092203) / 180.9883
    )
    assert v["registered"] == approx(v["equity"] / 181090000)
    stress = a["cases"]["熊"]["scenarios"][1]
    assert stress["bridge"]["end_shares"] == approx(181090000 * 1.02**3 - 101700)
    assert stress["grid"][1]["per_share"] < stress["grid"][1]["undiluted"]
    assert a["cases"]["基"]["scenarios"][0]["grid"][2]["per_share"] == approx(15.565323)


def test_beer():
    a = result(B)
    op = (
        2087.9672992
        + 2.20973873
        - 8.81072468
        - 32.69976117
        - 37.27413974
        - 0.06886645
        + 0.40125984
    )
    assert a["half"]["fcff"] / 1e6 == approx(
        op * (1 - 499.75913947 / 2085.98901674)
        + 317.68309474
        - 217.46527222
        - 33.56038427
        + 687.50219887
    )
    f = a["cases"]["基"]["scenarios"][1]
    v = f["grid"][1]
    debt = 44.54417925 + 75.70441658
    wd = debt / (debt + 42.44 * 483.971198 + 2102.17458838)
    w = (
        0.066897 * (1 - wd)
        + (3.23288706 * 4 / 3 / debt) * (1 - 700.03113169 / 2930.33165867) * wd
    )
    assert v["wacc"] == approx(w)
    tv = 2526.94564 * 1.015497 * (1 - 0.015497 / 0.554678606) / (w - 0.015497)
    ev = sum(
        x / (1 + w) ** (d / 365)
        for x, d in zip(
            [
                -52.65351,
                2331.687744,
                2374.139558,
                2399.079153,
                2430.320068,
                2456.34606 + tv,
            ],
            [6, 371, 737, 1102, 1467, 1832],
        )
    )
    assert v["ev"] / 1e6 == approx(ev)
    excess = 2887.20487745 - 755.46701583 - 1.30 * 483.971198 - 1010.19916896
    assert f["bridge"]["surplus"] / 1e6 == approx(excess)
    equity = (
        ev + excess + 500.05012521 + 123.32542929 + 13.61546362 - debt - 2102.17458838
    )
    assert v["per_share"] == approx(equity / 483.971198)
    assert v["profit_split"] == approx(47.793, abs=0.001)
    assert v["no_surplus"] == approx((equity - excess) / 483.971198)


@pytest.mark.parametrize(
    "i,j,k,g,dps",
    [
        (
            1,
            1,
            0.066897,
            0.015497,
            [
                2.41438931,
                2.45840876,
                2.48426931,
                2.51666388,
                2.54365095,
                2.72123928127 * 1.015497 * (1 - 0.015497 / 0.066897),
            ],
        ),
        (0, 2, 0.075997, 0, [2.41438931, 2.45840876, 2.48426931, 2.50, 2.50, 2.50]),
    ],
)
def test_two_dividend_timelines(i, j, k, g, dps):
    f = result(B)["cases"]["基"]["scenarios"][i]
    dates = [175, 541, 906, 1271, 1636, 2002]
    vals = [
        d * (0.48 / (1 + k) ** (t / 365) + 0.52 / (1 + k) ** ((t + 183) / 365))
        for t, d in zip(dates, dps)
    ]
    assert f["grid"][j]["ddm"]["pv"] == approx(
        sum(vals[:5]) + vals[5] / (1 - (1 + g) / (1 + k))
    )
    assert m.dividend(f["rows"], 483971198, k, g, 0.55, [0, 0])["pv"] == 0


@pytest.mark.parametrize(
    "rate,g,r",
    [
        (0.02, 0.02, 0.1),
        (0.01, 0.03, 0.1),
        (0.1, 0.04, 0.04),
        (0.1, 0.02, float("nan")),
    ],
)
def test_invalid(rate, g, r):
    with pytest.raises(ValueError):
        m.perpetuity(100, rate, g, r)


@pytest.mark.parametrize(
    "stamp", [None, "", "2026-12-26T17:20:00", "2026-12-27T00:00:00+08:00"]
)
def test_clocks(monkeypatch, stamp):
    monkeypatch.setitem(m.SEEN, "rates.html", stamp)
    for c in (B, T):
        assert "cases" not in result(c, CUT)
        assert "cases" not in result(c)


def test_original_reader(tmp_path):
    from mt1.data import atomic_json
    from mt1.value_relative_report import report
    from mt1.value_intrinsic_pool import audit

    source = tmp_path / "value-v2/forward/test/2026-12-25"
    work = tmp_path / "value-f559"
    atomic_json(
        source / "receipt.json",
        dict(registered=dict(scope_epoch="test", price_asof="20261225")),
    )
    atomic_json(source / "evidence.json", {})
    finding = dict(
        routes={},
        risk=dict(status="unknown", reasons=[]),
        questions=[],
        valuation=dict(basis="旧模型"),
    )
    atomic_json(source / "value_v2_shadow.json", dict(findings={B: finding}))
    atomic_json(tmp_path / "value-6e4c/sample.json", CACHE)
    atomic_json(
        tmp_path / "value-6c35/pool.json", {B: audit(dict(capex=0, dv_ttm=0), True)}
    )
    raw = work / "r2/raw"
    prior = []
    for code, data in CACHE.items():
        folder = raw if code == T else tmp_path / "value-v2/evidence/raw/2026-12-14"
        atomic_json(
            folder / f"income-{code}.json", dict(fetched_at=data["income_seen"])
        )
        atomic_json(
            raw / f"daily_basic-{code}.json", dict(fetched_at=data["quote_seen"])
        )
        prior.append(
            dict(
                code=code,
                relative_frozen=dict(v2="hit", relative=None, gaps=[]),
                post_freeze_shares=dict(
                    seen=data["quote_seen"],
                    shares=data["cases"]["基"]["path"][0]["shares"],
                ),
            )
        )
    atomic_json(work / "r2/consumer/company-packs.json", prior)
    before = {p: p.read_bytes() for p in source.iterdir()}
    for at, n in [(CUT, 0), (AT, 27)]:
        dest = work / str(n)
        report(source, work, dest, intrinsic_at=at)
        text = (dest / "company-report.md").read_text()
        receipt = json.loads((dest / "receipt.json").read_text())
        assert receipt["pool"]["capex"] == 1 and receipt["pool"]["fcff_inputs"] == 0
        assert ("40.808" in text) == bool(n)
        assert ("22.879" in text) == bool(n)
        assert ("V2.3 不可计算" in text) == (not n)
        packs = json.loads((dest / "company-packs.json").read_text())
        assert packs[0]["valuation_model"] == finding["valuation"]
        assert packs[1]["selection"]["status"] == "outside"
        for pack in packs:
            c = pack["code"]
            assert receipt["intrinsic"][c]["cells"] == n
            if n:
                assert pack["growth_research"]["cases"] == CACHE[c]["cases"]
                assert pack["intrinsic_research"]["cases"] == result(c)["cases"]
            else:
                assert "raw" not in pack["intrinsic_research"]
                assert "cases" not in pack["intrinsic_research"]
    assert before == {p: p.read_bytes() for p in source.iterdir()}


def test_binding_and_break_even_equity_return():
    f = result(B)["cases"]["基"]["scenarios"][1]
    d = f["grid"][1]["ddm"]
    assert d["roe_binding"]
    assert d["required_roe"] == approx(0.015497 / (1 - 2.54365094675 / 2.72123928127))
    assert d["next_dps"] == approx(2.123253521)
    assert d["pv"] == approx(40.808, abs=0.001)
    high = m.dividend(f["rows"], 483971198, 0.066897, 0.015497, 0.25, [1.2, 1.3])
    assert not high["roe_binding"]
    assert high["next_dps"] == approx(2.58306991)
    assert high["pv"] == approx(47.38810535)
    assert all(x["ddm"]["next_dps"] == d["next_dps"] for x in f["grid"])


def test_equity_cash_and_zero_growth():
    rows = [dict(year=2031, profit=10, parent_cash=5, dps_cap=10)]
    flat = m.dividend(rows, 1, 0.07, 0, 0, [2, 4])
    assert flat["retention"] == flat["required_roe"] == 0
    assert flat["earning_cap"] == 10 and flat["next_dps"] == 5
    assert not flat["roe_binding"]
    rows[0]["parent_cash"] = 10
    full = m.dividend(rows, 1, 0.07, 0.02, 0.10, [5, 5])
    assert full["required_roe"] is None
    assert full["next_dps"] == approx(8.16)


@pytest.mark.parametrize("roe", [0.02, 0.01, 0])
def test_growth_exhausts_equity_return(roe):
    with pytest.raises(ValueError, match="增量ROE不足"):
        m.dividend(
            [dict(year=2031, profit=1, parent_cash=1, dps_cap=1)],
            1,
            0.07,
            0.02,
            roe,
            [1, 1],
        )
