"""12/25 截面，价格日前的沪深300和个股复权日收益。只做风险估计。"""

from math import sqrt, prod
from statistics import mean, median, variance
from datetime import date


def fit(sample):
    n = len(sample)
    if n < 3:
        return dict(n=n, reason="残差自由度不足")
    x, y = zip(*sample)
    a, b = mean(x), mean(y)
    zz = sum((u - a) ** 2 for u in x)
    if not zz:
        return dict(n=n, reason="市场零方差")
    beta = sum((u - a) * (v - b) for u, v in sample) / zz
    err = [v - b - beta * (u - a) for u, v in sample]
    se = sqrt(n / (n - 2) * sum(((u - a) * e) ** 2 for u, e in zip(x, err))) / zz
    return dict(
        n=n,
        beta=beta,
        intercept=b - beta * a,
        hc1=se,
        interval=[beta - 1.96 * se, beta + 1.96 * se],
        max_leverage=max((u - a) ** 2 / zz + 1 / n for u in x),
    )


def sen(sample):
    slopes = [
        (v - b) / (u - a)
        for i, (a, b) in enumerate(sample)
        for u, v in sample[:i]
        if u != a
    ]
    return median(slopes) if slopes else None


def returns(days, tape, market):
    out = {}
    events = []
    gaps = []
    for prev, d in zip(days, days[1:]):
        before, after = tape.get(prev), tape.get(d)
        if not after or not after["vol"]:
            gaps.append([d, "缺日线或无量，不能据此认定停牌"])
        elif not before or not before["vol"]:
            gaps.append([d, "前日缺交易，排除跨缺口"])
        elif not before["factor"] or not after["factor"]:
            gaps.append([d, "缺复权因子"])
        else:
            raw = 100 * (after["close"] / before["close"] - 1)
            adj = 100 * (
                after["close"] * after["factor"] / (before["close"] * before["factor"])
                - 1
            )
            out[d] = (market[d], adj, raw, after["pct"])
            if after["factor"] != before["factor"] or before["close"] != after["pre"]:
                events.append(
                    dict(day=d, prior=before, current=after, raw=raw, adjusted=adj)
                )
    return out, events, gaps


def calculate(job, flow, perpetuity):
    days = job["days"]
    dates = days[1:]
    c = job["code"]
    sample, events, gaps = returns(days, job["tapes"][c], job["market"])
    adj = [v[:2] for v in sample.values()]
    full = fit(adj)
    windows = {}
    for span in (
        dates[-60:],
        dates[-120:],
        dates[-180:],
        dates[:-120],
        dates[-120:-60],
        dates,
    ):
        windows[span[0] + ":" + span[-1]] = fit(
            [sample[d][:2] for d in span if d in sample]
        )
    weeks = {}
    for d in dates:
        weeks.setdefault(date.fromisoformat(d).isocalendar()[:2], []).append(d)
    weekly = fit(
        [
            tuple(
                100 * (prod(1 + sample[d][k] / 100 for d in group) - 1)
                for k in range(2)
            )
            for group in list(weeks.values())[1:-1]
            if all(d in sample for d in group)
        ]
    )
    peers = {}
    for k, tape in job["tapes"].items():
        if k != c:
            series, actions, missing = returns(days, tape, job["market"])
            peers[k] = dict(
                fit([v[:2] for v in series.values()]),
                gaps=missing,
                actions=len(actions),
            )
    complete = {k: v for k, v in peers.items() if v["n"] == len(dates) and "beta" in v}
    pool = [complete[k] for k in job["members"] if k in complete]
    betas = [row["beta"] for row in pool]
    industry = dict(n=len(pool))
    if len(pool) >= 3:
        # 与原行业窗同样要求完整交易日。独立噪声假设只用于对照，非置信加权评分。
        dispersion = variance(betas)
        noise = mean(z["hc1"] ** 2 for z in pool)
        between = max(0, dispersion - noise)
        within = full["hc1"] ** 2
        weight = between / (between + within) if between + within else None
        industry.update(
            median=median(betas),
            mean=mean(betas),
            dispersion=dispersion,
            noise=noise,
            between=between,
            own_weight=weight,
            pooled=weight * full["beta"] + (1 - weight) * mean(betas)
            if weight is not None
            else None,
        )
    else:
        industry.update(reason="不足原三家行业口径")
    stage = {k: complete[k]["beta"] if k in complete else None for k in job["near"]}
    assets = {}
    for label, group in job["groups"].items():
        rows = []
        for item in group:
            k = item["code"]
            if k in complete and "de" in item:
                b = complete[k]["beta"]
                rows.append(
                    dict(
                        code=k,
                        de=item["de"],
                        tax=item["tax"],
                        beta=b,
                        asset=b / (1 + (1 - item["tax"]) * item["de"]),
                    )
                )
        assets[label] = rows
    return dict(
        code=c,
        full=full,
        windows=windows,
        weekly=weekly,
        sen=sen(adj),
        raw=fit([(v[0], v[2]) for v in sample.values()]),
        quoted=fit([(v[0], v[3]) for v in sample.values()]),
        event_free=fit(
            [v[:2] for d, v in sample.items() if d not in {e["day"] for e in events}]
        ),
        gaps=gaps,
        events=events,
        industry=industry,
        peers=peers,
        stage=stage,
        assets=assets,
        scope=job["scope"],
    )
