"""区间恒等式，不构造组合、数量或复投交易。"""

from .growth_v430_price import quote_gap


def events(action, start, stop):
    unique = {}
    for r in action:
        d = r["ex_date"]
        if not start < d <= stop or r["div_proc"] != "实施":
            continue
        pair = (r["stk_div"], r["cash_div_tax"])
        if "" in pair or (d in unique and unique[d] != pair):
            return dict(event_gap="同日冲突或缺分项")
        unique[d] = pair
    multiple = 1.0
    cash = 0.0
    for d in sorted(unique):
        bonus, div = map(float, unique[d])
        cash += multiple * div
        multiple *= 1 + bonus
    return dict(
        event_gap="", ex=";".join(sorted(unique)), split=multiple, per_share_cash=cash
    )


def attribution(a, b, x, y, actions):
    z = dict(
        a_close=a["close"],
        b_close=b["close"],
        a_factor=a["adj_factor"],
        b_factor=b["adj_factor"],
    )
    factor = b["adj_factor"] / a["adj_factor"]
    price = b["close"] / a["close"]
    z.update(raw=price - 1, ret=price * factor - 1, factor=factor, **actions)
    if actions["event_gap"]:
        return dict(z, basis="权益待拆")
    bonus = actions["split"]
    cash = actions["per_share_cash"] / a["close"]
    adjusted = price * bonus
    z.update(
        split_correction=adjusted - price,
        cash_return=cash,
        other=price * factor - adjusted - cash,
        split_return=adjusted - 1,
    )
    if any(not p.get("total_share") or p["total_share"] <= 0 for p in (a, b)):
        return dict(z, basis="缺股数")
    u, v = a["total_share"] / 1e4, b["total_share"] / 1e4
    cap = b["close"] * v / (a["close"] * u)
    z.update(
        shares0=u,
        shares1=v,
        economic_change=v / (bonus * u) - 1,
        share_effect=adjusted - cap,
        cap_growth=cap - 1,
    )
    for k in ("op", "s", "parent"):
        z[k + "0"], z[k + "1"] = x.get(k), y.get(k)
        if x.get(k) is not None and y.get(k) is not None:
            z[k + "_eps0"] = x[k] / u
            z[k + "_eps1"] = y[k] / v
            z[k + "_split_delta"] = y[k] * bonus / v - x[k] / u
    key = next(
        (
            k
            for k in ("parent", "s")
            if all(t.get(k) is not None and t[k] > 0 for t in (x, y))
        ),
        None,
    )
    if not key:
        return dict(z, basis="缺可用分母")
    growth = y[key] / x[key]
    z.update(
        basis="PE" if key == "parent" else "PS",
        fundamental=growth - 1,
        multiple0=a["close"] * u / x[key],
        multiple1=b["close"] * v / y[key],
        multiple_effect=cap - growth,
    )
    if key == "parent" and all(t.get("op") is not None and t["op"] > 0 for t in (x, y)):
        z.update(
            op_effect=y["op"] / x["op"] - 1,
            conversion_effect=growth - y["op"] / x["op"],
        )
    z["residual"] = z["ret"] - sum(
        z[k]
        for k in (
            "fundamental",
            "multiple_effect",
            "share_effect",
            "cash_return",
            "other",
        )
    )
    return z


def security(w, obs, c, action, x, y, exit_day, merger):
    start, stop = w["begin"], w["finish"]
    a, b = obs[c, start], obs[c, stop]
    idx0, idx1 = (obs["000300.SH", d]["close"] for d in (start, stop))
    z = dict(
        idx0=idx0,
        idx1=idx1,
        index_return=idx1 / idx0 - 1,
        ttm0=x.get("period"),
        ttm1=y.get("period"),
        refs0=x.get("refs"),
        refs1=y.get("refs"),
        at0=x.get("at"),
        at1=y.get("at"),
    )
    bad = []
    if exit_day and exit_day <= stop:
        bad.append("退市")
    if merger:
        bad.append("交割")
    for prefix, p in (("起", a), ("末", b)):
        if quote_gap(p):
            bad.append(prefix + quote_gap(p))
        if not p.get("adj_factor") or p["adj_factor"] <= 0:
            bad.append(prefix + "缺因子")
    if bad:
        return dict(z, reason=";".join(bad), lo=-1, hi="+∞")
    z.update(attribution(a, b, x, y, events(action, start, stop)))
    return dict(
        z, reason="", excess=z["ret"] - z["index_return"], lo=z["ret"], hi=z["ret"]
    )
