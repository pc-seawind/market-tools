"""两期附注与季末桥的增量逐股底稿。无卖方、无估值调用。"""

from decimal import Decimal as D
import re

BALANCE = "money_cap c_cash_equ_end_period note_cash excluded_total non_cur_liab_due_1y current_lease st_borr lt_borr bond_payable lease_liab long_payable acct_payable lt_eqt_invest oth_eq_invest trad_asset oth_non_cur_fin_assets minority_int capital treasury_share".split()
FLOW = "revenue n_income_attr_p n_cashflow_act c_pay_acq_const_fiolta operate_profit total_profit income_tax fin_exp_int_exp basic_eps diluted_eps depr_fa_coga_dpba fa_accrued use_right_asset_dep rou_accrued rou_additions rou_new rou_net amort_intang_assets lt_amort_deferred_exp".split()


def difference(a, b):
    if a is not None and b is not None:
        return str(D(str(a)) - D(str(b)))


def amounts_at(cells, prefix):
    return {k: cells.get(prefix + k, {}).get("value") for k in BALANCE + FLOW}


def due_bridge(items, prefix, face):
    # 只计算有明确证据的部分；到期分项只解释总额，不叠加。
    parts = {}
    for x in items:
        if x["label"] in ("合计", "小计"):
            continue
        v = x["pair"].get(prefix)
        if v and v["value"] is not None:
            parts[f"{x['page']}:{x['line']} {x['label']}"] = str(v["value"])
    subtotal = sum(map(D, parts.values())) if parts else None
    return dict(due=parts, due_residual=difference(face, subtotal))


def link(job):
    rows = []
    q = job["q"]
    for day, prefix in [("20251231", "opening."), ("20260630", "")]:
        x = amounts_at(job["h"], prefix)
        same = q and amounts_at(q["prior"], "") if prefix else None
        restated = {
            k: [x[k], same[k]]
            for k in BALANCE
            if same
            and k not in ("c_cash_equ_end_period", "note_cash")
            and difference(x[k], same[k]) is not None
            and D(difference(x[k], same[k])) != 0
        }
        cash = x["note_cash"] if prefix else x["c_cash_equ_end_period"]
        diff = difference(x["money_cap"], cash)
        ap = job["ap"].get(day)
        rows.append(
            dict(
                day=day,
                **x,
                **due_bridge(job["due"], prefix, x["non_cur_liab_due_1y"]),
                cash_diff=diff,
                ap=ap,
                compare_9m_opening=restated,
                fixed_delta=difference(x["depr_fa_coga_dpba"], x["fa_accrued"]),
                rou_delta=difference(x["use_right_asset_dep"], x["rou_accrued"]),
            )
        )
    if q:
        x = amounts_at(q["cells"], "")
        rows.append(
            dict(
                day="20260930",
                **x,
                cash_diff=difference(x["money_cap"], x["c_cash_equ_end_period"]),
                face_minus_direct=difference(x["capital"], job["direct"]),
                eps_delta=difference(x["basic_eps"], x["diluted_eps"]),
                **{"delta_" + k: difference(x[k], rows[1][k]) for k in BALANCE},
            )
        )
    return rows


def blue(quarter, h1):
    # 同控：同一摘要的累计减单季，而非重述九月减原半年。
    out = {}
    for k, line, old in zip(
        ["revenue", "total_profit", "parent", "cfo"], [48, 50, 52, 60], [4, 5, 6, 10]
    ):

        def money(row):
            return [
                D(s.replace(",", ""))
                for s in re.findall(r"-?[\d,]+\.\d\d", row)
                if "," in s
            ]

        raw = quarter[0].splitlines()[line - 1]
        hist = h1[5].splitlines()[old - 1]
        a, b, c, x, y, z = money(raw)
        old26, old25 = money(hist)
        out[k] = dict(
            line=line,
            raw=raw,
            h1_line=old,
            h1=hist,
            **{
                year: dict(
                    q3=str(q),
                    nine=str(n),
                    h1_rebuilt=str(n - q),
                    original=str(base),
                    diff=str(n - q - base),
                )
                for year, q, n, base in [
                    ("2026", a, x, old26),
                    ("2025_before", b, y, old25),
                    ("2025_restated", c, z, old25),
                ]
            },
        )
    return out


def calculate(job, flow, perpetuity):
    c = job["code"]
    rows = link(job)
    notes = {}
    for label, doc in job["texts"].items():
        pages = doc.split("\f")
        selected = {}
        for page, body in enumerate(pages, 1):
            lines = body.splitlines()
            for i, line in enumerate(lines):
                if re.search(
                    r"租赁负债利息|租赁利息|未确认融资|应付利息|本金及利息|支付.*租金|新增租赁|租赁变更|利息资本化|资本化.*利息|不属于现金及现金等价物|以.*结算的股份支付|稀释每股收益|同一控制下企业合并|追溯调整|应付工程设备|已[经]?收到.*款|实[际]?支付|已完成.*登记|专项应付款|长期应付款\(含|长期应付款（含|质押.*股|套期会计|黄金租赁|租借黄金|托管金|使用权资产本期",
                    "".join(line.split()),
                ):
                    selected[f"{page}:{i + 1}"] = lines[i : i + 2]
        notes[label] = selected
    result = dict(code=c, rows=rows, notes=notes)
    if c == "601798.SH":
        result["restored"] = blue(
            job["texts"]["601798-Q3"].split("\f"),
            job["texts"]["1225516888"].split("\f"),
        )
    return result
