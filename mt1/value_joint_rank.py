"""研究序：先限集合、再用共同信息排序和等预算截取。无交易、无评分加权。"""

from statistics import median


def history(e):
    periods = {r["end_date"]: r for r in e["periods"]}
    periods_wanted = ("20231231", "20241231", "20251231", "20250930", "20260930")
    rows = [periods.get(day, {}) for day in periods_wanted]
    out = dict(
        source=e["sources"],
        disclosed={k: r.get("ann_date") for k, r in zip(periods_wanted, rows)},
    )
    revenue = [r.get("revenue") for r in rows]
    roic = [r.get("roic") for r in rows[:3]]
    cash = [r.get("n_cashflow_act") for r in rows[:3]]
    out.update(roic=roic, cash=cash, revenue=revenue)
    if any(v is None for v in [*revenue, *roic, *cash]) or min(revenue) <= 0:
        return dict(out, reason="缺可比三年ROIC、经营现金或收入")
    increases = [revenue[b] / revenue[a] - 1 for a, b in [(0, 1), (1, 2), (3, 4)]]
    return dict(
        out,
        median_roic=median(roic),
        cash_positive=min(cash) > 0,
        sustained=min(increases) > 0,
        growth=increases,
        floor=min(increases),
    )


def metrics(pool, evidence):
    hist = {c: history(evidence[c]) for c in pool if evidence[c]["sw"].get("l3_code")}
    out = {}
    for c in pool:
        if c not in hist:
            out[c] = dict(reason="无申万三级")
            continue
        h = hist[c]
        sw = evidence[c]["sw"]
        peers = [
            k
            for k in sw["peer_codes"]
            if k != c and k in hist and "reason" not in hist[k]
        ]
        item = out[c] = dict(
            h, industry=sw["l3_name"], peer_codes=peers, peer_n=len(peers)
        )
        if "reason" in h:
            continue
        if len(peers) >= 3:
            item.update(
                peer_roic=median(hist[k]["median_roic"] for k in peers),
                peer_floor=median(hist[k]["floor"] for k in peers),
            )
        # 正经营现金与正资本回报必须跨年同时成立，行业仅作诊断，避免稀疏行业被按零分处理。
        item["quality"] = min(h["roic"]) > 0 and h["cash_positive"]
    return out


def key(h, result):
    if result is None or "tests" not in result or "quality" not in h:
        return None
    t = result["tests"]
    base = t["基档"]
    low = t["全压下沿"]
    if any(v["value"] is None for v in [base, low]):
        return None
    # 先按能否同时覆盖分组，同组先看跨期质量与增长，再按最弱空间和基档空间。
    # 非正权益也保留可排序的空间，绝不用负V算安全边际。
    return (
        base["covers"] and low["covers"],
        base["covers"],
        h["quality"],
        h["sustained"],
        low["upside"],
        base["upside"],
    )


def ranks(cohort, metrics, results):
    for row in cohort:
        c = row["code"]
        r = results.get(c)
        h = metrics[c]
        score = key(h, r) if row["included"] else None
        row.update(
            score=score,
            rankable=score is not None,
            bucket="可比较"
            if score is not None
            else "金融单列"
            if row["group"] == "financial"
            else "其他口径"
            if row["group"] != "new"
            else "条件历史"
            if row["conditional_only"]
            else "未覆盖机会"
            if r is None
            else "不适用"
            if "reason" in r
            else "证据不足",
        )
    return cohort


def comparable_changes(rows):
    """prior/position 是预算队列位置。只在有量值的同一批里比较名次。"""
    valid = sorted((r for r in rows if r["tied"] is not None), key=lambda r: r["prior"])
    prior = {r["code"]: i for i, r in enumerate(valid, 1)}
    for row in rows:
        rank = row["tied"]
        before = prior.get(row["code"])
        row.update(prior_rank=before, delta=None if rank is None else before - rank)


def compare(cohort, formal, old, budget):
    """未覆盖者作为单独队列按原行业轮转登记位，不赋估值名次。"""
    eligible = {r["code"]: r for r in cohort}

    def sort_key(r):
        score = r["score"]
        if score is not None:
            return (0, *[-v for v in score], r["rank"])
        return (1, r["rank"])

    order = [r["code"] for r in sorted(cohort, key=sort_key)]
    n = len(order)
    take = min(n, budget)
    groups = {}
    for i, c in enumerate(order, 1):
        s = eligible[c]["score"]
        if s is not None:
            groups.setdefault(tuple(s), i)
    out = dict(
        size=n,
        valid=sum(r["rankable"] for r in cohort),
        budget=take,
        floor=max(0, 2 * take - n),
        actual_new=[],
        order=order,
        top=order[:take],
        control={},
    )
    for label, base in [("formal", formal), ("r2", old)]:
        left = [c for c in base if c in eligible]
        if len(left) != n or len(set(left)) != n:
            raise ValueError("对照序未覆盖共同集")
        rank = {c: i for i, c in enumerate(left, 1)}
        a, b = left[:take], order[:take]
        same = [c for c in a if c in b]
        changes = []
        for i, c in enumerate(order, 1):
            s = eligible[c]["score"]
            tied = groups[tuple(s)] if s is not None else None
            changes.append(dict(code=c, prior=rank[c], position=i, tied=tied))
        comparable_changes(changes)
        # 可判别逆序只比较有量值且不并列的对，排除缺证尾队及机械破同分。
        pairs = [
            (x, y)
            for i, x in enumerate(changes)
            if x["tied"]
            for y in changes[i + 1 :]
            if y["tied"] and y["tied"] != x["tied"]
        ]
        out["control"][label] = dict(
            top=a,
            overlap=same,
            entered=[c for c in b if c not in a],
            exited=[c for c in a if c not in b],
            rows=changes,
            distinct_pairs=len(pairs),
            inversions=sum(x["prior"] > y["prior"] for x, y in pairs),
        )
    return out
