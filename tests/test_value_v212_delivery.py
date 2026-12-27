"""仅开发离线验算：PYTHONPATH=. python3 tests/test_value_v212_delivery.py OUT
OUT 含 study、首读 first 及两套真实 replay，独立复算另存 OUT/check。"""

import csv
from collections import Counter
from datetime import timedelta
from math import isclose
from pathlib import Path
import sys

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.review_time import instant
from mt1.value_note_source import now
from mt1.value_outlook import compute
from mt1.value_outlook_inputs import amounts, quarter, REQUIRED
from mt1.value_outlook_report import visible_layers
from mt1.value_v212_samples import VERSION


def calculate(job, flow, perpetuity):
    """从复权日线、资本原数及经营输入独立展开。不调用工作端载入的母版函数。"""
    from datetime import date
    from statistics import linear_regression, median

    x = job["x"]
    days = job["days"]
    tape = job["tape"]
    close = [tape[t]["factor"] * tape[t]["close"] for t in days]
    beta = linear_regression(
        [job["market"][t] for t in days[1:]],
        [100 * (b / a - 1) for a, b in zip(close, close[1:])],
    ).slope
    tax = x["tax"]
    debt = x["debt"]
    mv = x["market_equity"]
    g = 0.015497
    w = (mv * (g + 0.0514 * beta) + x["interest"] * 4 / 3 * (1 - tax)) / (debt + mv)
    margin = x["ebit"] / x["sales"]
    wc = x["gross_wc"] + x["project_h1"]
    start = margin * (1 - tax) * x["ttm"] / (x["productive"] + x["rou"] + max(0, wc))
    if "ops" in job:
        ops = job["ops"]  # R2 当前合并范围逐年收入与利润率，绝非初版
    else:
        rev = {k: r["revenue"] for k, r in x["periods"].items() if "revenue" in r}
        growth = [
            rev["20241231"] / rev["20231231"],
            rev["20251231"] / rev["20241231"],
            x["sales"] / rev["20250930"],
        ]
        totals = []
        for year in range(2026, 2029):
            sellers = x["seller"][str(year)]["op_rt"]
            if sellers["n"]:
                totals.append(sellers["median"])
            elif totals:
                totals.append(totals[-1] * median(growth))
            else:
                totals.append(
                    x["sales"] + (rev["20251231"] - rev["20250930"]) * growth[-1]
                )
        mul = totals[-1] / totals[-2]
        for j in (1, 2, 3):
            totals.append(totals[-1] * (mul * (3 - j) + (1 + g) * j) / 3)
        ops = [(annual, margin) for annual in totals]
    reserve = (
        x["sales"] - x["ebit"] - x["sales"] * x["history"]["da"] / x["h1_sales"]
    ) / 9
    elapsed = 86 / 92
    explicit = 0
    series = []
    for i, (annual, m) in enumerate(ops):
        years = (date(2026 + i, 12, 31) - date(2026, 12, 25)).days / 365
        sales = annual if i else annual - x["sales"]
        profit = sales * m * (1 - tax if m > 0 else 1)
        net_da = sales * (x["history"]["da"] - x["history"]["lease"]) / x["h1_sales"]
        if i:
            change = annual - ops[i - 1][0]
            cap = max(0, net_da) + max(0, change) * x["productive"] / x["ttm"]
        else:
            change = annual - x["ttm"]
            cap = (
                (x["capex"] - x["history"]["capex"])
                * sales
                / (x["sales"] - x["h1_sales"])
            )
        spend = cap - net_da + change * wc / x["ttm"]
        if i in (4, 5):
            h = (i - 3) / 2
            spend = spend * (1 - h) + h * max(0, profit) * g / ((1 - h) * start + h * w)
        f = profit - spend
        series.append(f)
        explicit += f * (1 if i else 6 / 92) / (1 + w) ** years
    cash = (
        x["cash"]
        + elapsed * (series[0] - x["interest"] * (1 - tax) / 3)
        - sum(x["profile"].get("payments", []))
    )
    if x["code"] == "600309.SH":
        # 042680121。9/30已计提，12/21应付；抵销平摊额，保留真实天数税盾。
        accrued = round(
            700000000 * 0.0156 * (date(2026, 10, 1) - date(2026, 3, 25)).days / 365, 2
        )
        due = 708107726.03
        extra = due - 700000000 - accrued
        cash += accrued * elapsed * (1 - tax) / 3 + extra * tax
        debt += extra
    bridge = cash - reserve + x["nonop"] - debt - x["nci"]
    terminal = profit * (1 + g) / w
    tv = terminal / (1 + w) ** years
    return dict(
        code=job["code"],
        value=(explicit + tv + bridge) / x["shares"],
        beta=beta,
        wacc=w,
        explicit=explicit,
        fcff=series,
        terminal=terminal,
        terminal_pv=tv,
        adjustment=bridge,
    )


