"""仅开发验收：从归档数表手算毛利、基数、现金、价格与工作簿，不进生产或计算路径。

python3 tests/test_growth_v49_delivery.py [原始研报缓存目录]
"""

import csv
import gzip
import json
import math
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal as D, localcontext
from pathlib import Path
from statistics import mean

DOC = Path(__file__).resolve().parents[1] / "docs"
BASE = DOC / "growth-v43"


def rows(name):
    with (BASE / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def dictionary(name, **filter_by):
    return {
        r["ticker"]: r
        for r in rows(name)
        if all(r[k] == v for k, v in filter_by.items())
    }


def check(a, b):
    assert math.isclose(float(a), float(b), rel_tol=3e-11, abs_tol=0.0001), (a, b)


def decimal(v):
    return D(str(v))


def examine(root=None):
    from openpyxl import load_workbook

    anchor = dictionary("../growth-v40/bridges")
    cdict = {r["key"]: r for r in rows("cost-pairs")}
    references = defaultdict(list)
    indices = set()
    rev = {r["key"]: r for r in rows("pairs") + rows("peer-pairs")}
    costs = Counter()
    for name, where in (
        ("forecast/reports", "evidence"),
        ("distribution/peer-reports", "public"),
    ):
        for a in rows(name):
            k = a["key"]
            c = a["ticker"]
            yr = a["origin"]
            entry = rev[k]
            assert a["since"] <= a["date"] <= yr + "1228"
            assert (c, yr, a["org"]) not in indices
            assert a["url"].endswith(k + "_1.pdf")
            indices.add((c, yr, a["org"]))
            if not entry["current"]:
                assert not a["current"] and not a["next"]
                costs["no_income"] += 1
                continue
            for term in ("current", "next"):
                check(D(entry[term]) * int(entry["scale"]), a[term])
            if root:
                text = (root / where / (k + ".txt")).read_text().split("\f")
                rline = text[int(entry["page"]) - 1].split("\n")[int(entry["line"]) - 1]
                if "图核" not in entry["note"]:
                    for field in ("current", "next"):
                        vals = [
                            D(z)
                            for z in re.findall(
                                r"\d+(?:\.\d+)?", rline.replace(",", "")
                            )
                        ]
                        # 中文财务表可能跨行，手工记录的跨行个案由页和字段定位。
                        if D(entry[field]) not in vals:
                            assert "跨行" in entry["note"] or "行" in entry["note"], (
                                k,
                                field,
                                rline[:110],
                            )
            if k in cdict:
                r = cdict[k]
                assert r["page"] and int(r["header"]) < int(r["line"])
                if root and "图核" not in r["field"] and "跨行" not in r["field"]:
                    cline = text[int(r["page"]) - 1].split("\n")[int(r["line"]) - 1]
                    nums = [
                        D(v)
                        for v in re.findall(r"\d+(?:\.\d+)?", cline.replace(",", ""))
                    ]
                    assert D(r["base"]) in nums and D(r["next"]) in nums, (a["key"], r)
                costs[where] += 1
            references[c, yr].append(a)

    st = rows("distribution/calibration")
    hist = [a for a in st if a["actual"]]
    assert len(st) == len({(a["ticker"], a["origin"]) for a in st}) == 178
    assert len(hist) == 172
    joints = 0
    for a in st:
        c = a["ticker"]
        t = a["origin"]
        cut = t + "1228"
        pool = references.get((c, t), [])
        assert int(a["used"]) == len(pool) <= 2
        if pool:
            check(mean(D(x["current"]) for x in pool), a["s0"])
            check(mean(D(x["next"]) for x in pool), a["s1"])
        agree = [x for x in pool if x["key"] in cdict]
        assert len(agree) == int(a["cost_n"])
        for fld, timing, tag in (
            ("base", "current", "pairgm0"),
            ("next", "next", "pairgm1"),
        ):
            if not agree:
                assert not a[tag]
            else:
                amt = sum(
                    D(cdict[x["key"]][fld]) * int(cdict[x["key"]]["scale"])
                    for x in agree
                )
                check(1 - amt / sum(D(x[timing]) for x in agree), a[tag])
        basis = []
        if D(a["s0"]) > D(a["nine"]):
            for b in hist:
                if (
                    b["ticker"] in anchor
                    or b["ticker"] == c
                    or b["group"] != a["group"]
                    or b["origin"] >= t
                ):
                    continue
                if (
                    b["covered"] != a["covered"]
                    or b["complete"] != "True"
                    or (b["selected"] != "0" and not b["broker"])
                ):
                    continue
                if b["scope"] and b["scope"] <= cut:
                    continue
                if not b["base_at"] or max(b["actual_at"], b["base_at"]) > cut:
                    continue
                if min(D(b["actual_base"]), D(b["s0"])) <= D(b["nine"]):
                    continue
                s1 = D(a["s1"]) * D(b["actual"]) / D(b["s1"])
                s0 = D(a["nine"]) + (D(a["s0"]) - D(a["nine"])) * (
                    D(b["actual_base"]) - D(b["nine"])
                ) / (D(b["s0"]) - D(b["nine"]))
                basis.append((s0, s1))
        assert int(a["matched"]) == len(basis)
        if basis:
            check(mean(j / i - 1 for i, j in basis), a["growth_mean"])
            check(mean(j for i, j in basis), a["next_mean"])
            check(mean(i for i, j in basis), a["base_mean"])
            joints += len(basis)
        else:
            assert not a["next_mean"]
    for entry in rows("distribution/attribution"):
        h = next(
            a
            for a in hist
            if a["ticker"] == entry["ticker"] and a["origin"] == entry["origin"]
        )
        check(
            D(entry["base"]) + D(entry["growth"]),
            D(h[entry["model"]]) / D(h["actual"]) - 1,
        )

    # 先从每份报告取收入、成本，独立在量价路径上做同销量纯成本变动，按销售与采购周转分别传导。
    src = dictionary("forecast/outcomes", branch="combined", scenario="main")
    passages = dictionary("distribution/margin_bridge", mechanism="raw")
    assert len(passages) == 6
    with gzip.open(BASE / "distribution/payload.json.gz") as fh:
        inputs = json.load(fh, parse_float=D, parse_int=D)
    for t, e in passages.items():
        f = anchor[t]
        margin = next(a for a in st if a["ticker"] == t and a["origin"] == "2026")
        g = D(margin["pairgm1"] or margin["gm"])
        s = D(margin["paired1"] or margin["s1"])
        check(s, e["sales"])
        x = inputs[t]["facts"]
        d = x["details"]
        if "storage" in x:
            # 两家存储按旧月度库存链；收入要先吻合，不能以混合分支替代未加权收入。
            origin = src[t]
            check(origin["sales"], s)
            c0 = D(origin["core"])
            cost = D(origin["cost"])
            cash0 = D(origin["cash"])
            tax = d["tax"] / d["pbt"]
        else:
            a = x["assets"]
            rate = D(f["variable"])
            annual = D(f["run"])
            tax = D(f["tax"])
            base = annual if "quarter_tons" in a else d["nine"] + d["q4"]
            # 等价增量收入/边际成本法，不调用量价模型。
            cost = (
                d["cost"] * base / annual + (s - base) * d["engine_cost"] / d["engine"]
            )
            peak = max(D(1), s / annual)
            c0 = s * (1 - rate) - cost - D(f["fixed"]) * peak
            ar = d["ar"] - a["advance"] + (a["recv_bills"] or 0)
            good = d["stock"] - d["ap"] + a["prepaid"] - (a["pay_bills"] or 0)
            invest = (peak - 1) * (a["ppe"] + a["cip"])
            cash0 = (
                c0
                - max(c0, 0) * tax
                - invest
                - ar * (s / annual - 1)
                - good * (cost / d["cost"] - 1)
            )
            check(good * ((1 - g) * s - cost) / d["cost"], e["added_wc"])
        check(c0, e["old_core"])
        check(cash0, e["old_cash"])
        c = c0 + cost - s * (1 - g)
        n = c - tax * max(c, 0)
        cash = cash0 + n - c0 + tax * max(c0, 0)
        check(c, e["core"])
        check(n, e["net"])
        check(cash, e["fixed_wc"])
        if e["added_wc"]:
            check(cash - D(e["added_wc"]), e["flex_wc"])
    # 与生产反解公式不同：明确计算 2028 起每年利润、期初投入、2032 年末按利润持平永续。
    # 只从配对表与原合并三表推增长、经营杠杆和压力；不调用计算模块。
    current = dictionary("rebase/paths", method="rebased")
    research = {(a["ticker"], a["origin"]): a for a in st}
    replay = 0
    for p in rows("rebase/paths"):
        t = p["ticker"]
        a = research[t, "2026"]
        base = D(a["base"])
        growth = D(a["s1"]) / D(a["s0"]) - 1
        if p["method"] == "replay":
            b = research[p["peer"], p["vintage"]]
            assert b["group"] == a["group"] and b["ticker"] not in anchor
            assert max(b["gross_at"], b["actual_at"], b["base_at"]) <= "20261228"
            base = D(a["nine"]) + (base - D(a["nine"])) * (
                D(b["actual_base"]) - D(b["nine"])
            ) / (D(b["base"]) - D(b["nine"]))
            growth = (growth + 1) * D(b["actual"]) / D(b["actual_base"]) * D(
                b["s0"]
            ) / D(b["s1"]) - 1
            check(
                D(a["pairgm1"] or a["gm"]) + D(b["gm1"]) - D(b["pairgm1"] or b["gm"]),
                p["margin"],
            )
            replay += 1
        check(base, p["s0"])
        check(growth, p["g"])
        check(base * (growth + 1), p["s1"])
        assert not p["reason"]
        f = anchor[t]
        s = D(p["s1"])
        margin = D(p["margin"])
        u = inputs[t]["facts"]
        annual = D(f["run"])
        storage = "storage" in u
        new = max(s / annual, 1) if not storage else D(1)
        core = s * (margin - D(f["variable"])) - new * D(f["fixed"])
        check(core, p["core"])
        after = core - D(f["tax"]) * max(0, core)
        check(after, p["net"])
        if storage:
            net_cost = D(p["as_is_core"])
            invested = net_cost - D(f["tax"]) * max(net_cost, 0) - D(p["as_is_cash"])
        else:
            d = u["details"]
            b = u["assets"]
            invested = (
                (s / annual - 1) * (d["ar"] + (b["recv_bills"] or 0) - b["advance"])
                + (s * (1 - margin) / d["cost"] - 1)
                * (d["stock"] + b["prepaid"] - d["ap"] - (b["pay_bills"] or 0))
                + (new - 1) * (b["ppe"] + b["cip"])
            )
        check(after - invested, p["cash"])
        check(after - invested - 30 * s / 365, p["stress"])
    for p in rows("rebase/steady"):
        f = anchor[p["ticker"]]
        w = D(p["w"])
        pre = D(p["sales"]) * D(p["required_margin"]) - D(p["costs"])
        n = pre - max(0, pre) * D(f["tax"])
        check(
            (D(f["bridge"]) + (D(p["cash"]) + n / w) / (1 + w)) / D(f["shares"]),
            p["price"],
        )
    oos = rows("rebase/oos")
    for a in rows("rebase/scores"):
        if a["selection"] != "all" or a["variable"] != "sales":
            continue
        part = [
            d
            for d in oos
            if d["held"] == a["held"] and d["actual"] and d["covered"] == "True"
        ]
        check(mean(abs(D(d[a["method"]]) / D(d["actual"]) - 1) for d in part), a["mae"])
    for d in oos:
        a = research[d["ticker"], d["year"]]
        check(D(a["base"]) * D(a["s1"]) / D(a["s0"]), d["point"])
    inv = rows("distribution/price_bridge") + rows("rebase/requirements")
    equated = 0
    for p in inv:
        if not p["required_g"]:
            continue
        n, w, r, g, c, b, z, f, quote = (
            D(p[k]) for k in "net w roic required_g cash bridge shares fx price".split()
        )
        ev = c / (1 + w)
        for j in range(1, 6):
            invest = n * g / r
            n *= 1 + g
            ev += n / (1 + w) ** (j + 1) - invest / (1 + w) ** j
        ev += n / w / (1 + w) ** 6
        per = (ev + b) / (z * f)
        check(per, p["back"])
        if g > 0:
            check(per, quote)
            equated += 1
        else:
            assert per >= quote - D("0.000001")
    formulas = load_workbook(BASE / "growth-8.xlsx", data_only=False)
    view = load_workbook(BASE / "growth-8.xlsx", data_only=True)
    tops = dictionary("distribution/price_bridge", mode="raw", w="0.1", roic="0.2")
    tops.update(dictionary("rebase/requirements", mode="rebased", w="0.1", roic="0.2"))
    assert set(tops) == set(anchor)
    cached = 0
    for sh in formulas:
        for line in sh:
            for c in line:
                if c.data_type == "f":
                    assert view[sh.title][c.coordinate].value is not None, (
                        sh.title,
                        c.coordinate,
                    )
                    cached += 1
    for i, t in enumerate(anchor, 5):
        p = tops[t]

        def read(sheet, k, idx=i):
            return view[sheet][k + str(idx)].value

        check(D(p["sales"]) / D("1e8"), read("八股总览", "C"))
        check(D(p["net"]) / D("1e8"), read("回款实验", "J"))
        check(D(p["cash"]) / D("1e8"), read("八股总览", "F"))
        check(D(p["required_g"]), read("八股总览", "I"))
        if t in current:
            check(current[t]["margin"], read("增长输入", "E"))
            check(D(current[t]["s0"]) / D("1e8"), read("八股总览", "B"))
        n = D(p["net"])
        remaining = D(p["cash"]) + (n * D("12.5"))
        v = (D(p["bridge"]) + remaining / D("1.1")) / (D(p["fx"]) * D(p["shares"]))
        check(v, read("回报门槛", "M"))
    assert view["滚动检验"].max_row == 176
    assert cached > 400
    return dict(
        registered=len(indices),
        financial_pairs=dict(costs),
        company_years=len(hist),
        analogs=joints,
        paired_replays=replay,
        direct=len(tops),
        reverse=len(inv),
        equated=equated,
        sheets=formulas.sheetnames,
        cached=cached,
    )


if __name__ == "__main__":
    with localcontext() as ctx:
        ctx.prec = 38
        print(
            json.dumps(
                examine(Path(sys.argv[1]) if len(sys.argv) > 1 else None),
                ensure_ascii=False,
            )
        )
