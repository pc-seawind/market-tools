"""公司年按原报告日归集；每次训练排除六家持股、待验公司和截止时点仍未披露的标签。"""

from collections import defaultdict
from statistics import median
from math import log
from .growth_v34_bridge import table
from .growth_v34 import DOC
from .growth_v48 import write48


def annual411(root):
    income = "biz_tax_surchg sell_exp admin_exp rd_exp".split()
    panel = defaultdict(dict)
    quarterly = defaultdict(dict)
    for r in table(root / "facts/annual.csv"):
        key = r["ticker"]
        yr = int(r["year"])
        y = dict(
            ticker=key,
            group=r["group"],
            held=r["held"] == "True",
            year=yr,
            at=r["last"],
            s=float(r["revenue"]),
        )
        for a, b in [
            ("c", "oper_cost"),
            ("cfo", "n_cashflow_act"),
            ("capex", "c_pay_acq_const_fiolta"),
        ]:
            if r[b]:
                y[a] = float(r[b])
        if "c" in y:
            y["m"] = 1 - y["c"] / y["s"]
        if "cfo" in y and "capex" in y:
            y["cash"] = y["cfo"] - y["capex"]
        if yr >= 2018 and all(r[j] for j in income) and "c" in y:
            y["ex"] = sum(float(r[j]) for j in income) / y["s"]
            y["operating"] = (y["m"] - y["ex"]) * y["s"]
        if (
            r["fix_assets_total"]
            and r["cip_total"]
            and "c" in y
            and y["c"] > 0
            and all(
                r[j]
                for j in [
                    "accounts_receiv",
                    "inventories",
                    "acct_payable",
                    "prepayment",
                ]
            )
        ):
            y["pfa"] = float(r["fix_assets_total"]) + float(r["cip_total"])
            y["skipped"] = ";".join(
                f
                for f in ["notes_receiv", "notes_payable", "contract_liab"]
                if r[f] == ""
            )
            # 票据与合同负债只含有值列；不认定未报告即为零，并存主科目口径。
            y["ar"] = float(r["accounts_receiv"])
            y["inven"] = (
                float(r["inventories"])
                + float(r["prepayment"])
                - float(r["acct_payable"])
            )
            y["recv"] = y["ar"] + sum(
                float(r[j]) * q
                for j, q in [("notes_receiv", 1), ("contract_liab", -1)]
                if r[j]
            )
            y["stock"] = y["inven"] - sum(
                float(r[j]) for j in ["notes_payable"] if r[j]
            )
            y["wc"] = y["recv"] + y["stock"]
        if r["end"].endswith("1231"):
            panel[key][yr] = y
        else:
            quarterly[key][r["end"]] = y
    return panel, quarterly


def clean411(events, t, lo, hi):
    return not any(lo < e <= hi for e in events.get(t, []))


def training411(panel, events):
    for c, series in panel.items():
        for y, row in series.items():
            prev = [series.get(t, {}) for t in range(y - 3, y + 2)]
            if not all("m" in r for r in prev) or not clean411(events, c, y - 3, y + 1):
                continue
            gm = median(r["m"] for r in prev[:3])
            anchor = prev[3]
            nxt = prev[-1]
            yield dict(
                ticker=c,
                held=row["held"],
                group=row["group"],
                year=y,
                at=max(r["at"] for r in prev),
                x=log(anchor["s"] / prev[2]["s"]),
                y=log(nxt["s"] / anchor["s"]),
                dev=anchor["m"] - gm,
                ret=nxt["m"] - gm,
                ref=gm,
                cfo=nxt.get("cfo"),
                cash=nxt.get("cash"),
                sales=nxt["s"],
            )


def pairs411(root, panel, q, events):
    pairs = defaultdict(list)
    for r in table(root / "facts/reports.csv"):
        if r["s2"] and r["c2"]:
            pairs[r["ticker"], int(r["origin"])].append(r)
    for (c, y), a in pairs.items():
        nine = q[c].get(f"{y}0930")
        half = q[c].get(f"{y}0630")
        if not nine or not half or max(nine["at"], half["at"]) > f"{y}1228":
            continue
        if not clean411(events, c, y, y + 2):
            continue
        base = nine["s"] * 2 - half["s"]
        if base <= 0:
            continue

        def avg(k, rows=a):
            return sum(float(r[k]) for r in rows) / len(rows)

        sale = [avg("s" + str(j)) for j in range(3)]
        margin = [1 - avg("c" + str(j)) / s for j, s in enumerate(sale)]
        row = dict(
            ticker=c,
            group=nine["group"],
            held=nine["held"],
            origin=y,
            n=len(a),
            ids=";".join(r["key"] for r in a),
            cut=f"{y}1228",
            base=base,
            known=max(nine["at"], half["at"], max(r["date"] for r in a)),
            gm9=nine["m"],
        )
        for j in (0, 1, 2):
            row[f"r{j}"] = sale[j]
            row[f"m{j}"] = margin[j]
            row[f"p{j}"] = base * sale[j] / sale[0]
            if j:
                row[f"g{j}"] = sale[j] / sale[j - 1] - 1
                sub = [r for r in a if r.get("cash" + str(j))]
                row[f"fc_n{j}"] = len(sub)
                if sub:
                    row[f"fc_{j}"] = avg(f"cash{j}", sub)
                    row[f"fc_rate{j}"] = avg(f"cash{j}", sub) / avg(f"s{j}", sub)
            actual = panel[c].get(y + j, {})
            if "m" not in actual:
                continue
            row[f"actual{j}"] = actual["s"]
            row[f"gm{j}"] = actual["m"]
            row[f"last{j}"] = actual["at"]
            if "cash" in actual:
                row[f"cf{j}"] = actual["cash"] / actual["s"]
        yield row


def compact411(root):
    events = defaultdict(list)
    for br in table(DOC / "growth-v40/scope.csv"):
        events[br["ticker"]].append(int(br["year"]))
    p, q = annual411(root)
    training = list(training411(p, events))
    forecasts = list(pairs411(root, p, q, events))
    return p, q, events, training, forecasts


def snapshot411(out, p, events, training, forecasts):
    write48(out / "inputs-history.csv", [r for v in p.values() for r in v.values()])
    write48(out / "transitions.csv", training)
    write48(out / "pairs.csv", forecasts)
    for c, values in p.items():
        group = next(iter(values.values()))["group"]
        data = [
            v
            for v in training
            if not v["held"] and v["group"] == group and v["ticker"] != c
        ]
        econ = [
            v
            for v in forecasts
            if v["ticker"] == c or (v["group"] == group and not v["held"])
        ]
        samples = []
        for yr in range(2019, 2025):
            if not clean411(events, c, yr - 3, yr):
                continue
            window = [values.get(t, {}) for t in range(yr - 3, yr + 1)]
            if not all("m" in a for a in window) or "ex" not in window[-1]:
                continue
            cut = f"{yr + 1}0630"
            if max(a["at"] for a in window) > cut:
                continue
            future = []
            for horizon in range(1, 4):
                obs = values.get(yr + horizon, {})
                if (
                    "m" not in obs
                    or not clean411(events, c, yr, yr + horizon)
                    or obs["at"] <= cut
                ):
                    break
                future.append(obs)
            if future:
                samples.append(dict(anchor=window, cut=cut, future=future))
        yield c, dict(training=data, group=group, forecasts=econ, samples=samples)
