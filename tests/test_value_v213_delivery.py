"""开发核验：仅作独立交付取证；不接入 发布、任务恢复或读端。"""

import csv
import json
from collections import Counter
from datetime import date, timedelta
from math import isclose
from pathlib import Path


def load(p):
    return json.loads(p.read_text())


def table(path):
    return list(csv.DictReader(path.open(encoding="utf-8-sig")))


def eq(a, b):
    assert isclose(a, b, abs_tol=1e-7, rel_tol=1e-10), (a, b)


def risk(root, c):
    # 从原页重建，市场用已提供的逐日涨跌百分点，不调生产收益与回归函数。
    plan = load(root / "plan.json")
    index = load(Path(plan["intake"]) / "index.json")
    ymd = {
        r[0]: r[3] for r in index["data"] if r[0] >= "20231222" and r[0] != "20260912"
    }
    raw = load(root / "risk/inputs" / f"{c}.json")
    old = load(Path(plan["s"]) / "beta/panel.json")
    prices = {}
    if c in ("600210.SH", "000419.SZ"):

        def page(ep):
            return {
                row[1]: row[2]
                for row in load(root / "pages" / f"{c}-{ep}.json")["body"]["data"][
                    "items"
                ]
            }

        closes = page("daily")
        factors = page("adj_factor")
        for d, v in closes.items():
            if d in ymd:
                prices[d] = v * factors[d]
        for d, r in old["tapes"][c].items():
            prices[d] = r["close"] * r["factor"]
    else:
        for d, r in raw["facts"]["tape"].items():
            if r["vol"] and r["factor"]:
                prices[d] = r["close"] * r["factor"]
    days = sorted(ymd)
    xy = [
        (ymd[d], 100 * (prices[d] / prices[b] - 1))
        for b, d in zip(days, days[1:])
        if b in prices and d in prices
    ]
    sx = sum(x for x, y in xy)
    sy = sum(y for x, y in xy)
    n = len(xy)
    beta = (sum(x * y for x, y in xy) * n - sx * sy) / (
        sum(x * x for x, y in xy) * n - sx * sx
    )
    actual = load(root / "risk/results" / f"{c}.json")["windows"]["3Y"]["daily"]
    eq(actual["beta"], beta)
    assert n == actual["n"]
    return beta


def raw(r, k):
    field = r[k]
    if field["raw"] == "":  # 勾稽明确排除，不以表格空白自动补值
        assert field["excluded"], k
        return 0
    return float(field["raw"].replace(",", ""))


def wc(cells, prefix=""):
    add = "accounts_receiv notes_receiv receiv_financing contract_assets prepayment inventories"
    less = "acct_payable notes_payable contract_liab payroll_payable"
    return sum(raw(cells, prefix + k) for k in add.split()) - sum(
        raw(cells, prefix + k) for k in less.split()
    )


def ebit(cells):
    return (
        raw(cells, "operate_profit")
        + raw(cells, "fin_exp_int_exp")
        - sum(
            raw(cells, k)
            for k in "fin_exp_int_inc oth_income invest_income fv_value_chg_gain asset_disp_income".split()
        )
    )


