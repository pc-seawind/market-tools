"""冻结 V2.1 公司包的字段交集；不把收益率当逐笔派息。"""

import json


def audit(fields, price):
    groups = dict(
        proxy_shares=("shares",),
        capex=("capex",),
        inventory=("inventories",),
        yield_ttm=("dv_ttm",),
        adjusted_ebit=("operate_profit", "int_exp", "int_income", "invest_income"),
        da=("depr_fa_coga_dpba", "amort_intang_assets", "rou_da"),
        delta_wc=("operating_wc_begin", "operating_wc_end"),
        bridge=("free_cash", "debt", "lease", "minority_equity"),
        dividend=("paid_dps", "pay_date"),
        shares=("total_share",),
    )
    flags = {
        k: all(fields.get(x) is not None for x in names) for k, names in groups.items()
    }
    flags["price"] = price
    flags["thin"] = all(
        flags[k] for k in ("price", "proxy_shares", "capex", "inventory")
    )
    flags["fcff_inputs"] = all(
        flags[k] for k in ("adjusted_ebit", "da", "capex", "delta_wc")
    )
    return flags


def inputs(root):
    packs = json.loads((root / "value-f559/research/companies.json").read_text())
    prices = json.loads((root / "value-6e4c/pool.json").read_text())
    return {c: (r["fields"], prices[c]["price"]) for c, r in packs.items()}


def counts(rows):
    return {k: sum(r[k] for r in rows.values()) for k in next(iter(rows.values()))}
