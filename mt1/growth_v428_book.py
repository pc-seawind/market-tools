"""八股独立事件账；首发只写一次，显式输入一批，按实际到达封日。"""

import sys
from datetime import date, datetime, timedelta, timezone
from .growth_v427_clock import qi, qend, extrapolate
from .growth_v427_batch import apply_batch
from .growth_v427_dynamic import summary, amounts
from .growth_v425_sources import lock, now, atomic_json
from .growth_v428_sources import DOC, R2, ROOT, LAST, CUT, read, save, table

HOME = ROOT / "prospective"
K = ("s", "op", "cfo", "buy")
BASE = "da5ff92714e9eed13a7e5c58650bb01ad7151ad4"


BJ = timezone(timedelta(hours=8))


def stamp(t):
    dt = datetime.fromisoformat(t)
    return dt.astimezone(BJ) if dt.tzinfo else dt.replace(tzinfo=BJ)


def day(t):
    return stamp(t).strftime("%Y%m%d")


def quarter(data, i, offset):
    x = data.get(str(i))
    if not x:
        return None
    p = data.get(str(i - 1))
    values = {}
    for k in K:
        cumulative = x["basis"] == "YTD" or (
            x["basis"] == "Q+YTD" and k in ("cfo", "buy")
        )
        if x[k] is None:
            return None
        v = x[k]
        if cumulative and i % 4 != offset:
            if not p or p["basis"] != x["basis"] or p[k] is None:
                return None
            v -= p[k]
        values[k] = v
    return dict(
        values,
        net=values["cfo"] - values["buy"],
        refs=str(x["id"] if "id" in x else x["ref"]),
    )


def seed(r, raw):
    c = r["code"]
    old = read(LAST / "journals" / (c + ".json"))
    base = qi(r["end"]) - 15
    data = {}
    if c.endswith("HK"):
        fixed = old["fixed"][str(base)]
        path, known = fixed["path"], fixed["known"]
        for x in old["events"]:
            m = raw[str(x["i"])]
            data[str(x["i"])] = dict(
                **{k: x[k] for k in K},
                basis="Q" if x["basis"] == "Q" else "Q+YTD",
                ann=x["day"],
                seen=m["seen"],
                ref=x["url"],
                lines=m["lines"],
                revenue_line=x["revenue_line"],
            )
    else:
        fixed = old["books"][0]
        path, known = fixed["动态"], fixed["known"]
        for i, x in old["state"].items():
            if int(i) < base - 6 or not all(k in x for k in K):
                continue
            refs = list(dict.fromkeys(x[k][2] for k in K))
            data[i] = dict(
                **{k: x[k][0] for k in K},
                basis="YTD",
                ann=max(x[k][1] for k in K),
                seen=max(raw[ref.split(":")[0]]["fetched_at"] for ref in refs),
                ref=refs,
                requests=[raw[ref.split(":")[0]]["request_id"] for ref in refs],
            )
    return dict(
        code=c,
        base=base,
        unit=r["unit"],
        data=data,
        first=data.copy(),
        path=path,
        known=known,
        events=[],
        fixed=[],
        rolling=[],
        cursor=r["asof"],
    )


def freeze(b, name, at):
    base = b["base"]
    q = qi(day(at)) + 1
    end = qend(base + 15)
    prior = quarter(b["data"], q - 4, base % 4)
    if not prior or prior["s"] <= 0 or q > base + 15:
        raise ValueError("缺可比季或已过窗口")
    seen = max(x["seen"] for x in b["data"].values())
    public = max(x["ann"] for x in b["data"].values())
    if public > CUT or seen > at:
        raise ValueError("不能倒签")
    lead = (date.fromisoformat(end) - date.fromisoformat(day(at))).days
    return dict(
        id="428:" + b["code"] + ":" + end + ":01",
        code=b["code"],
        name=name,
        cut=CUT,
        source=BASE,
        ann=public,
        source_seen=seen,
        generated=at,
        unit=b["unit"],
        next=qend(q),
        bridge=[qend(i) for i in range(base + max(b["known"]) + 1, q)],
        baseline=b["path"][q - base],
        min_sales=prior["s"] * 1.15,
        min_margin=prior["op"] / prior["s"] + 0.05,
        positive_profit=True,
        net_gt=0,
        additional="不可决策：无完整组时点训练及外部校准；不套历史分数",
        end=end,
        lead=lead,
        fixed_path=b["path"].copy(),
        original=summary(b["path"]),
    )