def manual(root, c):
    beta = risk(root, c)
    paper = load(root / f"papers/{c}.json")
    h = paper["cells"]
    q = paper["q3"]["cells"]
    prior = load(Path(load(root / "plan.json")["s"]) / f"inputs/{c}.json")["facts"]
    op = prior["old"]["flows"]["基"]  # 经营外生锚仅取原收入，不读预测现金流
    revenue = raw(q, "revenue")
    price = prior["x"]["price"]
    ttm = (
        revenue
        + prior["x"]["periods"]["20251231"]["revenue"]
        - prior["x"]["periods"]["20250930"]["revenue"]
    )
    shares = raw(q, "capital")
    d = sum(
        raw(q, k)
        for k in [
            "st_borr",
            "lt_borr",
            "lease_liab",
            "non_cur_liab_due_1y",
            "bond_payable",
        ]
    )
    mv = shares * price
    cash = raw(q, "c_cash_equ_end_period")
    nci = raw(q, "minority_int")
    tax = raw(q, "income_tax") / raw(q, "total_profit")
    interest = raw(q, "fin_exp_int_exp")
    kd = interest * 4 / 3 / d
    ke = 0.015497 + 0.0514 * beta
    w = (ke * mv + kd * d * (1 - tax)) / (mv + d)
    begin = wc(h, "opening.") + raw(h, "opening.ap_project")
    end = wc(h) + raw(h, "ap_project")
    da = sum(
        raw(h, k)
        for k in "depr_fa_coga_dpba use_right_asset_dep amort_intang_assets lt_amort_deferred_exp".split()
    )
    lease = raw(h, "rou_new")
    capex = raw(h, "c_pay_acq_const_fiolta")
    history = (
        ebit(h) * (1 - raw(h, "income_tax") / raw(h, "total_profit"))
        + da
        - capex
        - lease
        - (end - begin)
    )
    eq(history, paper["history"]["fcff"])
    da_rate = da / raw(h, "revenue")
    rent = lease / raw(h, "revenue")
    fixed = raw(q, "fixed") + raw(q, "intangibles")
    work = wc(q) + raw(h, "ap_project")
    m = ebit(q) / revenue
    reserve = (revenue * (1 - m - da_rate)) / 9
    ret = m * ttm * (1 - tax) / (fixed + raw(q, "use_right_assets") + max(work, 0))
    if c == "600210.SH":
        assets = 249000000 + 827700000 + 182000000 + raw(q, "lt_eqt_invest")
        net = assets - 71640560.76
        label = "含长投税后"
    else:
        assets = 123321299 * 9.71 + 76000000 * 1.8877
        net = assets - 217590007.89 - 123321299 * (9.71 - 8.71) * 0.25
        label = "九月税后"
    eq(assets, raw(q, "oth_eq_invest") + raw(q, "lt_eqt_invest"))
    actual = load(root / f"model/results/{c}.json")["windows"]["3Y"]["全窗"]
    eq(actual["capital"]["wacc"], w)
    out = dict(
        beta=beta,
        ke=ke,
        kd=kd,
        tax=tax,
        wacc=w,
        shares=shares,
        market=mv,
        opening=begin,
        h1=end,
        fcff_h1=history,
        ebit9=ebit(q),
        retention=reserve,
        debt=d,
        cash=cash,
        nci=nci,
        asset=assets,
        net=net,
        price=price,
    )
    for tag, shock in [("基档", 0), ("联合", 0.01)]:
        rate = w + shock
        stream = []
        g = 0.015497
        for i, r in enumerate(op):
            annual = r["annual"]
            sales = annual - revenue if not i else annual
            days = (date(2026 + i, 12, 31) - date(2026, 12, 25)).days
            change = annual - (op[i - 1]["annual"] if i else ttm)
            delta = change * work / ttm
            n = sales * (m - shock) * (1 - tax)
            if not i:
                cap = (
                    sales
                    * (raw(q, "c_pay_acq_const_fiolta") - capex)
                    / (revenue - raw(h, "revenue"))
                )
                reinvest = cap + delta + sales * (rent - da_rate)
            else:
                reinvest = delta + max(change, 0) * fixed / ttm
            weight = max(i - 3, 0) / 2
            if weight:
                reinvest = (1 - weight) * reinvest + weight * n * g / (
                    weight * w + (1 - weight) * ret
                )
            fcff = n - reinvest
            if not i:
                balance = (
                    cash
                    + (fcff - interest / 3 * (1 - tax)) * 86 / 92
                    - (ttm * 30 / 365 if shock else 0)
                )
            stream.append(
                dict(
                    days=days,
                    nopat=n,
                    reinvestment=reinvest,
                    fcff=fcff,
                    pv=fcff * (1 if i else 6 / 92) / (1 + rate) ** (days / 365),
                )
            )
        tv = n * (1 + g) * (1 - g / w) / (rate - g) / (1 + rate) ** (days / 365)
        ev = tv + sum(z["pv"] for z in stream)
        bridge = balance - reserve - d - nci
        total = ev + bridge + assets
        need = mv - ev - bridge
        z = actual["operating"][tag]
        for left, right in zip(stream, z["flows"], strict=True):
            eq(left["fcff"], right["fcff"])
        eq(total / shares, z["value"])
        eq(tv, z["terminal_pv"])
        az = next(
            r
            for r in actual["assets"]
            if r["asset"] == label and r["recognize_cash"] and r["stress"] == tag
        )
        eq(az["value"], (ev + bridge + net) / shares)
        eq(az["required_net"], need)
        out[tag] = dict(
            stream=stream,
            tv=tv,
            ev=ev,
            balance=balance,
            bridge=bridge + assets,
            equity=total,
            per_share=total / shares,
            min_net=need,
            tax_case=(ev + bridge + net) / shares,
            covers=total >= mv,
            net_covers=net >= need,
        )
    return out


