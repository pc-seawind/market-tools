"""仅开发回归。用原窗末期和独立权益桥核对增量，不重跑原模型。"""

from collections import Counter
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
import os

import pytest

from mt1.research_work import read
from mt1.value_v213 import table
from mt1.value_v214_projection import archived
from mt1.value_v216 import TC, ZJ
from mt1.value_v216_forward import publish
from mt1.value_v216_r2 import VERSION, run
from mt1.value_v216_r2_delta import NINE, POOL, margin_source, overlap, revise
from mt1.value_v216_r2_reader import window_text


def test_source_period_not_float_or_ticker():
    f = dict(
        x=dict(
            history=dict(ebit=0),
            h1_sales=10,
            periods={
                "20250930": {"grossprofit_margin": 25},
                "20260930": {"grossprofit_margin": 37.5},
            },
        )
    )
    assert margin_source(f, dict(margin=0.125))["driver"] != NINE
    assert margin_source(f, dict(margin=0.12499999999999999))["driver"] == NINE
    assert margin_source(dict(f, asset_special=True), dict(margin=0))["driver"] != NINE
    assert overlap(NINE, (2026, 2031), NINE, (2031, None))
    assert not overlap(NINE, (2026, None), POOL, (2031, None))
    r = dict(
        stress="专项",
        scenario="九月同比回摆",
        margin=".15",
        change="-.125",
        required_margin=".19",
        value="1",
    )
    for driver, end in [(NINE, 2030), ("margin:H1经营差", None)]:
        restored = revise(
            r.copy(),
            dict(loss=0.125),
            dict(driver=driver, half=0.125, nine=0.125, span=[2026, end]),
            dict(year=2031),
            100,
        )
        assert all(restored[k] == v for k, v in r.items())


@pytest.mark.parametrize(
    "value,expected",
    [
        (0, "联合0.0000"),
        ("0", "联合0.0000"),
        (-1, "联合-1.0000"),
        ("", "联合失败：稳态利润非正"),
        (None, "联合失败：稳态利润非正"),
    ],
)
def test_distinguish(value, expected):
    x = dict(
        key="k",
        slot="5Y周频",
        status="完整",
        value=-2,
        reason="",
        联合=value,
        联合_missing="稳态利润非正",
    )
    assert window_text(x) == "k 5Y周频 样本完整，基档-2.0000，" + expected
    assert "联合缺值" in window_text(dict(x, 联合=None, 联合_missing=""))
    b = window_text(dict(x, reason="再投资不适用", value=None, 联合=None))
    assert "基档失败：再投资不适用" in b and "联合亦失败：稳态利润非正" in b


@pytest.fixture(scope="module")
def paths():
    if not os.getenv("MT216_R2"):
        pytest.skip("需提供 R2 独立读本")
    root = Path(os.environ["MT216_R2"])
    return root, root.parent / "value-82e7"