def register():
    p = HOME / "opening.json"
    ack = HOME / "published.json"
    if not p.exists() and (DOC / "事前.json").exists():
        opening = read(DOC / "事前.json")
        atomic_json(p, opening["books"])
        atomic_json(ack, opening["receipt"])
    if not p.exists():
        hk = {
            (r["code"], r["i"]): r
            for r in table(R2.parent / "growth-v420/r2/港股季度.csv")
        }
        books = {}
        for r in table(R2 / "八股.csv"):
            c = r["code"]
            if c.endswith("HK"):
                raw = {i: x for (key, i), x in hk.items() if c == key}
            else:
                raw = {
                    str(f.relative_to(ROOT.parent)): read(f)
                    for f in (LAST.parent / "growth-v424/source").glob(c + "-*.json")
                }
            b = seed(r, raw)
            b["observation"] = freeze(b, r["name"], now())
            books[c] = b
        atomic_json(p, books)
    else:
        books = read(p)
    if not ack.exists():
        atomic_json(
            ack,
            dict(
                published=now(),
                place="market-tools/growth-v428/prospective/opening.json",
                ids=[b["observation"]["id"] for b in books.values()],
            ),
        )
    receipt = read(ack)
    if not (DOC / "事前.json").exists():
        atomic_json(DOC / "事前.json", dict(receipt=receipt, books=books))
        save(
            "登记",
            (
                dict(b["observation"], published=receipt["published"])
                for b in books.values()
            ),
        )
    return books, receipt


def append(book, batch, at):
    # 同日一次给齐，已封日不补写。调用者传入的时间不可替代接收时钟。
    d = day(at)
    old = {e["id"]: e for e in book["events"]}
    additions = {}
    for x in batch:
        key = x["id"]
        if key in old or key in additions:
            prev = old[key]["raw"] if key in old else additions[key]
            if prev != x:
                raise ValueError("事件ID已使用；修订使用新ID")
            continue
        if (
            x["code"] != book["code"]
            or x["unit"] != book["unit"]
            or not x["url"]
            or not x["version"]
        ):
            raise ValueError("标的、币种或来源")
        if (
            len(x["ann"]) != 8
            or not x["ann"].isdigit()
            or date.fromisoformat(x["ann"]) > date.fromisoformat(d)
            or not datetime.fromisoformat(x["seen"]).tzinfo
            or datetime.fromisoformat(x["seen"]) > datetime.fromisoformat(at)
        ):
            raise ValueError("尚未可见或无时区")
        if x["kind"] not in ("首报", "修订", "失效", "缺版"):
            raise ValueError("事件类型")
        additions[key] = x
    if not additions:
        return 0
    if d <= max(book["cursor"], day(book["observation"]["generated"])):
        raise ValueError("已封日")
    base = book["base"]
    changed = set()
    for key, x in additions.items():
        book["events"].append(dict(id=key, received=at, raw=x))
        if x["kind"] == "失效":
            book["invalid"] = key
            continue
        i = qi(x["end"])
        if qend(i) != x["end"] or x["end"] > x["ann"]:
            raise ValueError("季度尚未结束")
        if x["kind"] == "缺版":
            book.setdefault("gaps", {})[str(i)] = key
            continue
        if i in changed or x["basis"] != {"00992.HK": "Q+YTD", "01810.HK": "Q"}.get(
            book["code"], "YTD"
        ):
            raise ValueError("同日同季度先合并；累计口径不得变")
        if any(x[k] is None for k in K):
            raise ValueError("缺项须登记缺版")
        if x["kind"] == "首报":
            if str(i) in book["first"]:
                raise ValueError("已登记首报")
            book["first"][str(i)] = x
            if str(i) in book["data"]:
                # 迟到原版只补首次判卷，不冲掉先到更正。
                continue
        current = book["data"].get(str(i))
        if current and current["ann"] > x["ann"]:
            # 补到较早的修订，进事件账但不撤销较晚公告。
            continue
        book["data"][str(i)] = x
        changed.add(i)
    book["cursor"] = d
    if book.get("invalid") or not changed:
        return len(additions)
    obs = {int(i): quarter(book["data"], int(i), base % 4) for i in book["data"]}
    affected = changed | {i + 1 for i in changed if (i + 1) % 4 != base % 4}
    actual = {
        j - base: amounts(obs[j])
        for j in sorted(affected)
        if base <= j < base + 16 and obs.get(j)
    }
    diff = apply_batch(book["path"], book["known"], actual)
    remaining = (date.fromisoformat(qend(base + 15)) - date.fromisoformat(d)).days
    end = date.fromisoformat(qend(base + 15))
    limit = (
        (str(end.year - 1) + "0630")
        if end.month == 12
        else (str(end.year - 2) + "0930")
    )
    book["fixed"].append(
        dict(
            at=at,
            lead=remaining,
            eligible18=d <= limit,
            eligible365=remaining >= 365,
            changes=diff,
            path=book["path"].copy(),
            **summary(book["path"]),
        )
    )
    last = max(obs)
    start = (last - base % 4) // 4 * 4 + base % 4
    row = dict(at=at, end=qend(start + 15), status="缺版")
    if (
        obs[last]
        and obs.get(last - 4)
        and all(obs.get(i) for i in range(start, last + 1))
    ):
        pred = extrapolate(obs, last, start + 15)
        if pred.get(start + 15):
            path = [
                amounts(obs[i] if i <= last else pred[i])
                for i in range(start, start + 16)
            ]
            row.update(path=path, **summary(path))
    book["rolling"].append(row)
    return len(additions)


