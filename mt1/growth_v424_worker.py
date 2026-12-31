"""公司内纯计算：分离可见截面与结果路径。仅 Python 标准库。"""

from collections import defaultdict

REQUIRED = dict(
    equity="total_hldr_eqy_inc_min_int",
    s="revenue",
    cost="oper_cost",
    op="operate_profit",
    assets="total_assets",
    bank="money_cap",
    ap="acct_payable",
    cfo="n_cashflow_act",
    buy="c_pay_acq_const_fiolta",
)
DETAIL = dict(
    inv="inventories",
    ar="accounts_receiv",
    pre="prepayment",
    sell="sell_exp",
    admin="admin_exp",
    fin="fin_exp",
)
OPTIONAL = dict(
    rd="rd_exp",
    receipt="c_fr_sale_sg",
    dep="depr_fa_coga_dpba",
    amort="amort_intang_assets",
    deferred="lt_amort_deferred_exp",
    income_tax="income_tax",
    impairment="assets_impair_loss",
    credit="credit_impa_loss",
    surtax="biz_tax_surchg",
    goodwill="goodwill",
)
STAGES = ("技术验证", "商业化初期", "规模扩张", "成熟", "衰退")


def net24(x):
    return x - 0.2 * max(x, 0)


def enrich(b):
    b["cash"] = b["cfo"] - b["buy"]
    b["gross"] = b["s"] - b["cost"]
    b["gm"] = b["gross"] / b["s"]
    b["turn"] = b["s"] / b["cap"]
    if b.get("sell") is not None and b.get("admin") is not None:
        b["fees"] = b["sell"] + b["admin"]
    if b.get("fin") is not None:
        b["ebit"] = b["op"] + b["fin"]
        b["nopat"] = net24(b["ebit"])
        if "fees" in b:
            b["other_op"] = b["ebit"] - b["gross"] + b["fees"]
    if all(b.get(k) is not None for k in ("inv", "ar", "pre")):
        b["wc"] = b["inv"] + b["ar"] + b["pre"] - b["ap"]
        b["other_cap"] = b["cap"] - b["wc"]
    if all(b.get(k) is not None for k in ("dep", "amort", "deferred")):
        b["da"] = b["dep"] + b["amort"] + b["deferred"]
    return b


def snapshot24(rows, cut, initial=False):
    """保留确切来源。初报按最早初表，截面按最近公告；空值不能替代0。"""
    visible = [
        r
        for r in rows
        if r["clock"]
        and r["clock"] <= cut
        and r["typ"] in (("1",) if initial else ("1", "4"))
    ]
    vals, used, stamps = {}, {}, []
    for key, field in (REQUIRED | DETAIL | OPTIONAL).items():
        available = [r for r in visible if r.get(field) not in ("", None)]
        if not available:
            if key in REQUIRED:
                return None, "缺版:" + field
            vals[key] = None
            continue
        stamp = (min if initial else max)(r["clock"] for r in available)
        same = [r for r in available if r["clock"] == stamp]
        if len({float(r[field]) for r in same}) > 1:
            return None, "同日冲突:" + field
        vals[key] = float(same[0][field]) / 1e8
        used[key] = same[0]["id"]
        stamps.append(stamp)
    vals["cap"] = vals["assets"] - vals["bank"] - vals["ap"]
    if min(vals["s"], vals["cap"]) <= 0:
        return None, "收入或资本非正"
    vals.update(
        at=max(stamps),
        refs=";".join(k + ":" + v for k, v in used.items()),
        missing=";".join(k for k in DETAIL if vals[k] is None),
    )
    return enrich(vals), ""


def stage24(a, b, z=None):
    """只比较连续可见年度；不把收入反弹、资产突增直接当成商业化。"""
    s = b["s"]
    g = s / a["s"] - 1
    prev = a["s"] / z["s"] - 1 if z else None
    low = a["s"] < 5 or (z is not None and a["s"] < 0.7 * z["s"])
    bounce = prev is not None and prev < -0.1 and g >= 0.15
    jump = abs(g) >= 1 or b["cap"] >= 2 * a["cap"]
    rd = b.get("rd")
    collect = b.get("receipt")
    weak = collect is not None and collect < 0.8 * s
    fees = b.get("fees")
    burden = fees is not None and fees > b["gross"]
    testing = (
        rd is not None and rd >= 0.25 * s and b["op"] < 0 and (s < 10 or weak or burden)
    )
    invest = b["buy"] > 0.05 * s
    efficient = b["turn"] >= a["turn"] or b["gm"] >= a["gm"]
    if testing:
        phase = STAGES[0]
    elif g <= -0.1 and (not efficient or b["op"] < 0 or b["gm"] < a["gm"]):
        phase = STAGES[4]
    elif g >= 0.15 and (a["s"] < 10 or burden or (b["op"] < 0 and invest)):
        phase = STAGES[1]
    elif g >= 0.15 and (efficient or invest) and not bounce:
        phase = STAGES[2]
    else:
        phase = STAGES[3]
    flags = [
        k
        for k, v in (
            ("低基", low),
            ("回升", bounce),
            ("跳变", jump),
            ("弱回款", weak),
            ("缺研发", rd is None),
            ("缺收现", collect is None),
            ("缺前史", z is None),
            ("边缘", abs(g - 0.15) < 0.03 or abs(g + 0.1) < 0.03),
        )
        if v
    ]
    return dict(
        stage=phase,
        g=g,
        gprev=prev,
        low=int(low),
        bounce=int(bounce),
        jump=int(jump),
        uncertain=";".join(flags),
    )


def calculate(x, flow=None, perpetuity=None):
    by = defaultdict(list)
    for row in x["versions"]:
        by[int(row["year"])].append(row)
    first = {}
    for year, rows in by.items():
        value, reason = snapshot24(rows, x["freeze"], True)
        first[str(year)] = dict(value=value, reason=reason)
    origins = []
    for o in x["roster"]:
        y = int(o["year"])
        (z, _), (a, ea), (b, eb) = [
            snapshot24(by[t], o["cut"]) for t in (y - 2, y - 1, y)
        ]
        known = [i for i in x["events"] if i["public_by"] <= o["cut"]]
        problem = eb or ea
        if any(int(i["year"]) == y for i in known) or (
            x["code"] == "000927.SZ" and o["cut"] >= "20201203"
        ):
            problem = "已知重组"
        if any(int(i["year"]) == y - 1 for i in known):
            z = None
        meta = dict(o, problem=problem)
        if a and b:
            meta.update(
                stage24(a, b, z),
                last_stage=stage24(z, a)["stage"] if z else None,
                missing=b.get("missing"),
            )
        origins.append(dict(meta=meta, z=z, a=a, b=b))
    return dict(code=x["code"], first=first, origins=origins)
