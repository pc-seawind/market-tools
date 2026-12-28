"""离线研究复算，不进入模型与续接。"""

import os
from decimal import Decimal as D
from pathlib import Path
from statistics import median
from datetime import datetime, timedelta
import pytest
from mt1.research_work import read
from mt1.value_v213 import table
from mt1.value_v217 import lease_lines, run, VERSION
from mt1.value_v217_reader import duration, publish, LINES
from mt1.value_v217_worker import normal, finance, tail


def test_empty_and_zero():
    z = dict(value=0, unit="元")
    f = dict(
        h1=dict(cfo=z, capex=z),
        m9=dict(cfo=dict(z, value=-1), capex=None),
        leases={},
        info=dict(bridge="同口径倒挤"),
    )
    a = finance(f)["row"]
    assert a["q3_cfo"] == "-1" and a["q3_after"] is None
    assert finance(dict(f, info=dict(bridge="追溯")))["row"]["q3_cfo"] is None
    assert normal({}, 3)["reason"]


def test_leases():
    s = "支付的其他与筹资活动有关的现金\n支付租金 123.20 44.11\n与租赁相关的总现金流出 243.80 133.14"
    assert lease_lines(s)["financing"]["value"] == "123.20"
    assert not lease_lines(s + "\f" + s)
    assert "financing" not in lease_lines("支付租金 123.20 44.11")


def test_finite():
    assert duration(0.05, 90, 90) is None
    assert duration(0.05, -1, 90) == 0
    assert duration(0.05, 50, 100) == 15
    assert tail(dict(wacc=0.02, g=0.02, roic=0.09), {}, 1, 10, 0)["reason"]
    assert tail(dict(wacc=0.04, g=0.02, roic=0.02), {}, 1, 10, 0)["reason"]


@pytest.fixture(scope="module")
def v():
    if "MT217_RESULT" not in os.environ:
        pytest.skip("显式指定隔离目录")
    return Path(os.environ["MT217_RESULT"])


def test_cash(v):
    f = table(v / "annex/cash-review.csv")
    assert len(f) == len({r["code"] for r in f}) == 112
    assert sum(bool(x["q3_after"]) for x in f) == 105
    assert {x["code"] for x in f if x["flag"].startswith("累计")} == {
        "603210.SH",
        "603607.SH",
    }
    for r in f:
        if r["q3_after"]:
            assert D(r["q3_after"]) == D(r["m9_cfo"]) - D(r["m9_capex"]) - D(
                r["h1_cfo"]
            ) + D(r["h1_capex"])
        doc = Path(r["h1"]).stem
        if doc in LINES:
            for k, (page, line, amount) in LINES[doc].items():
                src = read(
                    v.parent / "value-82e7/finance/inputs" / f"{r['code']}.json"
                )["facts"]["texts"][doc]
                assert amount in src.split("\f")[page - 1].splitlines()[line - 1]
    assert D("602404058.90") - D("493349997.88") - D("79568852.23") == D("29485208.79")
    assert D("61160739.68") - D("47474874.41") == D("13685865.27")


def test_assets(v):
    rows = table(v / "annex/asset-review.csv")
    assert len(rows) == 64
    for r in rows:
        tc = r["code"] == "000419.SZ"
        n = D(543582655 if tc else 1516736158)
        credit = D("930091011.3962513") if tc and r["recognized"] == "False" else 0
        requirement = (
            D(r["required_before"])
            + n * (D(r["close"]) - D(r["previous_price"]))
            + D(r["paid"])
            + credit
        )
        assert abs(requirement - D(r["need"])) < D(".00001")
        if tc:
            gross = D("10.26") * 123321299
            net = gross - D(".25") * (gross - D("231541202.80"))
            if "合同" in r["branch"]:
                net += D("136522020")
            else:
                net += (D("471458000") - D("215197800")) * 76 / 177
        else:
            net = D("397534439.24")
            if "成本" in r["branch"]:
                net += D("789525000") + (D("675000000") - D("789525000")) * D(".9891")
            elif "账面" in r["branch"]:
                net += D("789525000")
            else:
                net += D("365390000")
        assert abs(net - D(r["net"])) < D(".01")
        assert abs(net - requirement - D(r["headroom"])) < D(".01")


