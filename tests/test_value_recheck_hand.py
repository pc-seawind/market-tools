"""仅开发复核：python3 tests/test_value_recheck_hand.py <study>。不导入估值模块。"""

from datetime import date
from decimal import Decimal as D
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys


def read(p):
    return json.loads(p.read_text(), parse_float=D)


def amount(s):
    return D(s.replace(",", ""))


def page_reader(doc):
    pages = (
        subprocess.run(
            ["pdftotext", "-layout", doc["pdf"], "-"],
            check=True,
            capture_output=True,
            timeout=20,
        )
        .stdout.decode()
        .split("\f")
    )

    def row(p, i, j=0):
        return amount(
            re.findall(r"-?[0-9][0-9,]*\.\d{2}", pages[p - 1].splitlines()[i - 1])[j]
        )

    return row


def near(x, y):
    assert abs(x - y) < D(".00001"), (x, y)


def debt(root):
    out = {}
    for name in ("600309.SH", "002415.SZ"):
        n = read(root / "notes" / (name + ".json"))
        r = page_reader(n["document"])
        # 反用主表非流动净额 + 到期总额法，不抄补证程序的分项加总。
        if name.startswith("6"):
            total = (
                sum(r(38, k) for k in (20, 41, 46, 47, 50, 51))
                - r(122, 46)
                + r(119, 33, -1)
            )
            liquid = r(37, 19) - r(113, 45)
            adj = r(37, 22) + r(37, 47) + r(37, 48) - r(39, 26)
            assert n["history"] == read(Path(n["parent"]))["history"]
            assert r(137, 6) == r(115, 18)
        else:
            total = sum(r(37, k) for k in (8, 17, 21, 22)) - r(106, 20)
            liquid = r(36, 9) - sum(r(81, k) for k in range(40, 44))
            adj = r(36, 23) - r(37, 37)
        net = total - liquid
        near(n["bridge"]["net_debt"], net)
        near(n["bridge"]["book_adjustment"], adj - net)
        out[name] = dict(debt=total, cash=liquid, net=net, bridge=adj - net)
    return out


