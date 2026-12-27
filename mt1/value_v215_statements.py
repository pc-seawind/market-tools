"""季报增量合并。不以表内空栏替代附注，不用未追溯半年报倒挤重述单季。"""

from collections import Counter
from decimal import Decimal as D
from pathlib import Path
from .research_work import read
from .value_note_statements import BS, CF
from .value_v212_evidence import DEBT, WC, NONOP, EBIT
from .value_outlook_inputs import amounts
from .value_range_report import csv_rows
from .value_v213 import table
from .value_v214_annex import compressed
from .value_v215_quarter import audit
from .value_note_source import now

PATCH = {
    "1225624946": [
        (BS, 6, 57, 57, "lt_amor_exp", "长期待摊费用", "13520323.84", "16183899.59"),
        (BS, 7, 40, 40, "long_payable", "长期应付款", "249708.06", ""),
        (
            CF,
            11,
            10,
            12,
            "c_pay_acq_const_fiolta",
            "购建固定资产、无形资产和其他长期资产支付的现金",
            "26710998.29",
            "31622480.12",
        ),
    ],
    "1225643377": [
        (
            BS,
            8,
            37,
            39,
            "归属于母公司所有者权益合计",
            "归属于母公司所有者权益合计",
            "4593545590.73",
            "4428099045.19",
        )
    ],
    "1225638424": [
        (
            BS,
            11,
            23,
            25,
            "归属于母公司所有者权益合计",
            "归属于母公司所有者权益合计",
            "14028836905.18",
            "5440242862.06",
        )
    ],
}
RESTATED = {
    "000631.SZ": "2:19-27 146958544.94 127720025.75 138332026.65 7198345.55 9842740.05 10616646.72",
    "002379.SZ": "1:45-55 44876213053.80 38466260377.41 38508511302.59 7701602500.77 5010337615.13 4949540765.26",
    "601798.SH": "1:46-53 409081392.04 176644028.08 312248605.32 15442353.34 12363521.93 14203881.80",
    "603000.SH": "2:13-18 374121580.53 417305324.77 418219525.80 18210242.29 38755923.13 38792650.26",
}
FLOWS = ("revenue", "n_income_attr_p", "n_cashflow_act", "c_pay_acq_const_fiolta")
KEYS = (
    *FLOWS,
    *DEBT,
    "long_payable",
    "acct_payable",
    "notes_payable",
    "money_cap",
    "c_cash_equ_end_period",
    "minority_int",
    "capital",
    "basic_eps",
    "diluted_eps",
    "use_right_assets",
    "fin_exp_int_exp",
    "total_profit",
    "income_tax",
    "lt_eqt_invest",
    "oth_eq_invest",
    "oth_non_cur_fin_assets",
    "trad_asset",
    "交易性金融负债",
    "应付股利",
)


def correct(q):
    for t, p, lower, u, k, row, a, b in PATCH.get(q["source"]["doc"], ()):
        for side, raw, col in [
            ("cells", a, "20260930" if t == BS else "20260101-20260930"),
            ("prior", b, "20251231" if t == BS else "20250101-20250930"),
        ]:
            q[side][k] = dict(
                table=t,
                page=p,
                lines=[[p, i] for i in range(lower, u + 1)],
                row=row,
                column=col,
                unit="元",
                raw=raw,
                value=float(raw) if raw else None,
                evidence="人工跨行复核 " + row + " | " + a + " | " + b,
            )
            q["checks"][side] = audit(q[side])
    return q


def get(cells, k):
    return cells.get(k, {}).get("value")


def minus(a, b):
    if None not in (a, b):
        return str(D(str(a)) - D(str(b)))


def quarter(q, h):
    c = q["code"]
    if c in RESTATED:
        return dict(
            zip(
                (
                    "page_lines",
                    "revenue",
                    "revenue_25_pre",
                    "revenue_25_restated",
                    "n_income_attr_p",
                    "profit_25_pre",
                    "profit_25_restated",
                ),
                RESTATED[c].split(),
            ),
            basis="摘要单季；同控/重述不减异基半年",
        )
    return dict(
        basis="9M减原H1，未见重述信号",
        **{k: minus(get(q["cells"], k), get(h["cells"], k)) for k in FLOWS},
    )


