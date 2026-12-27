"""离线二读：甘咨询扫描摘要、摘要与单季回代、四槽及资金敏感性。"""

from decimal import Decimal as D
from pathlib import Path
from .value_v214_projection import archived
from .value_v213 import table
from .value_range_report import csv_rows
from .data import atomic_json
from .value_note_source import now


def direct(d):
    code = d["code"]
    single = d["single"]
    fields = ("revenue", "n_income_attr_p")
    if code == "000779.SZ":
        return dict(
            page="2:主要会计数据和财务指标",
            unit="元",
            revenue="589281221.70",
            n_income_attr_p="35778671.16",
            revenue_25_pre="490563727.97",
            revenue_25_restated="490563727.97",
            profit_25_pre="24581190.92",
            profit_25_restated="24581190.92",
            basis="扫描摘要单季；会计差错更正",
            roe_25_q3="0.61%→0.63%",
            roe_25_9m="4.03%→4.06%",
            notice="2026-014",
            nine_month_25_revenue="1414754581.63",
            nine_month_25_profit="157715699.29",
        )
    if "page_lines" in single:
        return dict(single, page=single["page_lines"], unit="元")
    if code == "601808.SH":
        return dict(
            page="1:36-46",
            unit="百万元",
            revenue="11941.2",
            n_income_attr_p="1224.1",
            basis="摘要按披露精度比较，不据此消除原表冲突",
        )
    if code == "688525.SH":
        return dict(
            page="1:35-45",
            unit="万元",
            revenue="614223.27",
            n_income_attr_p="160218.84",
            basis="摘要按披露精度比较，不据此消除原表冲突",
        )
    positions = []
    for k in fields:
        value = f"{D(single[k]):.2f}"
        positions.extend(
            f"{p}:{line}"
            for p, line, s in d["summary_lines"]
            if value in "".join(s.split()).replace(",", "")
        )
    return dict(
        page=";".join(positions),
        unit="元",
        basis="摘要金额定位",
        **{k: single[k] for k in fields},
    )


def axes(folder):
    values = table(folder / "stress.csv")
    lookup = {
        (z["key"], z["period"], z["method"], z["scenario"]): z
        for z in values
        if z["stress"] == "基档"
    }
    for item in table(folder / "capital.csv"):
        k = item["key"]
        for method in ("全窗", "周频"):
            for period in ("3Y", "5Y"):
                r = lookup.get((k, period, method, method))
                short = r is None or r["sample"] == "上市不足"
                row = dict(
                    code=item["code"],
                    key=k,
                    period=period,
                    method=method,
                    status="上市不足" if short else r["sample"],
                )
                if not short:
                    row.update(
                        n=r["n"],
                        beta=r["beta"],
                        wacc=r["rate"],
                        base=r["value"],
                        result=r["result"],
                        price=r["price"],
                    )
                    for label in ("无盾", "仅AAA", "再杠杆"):
                        name = (
                            label
                            if item["layer"] == "原每股条件"
                            and label != "再杠杆"
                            and method == "全窗"
                            else method + "·" + label
                        )
                        case = lookup.get((k, period, method, name))
                        if case:
                            row[label] = case["result"]
                            row[label + "n"] = case["scenario_n"]
                            row[label + "β"] = case["beta"]
                            row[label + "WACC"] = case["rate"]
                            row[label + "V"] = case["value"]
                            if case["value"] and r["value"]:
                                row[label + "Δ"] = float(case["value"]) - float(
                                    r["value"]
                                )
                yield row


def review(root):
    folder = root / "annex"
    out = root / "supplement"
    out.mkdir(exist_ok=True)
    if (out / "review.json").exists():
        return
    docs = archived(folder, "statements")["docs"]
    rows = []
    for code, d in docs.items():
        s = direct(d)
        row = dict(code=code, doc=d["source"]["doc"], **s)
        unit = {"百万元": 1000000, "万元": 10000, "元": 1}[s["unit"]]
        for k in ("revenue", "n_income_attr_p"):
            raw = D(s[k])
            row[k + "_yuan_difference"] = str(raw * unit - D(d["single"][k]))
        rows.append(row)
    csv_rows(out / "direct.csv", rows)
    csv_rows(out / "axes.csv", list(axes(folder)))
    # 已登记货币与专户不同期。只测两者重叠时每股占用，不当作新增债。
    freeze = D("453631714.26")
    delta = freeze / 1904716435
    impact = [
        dict(
            period=t["period"],
            method=t["method"],
            stress=t["stress"],
            original=t["value"],
            overlap_only=str(D(t["value"]) - delta),
            covers_if_overlap=D(t["value"]) - delta >= D(t["price"]),
        )
        for t in table(folder / "stress.csv")
        if t["code"] == "000737.SZ"
        and t["scenario"] == t["method"]
        and t["value"]
        and t["stress"] in ("基档", "联合", "专项联合")
    ]
    proof = archived(folder, "proof")
    annual = proof["600630.SH"]["1225145675"]["source"]
    text = Path(annual["text"]).read_text().split("\f")
    atomic_json(
        out / "review.json",
        dict(
            observed_at=now(),
            correction=direct(docs["000779.SZ"]),
            source=docs["000779.SZ"]["source"],
            capital={
                "000737.SZ": dict(
                    doc="1225730236 p2:30",
                    amount=str(freeze),
                    delta_if_overlap=str(-delta),
                    impact=impact,
                    text=f"仅在专户全额与桥内现金重叠且冻结的假设下减{delta:.4f}元/股，不作实扣。",
                ),
                "600630.SH": dict(
                    source=annual,
                    lines={
                        "23:6-7": text[22].splitlines()[5:7],
                        "81:13-18": text[80].splitlines()[12:18],
                    },
                    text="1998年资产置换在窗口之前（年报p81），不将利润非正改判为可算。",
                ),
            },
        ),
    )


def reconcile(root):
    from .value_note_statements import BS, _exclude, FIELDS
    from .value_v215_statements import bridge
    from .value_outlook_inputs import amounts
    from .value_financial_facts import DEBT

    docs = archived(root / "annex", "statements")["docs"]
    doc = docs["300514.SZ"]
    cells = {v["row"]: v for v in doc["cells"].values() if v["table"] == BS}
    _exclude(BS, cells)
    for name in ("应付债券", "长期借款"):
        doc["cells"][FIELDS[BS][name]] = cells[name]
    a = amounts(doc["cells"])
    proof = {k: doc["cells"][k] for k in (*DEBT, "long_payable")}
    legs = bridge(doc, dict(gates={"shares": doc["shares"]}, cells=doc["h1_basis"]))
    legs.update(five_debt=str(sum(D(str(a[k])) for k in DEBT)), debt_open="")
    atomic_json(
        root / "supplement/reconciliation.json",
        dict(at=now(), code="300514.SZ", legs=legs, proof=proof),
    )


if __name__ == "__main__":
    import sys

    (reconcile if "--reconcile" in sys.argv else review)(Path(sys.argv[1]))
