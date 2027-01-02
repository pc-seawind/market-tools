"""开发复核分片：直接从披露长表取原币，重建特征、实绩；不读预测与计分表。"""

import math

FIELDS = {
    "s": "revenue",
    "cost": "oper_cost",
    "op": "operate_profit",
    "cfo": "n_cashflow_act",
    "buy": "c_pay_acq_const_fiolta",
    "assets": "total_assets",
    "bank": "money_cap",
    "ap": "acct_payable",
    "ar": "accounts_receiv",
    "inv": "inventories",
    "pre": "prepayment",
    "sell": "sell_exp",
    "admin": "admin_exp",
    "receipt": "c_fr_sale_sg",
    "rd": "rd_exp",
    "dep": "depr_fa_coga_dpba",
    "impairment": "assets_impair_loss",
    "credit": "credit_impa_loss",
    "fin": "fin_exp",
    "equity": "total_hldr_eqy_inc_min_int",
    "amort": "amort_intang_assets",
    "deferred": "lt_amort_deferred_exp",
    "income_tax": "income_tax",
    "surtax": "biz_tax_surchg",
    "goodwill": "goodwill",
}


def source(rows, y, cut, first=False):
    obs = {}
    for r in rows:
        if (
            not r["ann"]
            or not r["end"].startswith(str(y))
            or (first and r["typ"] != "1")
        ):
            continue
        clock = max(r["ann"], r["actual"])
        if clock > cut:
            continue
        for key, value in r.items():
            if (
                key
                not in set(FIELDS.values())
                | {
                    "contract_liab",
                    "adv_receipts",
                    "contract_assets",
                    "r_and_d",
                    "cip",
                    "cip_total",
                    "fix_assets",
                    "fix_assets_total",
                    "invest_income",
                    "fv_value_chg_gain",
                    "asset_disp_income",
                    "oth_income",
                }
                or not value
            ):
                continue
            obs.setdefault(key, {}).setdefault(clock, set()).add(float(value))
    p = {}
    for key, dates in obs.items():
        amount = dates[(min if first else max)(dates)]
        if len(amount) > 1 and key in FIELDS.values():
            return None
        if len(amount) == 1:
            alias = next((k for k, f in FIELDS.items() if key == f), key)
            p[alias] = next(iter(amount)) / 1e8
    if (
        not {"assets", "bank", "ap", "s", "cost", "op", "cfo", "buy", "equity"}
        <= p.keys()
    ):
        return None
    p["cap"] = p["assets"] - p["bank"] - p["ap"]
    if min(p["s"], p["cap"]) <= 0:
        return None
    p["cash"] = p["cfo"] - p["buy"]
    if "sell" in p and "admin" in p:
        p["fees"] = p["sell"] + p["admin"]
    if {"inv", "ar", "pre"} <= p.keys():
        p["wc"] = p["inv"] + p["ar"] + p["pre"] - p["ap"]
    for alias, src in [
        (
            "advance",
            "contract_liab" if y >= 2020 or "contract_liab" in p else "adv_receipts",
        ),
        ("cip_one", "cip_total" if "cip_total" in p else "cip"),
        (
            "fix_assets_one",
            "fix_assets_total" if "fix_assets_total" in p else "fix_assets",
        ),
    ]:
        p["basis" + alias] = src
        p[alias] = p.get(src)
    return p


def basis(z, a, b):
    s = b["s"]
    g = s / a["s"] - 1
    prev = a["s"] / z["s"] - 1 if z else None
    gp = s - b["cost"]
    gm = gp / s
    last = (a["s"] - a["cost"]) / a["s"]
    eff = s / b["cap"] >= a["s"] / a["cap"] or gm >= last
    burden = b["fees"] > gp
    rd = b.get("rd")
    receipt = b.get("receipt")
    if (
        rd is not None
        and rd >= s / 4
        and b["op"] < 0
        and (s < 10 or (receipt is not None and receipt < 0.8 * s) or burden)
    ):
        stage = 0
    elif g <= -0.1 and (not eff or b["op"] < 0 or gm < last):
        stage = 4
    elif g >= 0.15 and (a["s"] < 10 or burden or (b["op"] < 0 and b["buy"] > 0.05 * s)):
        stage = 1
    elif (
        g >= 0.15
        and (eff or b["buy"] > 0.05 * s)
        and not (prev is not None and prev < -0.1)
    ):
        stage = 2
    else:
        stage = 3
    cols = [
        math.log(s),
        math.log(s / a["s"]),
        prev,
        gm,
        gm - last,
        b["op"] / s,
        b["fees"] / s,
        rd / s if rd is not None else None,
        int(a["s"] < 5 or (z is not None and a["s"] < 0.7 * z["s"])),
        int(prev is not None and prev < -0.1 and g >= 0.15),
        int(abs(g) >= 1 or b["cap"] >= 2 * a["cap"]),
        s / b["cap"],
    ]
    cols.extend(
        b[k] / s if k in b else None
        for k in ("cash", "buy", "inv", "ar", "pre", "ap", "receipt")
    )
    cols.extend(int(i == stage) for i in range(5))
    # 新留出无一家属于旧五行业。
    return {"B" + str(i): v for i, v in enumerate(cols)} | {
        "B" + name: 0
        for name in (
            "数字芯片设计",
            "印制电路板",
            "光学元件",
            "综合乘用车",
            "其他计算机设备",
        )
    }


def calculate(x):
    result = []
    rows = x["rows"]
    for item in x["cases"]:
        y, cut = item["year"], item["cut"]
        a, b = [source(rows, yr, cut) for yr in (y - 1, y)]
        actual = [source(rows, yr, "20261229", True) for yr in range(y + 1, y + 5)]
        g = (actual[-1]["s"] / actual[0]["s"]) ** (1 / 3) - 1
        cash = sum(v["cash"] for v in actual[1:])
        result.append(
            dict(
                id=item["id"],
                group=item["group"],
                cut=cut,
                a=a,
                b=b,
                actual=actual,
                hc=int(g >= 0.15 and cash > 0),
                stall=int(g < 0 or actual[-1]["op"] < 0),
            )
        )
    return dict(code=x["code"], cases=result)
