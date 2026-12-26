"""已登记行与已发布估值的横截面对照。无取数、指派、概率或综合打分。"""

from .review_time import instant
from .value_panel_inputs import revisions


def seller_coverage(rows, day, cut):
    years = [str(y) for y in range(int(day[:4]), int(day[:4]) + 3)]
    details = {}
    for c, raw in rows.items():
        visible = [r for r in raw if instant(r["first_seen_at"]) <= cut]
        if not visible:
            continue
        annual = [
            r for r in visible if r["raw"]["quarter"] in {y + "Q4" for y in years}
        ]
        book, omitted = revisions(annual, day, cut)
        usable = {
            y: [
                o["org"]
                for o in book[y]["records"]
                if any(o[k] is not None for k in ("op_rt", "np", "eps"))
            ]
            for y in years
        }
        full = {y: book[y]["full"] for y in years}
        details[c] = dict(
            raw=len(visible),
            annual=len(annual),
            omitted=len(omitted),
            valid=usable,
            org_years=sum(map(len, usable.values())),
            full=full,
            full_min=min(map(len, full.values())),
        )
    facts = list(details.values())
    return dict(
        raw_issuers=len(facts),
        raw_rows=sum(x["raw"] for x in facts),
        valid_issuers=sum(x["org_years"] > 0 for x in facts),
        org_years=sum(x["org_years"] for x in facts),
        one=sum(x["full_min"] >= 1 for x in facts),
        two=sum(x["full_min"] >= 2 for x in facts),
        issuers=details,
    )


# 保留证据、分歧和敏感性三个维度。先限定证据层，在层内只比较同一个量。
LEVELS = ("多机构三字段", "单机构三字段", "部分字段", "仅EPS", "无卖方")
COMMON = ("利润率-1pp", "回款延长10天", "回款延长30天")
SPECIAL = ("库存多10天", "车载降价5%等额侵蚀EBIT")
METRICS = {
    "base": "基档",
    "common": "共同经营压力下限",
    "operating": "含专项经营压力下限",
}


def safety_row(item, rank):
    a = item["assessment"]
    mid = item["cases"]["基"]
    s = a["stress"]

    def floor(labels):
        # 无效情景（含非正价值）不能通过从最小值集合中删除来提高下限。
        if any(k not in s or s[k]["safety"] is None for k in labels):
            return None, None
        k = min(labels, key=lambda k: s[k]["safety"])
        return s[k]["safety"], k

    common, why = floor(COMMON)
    operating, driver = floor((*COMMON, *(k for k in SPECIAL if k in s)))
    return dict(
        code=item["code"],
        registered_rank=rank,
        tier=a["evidence"],
        base=mid["comparison"]["safety"],
        common=common,
        operating=operating,
        common_driver=why,
        operating_driver=driver,
        missing=a["missing"],
        spread=a["peak_spread"],
        invalid=a["invalid"],
        valid=a["valid"],
        covered=a["covered"],
        flags=a["sensitivity"],
        stress_cross=any(
            v["covers"] is not None and v["covers"] != mid["comparison"]["covers"]
            for v in s.values()
        ),
    )


def safety_key(row, metric):
    # 前两项决定可比层与实数名次。余项仅在量值完全相等时打破预算边界并列。
    return (
        LEVELS.index(row["tier"]),
        -row[metric],
        len(row["missing"]),
        row["invalid"],
        row["stress_cross"],
        row["spread"] is None,
        row["spread"],
        row["registered_rank"],
    )


def ranked(rows, metric):
    ordered = sorted(
        (r for r in rows if r[metric] is not None), key=lambda r: safety_key(r, metric)
    )
    ranks = {}
    first = {}
    for position, row in enumerate(ordered, 1):
        group = row["tier"], row[metric]
        ranks[row["code"]] = dict(
            position=position, tied_rank=first.setdefault(group, position)
        )
    return ranks


def contrast(formal, order, subset, explain):
    """两侧先过滤后截预算；不拿原450前十去交较小的可见集合。"""
    left = [c for c in formal["order"] if c in subset]
    right = [c for c in order if c in subset]
    k = formal["budget"]
    a, b = left[:k], right[:k]
    positions = {c: j for j, c in enumerate(right, 1)}
    rows = []
    for j, c in enumerate(left, 1):
        move = (
            ("共同" if c in a else "进入") if c in b else ("退出" if c in a else "均外")
        )
        rows.append(
            dict(code=c, formal=j, research=positions[c], move=move, **explain[c])
        )
    return dict(
        size=len(left),
        budget=k,
        control=a,
        research=b,
        order=right,
        overlap=[c for c in a if c in b],
        entered=[c for c in b if c not in a],
        exited=[c for c in a if c not in b],
        rows=rows,
        actual_new=[
            r["code"]
            for r in formal["actual"]
            if r["kind"] == "new" and r["code"] in subset
        ],
    )


def comparisons(formal, queue, cohort, original, strict):
    historical = {}
    for entry in cohort:
        c = entry["code"]
        if c not in original:
            historical[c] = dict(reason=entry["reason"], missing=entry["gaps"])
            continue
        item = original[c]
        a = item["assessment"]
        primary = item["cases"]["基"].get("comparison", {}).get("covers")
        reason = (
            "无基准DCF"
            if primary is None
            else "覆盖且有效格均覆盖"
            if primary and a["covered"] == a["valid"]
            else "覆盖但矩阵跨价"
            if primary
            else "部分格覆盖"
            if a["covered"]
            else "未覆盖"
        )
        historical[c] = dict(
            reason=f"R1 {reason}；{a['covered']}/{a['valid']}有效，完整机构下限{a['full_min']}，登记{entry['registered_rank']}",
            missing=a["missing"] + ([entry["reason"]] if c not in strict else []),
        )

    def dcf(book):
        return {
            c
            for c, r in book.items()
            if "dcf" in r["cases"]["基"] and not r["cases"]["基"].get("condition")
        }

    subsets = dict(
        pool=set(formal["order"]),
        r1_study=set(original),
        r1_dcf=dcf(original),
        strict_study=set(strict),
        strict_dcf=dcf(strict),
    )
    result = {
        k: contrast(formal, queue["order"], members, historical)
        for k, members in subsets.items()
    }
    names = {e["code"]: e for e in cohort}
    rows = [
        safety_row(strict[c], names[c]["registered_rank"])
        for c in formal["order"]
        if c in subsets["strict_dcf"]
    ]
    for metric, label in METRICS.items():
        rank = ranked(rows, metric)
        info = {}
        for r in rows:
            c = r["code"]
            if c in rank:
                info[c] = dict(
                    reason=f"{r['tier']}；{label} {r[metric]:.4%}，登记{r['registered_rank']}",
                    missing=r["missing"],
                    tied_rank=rank[c]["tied_rank"],
                )
            r[metric + "_rank"] = rank.get(c)
        result[metric] = contrast(formal, rank, rank, info)
    return result, rows
