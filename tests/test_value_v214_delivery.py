"""仅开发验算：直接读发行档案，不导入估值、观察或发布实现。"""

import csv
from datetime import date
import gzip
import json
from math import isclose
from pathlib import Path

SLOTS = [("3Y", "全窗"), ("5Y", "全窗"), ("3Y", "周频"), ("5Y", "周频")]


def load(path):
    return json.loads(path.read_text())


def table(path):
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def eq(a, b):
    assert isclose(a, b, rel_tol=1e-10, abs_tol=1e-5), (a, b)


def independent(x, op, beta, paid, loss, days, bump):
    """只拿年销售/经营率输入。独立展开期间、压力、净再投、终值和金额桥。"""
    t = x["tax"]
    d = x["debt"]
    e = x["market_equity"]
    ke = 0.015497 + 0.0514 * beta
    w = (ke * e + x["interest"] * 4 / 3 * (1 - t)) / (d + e)
    rate = w + bump
    g = 0.015497
    prior = x["ttm"]
    wc = x["gross_wc"] + x["project_h1"]
    assets = x["productive"]
    da = x["history"]["da"] / x["h1_sales"]
    rent = x["history"]["lease"] / x["h1_sales"]
    ar = x["ttm"] * days / 365
    reserve = (x["sales"] - x["ebit"] - x["sales"] * da) / 9
    efficiency = (
        x["ebit"] / x["sales"] * x["ttm"] * (1 - t) / (max(0, wc) + assets + x["rou"])
    )
    stream = []
    for i, r in enumerate(op):
        sales = r["annual"] - (0 if i else x["sales"])
        change = r["annual"] - prior
        prior = r["annual"]
        profit = sales * (r["margin"] - loss)
        n = profit * (1 - t if profit > 0 else 1)
        inv = change * wc / x["ttm"]
        if i:
            inv += max(0, change) * assets / x["ttm"] + sales * max(0, rent - da)
        else:
            inv += sales * (
                (x["capex"] - x["history"]["capex"]) / (x["sales"] - x["h1_sales"])
                + rent
                - da
            )
        if i == 4:
            inv = 0.5 * (
                inv + max(n, 0) * g / ((efficiency + w) / 2 if efficiency > 0 else w)
            )
        if i == 5:
            inv = max(n, 0) * g / w
        cf = n - inv
        if i == 0:
            balance = (
                x["cash"] - paid + (cf - x["interest"] / 3 * (1 - t)) * 86 / 92 - ar
            )
        factor = (1 + rate) ** (
            -(date(2026 + i, 12, 31) - date(2026, 12, 25)).days / 365
        )
        stream.append(cf * factor * (1 if i else 6 / 92))
    tv = n * (1 + g) * (1 - g / w) / (rate - g) * factor
    ev = sum(stream) + tv
    free = balance - reserve
    need = x["price"] * x["shares"] - ev - free + d + x["nci"]
    value = (ev + free + x["nonop"] - d - x["nci"]) / x["shares"]
    return dict(
        wacc=w,
        free=free,
        explicit=sum(stream),
        terminal_pv=tv,
        required=need,
        ev=ev,
        value=value,
    )


