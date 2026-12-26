"""开发核对，单独传入真实留档。独立Decimal、逐年折现和反代，不调用模型。"""

from decimal import Decimal as D
from datetime import date
import json
from pathlib import Path
from statistics import median
import sys


def load(path):
    return json.loads(Path(path).read_text())


def equal(x, y, eps=0.000001):
    assert abs(float(x) - float(y)) < eps, (x, y)


def history(folder, c, opening, closing, lease):
    p = load(folder / "notes" / (c + ".json"))

    def raw(k):
        cell = p["cells"][k]
        if cell["raw"]:
            return D(cell["raw"].replace(",", ""))
        assert cell["excluded"]
        return D(0)

    def wc(pre, cap):
        return (
            sum(
                raw(pre + k)
                for k in (
                    "accounts_receiv",
                    "notes_receiv",
                    "receiv_financing",
                    "contract_assets",
                    "prepayment",
                    "inventories",
                )
            )
            + cap
            - sum(
                raw(pre + k)
                for k in (
                    "acct_payable",
                    "notes_payable",
                    "contract_liab",
                    "payroll_payable",
                )
            )
        )

    ebit = (
        raw("operate_profit")
        + raw("fin_exp_int_exp")
        - sum(
            raw(k)
            for k in (
                "fin_exp_int_inc",
                "oth_income",
                "invest_income",
                "fv_value_chg_gain",
                "asset_disp_income",
            )
        )
    )
    da = sum(
        raw(k)
        for k in (
            "depr_fa_coga_dpba",
            "use_right_asset_dep",
            "amort_intang_assets",
            "lt_amort_deferred_exp",
        )
    )
    change = wc("", closing) - wc("opening.", opening)
    value = (
        ebit * (1 - raw("income_tax") / raw("total_profit"))
        + da
        - raw("c_pay_acq_const_fiolta")
        - lease
        - change
    )
    for k, x in dict(
        ebit=ebit, da=da, delta_wc=change, lease=lease, fcff=value
    ).items():
        equal(x, p["history"][k])
    return dict(fcff=str(round(value, 2)), ebit=str(ebit), da=str(da), wc=str(change))


def debt(folder):
    cp = D(700000000) * D(".0156") / 365
    accrued = round(cp * 190, 2)
    due = round(cp * 271, 2)
    book = load(folder / "focus/600309.SH.json")["book"]
    equal(accrued, book["cp_interest"])
    equal(due - accrued, book["cp_q4"])
    interest = sum(
        round(
            D(str(r["face"]))
            * D(str(r["rate_pct"]))
            / 36500
            * (
                (
                    date(2026, 9, 30)
                    - date.fromisoformat(r["start"]).replace(year=2026)
                ).days
                + 1
            ),
            2,
        )
        for r in book["issues"]
        if r["expiry"] > "2026-12-31"
    )
    equal(interest, book["long_accrual"])
    h = D("3111656466.64") + D("864920073.94") + D("313976611.51") - D("36601384451.69")
    w = (
        D("59672916268.96")
        + D("41629548197.73")
        + D("9950000000")
        + D("9994847679.01")
        - D("44285919477.04")
    )
    ranges = {
        "002415.SZ": [h, h + D("1090536778.14") + D("811638017.51") + D("9749569.60")],
        "600309.SH": [
            w + 700000000 + accrued + interest,
            w + D("12901694816.27") + D("1518969846.8") + D("1792609211.28"),
        ],
    }
    for c, pair in ranges.items():
        assert [float(x) for x in pair] == load(folder / "focus" / (c + ".json"))[
            "bounds"
        ]["net"]
    return {c: list(map(str, pair)) for c, pair in ranges.items()}


def present(records, a, w, g, roc, bridge, margin=None):
    pv = 0
    for i, r in enumerate(records):
        factor = (1 + w) ** (
            -((date(2026 + i, 12, 31) - date(2026, 12, 25)).days / 365)
        )
        if margin is None or not i:
            nopat = r["sales"] * r["margin"] * (1 - r["tax"])
            cf = nopat + r["da"] - r["lease"] - r["capex"] - r["delta_wc"]
            if not i:
                cf *= 6 / 92
        else:
            nopat = r["sales"] * margin * (1 - a["tax"])
            share = [0, 0, 0, 0, 0.5, 1][i]
            turn = (1 - share) * a["roic_proxy"] + share * roc
            cf = nopat * (1 - share * g / turn) - r["fixed"]
        pv += cf * factor
    tv = nopat * (1 + g) * (1 - g / roc) * factor / (w - g)
    return (pv + tv + bridge) / a["shares"], tv / (pv + tv)


