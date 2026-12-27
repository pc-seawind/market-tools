"""V2.15 离线单元和实盘外证据回放。"""

import json
from decimal import Decimal as D
from pathlib import Path
import math
import pytest

from mt1.research_work import read
from mt1.value_v213 import table
from mt1.value_v215_exit import needed_price, proportional
from mt1.value_v215_capital import peer_sample
from mt1.value_v215_quarter import audit
from mt1.value_v215_statements import quarter
from mt1.value_v215_evidence import identify
from mt1.value_v215_annex import status, details
from mt1.value_v215_market import VERSION
from mt1.value_v211_model import rate_gap
from mt1.value_joint_model import weighted
from mt1.value_v212_beta import returns
from test_value_v214_r2_delivery import load


def test_exit():
    lots = [(D(12), D(4)), (D(6), D(9))]
    for need in (1, 6, 17, 33):
        ratio = proportional(D(need), lots, D(".25"))
        assert float(
            sum(v * ratio - max(D(0), v * ratio - b) * D(".25") for v, b in lots)
        ) == pytest.approx(need)
    assert needed_price(100, 70, 40, 10, 0.25) == 3
    assert needed_price(100, 0, 40, 10, 0.25) == 12


def test_days():
    assert status(dict(short_listing=True)) == "上市不足"
    assert status(dict(short_listing=False, daily={"n": 1}, required=2)) == "同日有缺"
    tape = {
        k: dict(vol=5, close=p, factor=b, pre=10, pct=0)
        for k, p, b in [(1, 10, 1), (2, 5, 2), (4, 6, 2)]
    }
    r, events, gaps = returns([1, 2, 3, 4], tape, {2: 1, 4: 0})
    assert r[2][1:3] == (0, -50) and len(events) == 1 and len(gaps) == 2
    assert rate_gap(0.01, 0.01, 0.03) == "WACC≤g"
    assert "不可持续" in rate_gap(0.1, 0.02, 0.02)
    with pytest.raises(ValueError):
        weighted({}, 1, 5, 0, 0.03, 0.25)
    result = peer_sample(
        {}, [], "5Y", "全窗", dict(debt=0, x=dict(market_equity=1), a=dict(tax=0))
    )
    assert result["beta"] is None and result["n"] == 0
    assert (
        details({}, {}, "联合", dict(value=0, reverse={"status": "无解"}))["result"]
        == "非正"
    )


def test_revisions_and_blanks():
    docs = {
        i: dict(doc=i, ann_date="20261031", title=t)
        for i, t in enumerate(
            (
                "关于无法按期披露2026年第三季度报告",
                "2026年第三季度报告",
                "2026年第三季度报告（修订版）",
            )
        )
    }
    versions, notices = identify(docs)
    assert [r["doc"] for r in versions] == [1, 2] and notices == [docs[0]]
    assert quarter({"code": "000631.SZ"}, {})["revenue_25_restated"] == "138332026.65"
    x = {
        k: dict(row=k, raw=v)
        for k, v in zip(
            ("资产总计", "流动资产合计", "非流动资产合计"), ("9.01", "9.00", "")
        )
    }
    assert "资产总计" not in audit(x)
    x["非流动资产合计"]["raw"] = "0"
    assert D(audit(x)["资产总计"]) == D(".01")