def test_window_inputs_and_partial(paths):
    root, old = paths
    prior = table(old / "annex/windows.csv")
    rows = table(root / "annex/windows.csv")
    assert len(rows) == len(prior) == 240
    assert len({r["key"] for r in rows}) == 60 and len({r["code"] for r in rows}) == 48
    assert Counter(r["status"] for r in rows) == {
        "完整": 200,
        "同日有缺": 18,
        "上市不足": 22,
    }
    missing = []
    for r, o in zip(rows, prior):
        assert "equity" not in r
        assert all(
            r[k] == o[k]
            for k in (
                "key",
                "slot",
                "status",
                "value",
                "wacc",
                "reason",
                "n",
                "price",
                "联合",
            )
        )
        w = read(Path(o["source"]))["windows"]
        s = r["slot"]
        x = w[s[:2] if s[:2] in w else "上市以来"][s[2:]]
        assert float(r["market_equity"]) == x["capital"]["equity"]
        debt = D(r["debt"])
        assert abs(debt / (debt + D(r["market_equity"])) - D(r["debt_weight"])) < D(
            "1e-15"
        )
        short = r["status"] == "上市不足"
        field = "partial_" if short else ""
        if short:
            assert not (r["value"] or r["dcf_equity"] or r["wacc"] or r["联合"])
            assert float(r["partial_wacc"]) == x["capital"]["wacc"]
        p = r["partial" if short else "value"]
        equity = r[field + "dcf_equity"]
        if p:
            assert float(equity) == x["sides"]["基"]["equity"]
            assert abs(D(equity) / D(r["shares"]) - D(p)) < D("1e-12")
            if not short:
                assert equity == o["equity"]
                if not r["联合"]:
                    missing.append([r["key"], s, r["联合_missing"]])
        else:
            assert not equity and r[field + "reason"] == x["sides"]["基"]["reason"]
    assert len(missing) == 12 and {m[0] for m in missing} == {
        "002999.SZ",
        "603015.SH-0-0",
        "603015.SH-0-1",
    }
    assert all(m[-1] == "稳态利润非正" for m in missing)
    assert sum(bool(r["dcf_equity"]) for r in rows) == 206
    assert sum(bool(r["partial_dcf_equity"]) for r in rows) == 18
    tc = next(r for r in rows if r["key"] == TC and r["slot"] == "3Y全窗")
    assert D(tc["market_equity"]) == 2440686121 and D(tc["debt"]) == D("554779607.9")
    assert D(tc["dcf_equity"]) == D("3396439605.592329")


def test_replacements_from_original_flows(paths):
    root, old = paths
    changes = table(root / "annex/changes.csv")
    assert len(changes) == 48
    context = archived(old / "annex", "context")
    assert Counter(x["code"] for x in changes) == {
        "000737.SZ": 8,
        "300832.SZ": 8,
        "600309.SH": 24,
        "002999.SZ": 8,
    }
    for r in changes:
        v = context[r["key"]]
        p = v["periods"]
        gross = (
            p["20260930"]["grossprofit_margin"] - p["20250930"]["grossprofit_margin"]
        ) / 100
        slot = r["slot"]
        case = read(Path(v["source"]))["windows"][slot[:2]][slot[2:]]
        last = case["sides"]["基"]["flows"][-1]
        t = case["tests"][r["stress"]]
        assert r["scenario"] == "九月同比回摆" and r["stress"] in {"专项", "专项联合"}
        assert r["driver"] == NINE and t["loss"] == abs(gross)
        assert float(r["reference_margin"]) == pytest.approx(last["margin"])
        target = last["margin"] - gross
        shift = target - (last["margin"] - t["loss"])
        assert float(r["final_margin"]) == pytest.approx(target)
        assert float(r["change"]) == pytest.approx(shift)
        assert float(r["net_from_reference"]) == pytest.approx(-gross)
        g, w = t["g"], t["wacc"]
        retained = g / t["roic"]
        df = (1 + w) ** (last["days"] / 365)
        slope = last["sales"] * (1 - last["tax"])
        nopat = slope * target
        # 从新末期利润重建终值，再回接不变的前期与原权益桥。
        tv = nopat * (1 + g) * (1 - retained) / (w - g) / df
        explicit = t["explicit"] + (nopat - t["last"]) * (1 - retained) / df
        equity = tv + explicit + (t["equity"] - t["ev"])
        price = float(r["price"])
        n = v["shares"]
        unit = equity / n
        assert float(r["terminal_pv"]) == pytest.approx(tv, rel=1e-12)
        assert float(r["value"]) == pytest.approx(unit, abs=1e-10)
        assert float(r["headroom"]) == pytest.approx(equity - price * n, abs=0.001)
        assert r["status"] == ("有值" if unit > 0 else "非正")
        assert r["covers"] == str(unit >= price) and r["flip"] == "False"
        critical = float(r["required_margin"])
        d = (critical - target) * slope * (1 - retained) / df
        assert (equity + d + d * (1 + g) / (w - g)) / n == pytest.approx(
            price, abs=1e-10
        )
        assert float(r["required_from_reference"]) == pytest.approx(
            critical - last["margin"]
        )
        assert float(r["check"]) == pytest.approx(price)
    assert sum(r["r1_flip"] == "True" for r in changes) == 12
    assert sum(r["r1_status"] == "冲击后利润率不适用" for r in changes) == 8