def annual_result(b):
    # A股年末YTD不依赖中报；小米和联想按登记的季收入、原币现金口径。
    base = b["base"]
    idx = range(
        base + (0 if b["code"].endswith("HK") else 3),
        base + 16,
        1 if b["code"].endswith("HK") else 4,
    )
    missing = [str(i) for i in idx if str(i) not in b["first"]]
    if missing:
        return (
            "缺版"
            if any(k in b.get("gaps", {}) or k in b["data"] for k in missing)
            else "未披露"
        )
    if b["code"].endswith("HK"):
        return summary([amounts(quarter(b["first"], i, base % 4)) for i in idx])
    years = [b["first"][str(i)] for i in idx]
    start, last = years[0]["s"], years[-1]["s"]
    if min(start, last) <= 0:
        return "收入非正"
    cash = sum(x["cfo"] - x["buy"] for x in years[1:])
    return dict(
        bridge=start,
        sales=last,
        profit=years[-1]["op"],
        cash3=cash,
        g3=(last / start) ** (1 / 3) - 1,
        decision=int(last / start >= 1.15**3 and cash > 0),
    )


def scored_versions(b, publication, actual):
    o = b["observation"]
    end = date.fromisoformat(o["end"])
    limit = (
        str(end.year - 1) + "0630" if end.month == 12 else str(end.year - 2) + "0930"
    )
    rows = []
    for x in [dict(o["original"], at=publication), *b["fixed"]]:
        d = day(x["at"])
        lead = (end - date.fromisoformat(d)).days
        if lead <= 0:
            continue
        c = x.get("decision")
        y = actual.get("decision")
        rows.append(
            dict(
                at=x["at"],
                lead=lead,
                eligible365=lead >= 365,
                eligible18=d <= limit,
                forecast=c,
                truth=y,
                hit=None if c is None or y is None else c == y,
            )
        )
    for key in ("eligible365", "eligible18"):
        eligible = [x for x in rows if x[key]]
        if eligible:
            eligible[-1]["selected_" + key] = True
    return rows


def judge(b, publication, asof):
    o = b["observation"]
    if stamp(asof) < max(stamp(publication), stamp(o["generated"])):
        return dict(status="发布前不可见")
    if b["events"] and stamp(asof) < stamp(b["events"][-1]["received"]):
        raise ValueError("不可用未来游标回看；从opening按接收时序复原")
    if b.get("invalid"):
        return dict(status="失效")
    d = day(asof)
    q = qi(o["next"])
    base = b["base"]
    if qi(day(publication)) >= q:
        return dict(status="发布晚于完整季起点")
    actual = quarter(b["first"], q, base % 4)
    why = (
        "未到期"
        if d < o["next"]
        else "缺版"
        if str(q) in b["first"] or str(q) in b.get("gaps", {}) or str(q) in b["data"]
        else "未披露"
    )
    result = dict(status=why, three="未到期")
    if actual and d >= o["next"]:
        s, op, net = amounts(actual)
        result.update(
            status="首报已判",
            actual=[s, op, net],
            errors=[p - a for p, a in zip(o["baseline"], (s, op, net))],
            sales=s >= o["min_sales"],
            margin=(op > 0 and op / s >= o["min_margin"]) if s > 0 else None,
            net=net > 0,
        )
    end = date.fromisoformat(o["end"])
    if d >= (end + timedelta(days=1)).replace(
        month=6 if end.month == 12 else 9, day=30
    ).strftime("%Y%m%d"):
        actual3 = annual_result(b)
        result["three"] = actual3
        if isinstance(actual3, dict):
            result["fixed_scores"] = scored_versions(b, publication, actual3)
    return result


def execute(source=None):
    with lock(HOME, blocking=False):
        books, receipt = register()
        out = []
        if source and source.stem not in books:
            raise ValueError("仅八股")
        for c, b in books.items():
            p = HOME / (c + ".json")
            if p.exists():
                b = read(p)
            n = 0
            if source and source.stem == c:
                n = append(b, read(source), now())
                if n:
                    atomic_json(p, b)
            t = now()
            out.append(
                dict(
                    id=b["observation"]["id"],
                    at=t,
                    added=n,
                    cursor=b["cursor"],
                    **judge(b, receipt["published"], t),
                )
            )
        atomic_json(HOME / "receipts" / (t + ".json"), out)
        print(out)


if __name__ == "__main__":
    from pathlib import Path

    execute(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