def bridge(q, h):
    # V2.14 对照分腿。只用合计闭合所排除的空栏；未拆交易性负债等另列。
    a = amounts(q["cells"])
    data = {k: D(str(v)) for k, v in a.items()}
    fields = {}
    residual = q["checks"]["cells"].get("非流动负债合计")
    if "long_payable" not in data and residual is not None and D(residual) == 0:
        # 仅该合计能排除的附加金额；原行及原始空栏不变。
        data["long_payable"] = D(0)
        fields["long_basis"] = "非流动负债同列无余量；非报零"
    for name, plus, minus_keys in [
        ("nonop", NONOP, ()),
        ("gross_wc", WC[:6], WC[6:]),
        ("ebit", EBIT[:2], EBIT[2:]),
        ("debt_with_long", (*DEBT, "long_payable"), ()),
        (
            "cash_after_claims",
            ("c_cash_equ_end_period",),
            (*DEBT, "long_payable", "minority_int"),
        ),
    ]:
        missing = [k for k in (*plus, *minus_keys) if k not in data]
        if missing:
            fields[name + "_open"] = ";".join(missing)
        else:
            fields[name] = str(
                sum(data[k] for k in plus) - sum(data[k] for k in minus_keys)
            )
    q["shares"] = h["gates"]["shares"]
    q["h1_basis"] = {
        k: v
        for k, v in h["cells"].items()
        if k
        in (
            "ap_project",
            "capital",
            "basic_eps",
            "diluted_eps",
            "rou_net",
            "use_right_asset_dep",
            "depr_fa_coga_dpba",
            "amort_intang_assets",
            "lt_amort_deferred_exp",
            "lease",
        )
    }
    q["bridge_legs"] = fields
    return fields


def statements(root, intake, folder):
    registry = read(root / "quarter/registry.json")
    parent = Path(read(intake / "intake.json")["prior_r2"])
    old = table(parent / "finance.csv")
    docs = {}
    rows = []
    for r in table(intake / "quarter-75.csv"):
        c = r["code"]
        reg = registry[c]
        h = read(Path(r["prior_paper"]))
        obj = dict(
            code=c,
            name=r["name"],
            current=r["current"],
            protected=r["protected"],
            prior_paper=r["prior_paper"],
            h1=r["h1"],
            seen=r["h1_seen"],
            status=reg["status"],
            versions=len(reg["versions"]),
            notices=len(reg["notices"]),
            actions=len(reg["actions"]),
            AP_H1=r["nature_20260630"],
            AP_FY=r["nature_20251231"],
            AP_closed=r["ap_closed"],
            gap=r["gap"].split("本批未配齐")[0].rstrip("；"),
            prior_shares=r["prior_shares"],
            next=r["previous_step"],
            checked=reg["checked"],
        )
        rows.append(obj)
        if "source" not in reg:
            obj.update(
                status="延期/监管函，不是全文",
                source=";".join(n["source"] for n in reg["notices"]),
            )
            continue
        q = correct(read(root / "quarter/results" / (c + ".json")))
        docs[c] = q
        x = q["cells"]
        q["single"] = quarter(q, h)
        q["h1"] = {k: h["cells"].get(k) for k in FLOWS}
        err = [
            f"{side}:{k}={v}"
            for side, checks in q["checks"].items()
            for k, v in checks.items()
            if D(v)
        ]
        sel = h["gates"]["q3_summary"] or {}
        obj.update(
            doc=q["source"]["doc"],
            source=q["source"]["source"],
            ann_date=q["source"]["ann_date"],
            first_seen=q["source"]["first_seen_at"],
            computed=q["computed_at"],
            host=q["host"],
            checks=sum(map(len, q["checks"].values())),
            conflict=";".join(q["notes"] + err),
            **{"q3_" + k: v for k, v in q["single"].items()},
        )
        for side in ("cells", "prior"):
            for k in KEYS:
                obj[side + "_" + k] = get(q[side], k)
        for k in FLOWS[:3]:
            obj["summary_diff_" + k] = minus(get(x, k), sel.get(k))
        obj.update(bridge(q, h))
        obj.update(
            money_less_equiv=minus(
                get(x, "money_cap"), get(x, "c_cash_equ_end_period")
            ),
            share_face_diff=minus(
                get(x, "capital"),
                int(r["prior_shares"]) if r["prior_shares"].isdigit() else None,
            ),
            unpriced="须核期后实际股数、支付、限制、摊薄及附注；不以股本金额替代股数",
        )
        debt = [
            k for k in DEBT if get(x, k) is None and not x.get(k, {}).get("excluded")
        ]
        obj["debt_open"] = ";".join(debt)
        if not debt:
            obj["five_debt"] = str(
                sum(D(str(get(x, k))) for k in DEBT if get(x, k) is not None)
            )
    csv_rows(folder / "quarter.csv", rows)
    cur = {r["code"]: r for r in rows}
    csv_rows(
        folder / "union.csv",
        [
            dict(
                code=r["code"],
                name=r["name"],
                prior=r["quarter"],
                now=cur[r["code"]]["status"] if r["code"] in cur else "沿用",
                group=r["current"],
            )
            for r in old
        ],
    )
    compressed(
        folder / "statements.json.gz",
        dict(registry=registry, docs=docs, assembled=now()),
    )
    return dict(
        total=len(old),
        before=len({r["code"] for r in old if r["quarter"] != "本轮未增季报"}),
        focus=Counter(r["current"] for r in rows),
        after=len(docs),
        status=Counter(r["status"] for r in rows),
        conflicts=[r["code"] for r in rows if r.get("conflict")],
        distinct=len(
            set(cur) | {r["code"] for r in old if r["quarter"] != "本轮未增季报"}
        ),
    )


if __name__ == "__main__":
    import sys

    root, intake = map(Path, sys.argv[1:])
    folder = root / "annex"
    folder.mkdir(exist_ok=True)
    print(statements(root, intake, folder))
