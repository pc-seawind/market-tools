"""逐企业执行。只收披露和身份，不收价、横截面排名或同行结局。金额亿元。"""

from collections import defaultdict

if __package__:
    from .growth_v427_clock import qi, qend, visible
    from .growth_v428_worker import calculate as baseline
else:
    baseline = calculate  # noqa: F821 既有分片包前段是428 R2

FLOWS = dict(
    s="revenue",
    op="operate_profit",
    parent="n_income_attr_p",
    ebit30="ebit",
    total="total_profit",
    tax="income_tax",
    invest="invest_income",
    fair="fv_value_chg_gain",
    other="oth_income",
    disposal="asset_disp_income",
    cost="oper_cost",
    cfo="n_cashflow_act",
    cap="c_pay_acq_const_fiolta",
    receipts="c_fr_sale_sg",
    raise_eq="c_recp_cap_contrib",
    sub_eq="incl_cash_rec_saims",
    borrow="c_recp_borrow",
    repay="c_prepay_amt_borr",
    bond_in="proc_issue_bonds",
    payout="c_pay_dist_dpcp_int_exp",
    finance="n_cash_flows_fnc_act",
    cash_change="n_incr_cash_cash_equ",
    cfi="n_cashflow_inv_act",
    dep="depr_fa_coga_dpba",
    amort="amort_intang_assets",
    deferred="lt_amort_deferred_exp",
)
STOCKS = dict(
    inv="inventories",
    ar="accounts_receiv",
    pre="prepayment",
    ap="acct_payable",
    cip="cip_total",
    cip_old="cip",
    ppe="fix_assets_total",
    ppe_old="fix_assets",
    cash="money_cap",
    goodwill="goodwill",
    equity="total_hldr_eqy_inc_min_int",
    owner="total_hldr_eqy_exc_min_int",
    minority="minority_int",
    shares="total_share",
    st="st_borr",
    lt="lt_borr",
    bonds="bond_payable",
    due="non_cur_liab_due_1y",
    lease="lease_liab",
    contract="contract_liab",
)
DEBT = ("st", "lt", "bonds", "due", "lease")


def versions(rows, day, first=False):
    """按科目选可见版本；同日不同值不择优，空值不凭空生成数。"""
    v = defaultdict(dict)
    for r in rows:
        if not r["clock"] or r["clock"] > day or (first and r["report_type"] != "1"):
            continue
        cells = v[qi(r["end_date"])]
        for k, field in (FLOWS | STOCKS).items():
            if r.get(field) in ("", None):
                continue
            d = r["clock"]
            x = float(r[field]) / 1e8
            if k not in cells or (d < cells[k][1] if first else d > cells[k][1]):
                cells[k] = x, d, r["ref"]
            elif d == cells[k][1] and x != cells[k][0]:
                cells[k] = None, d, "冲突"
    return v


def span(v, q, kind):
    # 累计流量变单季或TTM；资产负债表只用期末。
    terms = [(q, 1)]
    if q % 4 != 3 and kind == "ttm":
        terms.extend([(q - q % 4 - 1, 1), (q - 4, -1)])
    if q % 4 and kind == "quarter":
        terms.append((q - 1, -1))
    refs, result = {}, {}
    for k in (*FLOWS, *STOCKS):
        total = 0
        for i, sign in terms if k in FLOWS else terms[:1]:
            cell = v.get(i, {}).get(k)
            if not cell or cell[0] is None:
                total = None
                break
            x, d, ref = cell
            refs[ref] = d
            total += x * sign
        result[k] = total
    for key in ("cip", "ppe"):
        if result[key] is None:
            result[key] = result[key + "_old"]
    result.update(
        period=qend(q), refs=";".join(sorted(refs)), at=max(refs.values(), default="")
    )
    if None not in (result["cfo"], result["cap"]):
        result["net"] = result["cfo"] - result["cap"]
    return result


def diff(x, y):
    return x - y if x is not None and y is not None else None