def legacy(root, parent):
    rows = table(root / "annex/asset-cross.csv")
    results = {}
    for c in ("600210.SH", "000419.SZ", "300832.SZ"):
        t = load(parent / f"model/inputs/{c}.json")["facts"]
        actual = load(parent / f"model/results/{c}.json")
        x = t["x"]
        out = []
        if c == "600210.SH":
            eq(338668874.83 + 14027993.22 - 18437970, 334258898.05)
            eq(round(298515900 / 16562301 * 18437970, 2), 332322616.81)
            net = (
                249000000
                + 827700000
                + 182000000
                - (130250000 + 152700000 + 3612243.04) * 0.25
                + 332322616.81
            )
            label = "权益工具税后+新材出表重估额"
        if c == "000419.SZ":
            qty = 123321299
            basis = qty * 8.71 - 842587311.49
            eq(114000000 * 1.8877, 215197800)
            other = 76000000 * 1.8877 - 27772720 / 4
            net = qty * 10.24 - (qty * 10.24 - basis) / 4 + other
            label = "20261225逐项税后"
        for period, method in SLOTS:
            case = actual["windows"][period][method]
            z = case["tests"]["联合"]
            paid = 937885436.4 if c == "300832.SZ" else 0
            hand = independent(
                x,
                t["old"]["flows"]["基"],
                case["capital"]["beta"],
                paid,
                0.01,
                30,
                0.01,
            )
            for k in ("value", "terminal_pv", "explicit", "ev"):
                eq(hand[k], z[k])
            hand["covers"] = hand["value"] >= x["price"]
            if c != "300832.SZ":
                for keep in (True, False):
                    row = next(
                        i
                        for i in rows
                        if i["code"] == c
                        and i["window"] == period
                        and i["cost"] == method
                        and i["stress"] == "联合"
                        and i["asset"] == label
                        and i["recognize_cash"] == str(keep)
                        and i["origin"] == "新条件"
                    )
                    need = hand["required"] + (0 if keep else max(hand["free"], 0))
                    price = x["price"] + (net - need) / x["shares"]
                    eq(float(row["required_net"]), need)
                    eq(float(row["net"]), net)
                    eq(float(row["value"]), price)
                    sub = dict(net=net, required=need, price=price, margin=net - need)
                    if c == "000419.SZ":
                        critical = (need - other - basis / 4) / (0.75 * qty)
                        eq(float(row["critical"]), critical)
                        sub.update(critical=critical)
                    hand["认余现" if keep else "不认余现"] = sub
            out.append(hand)
        results[c] = out
    assert [[x["covers"] for x in seq] for seq in results.values()] == [
        [1, 1, 0, 0],
        [1, 1, 1, 1],
        [0, 1, 0, 1],
    ]
    return results


def fresh(root):
    results = {}
    for path in sorted((root / "model/inputs").glob("*.json")):
        t = load(path)
        x = t["facts"]["x"]
        p = load(Path(t["source"]))
        m = load(root / "model/results" / path.name)
        q = p["q3"]["cells"]

        def raw(k):
            if q[k]["raw"] == "":
                assert q[k]["excluded"]
                return 0
            return float(q[k]["raw"].replace(",", ""))

        eq(raw("money_cap") - raw("c_cash_equ_end_period"), p["bridge"]["excluded"])
        eq(raw("c_cash_equ_end_period"), x["cash"])
        eq(x["shares"], round(p["bridge"]["market"]["raw"]["total_share"] * 10000))
        debt = sum(
            raw(k)
            for k in (
                "st_borr",
                "lt_borr",
                "bond_payable",
                "lease_liab",
                "non_cur_liab_due_1y",
            )
        )
        if "long_payable" in q and q["long_payable"]["value"] is not None:
            debt += raw("long_payable")
        else:
            assert p["bridge"]["long_claim"]["excluded"]
        eq(debt, x["debt"])
        eq(raw("minority_int"), x["nci"])
        eq(
            sum(raw(k) for k in ("trad_asset", "lt_eqt_invest", "oth_eq_invest")),
            x["nonop"],
        )
        b = m["relative"]
        for k in ("peer", "history"):
            if k in b:
                eq(
                    p["relative"][k]["median"] * b["profit"] / x["shares"],
                    b[k]["value"],
                )
        main = next(iter(m["windows"].values()))["全窗"]
        z = main["sides"]["基"]
        rev = z["reverse"]
        eq(rev["intercept"] + rev["slope"] * rev["margin"], x["price"])
        for tag, shock in (("基档", 0), ("联合", 0.01)):
            check = independent(
                x,
                z["flows"],
                main["capital"]["beta"],
                p["action"]["paid"],
                shock,
                30 if shock else 0,
                shock,
            )
            for k in ("value", "terminal_pv", "explicit", "ev"):
                eq(check[k], main["tests"][tag][k])
            results.setdefault(path.stem, {})[tag] = dict(
                check, reverse=rev["margin"] if not shock else None
            )
    return results


