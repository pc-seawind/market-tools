import pytest

from mt1.value_growth import CASES, T, point, reverse, scenario
from mt1.value_growth_pool import audit


@pytest.mark.parametrize("code,actual,anchor,shares,price", [
    ("688195.SH", (743685658.76, 96104230.88), 314292917.9, 129350000*1.4, 88.6),
    ("600132.SH", (12389910055.64, 1119260845.54), 1663118354.34, 483971198, 42.44),
])
def test_closure(code, actual, anchor, shares, price):
    lines, multiples, cases = CASES[code]
    assert T == 1102/365
    assert actual[1] == pytest.approx(lines[2]-lines[3]-lines[4])
    if code == "688195.SH":
        assert shares == pytest.approx(181090000)
        assert round(actual[1]/shares, 2) == .53
    for args in cases:
        s = scenario(actual, anchor, shares, price, lines, multiples, args)
        path = s["path"]
        assert path[0]["profit"] == actual[1]+s["q4_profit"]
        assert [r["year"] for r in path] == [2026, 2027, 2028, 2029]
        for i, row in enumerate(path[1:]):
            assert row["sales"] == pytest.approx(path[i]["sales"]*(1+args[2][i]/100)*(1+args[3][i]/100))
            assert row["shares"] == pytest.approx(shares*(1+args[-1]/100)**(i+1))
            assert row["eps"]*row["shares"] == pytest.approx(row["sales"]*row["margin"])
        for r in s["grid"]:
            factor = (1+r["rate"])**T
            assert r["pv"]*factor == pytest.approx(path[-1]["eps"]*r["pe"])
            for i, need in enumerate(r["required"], 1):
                assert need["profit"] == pytest.approx(path[0]["profit"]*(1+r["profit_cagr"])**i)
                assert need["sales"]*path[i]["margin"] == pytest.approx(need["profit"])
                assert path[i]["sales"]*need["margin"] == pytest.approx(need["profit"])
            assert need["eps"]*r["pe"]/factor == pytest.approx(price)


def test_loss():
    grid = reverse([point(y, 10, -1, 2) for y in range(2026, 2030)], 10, 20, .12)
    assert grid["pv"] is grid["profit_cagr"] is grid["required"][-1]["sales"] is None
    assert grid["required"][-1]["profit"] > 0


def test_period_and_vintage():
    r = dict(org_name=" a ", report_date="20261223", create_time=None,
             seen="2026-12-24T00:00:00+08:00", quarter="2027Q4", eps=1, op_rt=None, np=None)
    rows = [r, dict(r, org_name="a"), dict(r, org_name="  "), dict(r, org_name=None),
            dict(r, quarter="2029Q3"), dict(r, quarter="2028Q4", eps=-1),
            dict(r, quarter="2029Q4", seen="2026-12-25T16:48:00+08:00"),
            dict(r, quarter="2029Q4", create_time="2026-12-26 00:00:00"),
            dict(r, quarter="2029Q4", report_date="20261226")]
    out = audit(10, rows)
    assert out["2027"]["positive_eps"] == 1
    assert not out["2028"]["pe"] and not out["2029"]["eps"]
    assert not out["same_org_pe"] and not audit(None, rows)["2027"]["pe"]
    assert not audit(10, [])["2027"]["orgs"]


def test_later_restatement_not_backfilled():
    from mt1.value_growth import reported
    r = dict(end_date="20260930", ann_date="20261024", f_ann_date="20261024",
             revenue=100, n_income_attr_p=10)
    assert reported([r, dict(r, f_ann_date="20261226", revenue=110)], "20260930") == (100, 10)
    with pytest.raises(ValueError):
        reported([r], "20261231")


@pytest.mark.parametrize("cached", [None, {"income_seen": "2026-12-26T13:23:53+08:00",
                                         "quote_seen": "2026-12-26T13:23:51+08:00",
                                         "cases": {"基": {}}}])
@pytest.mark.parametrize("source", ["income", "quote", "1225531148.pdf", "1225619065.pdf"])
@pytest.mark.parametrize("stamp", [None, "", "2026-12-26T13:00:00", "2026-12-27T00:00:00+08:00"])
def test_growth_vintage(tmp_path, monkeypatch, cached, source, stamp):
    from datetime import datetime
    from mt1 import value_growth as growth
    from mt1.data import atomic_json
    code = "688195.SH"
    raw = tmp_path / "value-f559/r2/raw"
    for label, file in [('income', 'income'), ('quote', 'daily_basic')]:
        atomic_json(raw/f"{file}-{code}.json",
                    dict(fetched_at=stamp if source == label else "2026-12-26T13:24:00+08:00"))
    if source.endswith(".pdf"):
        monkeypatch.setitem(growth.PDF[code], source, (growth.PDF[code][source][0], stamp))
    data = growth.sample(tmp_path, code, at=datetime.fromisoformat("2026-12-26T13:40:00+08:00"),
                         cached=cached)
    assert data["gaps"][0].startswith(source)
    assert "cases" not in data and "price" not in data


def test_growth_company_reader(tmp_path):
    from datetime import datetime
    from pathlib import Path
    from mt1.data import atomic_json
    from mt1.research_work import read
    from mt1.value_relative_report import report
    from mt1.value_growth_pool import CUT
    source = tmp_path / "value-v2/forward/epoch/2026-12-25"
    work = tmp_path / "value-f559"
    atomic_json(source/"receipt.json", dict(registered=dict(scope_epoch="epoch", price_asof="20261225")))
    atomic_json(source/"evidence.json", {})
    finding = dict(routes={}, risk=dict(status="unknown", reasons=[]), questions=[],
                   valuation=dict(basis="原模型"))
    atomic_json(source/"value_v2_shadow.json", dict(findings={"600132.SH": finding}))
    cached = read(Path(__file__).parents[1]/"docs/value-growth-sample.json")
    atomic_json(tmp_path/"value-6e4c/sample.json", cached)
    old = []
    for c, data in cached.items():
        raw = work/"r2/raw"
        folder = raw if c == "688195.SH" else tmp_path/"value-v2/evidence/raw/2026-12-14"
        atomic_json(folder/f"income-{c}.json", dict(fetched_at=data["income_seen"]))
        atomic_json(raw/f"daily_basic-{c}.json", dict(fetched_at=data["quote_seen"]))
        old.append(dict(code=c, relative_frozen=dict(v2="hit", relative=None, gaps=["缺锚"]),
                        post_freeze_shares=dict(seen=data["quote_seen"])))
    atomic_json(work/"r2/consumer/company-packs.json", old)
    before = {p: p.read_bytes() for p in source.iterdir()}
    for at, n in [(CUT, 0), (datetime.fromisoformat("2026-12-26T13:40:00+08:00"), 36)]:
        dest = work/str(n)
        report(source, work, dest, growth_at=at)
        packs = read(dest/"company-packs.json")
        assert len(packs) == 2 and packs[0]["valuation_model"] == finding["valuation"]
        assert packs[1]["selection"]["status"] == "outside"
        text = (dest/"company-report.md").read_text()
        assert ("盈利CAGR" in text) == bool(n)
        for p in packs:
            assert ("post_freeze_shares" in p) == bool(n)
            assert read(dest/"receipt.json")["cases"][p["code"]]["cells"] == n
            if n:
                assert p["growth_research"]["cases"] == cached[p["code"]]["cases"]
            else:
                assert "cases" not in p["growth_research"]
    assert before == {p: p.read_bytes() for p in source.iterdir()}