def quality(cur, prior):
    r = cur.copy()
    for k in (
        "inv",
        "ar",
        "pre",
        "ap",
        "cip",
        "ppe",
        "cash",
        "shares",
        "op",
        "parent",
        "s",
        "goodwill",
        "cap",
        "cfo",
        "receipts",
        "ebit30",
    ):
        r["delta_" + k] = diff(cur[k], prior[k])
    for k in ("s", "op", "parent", "shares"):
        if prior[k] is not None and prior[k] > 0 and cur[k] is not None:
            r["growth_" + k] = cur[k] / prior[k] - 1
    if r["s"] and r["s"] > 0:
        for k in ("op", "parent", "net", "cap", "receipts", "ar", "inv", "ap"):
            if r.get(k) is not None:
                r[k + "_ratio"] = r[k] / r["s"]
    if (
        None not in (cur["cost"], prior["cost"], cur["ap"], prior["ap"])
        and min(cur["cost"], prior["cost"]) > 0
    ):
        r["ap_days_change"] = 365 * (
            cur["ap"] / cur["cost"] - prior["ap"] / prior["cost"]
        )
    if None not in (r["delta_inv"], r["delta_ar"], r["delta_pre"], r["delta_ap"]):
        r["wc"] = r["delta_inv"] + r["delta_ar"] + r["delta_pre"] - r["delta_ap"]
        if None not in (r["delta_ppe"], r["delta_cip"]):
            r["asset_investment"] = r["wc"] + r["delta_ppe"] + r["delta_cip"]
            if r["asset_investment"] > 0 and r["delta_op"] is not None:
                r["asset_efficiency"] = r["delta_op"] * 0.75 / r["asset_investment"]
        if None not in (cur["cap"], cur["dep"], cur["amort"], cur["deferred"]):
            ni = r["wc"] + cur["cap"] - cur["dep"] - cur["amort"] - cur["deferred"]
            r["net_investment"] = ni
            if cur["ebit30"] is not None:
                r["fcff_proxy"] = cur["ebit30"] * 0.75 - ni
            if ni > 0 and r["delta_ebit30"] is not None:
                r["incremental_return"] = r["delta_ebit30"] * 0.75 / ni
    if "net" in cur and r["delta_ap"] is not None:
        r["net_ex_ap_increase"] = cur["net"] - max(r["delta_ap"], 0)
    if cur["raise_eq"] is not None and cur["sub_eq"] is not None:
        r["ex_sub_raise"] = cur["raise_eq"] - cur["sub_eq"]
    r["loan_net"] = diff(cur["borrow"], cur["repay"])
    if "net" in cur:
        f, balance = cur["finance"], cur["cash_change"]
        r["coverage"] = (
            "覆盖购建" if cur["net"] > 0 else "平衡" if cur["net"] == 0 else "缺口"
        )
        r["financing"] = "筹资缺" if f is None else "净流入" if f > 0 else "非净流入"
        r["draw"] = (
            "变动缺" if balance is None else "消耗现金" if balance < 0 else "未净消耗"
        )
        if f is not None and balance is not None:
            r["without_financing"] = balance - f
            r["external_support"] = int(cur["net"] < 0 and f > 0 and balance - f < 0)
            r["other_bridge"] = balance - f - cur["net"]
    return r


