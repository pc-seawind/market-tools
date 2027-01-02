"""登记页→时点证据→条件定价→仅在协调端联合判卷。"""

from collections import defaultdict
from statistics import fmean

from .growth_v429_results import business, annual
from .growth_v429_signal import components, related
from .growth_v430_sources import DOC, ROOT, codes, table, save, read
from .growth_v430_price import CASES, solve, grade
from .growth_v430_returns import security, events as events_after
from .growth_v430_market import observations
from .growth_v430_stats import evaluate


def controls():
    return {
        r["code"]: set(r["control"].split(",")) - {"", "无实际控制人"}
        for r in table(DOC / "区间.csv")
    }


def groups_by_code(items):
    data = defaultdict(list)
    for r in items:
        data[r["SECUCODE"]].append(r)
    return data


def reconcile(z, w, issues, repurchases, events):
    def date8(s):
        return s[:10].replace("-", "")

    issued = [
        r for r in issues if w["begin"] < date8(r["ISSUE_LISTING_DATE"]) <= w["finish"]
    ]
    bought = [
        r for r in repurchases if w["begin"] < date8(r["FINISHDATE"]) <= w["finish"]
    ]
    z["seo_refs"] = ";".join(r["source"] + ":" + r["row"] for r in issued)
    z["buyback_refs"] = ";".join(r["source"] + ":" + r["row"] for r in bought)
    if bought and all(r["REPURNUM"] for r in bought):
        z["bought"] = sum(float(r["REPURNUM"]) / 1e8 for r in bought)
    if "shares1" not in z or not all(r["ISSUE_NUM"] for r in issued):
        return
    shares = 0.0
    for r in issued:
        after = events_after(events, date8(r["ISSUE_LISTING_DATE"]), w["finish"])
        if after["event_gap"]:
            return
        shares += float(r["ISSUE_NUM"]) * after["split"] / 1e8
    z["issued_split_adjusted"] = shares
    z["unexplained_change"] = z["shares1"] - z["shares0"] * z["split"] - shares
    z["seo_effect"] = (1 + z["cap_growth"]) * (
        z["shares0"] * z["split"] / (z["shares0"] * z["split"] + shares) - 1
    )
    z["other_share_effect"] = z["share_effect"] - z["seo_effect"]


def joined():
    quotes = observations()
    events = defaultdict(list)
    for event in table(DOC / "权益.csv"):
        events[event["ts_code"]].append(event)
    issues = groups_by_code(table(DOC / "增发.csv"))
    repurchases = groups_by_code(table(DOC / "回购.csv"))
    raw = {r["ref"]: r for r in table(DOC / "原行.csv")}
    win = table(DOC / "端点.csv")
    names = {r["code"]: r for r in table(DOC / "区间.csv")}
    full, market, sensitivity, errors, actual = [], [], [], [], []
    for c in codes():
        data = read(ROOT / "cohort/results" / (c + ".json"))
        issuer = names[c]
        starts = {r["origin"][:4]: r for r in data["ledger"]}
        forecasts = {x["base"]["day"]: x for x in data["results"]}
        for w in win:
            a = starts[w["year"]]
            key = dict(id=a["id"], code=c, name=issuer["name"], **w)
            x = forecasts.get(w["day"])
            row = dict(
                key,
                status=a["status"],
                short=a.get("short"),
                initial=a.get("sector"),
                label_at=a.get("maturity"),
                withdraw=a.get("withdraw"),
                problem=a["status"],
                hc=None,
            )
            if a["status"] == "成熟":
                y = [annual(f, raw) for f in a["actual_refs"].split(";")]
                row.update(hc=a["hc"], **business(y, a["hc"]))
            full.append(row)
            q = quotes[c, w["price"]]
            if x:
                base, info = x["base"], x["quality"]
                row.update({k: v for k, v in base.items() if k not in ("path", "refs")})
                row["income_gap"] = info["gap"]
                core = None
                for name, kwargs in CASES.items():
                    p = solve(info, x["path"], q, **kwargs)
                    sensitivity.append(
                        dict(
                            key,
                            case=name,
                            close=q.get("close"),
                            shares_wan=q.get("total_share"),
                            **p,
                        )
                    )
                    if name == "主":
                        core = p
                row["price_gap"] = core["issue"]
                row.update({k: info.get(k) for k in ("G", "Q", "M")}, P=core.get("P"))
                if not info["gap"]:
                    marks = grade(info, x["path"], x["actual"], core)
                    errors.append(dict(key, **marks))
                    actual.extend(dict(key, **t) for t in x["actual"])
                    if not a.get("withdraw") and a["status"] != "退市删失":
                        row["cash_realized"] = marks.get("cash_realized")
                        row["op_realized"] = marks.get("actual_op")
            z = security(
                w,
                quotes,
                c,
                events[c],
                x["begin"] if x else {},
                x["finish"] if x else {},
                issuer["delist_date"],
                a.get("withdraw"),
            )
            reconcile(z, w, issues[c], repurchases[c], events[c])
            market.append(dict(key, **z))
            row.update(ret=z.get("ret"), excess=z.get("excess"), price_loss=z["reason"])
    save("情景", sensitivity)
    save("判卷", errors)
    save("首见实绩", actual)
    save("归因", market)
    return full


def prepare(rows, ctrl):
    for r in rows:
        for k in (
            "I",
            "D",
            "relative",
            "peers",
            "blocked",
            "n_peer",
            "peer_return",
            "GQ",
            "GP",
            "sum",
            "interaction",
            "cell",
            "band",
        ):
            r.pop(k, None)
        if r["problem"]:
            for k in ("G", "Q", "P", "dynamic"):
                r[k] = None
            continue
        g, q, p = r["G"], r["Q"], r["P"]
        if g is not None:
            r["GQ"] = g + q
            if p is not None:
                r["GP"] = g + p
                r["sum"] = g + q + p
                r["interaction"] = g + q + p + 0.1 * int(q > 0 and p > 0)
                r["cell"] = str(int(q > 0)) + str(int(p > 0))
                if g >= 0.15:
                    r["band"] = int((g - 0.15 + 1e-12) * 10)
    components(rows, ctrl)
    pools = defaultdict(list)
    for r in rows:
        if not r["problem"] and r["ret"] is not None:
            pools[r["day"], r["sector"]].append(r)
    for r in rows:
        if not r["problem"] and r["ret"] is not None:
            peers = [
                x["ret"]
                for x in pools[r["day"], r["sector"]]
                if not related(x["code"], r["code"], ctrl)
            ]
            if len(peers) >= 3:
                r.update(peer_return=fmean(peers), relative=r["ret"] - fmean(peers))
    return rows


if __name__ == "__main__":
    ctrl = controls()
    panel = prepare(joined(), ctrl)
    save("逐笔", panel)
    evaluate(panel, ctrl, prepare)
