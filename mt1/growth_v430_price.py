"""条件反解。EV 和流量同为亿元；一条方程两个约束实验，不能联立当共识。"""

from datetime import date

from .growth_v430_worker import DEBT

CASES = {
    "主": {},
    "低折现": {"w": 0.08},
    "高折现": {"w": 0.12},
    "稳态零": {"g": 0},
    "稳态三": {"g": 0.03},
    "效率一": {"eff": 1},
    "效率三": {"eff": 3},
    "不扣现金": {"cash": False},
    "无对价增股": {"dilute": 0.1},
    "八折融资": {"dilute": 0.1, "paid": 0.8},
    "低税": {"tax": 0.15},
    "增收放慢": {"slope": -0.05},
    "增收加速": {"slope": 0.05},
}


def quote_gap(p):
    if p.get("halt"):
        return "停牌"
    if not p.get("vol") or p["vol"] <= 0 or not p.get("close") or p["close"] <= 0:
        return "缺价或成交"
    return ""


def enterprise(a, p, cash=True, dilute=0.0, paid=0.0):
    if quote_gap(p):
        return dict(issue=quote_gap(p))
    if not p.get("total_share") or p["total_share"] <= 0:
        return dict(issue="缺股数")
    if a.get("cash") is None:
        return dict(issue="缺资产表现金")
    missing = [k for k in DEBT if a[k] is None]
    debt = sum(a[k] for k in DEBT if a[k] is not None)
    minority = a["minority"]
    if minority is None and None not in (a["equity"], a["owner"]):
        minority = a["equity"] - a["owner"]
    if minority is None:
        return dict(issue="少数权益不可识别")
    equity = p["close"] * p["total_share"] / 10000
    proceeds = equity * dilute * paid
    ev = equity * (1 + dilute) - proceeds + debt + minority - (a["cash"] if cash else 0)
    return dict(
        equity_value=equity,
        debt_disclosed=debt,
        debt_missing=";".join(missing),
        minority=minority,
        cash_balance=a["cash"],
        proceeds=proceeds,
        ev=ev,
        issue="EV非正" if ev <= 0 else "",
    )


def discounted(path, day, model_margin, margin, mult, w, g, eff, tax):
    """从时钟以后的流量估值；若当季已开始，只含模型桥的剩余部分。"""
    explicit = 0.0
    capital = 0.0
    last = []
    clock = date.fromisoformat(day)
    lag = {}
    for t in path:
        end = date.fromisoformat(t["period"])
        year = end.year
        s = t["model_s"] * (mult if t["future"] else 1.0)
        last.append(s)
        prev = lag.get(t["period"][4:], t["base_s"])
        lag[t["period"][4:]] = s
        if end <= clock:
            continue
        start = date(year, end.month - 2, 1)
        share = min(1.0, (end - clock).days / ((end - start).days + 1))
        # 一季的TTM变化 = 当季销售减上年同季。桥不使用实际。
        m = margin if t["future"] else model_margin
        df = (1 + w) ** ((clock - end).days / 365)
        invest = (s - prev) / eff
        explicit += share * df * (s * m * (1 - tax) - invest)
        capital += share * df * invest
    base = sum(last[-4:])
    tv = df * base * ((1 + g) * margin * (1 - tax) - g / eff) / (w - g)
    return dict(
        pv=explicit + tv,
        explicit=explicit,
        pv_invest=capital,
        terminal=tv,
        run_rate=base,
    )


def linear(target, zero, one):
    if abs(one - zero) < 1e-12:
        return None, "多解" if abs(target - zero) < 1e-12 else "无解"
    return (target - zero) / (one - zero), ""


def solve(
    a,
    path,
    p,
    w=0.10,
    g=0.02,
    eff=2.0,
    tax=0.25,
    cash=True,
    dilute=0.0,
    paid=0.0,
    slope=0.0,
):
    result = dict(
        w=w,
        tg=g,
        eff=eff,
        tax=tax,
        cash_applied=cash,
        dilute=dilute,
        paid=paid,
        slope=slope,
    )
    if a["gap"]:
        return dict(result, issue=a["gap"])
    bridge = enterprise(a, p, cash, dilute, paid)
    result.update(bridge)
    if result["issue"]:
        return result
    if w <= g or eff <= 0:
        return dict(result, issue="稳态不可识别")
    m = a["M"]
    ev = bridge["ev"]
    if slope:
        path = [
            dict(
                t,
                model_s=t["base_s"]
                * (1 + a["G"] + slope)
                ** (int(t["period"][:4]) - int(t["base_period"][:4])),
            )
            for t in path
        ]

    def value(rate, scale):
        return discounted(path, a["cutoff"], m, rate, scale, w, g, eff, tax)

    u = value(0, 1)["pv"]
    v = value(1, 1)["pv"]
    required, why = linear(ev, u, v)
    if why:
        return dict(result, issue=why)
    back = value(required, 1)
    x, why = linear(ev, value(m, 0)["pv"], value(m, 1)["pv"])
    if x is not None and x <= 0:
        why = "收入尺度非正无解"
        x = None
    return dict(
        result,
        **back,
        required=required,
        P=m - required,
        residual=back["pv"] - ev,
        terminal_fraction=back["terminal"] / ev,
        model_pv=value(m, 1)["pv"],
        margin_flag="带外" if required > 1 or required < 0 else "带内",
        scale=x,
        scale_issue=why,
        scale_back=value(m, x)["pv"] if x is not None else None,
        cash_rate=a["Q"] + required - m,
    )


def grade(a, path, actual, price):
    future = [t for t in path if t["future"]]
    row = dict(start_q=future[0]["period"], quarters=len(future), seller="无同钟首见")
    base = sum(t["base_s"] for t in future)
    row["season_base"] = base
    sales = sum(t["model_s"] for t in future)
    req = price.get("required")
    scale = price.get("scale")
    implied = dict(
        s=sales * scale if scale is not None else None,
        op=sales * req if req is not None else None,
        net=sales * price["cash_rate"] if req is not None else None,
    )
    for k in ("s", "op", "net"):
        times = [t.get("at_" + k) for t in actual]
        model = sum(t["model_" + k] for t in future)
        obs = None
        if len(times) == len(future) and all(times):
            obs = sum(t["actual_" + k] for t in actual)
            row["at_" + k] = max(times)
            row["after_" + k] = int(max(times) > future[-1]["period"])
        row["model_" + k] = model
        row["actual_" + k] = obs
        row["implied_" + k] = implied[k]
        if obs is not None:
            row["error_" + k] = obs - model
        if implied[k] is not None:
            row["exante_" + k] = model - implied[k]
            if obs is not None:
                row["surprise_" + k] = obs - implied[k]
    for tag in ("actual", "implied", "model", "exante", "error", "surprise"):
        if row.get(tag + "_s") is not None:
            row[tag + "_growth"] = row[tag + "_s"] / base - int(
                tag in ("actual", "implied", "model")
            )
    if row.get("actual_net") is not None:
        row["cash_realized"] = row["actual_net"] / sales
    return row
