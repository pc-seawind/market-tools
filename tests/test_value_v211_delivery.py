"""开发复算及发布边界；只读研究结果，不调估值器、生产写端或行情接口。

PYTHONPATH=. python3 tests/test_value_v211_delivery.py STUDY REPLAY NEW_OUT
"""

import csv
import sys
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal as D
from math import isclose
from pathlib import Path
from statistics import median, covariance, variance

from mt1.action_integration import value_material
from mt1.action_report import report_sections
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_daily import ROOT
from mt1.value_financial_report import company_line
from mt1.value_shadow import company_pack


def near(a, b):
    assert isclose(a, b, abs_tol=1e-6, rel_tol=1e-11), (a, b)


def denominator(root, view):
    with (root / "cohort.csv").open(encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    mother = read(Path(view["parent"]))
    assert view["summary"] == mother["summary"] and view["items"] == mother["items"]
    c = set(view["condition"]["items"])
    a = set(view["recheck"]["base_codes"])
    r = set(view["recheck"]["rankable_codes"])
    assert len(c) == 8 and len(a) == 22 and len(r) == 21 and r < a
    layers = mother["summary"]["classification"]
    for group, expected in [
        (rows, [450, 118, 53, 131, 36, 138, 43]),
        ([t for t in rows if t["group"] == "new"], [431, 114, 49, 127, 32, 134, 39]),
    ]:
        codes = {x["code"] for x in group}

        def yes(field):
            return {x["code"] for x in group if x[field] == "True"}

        hist, book, add = yes("historical"), yes("bridge"), yes("new_bridge")
        assert add <= hist - book and book | add == yes("after_bridge")
        assert yes("after_both") == hist & (book | add)
        fin = {k for k in codes if layers[k] == "仅财务"}
        missing = {k for k in codes if layers[k] == "不可估"}
        assert len(codes) == len(group) and codes == a | c | fin | missing
        assert len(codes) == len(a) + len(c) + len(fin) + len(missing)
        assert [
            len(k)
            for k in [
                codes,
                fin,
                hist,
                book,
                hist & book,
                book | add,
                hist & (book | add),
            ]
        ] == expected
        assert len(yes("protected")) == 16 and len(yes("protected") & fin) == 5
        assert yes("study") == set(mother["items"]) and len(yes("study")) == 26
        assert yes("base") == a and yes("rankable") == r
    files = [read(p) for p in (root / "coverage").glob("*.json")]
    parts = Counter(x["summary"]["subset"] for x in files)
    assert parts == {
        "账面桥": 49,
        "历史条件": 37,
        "原条件保护": 5,
        "缺权益桥": 17,
        "旧独立样本": 4,
        "已入研但无完整基档": 4,
        "缺后续证据": 2,
    }
    assert {x["summary"]["code"] for x in files} == {
        k for k in layers if layers[k] == "仅财务"
    }
    assert set(view["observation"]["items"]) == set(layers)
    for x in files:
        code = x["summary"]["code"]
        assert x["scope"] == "合并" and x["currency"] == "CNY" and x["unit"] == "元"
        assert x["periods"] == ["20260630", "20251231"]
        assert x["document"]["source"] and x["document"]["first_seen_at"]
        assert read(root / "gates" / (code + ".json"))["code"] == code
    return dict(parts=parts, sets=view["v211"]["sets"])


def books(root):
    def entry(c):
        return read(root / "coverage" / (c + ".json"))

    def june(c):
        return entry(c)["increment"]["periods"]["20260630"]

    sk = june("000810.SZ")
    debt = sum(
        map(
            D,
            ["2908176915.69", "9940000", "53256669.96", "22702565.99", "-47570722.51"],
        )
    )
    assert debt == D(sk["book"]["debt"])
    cash = D("2098256443.65") - D("83348572.11") - D("130064660.12")
    assert cash == D(sk["cash"])
    assert cash + D("357990390.63") - debt + D("44333723.73") == D(
        sk["book"]["adjustment"]
    )
    ts = june("002531.SZ")
    rent = D("1035990359.68") - D("132279405.42")
    assert D(ts["extra_long"]) == rent
    total = rent + sum(
        map(D, ["3197636526.43", "9047149853.42", "1744048460.26", "82688279.71"])
    )
    assert total == D(ts["book"]["debt"])
    assert total - D("574885060.13") == D(ts["book"]["net_debt"])
    unavailable = sum(
        map(
            D,
            [
                "20586240.98",
                "7697956.33",
                "10556895",
                "909737.21",
                "4300000",
                "92553.15",
            ],
        )
    )
    assert D("309856884.46") - unavailable == D(june("601798.SH")["cash"])
    for p in entry("688183.SH")["increment"]["periods"].values():
        assert D(p["nci"]) == 0 and p["nci_derived"]
    for c, sign in [("300660.SZ", -1), ("688472.SH", 1)]:
        assert D(june(c)["residual"]) == D("0.01") * sign and "book" not in june(c)
    for p in entry("600519.SH")["increment"]["periods"].values():
        assert D(p["details"]["cash_residual"]) == 0 and "book" not in p
    h = entry("000028.SZ")["conditional_history"]
    zero = (
        776731961.01 * (1 - 0.2170535679997139)
        + 654956517.76
        - 59415362.07
        - (11918891105.23 - 10314480320.74)
    )
    near(h["cases"][0]["fcff"], zero)
    near(h["cases"][1]["fcff"], zero - 436102479.02)
    return dict(
        skyworth=str(debt),
        tianshun=str(total),
        lanke=str(unavailable),
        guoyao=[zero, zero - 436102479.02],
    )


def independent(t, x, a, m=None):
    w, g, roc = t["wacc"], t["g"], t["roic"]
    rows = t["flows"]
    b = t["paths"][0]
    adjustment = b["balance"] - b["reserve"] + b["nonop"] - b["nci"] - b["debt"]
    near(adjustment, b["adjustment"])
    pv = 0
    for i, r in enumerate(rows):
        factor = (1 + w) ** (-r["days"] / 365)
        ebit = (r["margin"] if not i or m is None else m) * r["sales"]
        nopat = ebit - max(0, ebit) * a["tax"]
        future = (nopat * (1 - r["variable"]) - r["fixed"]) if i else r["fcff"] * 6 / 92
        if m is None:
            near(future, r["future"])
            near(nopat + r["da"] - r["capex"] - r["lease"] - r["delta_wc"], r["fcff"])
        pv += future * factor
    terminal = nopat * (1 + g) * (1 - g / roc) / (w - g)
    if m is None:
        near(terminal, t["terminal"])
        near(terminal * factor / (pv + terminal * factor), t["weight"])
        if w == roc:
            near(terminal, nopat * (1 + g) / w)
    value = (pv + terminal * factor + adjustment) / x["shares"]
    if m is None:
        near(value, t["value"])
        near(1 - x["price"] / value, t["safety"])
        assert t["covers"] == (value >= x["price"])
    else:
        near(value, x["price"])
    return value


def new_costs(root):
    values = {}
    for file in (root / "added-cost/inputs").glob("*.json"):
        x = read(file)["facts"]
        c = x["code"]
        rows = x["early"]["samples"][c] + x["risk"]["samples"][c]
        z = read(root / "added-cost/results" / file.name)
        beta = []
        for n in (60, 120, 180):
            _, market, stock = zip(*rows[-n:], strict=True)
            slope = covariance(market, stock) / variance(market)
            near(z["windows"][str(n)]["beta"], slope)
            beta.append(slope)
        rate = 2 * x["interest"] / ((x["debt"] + x["opening_debt"]) / 2)
        ke = 0.015497 + median(beta) * 0.0514
        value = (x["market"] * ke + x["debt"] * rate * (1 - x["tax"] / x["pretax"])) / (
            x["market"] + x["debt"]
        )
        near(z["tests"]["issuer"]["wacc"], value)
        values[c] = value
    assert len(values) == 7
    return values


def models(root):
    checks = {}
    for path in sorted((root / "cost/results").glob("*.json")):
        z = read(path)
        job = read(root / "cost/inputs" / path.name)["facts"]
        x, a = job["x"], job["a"]
        c = x["code"]
        p = x["periods"]
        q4 = []
        for y in ["2023", "2024", "2025"]:
            f, q = p[y + "1231"], p[y + "0930"]
            q4.append(
                (
                    f["grossprofit_margin"] * f["revenue"]
                    - q["grossprofit_margin"] * q["revenue"]
                )
                / (f["revenue"] - q["revenue"])
                / 100
            )
        near(median(q4) - p["20260930"]["grossprofit_margin"] / 100, z["shift"]["q4"])
        if c == "000680.SZ":
            near(
                1.2203 / (p["20260630"]["revenue"] / p["20250630"]["revenue"]),
                job["main"]["path"]["tilt"],
            )
        b = median(s["beta"] for s in x["windows"].values())
        e = x["market_equity"]
        w = (e * (0.015497 + b * 0.0514) + x["interest"] * 4 / 3 * (1 - a["tax"])) / (
            e + x["debt"]
        )
        t = z["tests"]["基档"]
        near(w, t["wacc"])
        near(w, t["roic"])
        for k in ("基档", "折现", "利润率", "占款", "联合", "专项", "专项联合"):
            case = z["tests"][k]
            near(case["wacc"], w + (0.01 if k in ("折现", "联合", "专项联合") else 0))
            extra = x["ttm"] * 30 / 365 if k in ("占款", "联合", "专项联合") else 0
            loss = (
                z["specific"]
                if k.startswith("专项")
                else 0.01
                if k in ("利润率", "联合")
                else 0
            )
            for base, line in zip(t["flows"], case["flows"], strict=True):
                near(line["margin"], base["margin"] - loss)
            a0 = case["paths"][0]
            near(a0["extra_wc"], extra)
            div = 281853934.1 if c == "000729.SZ" else 0
            elapsed = (
                (case["flows"][0]["fcff"] - x["interest"] * (1 - a["tax"]) / 3)
                * 86
                / 92
            )
            if c == "600309.SH":
                proxy = 5684383.56 / 3 * 86 / 92
                elapsed += proxy * (1 - a["tax"]) + 2423342.47 * a["tax"]
            near(a0["balance"], x["cash"] + elapsed - div - extra)
            if c == "600309.SH":
                a1 = case["paths"][1]
                near(a0["debt"], x["debt"] + 708107726.03 - 705684383.56)
                near(a0["debt"] - a1["debt"], 708107726.03)
                near(a0["balance"] - a1["balance"], 708107726.03)
                near(a0["adjustment"], a1["adjustment"])
            independent(case, x, a)
            independent(case, x, a, case["reverse"]["margin"])
        d = z["effects"]
        near(
            d["old"] + d["pure"] + d["linked"] + d["operations"] + d["new_facts"],
            t["value"],
        )
        checks[path.stem] = dict(
            wacc=w,
            tv_weight=t["weight"],
            value=t["value"],
            safety=t["safety"],
            joint=z["tests"]["联合"]["value"],
            reverse=t["reverse"]["margin"],
        )
    assert len(checks) == 9
    return checks


def readers(root, replay, out, view):
    rec = read(replay / "receipt.json")
    assert rec["not_published"] and rec["outlook_at"] == view["published_at"]
    ready = read(Path(rec["source"]) / "receipt.json")["registered"]
    after = read(replay / "company-packs.json")
    at = datetime.fromisoformat(view["published_at"]) - timedelta(microseconds=1)
    early = out / "early"
    early.mkdir()
    tracking = value_material(
        early, note_at=view["note_at"], outlook=view, research_at=at.isoformat()
    )
    assert (
        "observation" not in tracking["financial_audit"]
        and "note_audit" in tracking["financial_audit"]
    )
    packs = [
        company_pack(
            ROOT,
            ready,
            dict(code=p["code"], selection=p["selection"]),
            research_at=at,
            outlook=view,
        )
        for p in after
    ]
    atomic_json(early / "company-packs.json", packs)
    assert not any("observation_research" in p for p in packs)
    empty = early / "empty.md"
    empty.write_text("")
    section = early / "companies.md"
    section.write_text("\n\n".join(company_line(p) for p in packs))
    (early / "original-report.md").write_text(
        report_sections(empty, empty, section, tracking=tracking)
    )
    for name in ("original-report.md", "value-tracking.md"):
        assert "V2.11" not in (early / name).read_text()
        txt = (replay / name).read_text()
        for p in after:
            assert p["observation_research"]["text"] in txt
            key = {
                "688183.SH": "recheck",
                "000810.SZ": "recheck",
                "601579.SH": "outlook",
            }.get(p["code"])
            if p["code"] in ("000680.SZ", "000729.SZ", "600309.SH"):
                key = "condition"
            if key:
                assert p[key + "_research"]["text"] in txt
    return dict(
        at=at.isoformat(),
        visible=view["published_at"],
        readers=rec["readers"],
        not_published=True,
        companies=rec["companies"],
    )


if __name__ == "__main__":
    root, replay, out = map(Path, sys.argv[1:])
    view = read(root / "published.json")
    result = dict(
        coverage=denominator(root, view),
        balance=books(root),
        model=models(root),
        added_cost=new_costs(root),
    )
    out.mkdir()
    result["readers"] = readers(root, replay, out, view)
    atomic_json(out / "verification.json", result)
    print(result)