def liquor(root):
    data = read(root / "inputs/601579.SH.json")
    res = read(root / "results/601579.SH.json")
    x = data["facts"]
    r = page_reader(data["document"])

    def cell(k):
        q = data["h1_cells"][k]
        s = amount(q["raw"])
        assert s == q["value"]
        return s

    def wc(j):
        return (
            sum(r(25, k, j) for k in (22, 23, 24, 32))
            - sum(r(26, k, j) for k in (21, 24, 29))
            - r(82, 20, j)
            - r(82, 22, j)
        )

    ebit = (
        cell("operate_profit")
        + cell("fin_exp_int_exp")
        - sum(
            cell(k)
            for k in (
                "fin_exp_int_inc",
                "oth_income",
                "invest_income",
                "fv_value_chg_gain",
                "asset_disp_income",
            )
        )
    )
    nopat = ebit * (1 - cell("income_tax") / cell("total_profit"))
    da = sum(r(97, k) for k in (20, 22, 23, 24))
    rent = r(76, 24, -1) + r(76, 23, -1) - r(76, 20, -1)
    historical = nopat + da - cell("c_pay_acq_const_fiolta") - rent - wc(0) + wc(1)
    near(historical, x["history"]["fcff"])
    assert not rent
    samples = read(Path(read(root / "manifest.json")["risk"]))["samples"]

    def beta(c):
        u = [x for _, x, y in samples[c]]
        v = [y for _, x, y in samples[c]]
        n = len(u)
        return (n * sum(i * j for i, j in zip(u, v)) - sum(u) * sum(v)) / (
            n * sum(i * i for i in u) - sum(u) ** 2
        )

    b = median(beta(a["code"]) for a in data["risk_sample"]["peers"] if a["n"] == 120)
    g = x["rates"]["rf"]
    wdebt = x["debt"]
    t = x["tax"]
    ke = g + x["rates"]["erp"] * b
    kd = max(x["rates"]["aaa"], x["interest"] * 4 / 3 / wdebt)
    w = (ke * x["equity"] + kd * (1 - t) * wdebt) / (wdebt + x["equity"])
    p = x["periods"]
    y = x["sales"]
    h = cell("revenue")
    ttm = y + p["20251231"]["revenue"] - p["20250930"]["revenue"]
    capital = x["gross_wc"] + r(82, 21)
    margin = x["ebit"] / y
    roc = margin * ttm * (1 - t) / (x["productive"] + x["rou"] + max(0, capital))
    sales = [
        median(
            row["versions"][0]["raw"]["op_rt"] * 10000
            for row in data["reports"][str(year)]["records"]
            if row["op_rt"] is not None
        )
        for year in range(2026, 2029)
    ]
    growth = sales[2] / sales[1] - 1
    for i in (1, 2, 3):
        sales.append(sales[-1] * (1 + (growth * (3 - i) + g * i) / 3))
    u = page_reader(data["actions"][0])
    tilt = (
        (u(1, 16) + u(1, 17))
        / (u(1, 16, 1) + u(1, 17, 1))
        * p["20250630"]["revenue"]
        / h
    )
    share = r(89, 46) / h
    gap = (1 - r(89, 46, 1) / r(89, 46) - p["20260630"]["grossprofit_margin"] / 100) / (
        1 - share
    )
    shares = data["share_source"]["raw"]["total_share"] * 10000
    price = data["quote"]["close"]

    def pv(loss=0, joint=False, uniform=None):
        rate = w + D(".01") * joint
        flows = []
        for i, s in enumerate(sales):
            mix = 1 / (1 + (1 / share - 1) / tilt ** min(i + 1, 3))
            m = (
                uniform
                if uniform is not None and i
                else margin + (mix - share) * gap - loss
            )
            vol = s if i else s - y
            profit = vol * m * (1 - t)
            increase = s - (sales[i - 1] if i else ttm)
            invest = increase * capital / ttm
            if i:
                invest += max(0, increase) * x["productive"] / ttm
            else:
                invest += vol * (
                    (x["capex"] - cell("c_pay_acq_const_fiolta")) / (y - h) - da / h
                )
            if i == 4:
                invest = invest / 2 + profit * g / (w + roc)
            if i == 5:
                invest = profit * g / w
            fcff = profit - invest
            if i == 0:
                elapsed = (fcff - x["interest"] / 3 * (1 - t)) * 86 / 92
                fcff *= D(6) / 92
            days = (date(2026 + i, 12, 31) - date(2026, 12, 25)).days
            factor = (1 + rate) ** (-D(days) / 365)
            flows.append(fcff * factor)
        bridge = (
            x["cash"]
            + elapsed
            + x["nonop"]
            - wdebt
            - x["nci"]
            - (y - x["ebit"] - y * da / h) / 9
            - joint * ttm * 30 / 365
        )
        terminal = profit * (1 + g) * (1 - g / w) / (rate - g) * factor
        return (sum(flows) + terminal + bridge) / shares

    special = max(
        abs(margin - ebit / h),
        abs(p["20260930"]["grossprofit_margin"] - p["20250930"]["grossprofit_margin"])
        / 100,
    )
    values = {}
    for k, loss, j in (
        ("基档", 0, False),
        ("联合", D(".01"), True),
        ("专项", special, False),
        ("专项联合", special, True),
    ):
        actual = res["tests"][k]
        v = pv(loss, j)
        near(v, actual["value"])
        near(1 - price / v, actual["safety"])
        near(v / price - 1, actual["upside"])
        assert (v >= price) == actual["covers"]
        values[k] = dict(value=v, margin=1 - price / v, covered=v >= price)
    lo, hi = D(0), D(1)
    for _ in range(80):
        mid = (lo + hi) / 2
        if pv(uniform=mid) < price:
            lo = mid
        else:
            hi = mid
    near(mid, res["extension"]["cases"]["基"]["reverse"]["margin"])
    near(pv(uniform=mid), price)
    anchors = {
        k: x["relative"]["normal_parent"] * x["relative"][k]["median"] / shares
        for k in ("peer", "history")
    }
    for k, v in anchors.items():
        near(v, res["extension"]["relative"][k]["value"])
    return dict(
        h1=historical,
        price=price,
        wacc=w,
        roic=roc,
        reverse=mid,
        forward=pv(uniform=mid),
        anchors=anchors,
        values=values,
    )


if __name__ == "__main__":
    study = Path(sys.argv[1])
    print(
        json.dumps(
            dict(bridges=debt(study), liquor=liquor(study)),
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )
