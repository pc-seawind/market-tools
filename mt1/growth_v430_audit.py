"""仅开发复核：从原始科目和端点重建20241231整年，独立于生产求值函数。"""

from collections import defaultdict
from decimal import Decimal as D

from .growth_v430_sources import DOC, save, table


def audit(c, rows, prices, actions):
    used = set()

    def fact(d, k, asof="20241231", first=False):
        good = [
            r
            for r in rows
            if r["end_date"] == d
            and r[k]
            and r["clock"]
            and r["clock"] <= asof
            and (not first or r["report_type"] == "1")
        ]
        if not good:
            return None
        when = (min if first else max)(t["clock"] for t in good)
        cells = {D(t[k]): t["ref"] for t in good if t["clock"] == when}
        if len(cells) != 1:
            return None
        x, ref = cells.popitem()
        used.add(ref)
        return x / D(10**8)

    def ttm(y, k, asof="20241231"):
        return (
            fact(f"{y}0930", k, asof)
            + fact(f"{y - 1}1231", k, asof)
            - fact(f"{y - 1}0930", k, asof)
        )

    sales = "revenue"
    profit = "operate_profit"
    cash = "n_cashflow_act"
    cap = "c_pay_acq_const_fiolta"

    def quarter(y):
        return fact(f"{y}0930", sales) - fact(f"{y}0630", sales)

    s = ttm(2024, sales)
    g = max(
        D("-.40"),
        min(D(".60"), (s / ttm(2023, sales) + quarter(2024) / quarter(2023)) / 2 - 1),
    )
    m = ttm(2024, profit) / s
    cfo, capex = ttm(2024, cash), ttm(2024, cap)
    q = (cfo - capex) / s
    # 24年Q4尚未披露，绝不读24年年报。
    prior = [
        fact("20240331", sales),
        fact("20240630", sales) - fact("20240331", sales),
        quarter(2024),
        (fact("20231231", sales) - fact("20230930", sales)) * (1 + g),
    ]
    total = sum(prior) * (1 + g)
    pv = sum(
        x * (1 + g) / D("1.10") ** (D(t) / 365)
        for x, t in zip(prior, (90, 181, 273, 365))
    )
    outlay = pv * g / (1 + g) / 2
    terminal_sales = total / D("1.10") / D(".08")

    def b(k):
        return fact("20240930", k)

    debt = sum(
        v
        for v in map(
            b,
            ("st_borr", "lt_borr", "bond_payable", "non_cur_liab_due_1y", "lease_liab"),
        )
        if v is not None
    )
    minority = b("minority_int")
    if minority is None:
        minority = b("total_hldr_eqy_inc_min_int") - b("total_hldr_eqy_exc_min_int")
    price = prices[c, "20241231"]
    ev = (
        price["close"] * price["total_share"] / 10000 + debt + minority - b("money_cap")
    )
    cost = outlay + terminal_sales / D(100)
    req = (ev + cost) / (D(".75") * (pv + D("1.02") * terminal_sales))
    back = (pv * req * D(".75") - outlay) + terminal_sales * (
        D("1.02") * req * D(".75") - D(".01")
    )
    fixed_m = (
        m * D(".75") * (pv + D("1.02") * terminal_sales)
        - pv / 2
        - terminal_sales / D(100)
    )
    scale = (ev - pv / (1 + g) / 2) / fixed_m if fixed_m else None

    def actual(k):
        return fact("20251231", k, "20261229", True)

    real_s, real_op, real_net = (
        actual(sales),
        actual(profit),
        actual(cash) - actual(cap),
    )
    a, z = prices[c, "20250102"], prices[c, "20251231"]
    split = D(1)
    div = D(0)
    for _, (bonus, d) in sorted(actions.items()):
        div += d * split
        split *= 1 + bonus
    cash_return = div / a["close"]
    ret = z["close"] * z["adj_factor"] / (a["close"] * a["adj_factor"]) - 1
    before = ttm(2024, "n_income_attr_p", "20250102")
    after = ttm(2025, "n_income_attr_p", "20251231")
    cap_ratio = z["close"] * z["total_share"] / (a["close"] * a["total_share"])
    fundamental = after / before - 1
    mult = cap_ratio - after / before
    dilution = cap_ratio * (split * a["total_share"] / z["total_share"] - 1)
    other = ret - (z["close"] * split / a["close"] - 1) - cash_return
    return dict(
        G=g,
        M=m,
        Q=q,
        cfo=cfo,
        cap=capex,
        s=s,
        debt_disclosed=debt,
        ev=ev,
        required=req,
        pv=back,
        scale=scale if scale and scale > 0 else None,
        model_s=total,
        actual_s=real_s,
        error_s=real_s - total,
        actual_op=real_op,
        error_op=real_op - total * m,
        surprise_op=real_op - total * req,
        actual_net=real_net,
        error_net=real_net - total * q,
        surprise_net=real_net - total * (q + req - m),
        ret=ret,
        fundamental=fundamental,
        multiple_effect=mult,
        share_effect=dilution,
        cash_return=cash_return,
        other=other,
        refs=";".join(sorted(used)),
    )


def main():
    data, prices, events = defaultdict(list), defaultdict(dict), defaultdict(dict)
    for r in table(DOC / "原行.csv"):
        data[r["ts_code"]].append(r)
    for r in table(DOC / "市场原值.csv"):
        for k in ("total_share", "close", "adj_factor"):
            if r[k]:
                prices[r["ts_code"], r["trade_date"]][k] = D(r[k])
    for r in table(DOC / "权益.csv"):
        if r["div_proc"] == "实施" and "20250102" < r["ex_date"] <= "20251231":
            events[r["ts_code"]][r["ex_date"]] = r["stk_div"], r["cash_div_tax"]
    expected = defaultdict(dict)
    for name in ("时点质量", "情景", "判卷", "归因", "逐笔"):
        for r in table(DOC / (name + ".csv")):
            if (
                r.get("day", r.get("cutoff")) == "20241231"
                and r.get("case", "主") == "主"
            ):
                expected[r["id"]].update(r)
    results = []
    for t, r in sorted(expected.items()):
        if (
            r["problem"]
            or r.get("period") != "20240930"
            or r.get("basis") != "PE"
            or r.get("ttm0") != "20240930"
            or r.get("ttm1") != "20250930"
            or not r.get("P")
            or not r.get("actual_net")
            or r["status"] != "成熟"
        ):
            continue
        c = r["code"]
        result = audit(
            c,
            data[c],
            prices,
            {d: (D(b), D(cash)) for d, (b, cash) in events[c].items()},
        )
        for k, v in result.items():
            if k == "refs":
                continue
            if v is None:
                assert not r[k], (c, k, r[k])
            else:
                assert abs(v - D(r[k])) < D("1e-7"), (c, k, v, r[k])
        results.append(dict(id=t, name=r["name"], industry=r["sector"], **result))
    save("独算", results)
    sectors = {x["industry"] for x in results}
    print(len(results), sectors)
    assert len(sectors) >= 2


if __name__ == "__main__":
    main()