def test_unaffected_and_counts(paths):
    root, old = paths
    f = root / "annex"
    changes = table(f / "changes.csv")
    summary = read(f / "summary.json")
    assert summary["after"] == read(old / "annex/summary.json")["after"]
    for label, n, changed, flips in [("cycle", 220, 40, 55), ("low", 124, 8, 0)]:
        rows = table(f / (label + ".csv"))
        prior = table(old / "annex" / (label + ".csv"))
        revised = {int(x["r1_row"]) for x in changes if x["table"] == label}
        assert len(revised) == changed and len(rows) == len(prior) == n
        for i, (x, y) in enumerate(zip(rows, prior), 2):
            assert int(x["r1_row"]) == i
            if i not in revised:
                assert all(x[k] == v for k, v in y.items())
            if x["value"]:
                assert float(x["value"]) == pytest.approx(
                    float(x["base"]) + float(x["per_unit"]) * float(x["change"])
                )
            if x["check"]:
                assert float(x["check"]) == pytest.approx(float(x["price"]))
        assert sum(x["flip"] == "True" for x in rows) == flips
        assert (
            Counter(x["status"] for x in rows)
            == summary["capital"]["scenarios" if label == "cycle" else "low"]
        )


def test_replay_increment_and_cut(paths):
    root, old = paths
    prior = read(old / "forward/reader/published.json")
    cut = read(root / "replay-cut/receipt.json")
    codes = (root / "codes.txt").read_text().split()
    assert cut["at"] == prior["published_at"] and cut["companies"] == codes
    assert not cut["visible"] and cut["not_published"]
    for file in ("original-report.md", "value-tracking.md"):
        assert VERSION not in (root / "replay-cut" / file).read_text()
    stamp = cut["at"]
    targets = table(old / "annex/targets-close.csv")
    for step in ("first", "next"):
        folder = root / ("replay-" + step)
        receipt = read(folder / "receipt.json")
        assert (
            receipt["companies"] == codes
            and receipt["not_published"]
            and len(receipt["readers"]) == 3
        )
        assert {"000737.SZ", "600309.SH", "002999.SZ", "603015.SH"} <= set(codes)
        view = read(
            (root if step == "first" else root / "forward/reader") / "published.json"
        )
        assert not view["external_delivery"] and view["version"] == VERSION
        assert (
            stamp == view["parent_at"] < view["published_at"] == receipt["outlook_at"]
        )
        stamp = receipt["outlook_at"]
        assert publish(root, step, revision=True) == stamp
        current = table(root / "annex" / ("targets-" + step + ".csv"))
        assert len(current) == len(targets) == 1702
        for x, y in zip(current, targets):
            assert all(
                x[k] == v for k, v in y.items() if k not in ("published_at", "read_at")
            )
            assert x["read_at"] == view["asof"] and x["published_at"] == stamp
        assert view["observation_start"] == prior["observation_start"]
        assert len(view["observation"]["items"]) == 450
        for c in (TC, ZJ):
            for key in ("exit216", "joint216", "party216"):
                assert (
                    view["capital"]["items"][c][key]
                    == prior["capital"]["items"][c][key]
                )
        for label in ("windows", "cycle", "low"):
            data = table(root / "annex" / (label + ".csv"))
            for r in data:
                assert r["code"] in view["capital"]["items"]
            visible = [
                r
                for o in view["capital"]["items"].values()
                for r in o.get(label + "216", {}).get("rows", [])
            ]
            assert len(visible) == len(data)
            assert all(
                r == dict(data[r["csv_row"] - 2], csv_row=r["csv_row"]) for r in visible
            )
        materials = [
            (folder / name).read_text()
            for name in ("value-tracking.md", "original-report.md")
        ]
        for body in materials:
            assert "联合完整" not in body and body.count("联合失败：稳态利润非正") == 12
            assert body.count("基档失败：稳态利润非正") == 12
            assert "同向只计一次" in body and "相对扣前回摆" in body
        for visible, filename in [
            (False, "company-packs-frozen.json"),
            (True, "company-packs.json"),
        ]:
            packs = read(folder / filename)
            assert len(packs) == len(codes)
            for p in packs:
                for name in (
                    "capital",
                    "condition",
                    "observation",
                    "outlook",
                    "recheck",
                ):
                    section = view if name == "outlook" else view[name]
                    field = p.get(name + "_research")
                    assert bool(field) == (visible and p["code"] in section["items"])
                    if field:
                        assert field == section["items"][p["code"]]
                        assert (
                            field["version"] == VERSION
                            and field["published_at"] == stamp
                            and field["asof"] == view["asof"]
                        )
                        assert all(field["text"] in body for body in materials)


