"""每证券一次，行情明细与缺口保存在协调端。"""

from datetime import date
from math import prod

if __package__:
    from .value_v212_beta import fit, returns, sen


def estimate(sample, dates, event_days, detail):
    pairs = [(d, sample[d]) for d in dates if d in sample]
    adj = [v[:2] for d, v in pairs]
    weeks = {}
    for d in dates:
        weeks.setdefault(date.fromisoformat(d).isocalendar()[:2], []).append(d)
    # 整组市场交易日复合，首末周一律截去。任一天缺失即不以跨停牌回报替代。
    weekly = [
        tuple(100 * (prod(1 + sample[d][i] / 100 for d in days) - 1) for i in (0, 1))
        for days in list(weeks.values())[1:-1]
        if all(d in sample for d in days)
    ]
    out = dict(
        required=len(dates),
        start=dates[0],
        end=dates[-1],
        first=pairs[0][0] if pairs else None,
        last=pairs[-1][0] if pairs else None,
        daily=fit(adj),
        weekly=fit(weekly),
        weeks=len(weeks) - 2,
    )
    if detail:
        mid = dates[len(dates) // 2]
        out.update(
            early=fit([v[:2] for d, v in pairs if d < mid]),
            late=fit([v[:2] for d, v in pairs if d >= mid]),
            split=mid,
            sen=sen(adj),
            week_sen=sen(weekly),
            raw=fit([(v[0], v[2]) for d, v in pairs]),
            event_free=fit([v[:2] for d, v in pairs if d not in event_days]),
        )
    return out


def calculate(job, flow, perpetuity):
    days = sorted(job["market"])
    sample, events, gaps = returns(days, job["tape"], job["market"])
    listed = job["listed"]
    event_days = {z["day"] for z in events}
    windows = {}
    for label, begin in [("3Y", "20231224"), ("5Y", "20211224")]:
        dates = [d for d in days if d > begin]
        w = estimate(sample, dates, event_days, job["detail"])
        w.update(
            short_listing=listed > begin if listed else None,
            events=sum(d > begin for d in event_days),
        )
        windows[label] = w
    return dict(
        code=job["code"],
        listed=listed,
        windows=windows,
        events=events,
        gaps=[(d, "上市前" if listed and d < listed else reason) for d, reason in gaps],
        zero=[d for d, row in job["tape"].items() if not row["vol"]],
        missing=[
            d for d in days if d not in job["tape"] and (not listed or d >= listed)
        ],
    )


def peers(plan, samples, window):
    rows = {c: samples[c]["windows"][window] for c in plan["selected"] if c in samples}
    complete = {
        c: w["daily"]
        for c, w in rows.items()
        if w["daily"]["n"] == w["required"] and "beta" in w["daily"]
    }
    inside = [complete[c]["beta"] for c in plan["members"] if c in complete]
    stage = [complete[c]["beta"] for c in plan["near"] if c in complete]
    unlevered = {}
    for label, items in plan["groups"].items():
        unlevered[label] = [
            dict(
                code=r["code"],
                de=r["de"],
                tax=r["tax"],
                beta=b,
                asset=b / (1 + (1 - r["tax"]) * r["de"]),
            )
            for r in items
            if "de" in r and r["code"] in complete
            for b in [complete[r["code"]]["beta"]]
        ]
    return dict(
        universe=plan["universe"],
        selected=len(plan["selected"]),
        not_sampled=sorted(set(plan["selected"]) - rows.keys()),
        incomplete=sorted(rows.keys() - complete.keys()),
        industry=inside,
        noise=[complete[c]["hc1"] ** 2 for c in plan["members"] if c in complete],
        near=plan["near"],
        stage=stage,
        assets=unlevered,
    )
