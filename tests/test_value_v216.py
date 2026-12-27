"""显式读本验算只用于开发，非在线调用。"""

from datetime import datetime
from decimal import Decimal as D
from pathlib import Path
import os
import pytest
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_v213 import table
from mt1.value_v214_projection import archived
from mt1.value_v216 import TC, ZJ, VERSION
from mt1.value_v216_exit import settlement, after_tax, before_tax, vc_delta
from mt1.value_v216_finance import difference, due_bridge
from mt1.value_v216_cycle import pivot, pool
from mt1.value_v216_cases import reconcile
from mt1.value_v216_forward import publish


def test_party():
    a = settlement(471458, 215197800, 114000000, 177000000, 76000000)
    assert a["unit"] == "1.8877" and a["executable"] is None
    assert a["conditional_residual"] == 256260200
    assert after_tax(D("143465200"), D("115692480"), D(".25")) == 136522020
    assert before_tax(100, 150, D(".25")) == 100
    assert before_tax(175, 100, D(".25")) == 200
    assert vc_delta(789525000, 789525000, D(".0109")) == 0
    assert vc_delta(675000000, 789525000, D(".0109")) == -1248322.5


def test_precision_no_impute():
    assert difference(None, "1") is None and difference(0, "0.01") == "-0.01"
    assert due_bridge([], "", 0)["due_residual"] is None
    a = dict(
        day="20260630",
        lease_payments="1688742.35",
        lease_unrecognized="-68975.48",
        current_lease="366181.54",
        lease_liab="1253585.32",
    )
    assert reconcile("000619.SZ", a) == "0.01"
    assert reconcile("000619.SZ", dict(a, lease_unrecognized=None)) is None
    a.update(lease_liab="1619766.87")
    assert D(reconcile("603966.SH", a)) == 0


def test_cycle():
    assert pool([dict(day="20251231")], 3) is None
    x = dict(wacc=0.01, g=0.01, roic=0.05, last=20, value=1, terminal_pv=5, ev=10)
    last = dict(days=1825, sales=100, tax=0.2)
    assert "不适用" in pivot(x, last, 0, 100, 1)["status"]
    assert "不适用" in pivot(dict(x, roic=0.01, wacc=0.06), last, 0, 100, 1)["status"]
    z = pivot(dict(x, wacc=0.01000001), last, -0.01, 100, 1)
    assert z["status"] == "非正" and z["check"] == 1
    assert pivot(dict(x, wacc=0.06), last, -0.26, 100, 1000)["reverse"] == "无解"
    assert pivot(dict(x, wacc=0.06, last=0), last, 0, 100, 1)["status"] == "稳态非正"


def old_cut(root, codes=None):
    from mt1.action_integration import value_material
    from mt1.action_report import report_sections
    from mt1.value_daily import ROOT
    from mt1.value_financial_report import company_line
    from mt1.value_shadow import company_pack

    view = read(root / "published.json")
    at = view["parent_at"]
    folder = root / "replay-cut"
    folder.mkdir(exist_ok=True)
    s = value_material(folder, note_at=view["note_at"], outlook=view, research_at=at)
    a = s["financial_audit"]
    assert not (
        {"recheck", "outlook", "condition", "capital", "observation"} & a.keys()
    )
    src = ROOT / "forward" / a["scope_epoch"] / a["note_audit"]["asof"]
    ready = read(src / "receipt.json")["registered"]
    status = read(src / "coverage.json")["status"]
    codes = codes or [
        TC,
        ZJ,
        "600309.SH",
        "000680.SZ",
        "000425.SZ",
        "601798.SH",
        "688613.SH",
        "300832.SZ",
        "601928.SH",
        "600916.SH",
        "002241.SZ",
    ]
    lines = []
    for c in codes:
        pack = company_pack(
            ROOT,
            ready,
            dict(code=c, selection=dict(cohort=str(src), status=status[c])),
            research_at=datetime.fromisoformat(at),
            outlook=view,
        )
        assert "financial_facts" in pack and not any(
            k + "_research" in pack
            for k in ["outlook", "capital", "observation", "condition", "recheck"]
        )
        lines.append(company_line(pack))
    empty = folder / "empty.md"
    empty.write_text("")
    body = folder / "companies.md"
    body.write_text("\n".join(lines))
    report = report_sections(empty, empty, body, tracking=s)
    assert view["version"] not in report + (folder / "value-tracking.md").read_text()
    (folder / "original-report.md").write_text(report)
    atomic_json(
        folder / "receipt.json",
        dict(
            at=at,
            projection=view["published_at"],
            companies=codes,
            visible=False,
            not_published=True,
        ),
    )


@pytest.fixture(scope="module")
def root():
    if not os.getenv("MT216_RESULT"):
        pytest.skip("本地显式指定真实读本")
    return Path(os.environ["MT216_RESULT"])


def test_exit_hand(root):
    # 手算独立从四窗原EV、桥与股数重建门槛，不调用本版反解。
    f = root / "annex"
    x = table(f / "exit.csv")
    assert len(x) == 4032
    for c, shares, price in [(TC, 543582655, D("4.49")), (ZJ, 1516736158, D("6.86"))]:
        rows = [r for r in x if r["code"] == c]
        assert len({(r["period"], r["method"]) for r in rows}) == 4
        for row in rows:
            r = D(row["required"])
            debt, nci = (
                ("554779607.90", "354719379.80")
                if c == TC
                else ("3993906484.36", "257033277.93")
            )
            manual = (
                shares * price + D(debt) + D(nci) - D(row["retained"]) - D(row["ev"])
            )
            assert abs(r - manual) < D("0.00001")
            assert abs(
                D(row["value"]) - price - (D(row["net_total"]) - r) / shares
            ) < D("1e-18")
            if (
                row["need_pre_share"]
                and D(row["need_pre_share"]) > 0
                and row["back_headroom"]
            ):
                assert abs(D(row["back_headroom"])) < D("0.0000001")
    assert all(not r["stress"].startswith("专项") for r in x if r["code"] == TC)
    bank = D("10.24") * 123321299
    bank -= (bank - D("231541202.80")) / 4
    assert bank == D("1004992877.02")
    needed = D("1118510831.7823107") - bank
    assert round(needed / 76000000, 6) == D("1.493657")
    pair = [
        r
        for r in x
        if r["code"] == TC and r["line"] == "10" and r["branch"].startswith("银行税后")
    ]
    assert len(pair) == 2
    assert D(pair[0]["headroom"]) < 0 < D(pair[1]["headroom"])
    assert abs(D(pair[0]["headroom"]) - (D(256260200) * 76 / 177 - needed)) < D("1e-8")
    assert D(pair[1]["headroom"]) == D("136522020") - needed
    net = D(827700000) - D(152700000) / 4
    cost = net + (D(675000000) - net) * D(".9891")
    assert D(".15") * (D(".7475") + D(".2416")) == D(".148365")
    assert all(
        D(r["recognized"]) == cost for r in x if r["branch"].startswith("持有成本")
    )
    for r in table(f / "joint.csv"):
        orig = x[int(r["exit_row"]) - 2]
        assert r["code"] == orig["code"]
        if r["reverse"] == "唯一":
            assert abs(float(r["check"]) - float(orig["price"])) < 1e-9


def test_cohort_hand(root):
    f = root / "annex"
    co = table(f / "cohort.csv")
    assert len({v["code"] for v in co}) == 450
    assert all(not v["rank_change"] for v in co)
    assert (
        read(f / "research.json")["after"]
        == read(root.parent / "value-a0d6-r2/forward/reader/published.json")["summary"][
            "after"
        ]
    )
    ev = archived(f, "evidence")
    assert len(ev) == 112 and sum(bool(x["prior"]["q"]) for x in ev.values()) == 111
    assert not ev["688613.SH"]["prior"]["q"]
    x = ev["601798.SH"]["annex"]["restored"]
    for k, delta in zip(
        ["revenue", "total_profit", "parent", "cfo"],
        ["286852224.67", "7051529.76", "2494504.01", "-72490263.93"],
    ):
        assert D(x[k]["2026"]["diff"]) == D(delta)
    assert D(ev["600916.SH"]["annex"]["pnl"]) == D("293829481.60") + D(
        "157963720.88"
    ) - D("507090585.80") + D("2774127.55")
    assert D(ev["601928.SH"]["annex"]["special_only"]) == D("1041668429.55")
    z = table(f / "periods.csv")
    assert (
        len(z) == 335
        and len([v for v in z if v["lease_residual"] and D(v["lease_residual"])]) == 2
    )
    assert not any(v["diluted_eps"] for v in z if v["code"] == "601928.SH")
    assert len(table(f / "restated.csv")) == 8


def test_cost_hand(root):
    f = root / "annex"
    windows = table(f / "windows.csv")
    assert len({(x["key"], x["slot"]) for x in windows}) == 240
    assert len({x["code"] for x in windows}) == 48
    assert sum(x["status"] == "上市不足" for x in windows) == 22
    assert sum(x["status"] == "同日有缺" for x in windows) == 18
    assert all(abs(float(r["residual"])) < 1e-9 for r in windows if r["residual"])
    for key in [TC, ZJ, "300832.SZ", "600309.SH-mix-0"]:
        job = read(root / f"cycle/inputs/{key}.json")["facts"]
        seq = []
        for z in job["cases"]:
            b = z["base"]
            cap = z["capital"]
            w = cap["debt_weight"]
            rate = (1 - w) * cap["ke"] + w * (cap["kd"] or 0) * (1 - cap["shield"])
            assert rate == pytest.approx(b["wacc"])
            a = z["tests"]["联合"]
            terminal = (
                a["last"]
                * (1 + a["g"])
                * (1 - a["g"] / a["roic"])
                / (a["wacc"] - a["g"])
                / (1 + a["wacc"]) ** (b["flows"][-1]["days"] / 365)
            )
            assert terminal == pytest.approx(a["terminal_pv"])
            seq.append(
                (terminal + a["explicit"] + (a["equity"] - a["ev"])) / job["shares"]
                >= job["price"]
            )
        if key == ZJ:
            assert seq == [True, True, False, False]
        if key == "300832.SZ":
            assert seq == [False, True, False, True]
    for row in table(f / "cycle.csv") + table(f / "low.csv"):
        if row.get("check"):
            assert float(row["check"]) == pytest.approx(float(row["price"]))
        if row.get("value"):
            assert float(row["value"]) == pytest.approx(
                float(row["base"]) + float(row["change"]) * float(row["per_unit"])
            )


def test_readers(root):
    f = root / "annex"
    old = read(root.parent / "value-a0d6-r2/forward/progress.json")["items"]
    stamp = ""
    for step in ["first", "next", "close"]:
        folder = root / ("replay-" + step)
        r = read(folder / "receipt.json")
        assert r["not_published"] and len(r["readers"]) == 3 and stamp < r["outlook_at"]
        stamp = r["outlook_at"]
        assert publish(root, step) == stamp
        view = read(root / "forward/history" / (stamp + "-view.json"))
        progress = view["observation"]["items"]
        assert set(progress) == set(old)
        for c, x in progress.items():
            assert x["progress"]["targets"] == old[c]["targets"]
        assert len(table(f / ("targets-" + step + ".csv"))) == 1702
        report = (folder / "original-report.md").read_text()
        material = (folder / "value-tracking.md").read_text()
        for cut, file in [
            (False, "company-packs-frozen.json"),
            (True, "company-packs.json"),
        ]:
            for pack in read(folder / file):
                c = pack["code"]
                for k in ("outlook", "condition", "recheck", "capital", "observation"):
                    expected = view if k == "outlook" else view[k]
                    item = pack.get(k + "_research")
                    assert bool(item) == (cut and c in expected["items"])
                    if item:
                        assert (
                            item["version"] == VERSION and item["published_at"] == stamp
                        )
                        assert item["asof"] == view["asof"]
                        assert item["text"] in report and item["text"] in material
                        assert item == expected["items"][c]
        assert view["external_delivery"] is False
        assert (
            view["capital"]["items"][TC]["party216"]
            and view["capital"]["items"][ZJ]["joint216"]
        )
    assert read(root / "replay-cut/receipt.json")["visible"] is False


if __name__ == "__main__":
    old_cut(Path(os.environ["MT216_RESULT"]))


def test_delivery_boundary(root):
    from hashlib import sha256

    original = read(root / "before.json")
    assert len(original) == 792
    assert all(
        sha256(Path(k).read_bytes()).hexdigest() == v for k, v in original.items()
    )
    work = Path(".cron_state/mt1/research-work")
    assert {str(k) for k in work.glob("*/*.json")} == {
        k for k in original if k.startswith(str(work) + "/")
    }
    assert len(list(work.glob("*/*.json"))) == 23
    assert not (root / "forward/actions.json").exists()
    assert not (root / "forward/events.json").exists()
    for stage, size in [
        ("finance", 112),
        ("leases", 112),
        ("cycle", 60),
        ("assets", 8),
        ("joint", 8),
        ("supplement", 9),
    ]:
        actual = [read(p) for p in (root / stage / "results").glob("*.json")]
        assert len(actual) == size
        assert len({x["host"] for x in actual}) == 4
    s = read(root / "annex/summary.json")
    assert s["observation"]["supplement"]["target_rows"] == 0
    assert s["observation"]["counts"]["未到期"] == 1702
    assert s["gate"]["count"] == s["end_gate"]["count"] == 449


def test_reentry_not_recompute(tmp_path, monkeypatch):
    from mt1 import value_v216 as api
    from mt1.value_v216_forward import publish

    atomic_json(tmp_path / "annex/research.json", {"version": VERSION})
    atomic_json(tmp_path / "forward/runs/once.json", dict(published_at="prior"))
    monkeypatch.setattr(api, "compute", lambda *a, **kw: pytest.fail("重复分片"))
    api.run(tmp_path, "finance")
    assert publish(tmp_path, "once") == "prior"
    with pytest.raises(ValueError):
        publish(tmp_path, "../once")