def shares(folder, c):
    data = load(folder / "matrix" / (c + ".json"))
    receipt = {}
    for key, u in data["values"].items():
        r = load(u["result"])
        x = load(u["inputs"])["facts"]["issuer"]
        a = dict(u["assumptions"], shares=x["shares"])
        k = x["debt"] / (x["debt"] + x["equity"])
        w = (1 - k) * (0.015497 + 0.0514 * a["beta"]) + k * max(
            0.019553, x["interest"] * 4 / 3 / x["debt"]
        ) * (1 - a["tax"])
        equal(w, a["wacc"])
        g, roc = 0.015497, a["steady"]
        base = r["extension"]["cases"]["基"]
        lines = base["flows"]
        bridge = (
            x["cash"]
            + (lines[0]["fcff"] - x["interest"] / 3 * (1 - a["tax"])) * 86 / 92
            - sum(x["profile"].get("payments", []))
            - a["reserve"]
            + x["nonop"]
            - x["nci"]
            - x["debt"]
        )
        if c == "600309.SH":
            bridge += (5684383.56 / 3 * 86 / 92 - 2423342.47) * (1 - a["tax"])
        for p in u["paths"]:
            equal(
                bridge,
                p["balance"] - p["reserve"] + p["nonop"] - p["debt"] - p["nci"],
                0.001,
            )
        base_value, tv = present(lines, a, w, g, roc, bridge)
        equal(base_value, u["tests"]["基档"]["value"])
        equal(tv, u["cases"]["基"]["terminal_weight"])
        margin = u["cases"]["基"]["reverse"]["margin"]
        equal(present(lines, a, w, g, roc, bridge, margin)[0], x["price"])
        joint = r["tests"]["联合"]
        value = None
        if joint["value"] is not None:
            flows = joint["flows"]
            for row, original in zip(flows, lines, strict=True):
                equal(row["margin"], original["margin"] - 0.01)
            shocked = (
                bridge
                + (flows[0]["fcff"] - lines[0]["fcff"]) * 86 / 92
                - x["ttm"] * 30 / 365
            )
            value = present(flows, a, w + 0.01, g, roc, shocked)[0]
            equal(value, u["tests"]["联合"]["value"])
        else:
            assert joint["reason"]
        receipt[key] = dict(base=base_value, terminal=tv, reverse=margin, joint=value)
    return receipt


def finance(folder):
    rows = load(folder / "peers/inputs/601579.SH.json")["facts"]
    d, e = 148062896.37, 10648882314
    x = rows["x"]
    asset = []
    for p in rows["groups"]["新报·酒类宽组"]:
        if p["code"] == "600616.SH":
            assert p["cells"]["total_profit"]["value"] < 0
            continue
        b = x["windows"]["120"]["peers"][p["code"]]
        row = p["cells"]
        debt = sum(
            row[k]["value"]
            for k in (
                "st_borr",
                "lt_borr",
                "lease_liab",
                "bond_payable",
                "non_cur_liab_due_1y",
            )
            if row[k]["value"] is not None
        )
        tax = row["income_tax"]["value"] / row["total_profit"]["value"]
        asset.append(b / (1 + (1 - tax) * debt / (p["quote"]["total_mv"] * 10000)))
    t = rows["a"]["tax"]
    beta = median(asset) * (1 + (1 - t) * d / e)
    w = ((0.015497 + beta * 0.0514) * e + 0.019553 * d * (1 - t)) / (d + e)
    r = load(folder / "peers/results/601579.SH.json")["stages"]["新报·酒类宽组"]["120"]
    equal(w, r["parameters"]["再杠杆"]["wacc"])
    equal(beta, r["beta"])
    return dict(wacc=w, asset=median(asset), beta=beta)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    out = dict(
        h1={
            "000677.SZ": history(
                root,
                "000677.SZ",
                D("5371276.18") + D("30073725.03"),
                D("4430384.94") + D("17629492.61"),
                D(0),
            ),
            "603015.SH": history(
                root,
                "603015.SH",
                D("2240169.40"),
                D("1157203.81"),
                D("767840.35") + D("640153.80"),
            ),
        },
        net=debt(root),
        capital=finance(root),
        dcf={
            c: shares(root, c)
            for c in ("002415.SZ", "600309.SH", "000677.SZ", "603015.SH")
        },
    )
    print(json.dumps(out, ensure_ascii=False))