def predict30(v, day, end):
    # 不传任何当期或未来价格，更不传首报结局。
    qs = [i for i, fields in v.items() if "s" in fields]
    if not qs:
        return dict(gap="无披露"), []
    q = max(qs)
    cur, prev = span(v, q, "ttm"), span(v, q - 4, "ttm")
    r = quality(cur, prev)
    r.update(prior_refs=prev["refs"], cutoff=day)
    if q < qi(day) - 3:
        return dict(r, gap="缺近季"), []
    hist = {i: span(v, i, "quarter") for i in range(q - 4, q + 1)}
    r["season_refs"] = "|".join(x["refs"] for x in hist.values())
    if (
        any(not x["s"] or x["s"] < 0 for x in hist.values())
        or not r["s"]
        or r["s"] < 0
        or r.get("growth_s") is None
        or r.get("op_ratio") is None
        or r.get("net_ratio") is None
    ):
        return dict(r, gap="缺TTM/季或基数非正"), []
    qg = hist[q]["s"] / hist[q - 4]["s"] - 1
    g = min(0.6, max(-0.4, (qg + r["growth_s"]) / 2))
    r.update(G=g, Q=r["net_ratio"], M=r["op_ratio"], quarter_g=qg, gap="")
    path = []
    for t in range(q + 1, qi(end) + 1):
        i = q - (q - t) % 4
        s = hist[i]["s"] * (1 + g) ** ((t - i) // 4)
        path.append(
            dict(
                period=qend(t),
                base_period=qend(i),
                base_s=hist[i]["s"],
                model_s=s,
                model_op=s * r["M"],
                model_net=s * r["Q"],
                future=int(t > qi(day)),
            )
        )
    return r, path


def actual30(first, path):
    """与价和估计隔离的首报；只评价尚未开始的整季。"""
    future = []
    for t in path:
        if not t["future"]:
            continue
        q = qi(t["period"])
        a = span(first, q, "quarter")
        item = dict(period=t["period"], refs=a["refs"])
        for key, fields in (("s", ("s",)), ("op", ("op",)), ("net", ("cfo", "cap"))):
            if a.get(key) is not None:
                item["actual_" + key] = a[key]
                item["at_" + key] = max(
                    first[i][k][1]
                    for k in fields
                    for i in ([q, q - 1] if q % 4 else [q])
                )
        future.append(item)
    return future


def calculate(item):
    # 427里“训练”仅为允许2013起枚举的分支；取本批锁定年，不接入旧训练。
    base = baseline(item)
    years = item["years"]
    first = versions(item["rows"], item["freeze"], True)
    annual = []
    for y in sorted({y + j for y in years for j in range(4)}):
        t = y * 4 + 3
        if t in first:
            annual.append(
                quality(span(first, t, "annual"), span(first, t - 4, "annual"))
            )
    ledger = [
        dict(a, role="430") for a in base["audit"] if int(a["origin"][:4]) in years
    ]
    for a in ledger:
        if a["status"] != "成熟":
            a.pop("hc", None)
    result = []
    for x in base["obs"]:
        y = int(x["origin"][:4])
        if y not in years[:-1] or x["horizon"] == "180日":
            continue
        intervals = [r for r in item["intervals"] if visible(r, x["day"])]
        info = versions(item["rows"], x["day"])
        est, path = predict30(info, x["day"], x["end"])
        actual = actual30(first, path)
        w = item["windows"][x["day"]]
        begin_info = versions(item["rows"], w["begin"])
        begin_q = max((i for i, s in begin_info.items() if "s" in s), default=None)
        begin = span(begin_info, begin_q, "ttm") if begin_q is not None else {}
        end_info = versions(item["rows"], w["finish"])
        last = max((i for i, s in end_info.items() if "s" in s), default=None)
        finish = span(end_info, last, "ttm") if last is not None else {}
        problem = x["problem"]
        if len(intervals) != 1:
            problem = "出界或冲突"
        if x.get("withdraw") and x["withdraw"] <= x["day"]:
            problem = "已公开交割"
        row = {
            k: x.get(k)
            for k in (
                "id",
                "day",
                "end",
                "horizon",
                "q",
                "at",
                "refs",
                "g",
                "dm",
                "dc",
                "dyn_g",
                "dyn_cash",
                "动态",
                "version",
                "path",
            )
        }
        row.update(
            problem=problem,
            sector=intervals[0]["sector"] if len(intervals) == 1 else None,
        )
        if not problem and x.get("dyn_g") is not None:
            row["dynamic"] = min(x["dyn_g"] - 0.15, x["dyn_cash"])
        result.append(
            dict(
                base=row,
                quality=est,
                path=path,
                actual=actual,
                begin=begin,
                finish=finish,
            )
        )
    return dict(code=item["code"], ledger=ledger, annual=annual, results=result)
