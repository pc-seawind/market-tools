"""只在决策之后联结结局；不以可评分或有价格作为入池条件。"""

from collections import defaultdict
from statistics import fmean
from .growth_v428_verdict import exact
from .growth_v429_sources import table, DOC
from .growth_v429_market import security, market
from .growth_v429_signal import owners, related


def annual(refs, raw):
    rows = [raw[ref] for ref in refs.split(",")]

    def amount(k):
        return exact(next(r[k] for r in rows if r[k] != ""))

    return (
        amount("revenue"),
        amount("operate_profit"),
        amount("n_cashflow_act") - amount("c_pay_acq_const_fiolta"),
    )


def business(years, hc):
    s, p, c = years[0]
    t, q, d = years[-1]
    upper = {
        f"super{x}": int(hc and t * 100**3 >= s * (100 + x) ** 3) for x in (25, 30, 35)
    }
    label = (
        ("超级" if upper["super30"] else "赢家")
        if hc
        else ("失速" if t < s or q < 0 else "普通")
    )
    return dict(
        **upper,
        kind=label,
        op_value=float(t / s - exact("1.15") ** 3),
        growth=float(t / s - 1),
        op_change=float(q / t - p / s),
        cf_change=float(d / t - c / s),
        op0=float(p / s),
        cf0=float(c / s),
        op1=float(q / t),
        cf1=float(d / t),
        low_base=int(s < 100000000),
        profit_delta=float((q - p) / s),
        cash_scale=float(sum(x[-1] for x in years[1:]) / s),
    )


def enrich_results(cohort, rows):
    raw = {r["ref"]: r for r in table(DOC / "原行.csv")}
    facts = {}
    for a in cohort:
        if a["status"] == "成熟":
            years = [annual(f, raw) for f in a["actual_refs"].split(";")]
            facts[a["id"]] = business(years, a["hc"])
            a.update(facts[a["id"]])
    win = {r["day"]: r for r in table(DOC / "端点.csv")}
    obs, events = market()
    group = defaultdict(list)
    quotes = []
    ctrl = owners()
    crossed = {x["ticker"] for x in table(DOC / "事件.csv") if x["treatment"] == "交割"}
    for r in rows:
        c = r["code"]
        quote = security(c, win[r["day"]], obs, events, r["delist"], c in crossed)
        quotes.append(dict(id=r["id"], **quote))
        r.update(
            {
                k: quote.get(k)
                for k in (
                    "gap",
                    "ret",
                    "excess",
                    "raw",
                    "index_return",
                    "ps_change",
                    "a_ps_ttm",
                    "b_ps_ttm",
                    "sales_per_share_change",
                )
            }
        )
        if r["id"] in facts:
            r.update(facts[r["id"]])
            if r["sector"]:
                group[r["day"], r["sector"]].append(r)
    for pool in group.values():
        for r in pool:
            peers = [p for p in pool if not related(r["code"], p["code"], ctrl)]
            r.update(post_n=len(peers), post_peers=";".join(p["code"] for p in peers))
            if len(peers) >= 3:
                for k in ("growth", "op_change", "cf_change"):
                    r["post_" + k] = fmean(p[k] for p in peers)
                    r["relative_" + k] = r[k] - r["post_" + k]
    return quotes