def hand(root, c):
    # 不调用生产拟合/现金流/估值函数。复用冻结销量和原投入路径，逐项从定义算。
    job = read(root / f"cost/inputs/{c}.json")["facts"]
    fact = read(root / f"market/risk/inputs/{c}.json")["facts"]
    x, a = job["x"], job["a"]
    market, tape = fact["market"], fact["tape"]
    days = sorted(market)
    pairs = [
        (
            market[d],
            100
            * (
                tape[d]["close"]
                * tape[d]["factor"]
                / tape[p]["close"]
                / tape[p]["factor"]
                - 1
            ),
        )
        for p, d in zip(days, days[1:])
        if d > "20231224"
    ]
    n = len(pairs)
    assert n == 727
    sx, sy = map(sum, zip(*pairs))
    beta = (n * sum(x * y for x, y in pairs) - sx * sy) / (
        n * sum(x * x for x, y in pairs) - sx * sx
    )
    g = x["rates"]["rf"]
    tax = a["tax"]
    equity, debt = x["market_equity"], job["debt"]
    w = (
        equity * (g + beta * x["rates"]["erp"]) + x["interest"] * 4 / 3 * (1 - tax)
    ) / (equity + debt)
    case = read(root / f"cost/results/{c}.json")["windows"]["3Y"]["全窗"]
    assert beta == pytest.approx(case["capital"]["beta"], abs=1e-10)
    assert w == pytest.approx(case["capital"]["wacc"], abs=1e-12)
    rows = case["sides"]["基"]["flows"]
    summary = dict(beta=beta, wacc=w)
    for key, loss, day, rate in [("基档", 0, 0, w), ("联合", 0.01, 30, w + 0.01)]:
        t = case["tests"][key]
        sales = [r["sales"] for r in rows]
        nop = [(r["margin"] - loss) * r["sales"] * (1 - tax) for r in rows]
        spend = [r["fixed"] + r["variable"] * v for r, v in zip(rows, nop)]
        flow = [a - b for a, b in zip(nop, spend)]
        bridge = (
            x["cash"]
            + (flow[0] - x["interest"] / 3 * (1 - tax)) * 86 / 92
            - sum(x["profile"].get("payments", []))
            - x["ttm"] * day / 365
            - a["reserve"]
            + x["nonop"]
            + x["profile"].get("asset_swap", 0)
            - debt
            - x["nci"]
        )
        pv = [(1 + rate) ** (-r["days"] / 365) for r in rows]
        terminal = pv[-1] * (1 + g) * (1 - g / w) / (rate - g)
        intercept = (
            bridge
            + flow[0] * 6 / 92 * pv[0]
            - sum(f * r["fixed"] for f, r in zip(pv[1:], rows[1:]))
        )
        slope = (
            sum(f * r["sales"] * (1 - r["variable"]) for f, r in zip(pv[1:], rows[1:]))
            + terminal * sales[-1]
        ) * (1 - tax)
        margin = (x["price"] * x["shares"] - intercept) / slope
        calc = (intercept + margin * slope) / x["shares"]
        ev = (
            sum(f * y for f, y in zip(pv[1:], flow[1:]))
            + flow[0] * pv[0] * 6 / 92
            + terminal * nop[-1]
        )
        value = (ev + bridge) / x["shares"]
        for v, z in [
            (margin, t["reverse"]["margin"]),
            (calc, x["price"]),
            (value, t["value"]),
            (bridge, t["equity"] - t["ev"]),
        ]:
            assert math.isclose(v, z, rel_tol=1e-10, abs_tol=1e-7), (c, key, v, z)
        summary[key] = dict(
            bridge=bridge, value=value, margin=margin, check=calc, ev=ev, flows=flow
        )
    return summary


def old_cut(root, prior):
    """把新投影显式递给三个原入口，但时间停在 R2 末次读本。"""
    from datetime import datetime
    from mt1.action_integration import value_material
    from mt1.action_report import report_sections
    from mt1.value_daily import ROOT
    from mt1.value_financial_report import company_line
    from mt1.value_shadow import company_pack

    dest = root / "replay-cut"
    if dest.resolve().is_relative_to(ROOT):
        raise ValueError("须用独立研究目录")
    dest.mkdir()
    at = load(prior / "forward/reader/published.json")["published_at"]
    projection = load(root / "published.json")
    assert at < projection["published_at"]
    summary = value_material(
        dest, note_at=projection["note_at"], outlook=projection, research_at=at
    )
    audit = summary["financial_audit"]
    assert "capital" not in audit and "recheck" not in audit
    src = ROOT / "forward" / audit["scope_epoch"] / audit["note_audit"]["asof"]
    ready = load(src / "receipt.json")["registered"]
    status = load(src / "coverage.json")["status"]
    codes = [
        "000419.SZ",
        "600210.SH",
        "600630.SH",
        "000856.SZ",
        "000779.SZ",
        "688613.SH",
        "600276.SH",
    ]
    lines = []
    for c in codes:
        item = dict(code=c, selection=dict(cohort=str(src), status=status[c]))
        pack = company_pack(
            ROOT,
            ready,
            item,
            research_at=datetime.fromisoformat(at),
            outlook=projection,
        )
        assert "financial_facts" in pack and "note_error" not in pack
        assert "recheck_research" not in pack and "capital_research" not in pack
        lines.append(company_line(pack))
    blank = dest / "empty.md"
    blank.write_text("")
    block = dest / "companies.md"
    block.write_text("\n".join(lines))
    report = report_sections(blank, blank, block, tracking=summary)
    assert (
        projection["version"] not in report + (dest / "value-tracking.md").read_text()
    )
    (dest / "original-report.md").write_text(report)
    receipt = dict(
        companies=codes,
        at=at,
        projection=projection["published_at"],
        visible=False,
        not_published=True,
    )
    (dest / "receipt.json").write_text(json.dumps(receipt, indent=2))
    return receipt