def test_norm(v):
    rows = table(v / "annex/runway.csv")
    assert (
        len(rows)
        == len({(z["profile"], z["slot"], z["stress"], z["years"]) for z in rows})
        == 960
    )
    assert sum(bool(r["value"]) for r in rows) == 748
    src = v.parent / "value-82e7/cycle/inputs"
    prior = {
        (x["key"], x["slot"]): x
        for x in table(v.parent / "value-82e7-r2/annex/windows.csv")
    }
    for r in rows:
        if not r["value"]:
            assert r["reason"] and not r["covers"]
            continue
        assert float(r["old"]) == float(prior[r["profile"], r["slot"]][r["stress"]])
        if r["reverse"]:
            assert float(r["reverse"]) == pytest.approx(float(r["price"]), abs=1e-9)
        if r["profile"] not in ("000419.SZ", "300832.SZ", "600309.SH-mix-0"):
            continue
        f = read(src / (r["profile"] + ".json"))["facts"]
        ref = next(x for x in f["cases"] if x["slot"] == r["slot"])
        t = ref["tests"][r["stress"]]
        last = ref["base"]["flows"][-1]
        w, g, rho = t["wacc"], t["g"], t["roic"]
        gm = [
            f["periods"][str(y) + "1231"]["grossprofit_margin"]
            for y in range(2026 - int(r["years"]), 2026)
        ]
        change = (median(gm) - gm[-1]) / 100 * last["sales"] * (1 - last["tax"])
        df = (1 + w) ** (-last["days"] / 365)
        annual = (change + t["last"]) * (1 - g / rho)
        tv = annual * (1 + g) / (w - g) * df
        equity = t["equity"] - t["terminal_pv"] + change * (1 - g / rho) * df + tv
        assert equity / f["shares"] == pytest.approx(float(r["value"]), abs=1e-9)
        flat = (change + t["last"]) * df / w
        assert float(r["flat_pv"]) == pytest.approx(flat)
        need = float(r["required_tail"])
        if r["years_required"]:
            n = int(r["years_required"])
            assert (
                flat * (1 - (1 + w) ** (1 - n)) < need <= flat * (1 - (1 + w) ** (-n))
            )
        else:
            assert need >= flat


def test_original(v):
    parent = read(v.parent / "value-82e7-r2/forward/reader/published.json")
    child = read(v / "forward/reader/published.json")
    assert parent["observation_start"] == child["observation_start"]
    assert parent["summary"]["after"] == child["summary"]["after"]
    assert len(child["observation"]["items"]) == 450
    n = 0
    for c, z in child["observation"]["items"].items():
        original = parent["observation"]["items"][c]
        assert original["source"] == z["source"]
        assert original["progress"]["targets"] == z["progress"]["targets"]
        n += len(z["progress"]["targets"])
        assert all(
            h["net_return"] is None
            for h in z["progress"]["market"]["horizons"].values()
        )
    assert n == 1702
    assert child["observation"]["summary"]["anchors"] == 449
    assert not child["observation"]["items"]["000826.SZ"]["progress"]["market"][
        "anchor_date"
    ]
    assert run(v, None, None) == read(v / "receipt.json")
    assert publish(v, "next")["published_at"] == child["published_at"]


def test_readers(v, tmp_path):
    from mt1.action_integration import value_material

    view = read(v / "published.json")
    at = (
        datetime.fromisoformat(view["published_at"]) - timedelta(microseconds=1)
    ).isoformat()
    summary = value_material(
        tmp_path, note_at=view["note_at"], outlook=view, research_at=at
    )
    assert not {
        "capital",
        "recheck",
        "observation",
        "condition",
        "outlook",
    }.intersection(summary["financial_audit"])
    for stage in ["first", "next"]:
        p = v / ("replay-" + stage)
        assert read(p / "receipt.json")["not_published"]
        assert all(
            "observation_research" not in x
            for x in read(p / "company-packs-frozen.json")
        )
        items = read(p / "company-packs.json")
        assert len(items) == 15
        for row in items:
            assert row["observation_research"]["version"] == VERSION
            assert (
                row["observation_research"]["published_at"]
                == read(v / "forward/requests" / (stage + ".json"))["published_at"]
            )
        for name in ["original-report.md", "value-tracking.md"]:
            body = (p / name).read_text()
            for text in [
                "449/450",
                "12/28只换",
                "累计购建回落",
                "三年日联合，末段",
                "首个不复权",
            ]:
                assert text in body