def delivery(root):
    from mt1.value_outlook_report import visible_layers
    from mt1.review_time import instant

    receipt = load(root / "receipt.json")
    result = {c: manual(root, c) for c in ["600210.SH", "000419.SZ"]}
    for c in ["600309.SH", "000729.SZ", "300832.SZ"]:
        risk(root, c)
    grid = table(root / "grid.csv")
    coords = {
        (t["key"], t["window"], t["cost"], t["side"], t["g"], t["rule"]) for t in grid
    }
    assert len(coords) == len(grid) == receipt["grid"]["planned"]
    for row in grid:
        if row["computed"] == "False":
            assert not row["wacc"] and not row["value"] and row["reason"]
        elif not row["value"]:
            assert row["reason"]
        elif float(row["value"]) <= 0:
            assert not row["safety"]
    rev = Counter()
    for r in (root, root / "extension"):
        for p in (r / "model/results").glob("*.json"):
            for rates in load(p)["windows"].values():
                for t in rates.values():
                    for test in t.get("tests", {}).values():
                        if "reverse" not in test:
                            continue
                        q = test["reverse"]
                        rev[q["status"]] += 1
                        if q["status"] == "唯一":
                            eq(q["residual"], 0)
    view = load(root / "published.json")
    origin = load(Path(load(root / "plan.json")["b"]) / "published.json")
    before = instant(view["published_at"]) - timedelta(microseconds=1)
    assert not visible_layers(view, view["epoch"], view["day"], "000419.SZ", before)
    assert (
        view["observation_start"]
        == origin["observation_start"]
        == "2026-12-27T16:30:56.983010+08:00"
    )
    reads = []
    for label, path in [("first", root), ("next", root / "forward/reader")]:
        v = load(path / "published.json")
        n = 0
        for c, item in v["observation"]["items"].items():
            assert item["source"] == origin["observation"]["items"][c]["source"]
            frozen = load(Path(item["source"]))
            for i, (t, p) in enumerate(
                zip(frozen["targets"], item["progress"]["targets"], strict=True)
            ):
                n += 1
                assert (
                    p["target"] == item["source"] + f"#/targets/{i}"
                    and p["point"] == t["point"]
                )
                assert p["registered_at"] == frozen["registered_at"]
        assert n == 1702
        folder = root / ("replay-" + label)
        audit = load(folder / "value-tracking.json")["financial_audit"]
        report = (folder / "original-report.md").read_text()
        packs = load(folder / "company-packs.json")
        rc = load(folder / "receipt.json")
        assert rc["not_published"] and v["published_at"] == rc["outlook_at"]
        for pack in load(folder / "company-packs-frozen.json"):
            assert not any(
                k in pack
                for k in [
                    "capital_research",
                    "observation_research",
                    "outlook_research",
                    "condition_research",
                ]
            )
        for pack in packs:
            c = pack["code"]
            for section in (
                "condition",
                "outlook",
                "observation",
                "capital",
                "recheck",
            ):
                obj = v if section == "outlook" else v[section]
                if c not in obj["items"]:
                    continue
                shown = pack[section + "_research"]
                assert shown == obj["items"][c] == audit[section]["items"][c]
                assert shown["text"] in report, (label, c, section)
        reads.append(
            dict(at=v["published_at"], n=len(packs), readers=rc["readers"], targets=n)
        )
    listing = table(root / "cohort.csv")
    assert len(listing) == 450 and sum(r["group"] == "new" for r in listing) == 431
    assert all(not r["rank"] for r in listing if r["layer"] != "完整基档")
    assert all(not r["change"] for r in listing if not r["prior_rank"])
    assert sum(r["protected"] == "True" for r in listing) == 16
    return dict(
        examples=result,
        reverse=rev,
        reads=reads,
        coordinates=len(coords),
        checks=annex(root, listing),
    )