def test_r1_and_reentry(paths, monkeypatch):
    from mt1 import value_v216_r2

    root, old = paths
    monkeypatch.setattr(
        value_v216_r2, "dispatch", lambda *a, **kw: pytest.fail("重新分片")
    )
    assert run(root) == read(root / "annex/revision.json")
    assert not (root / "forward/events.json").exists()
    assert not (root / "forward/actions.json").exists()
    before = read(root / "before.json")
    assert set(before) == {str(p) for p in old.rglob("*") if p.is_file()}
    assert all(sha256(Path(k).read_bytes()).hexdigest() == v for k, v in before.items())


def test_investment_review_coordinates(paths):
    """对照退单的独验坐标。只在开发验算读 review，不用它确定分片或选择场景。"""
    root, old = paths
    review = old.parent / "review-invest-v216-r1-ibfD9LQa"
    f = root / "annex"
    original = read(review / "overlap.json")

    def coord(x):
        return x["key"], x["slot"], x["stress"]

    revised = {coord(x): x for x in table(f / "changes.csv")}
    assert len(revised) == len(original) == 48
    for x in original:
        row = revised[coord(x)]
        assert (
            float(row["base"]) == x["stress_value"]
            and row["r1_value"] == x["calc_value"]
        )
        assert float(row["final_margin"]) == pytest.approx(
            x["margin"] + float(x["shift"])
        )
        if float(x["shift"]) < 0:
            assert float(row["value"]) == x["stress_value"]
    windows = table(f / "windows.csv")
    by_key = {(x["key"], x["slot"]): x for x in windows}
    equity = read(review / "equity.json")
    assert len(equity["mixed"]) == 206
    for key, slot, market, dcf, weight, _ in equity["mixed"]:
        r = by_key[key, slot]
        assert (D(r["market_equity"]), D(r["dcf_equity"]), D(r["debt_weight"])) == (
            D(market),
            D(dcf),
            D(weight),
        )
    assert [
        [x["key"], x["slot"], x["联合_missing"]]
        for x in windows
        if x["value"] and not x["联合"]
    ] == equity["missing"]
    four = table(Path("docs/value-v216/four.csv"))
    reviewed = read(review / "assets.json")
    assert len(four) == len(reviewed) == 20
    for r, (code, period, method, branch, required, room) in zip(four, reviewed):
        assert (r["code"], r["period"], r["method"], r["branch"]) == (
            code,
            period,
            method,
            branch,
        )
        assert abs(D(r["required"]) - D(required)) < D(".00001")
        assert abs(D(r["headroom"]) - D(room)) < D(".00001")