def rows(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def independent(out, view):
    base = out / "check"
    study = out / "study"
    panel = read(study / "beta/panel.json")
    jobs = {}
    for path in sorted((study / "inputs").glob("*.json")):
        facts = read(path)["facts"]
        c = facts["x"]["code"]
        k = path.stem
        if "old" in facts and c not in ("600309.SH", "000729.SZ", "000680.SZ"):
            continue
        item = dict(
            code=k,
            x=facts["x"],
            model_version=VERSION,
            days=panel["days"],
            market=panel["market"],
            tape=panel["tapes"][c],
        )
        if "old" in facts:
            old = view["condition"]["items"][c]["profiles"][k]
            item["ops"] = [
                (r["annual"], r["margin"]) for r in old["cases"]["基"]["flows"]
            ]
        jobs[k] = item
        target = base / "inputs" / path.name
        if not target.exists():
            atomic_json(target, dict(facts=item))
    compute(base, list(jobs), extension=calculate)
    solutions = []
    for k in jobs:
        answer = read(base / "results" / (k + ".json"))
        model = read(study / "results" / (k + ".json"))
        b = model["tests"]["基档"]
        assert isclose(answer["beta"], model["costs"]["全窗"]["beta"], abs_tol=1e-12)
        for metric in ("value", "wacc", "explicit", "terminal", "terminal_pv"):
            assert isclose(answer[metric], b[metric], rel_tol=1e-10, abs_tol=1e-10), (
                k,
                metric,
                answer[metric],
                b[metric],
            )
        assert isclose(answer["adjustment"], b["paths"][0]["adjustment"], abs_tol=0.001)
        for f, t in zip(answer["fcff"], b["flows"], strict=True):
            assert isclose(f, t["fcff"], abs_tol=0.001), (k, f, t["fcff"])
        solutions.append(answer)
    return dict(
        matched=len(solutions),
        hosts=dict(Counter(p["host"] for p in solutions)),
        seconds=sum(p["seconds"] for p in solutions),
    )


def filings(study):
    counts = Counter()
    for path in (study / "papers").glob("*.json"):
        p = read(path)
        c = p["code"]
        b = p["bridge"]
        q = p["q3"]
        page = quarter(Path(q["text"]).read_text())
        a = amounts(q["cells"])
        original = amounts(page["cells"])
        assert all(a[k] == original[k] for k in REQUIRED)
        assert all(cell["lines"] and cell["evidence"] for cell in q["cells"].values())
        for key, which in [("value", "cells"), ("prior", "prior")]:
            cash = q["cash_lines"]
            assert isclose(
                cash["opening"][key] + cash["change"][key],
                cash["closing"][key],
                abs_tol=0.005,
            )
            assert q[which]["c_cash_equ_end_period"]["value"] == cash["closing"][key]
        assert b["debt"] == sum(b["debt_items"].values()) + b["extra_long"]
        ebit = (
            a["operate_profit"]
            + a["fin_exp_int_exp"]
            - a["fin_exp_int_inc"]
            - a["oth_income"]
            - a["invest_income"]
            - a["fv_value_chg_gain"]
            - a["asset_disp_income"]
        )
        assert isclose(ebit, b["ebit"], abs_tol=0.01)
        assert (
            b["capital_9m"] == a["capital"] and b["cash"] == a["c_cash_equ_end_period"]
        )
        assert b["basic"] == a["basic_eps"] and b["diluted"] == a["diluted_eps"]
        change = {"001339.SZ": -951730, "000810.SZ": -90000, "688183.SH": 22669833}.get(
            c, 0
        )
        assert b["delta"] + (b["after"]) == change
        assert (
            round(b["market"]["raw"]["total_share"] * 10000)
            == b["market"]["shares"]
            == b["capital_h1"] + change
        )
        assert b["after"] == (-90000 if c == "000810.SZ" else 0)
        paid = {"000810.SZ": 622800, "688183.SH": 129999518.49}.get(c, 0)
        assert b["post_9m_paid"] == paid
        if c == "688183.SH":
            r = p["action"]
            assert (
                isclose(r["gross"] - r["fee"], r["in9"], abs_tol=0.005)
                and r["in9"] == 2519680466.29
            )
        if c == "601798.SH":
            assert b["restated_9m25"] == 985513827.88 and b["old_9m25"] == 588910054.71
            assert not {"q4_25", "q3", "wc_change"}.intersection(b)
            assert not (study / "inputs" / path.name).exists()
        else:
            assert b["prior9"] == p["periods"]["20250930"]["revenue"]
            result = read(study / "results" / path.name)
            bridge = result["tests"]["基档"]["paths"][0]
            assert (
                bridge["debt"] == b["debt"]
                and bridge["paid"] == paid
                and bridge["cash"] == b["cash"]
            )
            assert bridge["shares"] == b["market"]["shares"]
            assert isclose(
                bridge["balance"], b["cash_before_operations"] + bridge["elapsed"]
            )
            trial = read(study / "drivers/results" / path.name)
            assert trial["base"] == result["tests"]["基档"]["value"]
            counts["drivers"] += len(trial["cases"])
        for y, t in p["stats"].items():
            assert t["orgs"] == len({i["org"] for i in t["comparisons"]})
            counts.update(raw=t["raw"], distinct=t["orgs"], complete=len(t["full"]))
        counts.update(companies=1, sources=len(p["sources"]), fields=len(REQUIRED))
        for t in p["sources"].values():
            assert (
                t["status"] == 200
                and t["url"]
                and instant(t["saved_at"]) <= instant(p["reviewed_at"])
            )
            if "index" not in t["id"]:
                assert t["announcement"]
    assert counts == dict(
        raw=9, distinct=9, complete=6, companies=7, sources=36, fields=287, drivers=8
    )
    return dict(counts)


def matrices(study, view, prior):
    source = Path(view["intake"])
    pointers = {r["key"]: r for r in rows(source / "cost-pointers.csv")}
    lines = rows(study / "diagnostics.csv")
    assert (
        len(lines) == 47
        and len(pointers) == 41
        and len({p["code"] for p in pointers.values()}) == 30
    )
    status = Counter()
    missing = Counter()
    for r in lines:
        k, c = r["key"], r["code"]
        z = read(study / "results" / (k + ".json"))
        cond = c in view["condition"]["codes"]
        m = (view["condition"] if cond else view)["items"][c]
        profile = m["profiles"][k]
        file = read(Path(m["source"]))
        assert (
            file["version"]
            == m["version"]
            == profile["model_version"]
            == z["version"]
            == VERSION
        )
        assert file["values"][k] == profile and profile["tests"] == z["tests"]
        assert file["cash_stress"] == m["cash_stress"]
        assert (
            profile["source"]
            == profile["result"]
            == str(study / "results" / (k + ".json"))
        )
        base = z["tests"]["基档"]
        capital = view["capital"]["items"][c]["profiles"][k]
        assert capital["assumptions"] == profile["assumptions"] == z["costs"]["全窗"]
        assert profile["assumptions"]["wacc"] == base["wacc"]
        assert profile["grid"] == capital["sensitivity"]
        assert profile["paths"] == base.get("paths", [])
        assert capital["base"]["value"] == base["value"]
        assert m["published_at"] == view["published_at"]
        frozen = read(study / "forward/frozen" / (c + ".json"))
        assert frozen["valuations"][k]["tests"] == {
            label: t["value"] for label, t in z["tests"].items()
        }
        for side, i in profile["cases"].items():
            assert i["grid"] == [t for t in z["grid"] if t["side"] == side]
            assert all(i[a] == b for a, b in z["sides"][side].items())
        if base["value"] is not None:
            assert f"{base['value']:.6f}" in m["text"]
        if k not in pointers:
            controls = profile["driver_controls"]
            trials = read(Path(controls["source"]))
            for label, test in controls["cases"].items():
                assert trials["cases"][label]["value"] == test["value"]
                assert f"{test['value']:.6f}" in m["text"]
        if k in pointers:
            old = pointers[k]
            current = profile["previous"]
            for a, b in [
                ("value", "value"),
                ("wacc", "wacc"),
                ("g", "g"),
                ("roic", "roic"),
                ("terminal_weight", "tv_weight"),
            ]:
                assert current[a] == float(old[b]), (k, a)
            if "更正矩阵" in old["inputs"]:
                item = prior["condition"]["items"][c]
                assert current["source"] == item["source"]
                q = item["profiles"][k]
                assert q == read(Path(item["source"]))["values"][k]
                for n in ["基档", "折现", "利润率", "占款", "联合", "专项", "专项联合"]:
                    assert (
                        q["tests"][n]["value"]
                        == current["tests"][n]
                        == z["tests"][n]["previous"]
                    )
                    status["r2_tests"] += 1
                for a, b in zip(q["cases"]["基"]["flows"], base["flows"], strict=True):
                    assert (
                        isclose(a["sales"], b["sales"]) and a["margin"] == b["margin"]
                    )
            if base["value"] is not None:
                e = z["effects"]
                assert isclose(
                    e["pure"] + e["reinvestment"] + float(old["value"]), base["value"]
                )
        if len(profile["paths"]) == 2:
            if c == "600309.SH":
                assert m["cash_stress"] == view["recheck"]["items"][c]["cash_stress"]
            for path, payment in zip(profile["paths"], base["payments"], strict=True):
                tag = "已付" if payment["paid"] else "未付"
                cell = m["cash_stress"][k]["不认剩余现等·假设" + tag]
                assert cell["value"] == z["tests"]["余现不认" + tag]["value"]
                assert isclose(path["adjustment"], profile["paths"][0]["adjustment"])
                assert isclose(
                    cell["value"], base["value"] - path["surplus"] / path["shares"]
                )
                assert f"{cell['value']:.6f}" in m["text"]
                status["payment_branches"] += 1
        for t in z["grid"]:
            status["grid"] += 1
            if t["value"] is None:
                missing[t["reason"]] += 1
                assert t["covers"] is None
                continue
            assert t["covers"] == (t["value"] >= z["price"])
            assert t["wacc"] > t["g"] and t["roic"] > t["g"]
            assert isclose(t["parts"]["sum"], t["terminal"], rel_tol=1e-8)
            if t["rule"] == "联动":
                assert isclose(t["terminal"], t["last"] * (1 + t["g"]) / t["wacc"])
            if t["value"] <= 0:
                status["nonpositive"] += 1
                assert t["safety"] is None
            status["valid"] += 1
        for t in z["tests"].values():
            if "reverse" in t:
                inv = t["reverse"]
                status[inv["status"]] += 1
                if "check" in inv:
                    assert isclose(inv["check"], z["price"], abs_tol=1e-8)
    assert status["r2_tests"] == 63 and status["grid"] == len(
        rows(study / "sensitivity.csv")
    )
    return dict(status=status, missing=missing)


def replay(directory, view):
    audit = read(directory / "value-tracking.json")["financial_audit"]
    receipt = read(directory / "receipt.json")
    assert receipt["not_published"] and receipt["outlook_at"] == view["published_at"]
    report = (directory / "original-report.md").read_text()
    assert view["recheck"]["text"] in report
    for name in ["observation", "condition", "capital", "recheck"]:
        assert audit[name] == view[name]
    assert audit["outlook"]["items"] == view["items"]
    event = instant(view["published_at"])
    frozen = read(directory / "company-packs-frozen.json")
    after = read(directory / "company-packs.json")
    codes = {p["code"] for p in after}
    assert (
        set(view["capital"]["codes"]) <= codes
        and "000028.SZ" in codes
        and "000425.SZ" in codes
    )
    for a, b in zip(frozen, after, strict=True):
        c = b["code"]
        assert a["code"] == c

        def layers(stamp):
            return visible_layers(
                view, view["epoch"], view["day"], c, stamp.isoformat()
            )

        assert not layers(event - timedelta(microseconds=1))
        for k, row in layers(event).items():
            assert k not in a and row == b[k] and row["text"] in report, (c, k)
            assert row == audit[k.removesuffix("_research")]["items"][c]
    return len(codes)


def verify(out):
    study = out / "study"
    view = read(study / "published.json")
    prior = read(Path(view["parent"]))
    old_reader = read(Path(view["parent"]).parent / "forward/reader/published.json")
    assert old_reader["version"] == prior["version"] == "mt1.v2.11.1"
    assert old_reader["published_at"] < view["published_at"]
    assert "688580.SH" not in old_reader["codes"]
    first = read(out / "first/published.json")
    last = read(study / "forward/reader/published.json")
    assert view["published_at"] < first["published_at"] < last["published_at"]
    assert (
        view["observation_start"]
        == first["observation_start"]
        == last["observation_start"]
    )
    for name in ["condition", "recheck", "capital", "items"]:
        assert last[name] == first[name] == view[name]
    assert (
        last["observation"]["summary"]["targets"]
        == first["observation"]["summary"]["targets"]
        == 1702
    )
    assert last["observation"]["summary"]["anchors"] == 0
    assert len(view["observation"]["items"]) == 450
    for c, r in last["observation"]["items"].items():
        assert (
            r["source"]
            == view["observation"]["items"][c]["source"]
            != prior["observation"]["items"][c]["source"]
        )
    ranks = read(study / "comparison.json")
    assert ranks["added"] == ["688580.SH"]
    assert ranks["全可比"]["size"] == 21 and ranks["交集"]["size"] == 20
    assert ranks["全可比"]["budget"] == ranks["交集"]["budget"] == 10
    assert not set(ranks["全可比"]["order"]).intersection(view["condition"]["codes"])
    assert set(view["condition"]["codes"]) - set(prior["condition"]["codes"]) == {
        "001339.SZ",
        "000810.SZ",
        "002531.SZ",
        "002999.SZ",
        "688183.SH",
    }
    assert len(view["condition"]["codes"]) == 13
    cap = view["capital"]
    assert (
        len(cap["items"]) == 37
        and len(cap["diagnostic_codes"]) == 30
        and len(cap["added_codes"]) == 7
    )
    assert set(cap["diagnostic_codes"]).isdisjoint(cap["added_codes"])
    assert len(cap["modeled_codes"]) == 36
    assert (
        view["observation_start"]
        == last["observation"]["summary"]["visible_at"]
        <= view["published_at"]
    )
    assert view["summary"]["before"] == prior["v211"]["sets"]
    for n, both in [("450", 43), ("431", 39)]:
        row = view["summary"]["after"][n]
        assert sum(row["layers"].values()) == int(n)
        assert row["protected"] == 16 and row["both"] == both
    receipt = dict(
        at=now(),
        filings=filings(study),
        matrix=matrices(study, view, prior),
        previous=replay(out / "replay-r2", old_reader),
        published=replay(out / "replay", view),
        latest=replay(out / "replay-latest", last),
        independent=independent(out, prior),
    )
    atomic_json(out / "verification.json", receipt)
    return receipt


if __name__ == "__main__":
    print(verify(Path(sys.argv[1]).resolve()))