def annex(root, listing):
    # 非运行路径。从各自窗口的现金流、税、债务和桥重算每条资产压力，不借全窗差额。
    total = 0
    for c in ("600210.SH", "000419.SZ"):
        paper = load(root / "papers" / f"{c}.json")
        q = paper["q3"]["cells"]
        model = load(root / "model/results" / f"{c}.json")
        eq(paper["parent"], raw(q, "equity") - raw(q, "minority_int"))
        if c == "000419.SZ":
            cash_in = paper["documents"]["1225619568"]["lines"]["10:11"]
            proceeds = float(cash_in.split()[-1].replace(",", ""))
            eq(paper["details"]["sale_received"], 114000000 * 1.8877)
            eq(
                round((proceeds - paper["details"]["sale_received"]) / 10000, 2)
                * 10000,
                paper["details"]["liquidation_approx"],
            )
            eq(sum(paper["details"]["dividends"]), raw(q, "invest_income"))
            eq(
                paper["details"]["market"]["20260630"] + 76000000 * 1.8877,
                raw(paper["cells"], "oth_eq_invest"),
            )
        for rates in model["windows"].values():
            for window in rates.values():
                for v in window.get("assets", []):
                    if v["value"] is None:
                        continue
                    t = window["operating"][v["stress"]]
                    b = t["paths"][0]
                    free = b["balance"] - b["reserve"]
                    if not v["recognize_cash"]:
                        free = min(0, free)
                    eq(v["free"], free)
                    rate = t["wacc"]
                    last = t["flows"][-1]
                    ev = sum(
                        f["future"] / (1 + rate) ** (f["days"] / 365)
                        for f in t["flows"]
                    )
                    ev += (
                        last["nopat"]
                        * (1 + t["g"])
                        * (1 - t["g"] / t["roic"])
                        / (rate - t["g"])
                        / (1 + rate) ** (last["days"] / 365)
                    )
                    eq(ev, v["ev"])
                    base = ev + free - b["debt"] - b["nci"]
                    eq(v["value"], (base + paper["assets"][v["asset"]]) / b["shares"])
                    eq(v["required_net"], model["price"] * b["shares"] - base)
                    assert v["covers"] == (v["net"] >= v["required_net"])
                    if c == "000419.SZ" and "专项" in v["stress"]:
                        assert v["net"] == 0
                    total += 1
    assert total == len(table(root / "assets.csv"))
    comparison = load(root / "comparison.json")
    for label, n in (("全可比", 22), ("交集", 21)):
        study = comparison[label]
        assert len(study["order"]) == n and study["top"] == study["order"][:10]
        for ref in study["control"].values():
            assert len(ref["top"]) == 10 and set(ref["top"]) <= set(study["order"])
            assert set(ref["overlap"]) == set(ref["top"]) & set(study["top"])
    assert {r["code"] for r in listing if r["rank"]} == set(
        comparison["全可比"]["order"]
    )
    return dict(
        assets=total,
        ranked=len(comparison["全可比"]["order"]),
        common=len(comparison["交集"]["order"]),
    )


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    receipt = delivery(root)
    (root / "verification.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2)
    )
    print(receipt["reads"], receipt["reverse"])