def check(root, parent):
    old = load(parent / "forward/reader/published.json")
    initial = load(root / "published.json")
    early = load(root / "first-continuation/published.json")
    late = load(root / "final-continuation/published.json")
    supplement = load(root / "supplement/review.json")
    assert early["published_at"] < supplement["at"] < late["published_at"]
    for code, r in supplement["items"].items():
        if "ending" in r:
            assert r["ending"] == r["direct"]
        assert "supplement" not in early["recheck"]["items"][code]
        assert late["recheck"]["items"][code]["supplement"] == r
    assert [r["index"] for r in supplement["items"]["000682.SZ"]["reused"]] == [6, 7]
    assert old["published_at"] < initial["published_at"] < late["published_at"]
    assert (
        initial["observation_start"]
        == old["observation_start"]
        == late["observation_start"]
    )
    targets = []
    for code, i in old["observation"]["items"].items():
        for view in (initial, early, late):
            seen = view["observation"]["items"][code]
            assert seen["source"] == i["source"]
            for j, k in zip(
                i["progress"]["targets"], seen["progress"]["targets"], strict=True
            ):
                for field in ("target", "registered_at", "profile", "key", "point"):
                    assert j[field] == k[field]
        targets.extend(dict(code=code, **t) for t in seen["progress"]["targets"])
    assert len(targets) == len({t["target"] for t in targets}) == 1702
    cohort = table(root / "annex/cohort.csv")
    assert len({i["code"] for i in cohort}) == 450
    assert all(
        i["old"] == i["after"]
        and (i["rank_change"] == "0" if i["rank_old"] else i["rank_change"] == "")
        for i in cohort
    )
    assert sum(bool(i["rank_old"]) for i in cohort) == 22
    assert len({i["code"] for i in table(root / "annex/finance.csv")}) == 112
    assert len(table(parent / "grid.csv")) == 15264
    source = table(parent / "annex/cohort.csv")
    assert {i["code"]: i["layer"] for i in source} == {
        i["code"]: i["old"] for i in cohort
    }
    for sample, total, both in [
        (cohort, 450, 43),
        ([r for r in cohort if r["group"] == "new"], 431, 39),
    ]:
        assert len(sample) == total and sum(r["both"] == "True" for r in sample) == both
        assert sum(r["protected"] == "True" for r in sample) == 16
    assert (
        len([r for r in table(root / "annex/asset-cross.csv") if r["origin"] == "原格"])
        == 2470
    )
    receipts = []
    for stage, view in (
        ("old", old),
        ("first", initial),
        ("next", early),
        ("latest", late),
    ):
        folder = root / ("replay-" + stage)
        r = load(folder / "receipt.json")
        assert r["not_published"] and r["outlook_at"] == view["published_at"]
        assert r["recheck_version"] == view["version"]
        text = (folder / "original-report.md").read_text()
        for code, z in r["observed"]["before"].items():
            assert not set(z).intersection(
                {"recheck", "capital", "observation", "condition", "outlook"}
            )
            after = r["observed"]["after"][code]
            for section in (
                "recheck",
                "capital",
                "observation",
                "condition",
                "outlook",
            ):
                stack = view if section == "outlook" else view[section]
                if code in stack["items"]:
                    assert after[section] == view["version"]
                    assert stack["items"][code]["text"] in text, (code, section)
                else:
                    assert section not in after
        receipts.append(
            {
                k: r[k]
                for k in (
                    "outlook_at",
                    "frozen_at",
                    "recheck_version",
                    "not_published",
                    "readers",
                    "companies",
                )
            }
            | dict(
                after={
                    c: {
                        k: v
                        for k, v in a.items()
                        if k
                        in ("recheck", "capital", "observation", "condition", "outlook")
                    }
                    for c, a in r["observed"]["after"].items()
                },
                path=str(folder),
            )
        )
    return dict(
        legacy=legacy(root, parent),
        trials=fresh(root),
        readers=receipts,
        initial=initial["observation"]["summary"],
        latest=late["observation"]["summary"],
    ), targets


if __name__ == "__main__":
    import sys

    root, parent, out = map(Path, sys.argv[1:])
    details, targets = check(root, parent)
    (out / "verification.json").write_text(
        json.dumps(details, indent=2, ensure_ascii=False) + "\n"
    )
    with gzip.open(out / "targets.json.gz", "wt") as f:
        json.dump(targets, f, ensure_ascii=False)
    print("通过：四窗手算、增量研究、原预测行、原三端回放")
