"""同一份中报内核算。只使用原始提取和有勾稽依据的排除项，不读验收底稿。"""

from .value_financial_facts import CAPEX, DA, DEBT, EBIT, NONOP, TAX, WC
from .value_intrinsic import bridge, history

BALANCE = (*WC[:7], "ap_project", *WC[7:])
GROUPS = {
    "h1": (*EBIT, *TAX, CAPEX),
    "da": (*DA, "rou_net"),
    "opening": tuple("opening." + k for k in BALANCE),
    "june": BALANCE,
    "assets": ("money_cap", "c_cash_equ_end_period", *NONOP),
    "claims": (*DEBT, "minority_int"),
}
CORE = sum((GROUPS[k] for k in ("h1", "da", "opening", "june")), ())
BRIDGE = (*GROUPS["assets"], *GROUPS["claims"], "current_lease", "excluded_total")


def payable_conflicts(cells):
    return [
        prefix + "应付其他款性质未明，明列购建以外的余额不能全作材料服务款"
        for prefix in ("", "opening.")
        if cells.get(prefix + "ap_other", {}).get("value")
    ]


def calculate(extracted, *, history_only=False):
    cells = extracted["cells"]
    values = {k: c["value"] for k, c in cells.items() if c["value"] is not None}
    excluded = {k: c["excluded"] for k, c in cells.items() if c.get("excluded") and c["value"] is None}
    calc = {**dict.fromkeys(excluded, 0), **values}
    raw = {g: [values.get(k) for k in keys] for g, keys in GROUPS.items()}
    inputs = {g: [calc.get(k) for k in keys] for g, keys in GROUPS.items()}
    conflicts = [*extracted["conflicts"], *payable_conflicts(cells)]
    differences, bridge_issues = [], []

    def reconcile(a, b, target):
        if a in values and b in values and abs(values[a] - values[b]) > 0.005:
            target.append(f"{a} {values[a]:,.2f} 与 {b} {values[b]:,.2f} 差 {values[a] - values[b]:+,.2f}元")

    for prefix in ("", "opening."):
        reconcile(prefix + "acct_payable", prefix + "ap_total", conflicts)
        if all(prefix + k in calc for k in ("ap_project", "ap_operating", "acct_payable")):
            residual = (
                calc[prefix + "acct_payable"] - calc[prefix + "ap_project"] - calc[prefix + "ap_operating"]
            )
            if abs(residual) > 0.005:
                conflicts.append(prefix + "应付材料、工程与报表未勾平")
    reconcile("n_cashflow_act", "supplement_cfo", conflicts)
    reconcile(DA[0], "fa_accrued", differences)
    reconcile(DA[1], "rou_accrued", differences)
    reconcile("non_cur_liab_due_1y", "current_total", bridge_issues)
    reconcile("c_cash_equ_end_period", "note_cash", bridge_issues)
    reconcile("lease_liab", "lease_total", bridge_issues)

    missing = [k for k in CORE if k not in calc]
    missing_bridge = [k for k in BRIDGE if k not in calc]
    h = b = proxy = None
    if "n_cashflow_act" in values and CAPEX in values:
        proxy = values["n_cashflow_act"] - values[CAPEX]
    if "total_profit" in calc and calc["total_profit"] <= 0:
        conflicts.append("税前利润非正，经营税率不能据此确定")
    if not missing and not conflicts:
        h = dict(history(inputs, "h1"), period="20260630")
        if "noncash_purchase" in values:
            bills = values["noncash_purchase"]
            h.update(noncash_purchase=bills, fcff_after_bills=h["fcff"] - bills)
        if "rou_accrued" in values and abs(values[DA[1]] - values["rou_accrued"]) > 0.005:
            h["alternative_rou"] = h["fcff"] + values["rou_accrued"] - values[DA[1]]
    if history_only:
        return dict(raw=raw, excluded=excluded, history=h, missing=missing, conflicts=list(dict.fromkeys(conflicts)))
    cash_items = {k: v for k, v in values.items() if k.startswith("excluded_cash.")}
    if all(k in calc for k in ("money_cap", "c_cash_equ_end_period", "excluded_total")):
        if abs(calc["money_cap"] - calc["c_cash_equ_end_period"] - calc["excluded_total"]) > 0.005:
            bridge_issues.append("货币资金与现金等价物差额未由附注勾平")
        if abs(sum(cash_items.values()) - calc["excluded_total"]) > 0.005:
            bridge_issues.append("受限、定存等分项未勾平")
    if "non_cur_liab_due_1y" in calc:
        due = sum(
            values[k]
            for k in ("current_lt", "current_interest", "current_lease", "current_bond")
            if k in values
        )
        if abs(calc["non_cur_liab_due_1y"] - due) > 0.005:
            bridge_issues.append("一年内到期未完全拆为计息本金、息及租赁")
    if any(values.get(k) for k in ("current_other", "current_provision", "st_bonds_payable")):
        bridge_issues.append("存在一年内到期其他款、预计负债或短债待拆")
    if not missing_bridge and not bridge_issues and not extracted["conflicts"]:
        # 仅为六月账面界限：零跨期调整，非假定经营留存为零的实际权益估值。
        cash = calc["c_cash_equ_end_period"]
        shares = values.get("shares")
        bound = bridge(inputs, shares, paid=0, elapsed=0, reserve=0)
        b = dict(
            period="20260630",
            debt=bound["debt"],
            net_debt=bound["net_debt"],
            current_lease_included=calc["current_lease"],
            cash=cash,
            money=calc["money_cap"],
            excluded_cash=cash_items,
            nci=bound["nci"],
            nonop=bound["nonop"],
            shares=shares,
            excess_cash=None,
            excess_cash_bounds=[0, cash],
            outside_bridge=values.get("oth_non_cur_fin_assets"),
        )
    return dict(
        raw=raw,
        excluded=excluded,
        history=h,
        bridge=b,
        proxy=proxy,
        missing=missing,
        missing_bridge=missing_bridge,
        conflicts=conflicts,
        bridge_issues=bridge_issues,
        differences=differences,
    )