def readers(root, prior):
    old = read(prior / "forward/reader/published.json")
    clock = old["published_at"]
    result = {"cut": read(root / "replay-cut/receipt.json")}
    assert result["cut"]["visible"] is False
    for stage, src in [
        ("first", root),
        ("next", root / "forward/reader"),
        ("corrected", root / "forward/corrected"),
        ("final", root / "forward/final"),
    ]:
        folder = root / ("replay-" + stage)
        view = read(src / "published.json")
        receipt = read(folder / "receipt.json")
        assert (
            receipt["not_published"]
            and receipt["outlook_at"] == view["published_at"] > clock
        )
        clock = view["published_at"]
        assert (
            view["version"] == VERSION
            and view["observation_start"] == old["observation_start"]
        )
        revised = stage in ("corrected", "final")
        gan = view["recheck"]["items"]["000779.SZ"]
        assert ("会计差错更正" in gan["text"]) == revised
        assert ("q3_roe_25_q3" in gan["review"]["evidence_v215"]) == revised
        assert ("direct" in gan["review"]) == (stage == "final")
        if stage == "final":
            assert "-62321.0" in view["recheck"]["items"]["601808.SH"]["text"]
            assert gan["review"]["evidence_v215"]["q3_n_cashflow_act"] is None
        targets = set()
        for c, o in old["observation"]["items"].items():
            item = view["observation"]["items"][c]
            assert o["source"] == item["source"]
            for t, q in zip(
                o["progress"]["targets"], item["progress"]["targets"], strict=True
            ):
                assert all(
                    t[k] == q[k]
                    for k in ("target", "registered_at", "profile", "key", "point")
                )
                targets.add(q["target"])
        assert len(targets) == 1702
        audit = read(folder / "value-tracking.json")["financial_audit"]
        assert VERSION not in (folder / "company-packs-frozen.json").read_text()
        texts = [
            (folder / k).read_text()
            for k in ("original-report.md", "value-tracking.md")
        ]
        for pack in read(folder / "company-packs.json"):
            c = pack["code"]
            for section in ("capital", "condition", "recheck", "observation"):
                item = view[section]["items"].get(c)
                assert (
                    pack.get(section + "_research")
                    == audit[section]["items"].get(c)
                    == item
                )
                if item:
                    assert item["version"] == VERSION and all(
                        item["text"] in text for text in texts
                    ), (section, c)
        for token in (
            "9.9913",
            "11.4673",
            "6.9928",
            "固定结构",
            "-1.1001个百分点",
            "稳态利润非正",
            "33.3101",
            "51.3057",
            "1225623733",
            "延期/监管函",
            "123,321,299",
            "退出分支",
        ):
            assert all(token in text for text in texts), token
        result[stage] = dict(
            receipt=receipt, observation=view["observation"]["summary"]
        )
    return result


def verify_exit(root, prior):
    old = table(prior / "annex/asset-cross.csv")
    assert len(old) == 3166
    out = {}
    for r in table(root / "annex/exit.csv"):
        c = r["code"]
        bank = c == "000419.SZ"
        orig = old[int(r["parent_line"]) - 2]
        count = 543582655 if bank else 1516736158
        change = (
            D(r["return_500"]) + D(r["return_450"]) - D(r["new_950"]) - D(r["reloan"])
        )
        free = D(r["free"]) + change
        keep = free if r["recognize_cash"] == "True" else min(0, free)
        need = (
            D(r["price"]) * count
            - D(orig["ev"])
            - D(orig["adjustment"])
            - keep
            + D(orig["retained"])
        )
        assert abs(need - D(r["required"])) < D(".00001")
        if bank:
            qty = 123321299
            basis = D("8.71") * qty - D("842587311.49")
            other = (
                D("1.8877") * 76000000 - D(27772720) / 4 if "逐项" in r["asset"] else 0
            )
            gross = D("10.24") * qty
            net = gross - (gross - basis) / 4 + other if "剔除" not in r["asset"] else 0
            if r["critical_bank"]:
                quote = D(r["critical_bank"]) * qty
                assert abs(
                    quote - max(D(0), quote - basis) / 4 - max(0, need - other)
                ) < D(".00001")
        else:
            lots = {
                "紫竹高新区": (249000000, 130250000),
                "中航民用航空电子": (827700000, 152700000),
                "紫都置业": (182000000, D("3612243.04")),
            }
            chosen = [lots[k] for k in r["asset"].split("+")]
            net = sum(v - D(g) / 4 for v, g in chosen)
            ratio = D(r["critical_multiple"])
            assert abs(
                sum(v * ratio - max(D(0), v * ratio - v + g) / 4 for v, g in chosen)
                - max(0, need)
            ) < D(".00001")
        assert abs(net - need - D(r["headroom"])) < D(".00001")
        assert abs(D(r["value"]) - D(r["price"]) - (net - need) / count) < D(
            ".00000001"
        )
        if (
            r["period"] == "3Y"
            and r["method"] == "全窗"
            and r["stress"] == "联合"
            and r["recognize_cash"] == "True"
            and (bank or len(chosen) == 3)
        ):
            out.setdefault(c, []).append(
                {
                    k: r[k]
                    for k in (
                        "asset",
                        "return_500",
                        "return_450",
                        "new_950",
                        "reloan",
                        "net",
                        "required",
                        "headroom",
                        "critical_bank",
                        "critical_multiple",
                        "value",
                    )
                }
            )
    return out


def verify(root, prior):
    from collections import Counter
    from mt1.value_v214_projection import archived

    a = root / "annex"
    cohort = table(prior / "annex/cohort.csv")
    assert len(set(r["code"] for r in cohort)) == 450
    for sample, n, both in (
        (cohort, 450, 43),
        ([r for r in cohort if r["group"] == "new"], 431, 39),
    ):
        assert len(sample) == n and sum(r["both"] == "True" for r in sample) == both
        assert sum(r["protected"] == "True" for r in sample) == 16
        assert sum(bool(r["rank_old"]) for r in sample) == 22
        assert all(
            r["old"] == r["after"]
            and r["rank_change"] == ("0" if r["rank_old"] else "")
            for r in sample
        )
    assert Counter(r["old"] for r in cohort) == {
        "完整基档": 23,
        "仅财务": 112,
        "不可估": 302,
        "每股条件": 13,
    }
    capital = table(a / "capital.csv")
    assert len(capital) == 34 and len({r["code"] for r in capital}) == 22
    assert Counter(r["layer"] for r in capital) == {
        "原每股条件": 24,
        "新增条件试算": 6,
        "独立迁移": 4,
    }
    assert all(
        not r["safety"]
        for r in table(a / "stress.csv")
        if not r["value"] or float(r["value"]) <= 0
    )
    union = table(a / "union.csv")
    assert (
        len({r["code"] for r in union}) == len(union) == 112
        and sum(r["now"] == "沿用" for r in union) == 37
    )
    q = table(a / "quarter.csv")
    assert len(q) == 75 and sum(bool(r["doc"]) for r in q) == 74
    assert sum(bool(r["conflict"]) for r in q) == 5
    docs = archived(a, "statements")["docs"]
    assert "688613.SH" not in docs
    assert all(len(d["headers"]) == 3 for d in docs.values())
    assert all(
        D(r["summary_diff_" + k]) == 0
        for r in q
        if r["doc"]
        for k in ("revenue", "n_income_attr_p", "n_cashflow_act")
    )
    assert sum(bool(r["q3_page_lines"]) for r in q) == 4
    assert all("" != r["q3_revenue"] for r in q if r["doc"])
    return dict(
        hand={c: hand(root, c) for c in ("600276.SH", "000737.SZ")},
        exits=verify_exit(root, prior),
        readers=readers(root, prior),
    )


if __name__ == "__main__":
    import sys

    root, prior = map(Path, sys.argv[2:])
    result = old_cut(root, prior) if sys.argv[1] == "--cut" else verify(root, prior)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


def test_resume_and_scope(tmp_path, monkeypatch):
    from mt1 import value_v215_intake as intake
    from mt1.data import atomic_json
    from mt1.value_v215_forward import publish

    root = tmp_path / "study"
    source = tmp_path / "incoming"
    atomic_json(source / "intake.json", {"gate": str(tmp_path / "locked")})
    atomic_json(source / "q3/runs/first.json", {"status": "本片暂停", "requests": 60})
    atomic_json(
        source / "plan-q3.json", {"jobs": [{"code": "000779.SZ", "range": "Q3"}]}
    )
    atomic_json(root / "extra.json", {"jobs": []})
    atomic_json(source / "q3/000779.SZ-Q3.json", {"1225623733": {}, "new": {}})
    atomic_json(root / "scans/1225623733.json", {"doc": "1225623733"})
    attempts = []

    def collect(gate, dest, plan):
        assert dest == source / "q3"
        attempts.append(plan)
        return "完成"

    monkeypatch.setattr(intake, "collect", collect)
    intake.resume(root, source)
    intake.resume(root, source)
    assert attempts[0] == attempts[2] and attempts[0]["jobs"][0]["documents"] == ["new"]
    assert "documents" not in read(source / "plan-q3.json")["jobs"][0]
    atomic_json(root / "published.json", {"version": "mt1.v2.14.1"})
    with pytest.raises(ValueError, match="仅续接"):
        publish(root)
    assert not (root / "forward/reader/published.json").exists()
