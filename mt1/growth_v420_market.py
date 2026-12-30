"""本地行情只读截取；只配对同代码、同机构、同年EPS，保留初见。"""

from pathlib import Path

import duckdb

from .data import atomic_json
from .growth_v420 import OUT, ROOT, D, facts, read, table, write
from .value_note_source import now


def market():
    dst = ROOT / "growth-v420/quotes.json"
    if not dst.exists():
        q = {c: {} for c in facts}
        for n in ("daily", "hk_daily"):
            p = Path.home() / f".homespace/data/market-tools/{n}/{n}.parquet"
            for c, d, v in duckdb.sql(
                f"select ts_code, trade_date,close from '{p}' where ts_code in {tuple(facts)} and trade_date between '20260701' and '20261230' and close is not null order by trade_date"
            ).fetchall():
                q[c][d] = v
        atomic_json(dst, dict(at=now(), q=q))
    return read(dst)


def event(prices, day):
    before = [k for k in prices if k < day]
    after = [k for k in prices if k > day]
    pre = max(before) if before else None
    post = min(after) if after else None
    if not pre or not post:
        pre = post = None
    return dict(
        pre=pre,
        p0=prices.get(pre),
        post=post,
        p1=prices.get(post),
        move=prices[post] / prices[pre] - 1 if pre and post else None,
    )


def revisions(rows):
    prev = {}
    daily = {
        (r["code"], r["org"], r["year"], r["date"]): r
        for r in sorted(rows, key=lambda r: r["id"])
        if r["org"] and r["eps"] is not None
    }
    for r in sorted(daily.values(), key=lambda r: (r["date"], r["id"])):
        key = r["code"], r["org"], r["year"]
        if key in prev and prev[key]["date"] < r["date"]:
            a = prev[key]
            yield dict(
                code=r["code"],
                org=r["org"],
                broker=r["broker"],
                year=r["year"],
                prior=a["id"],
                current=r["id"],
                first=a["date"],
                last=r["date"],
                eps0=a["eps"],
                eps1=r["eps"],
                change=r["eps"] - a["eps"],
                close0=a["p1"],
                close1=r["p1"],
                ret=r["p1"] / a["p1"] - 1 if a["p1"] and r["p1"] else None,
            )
        prev[key] = r


def build():
    tape = market()
    issuers = []
    rows = []
    receipts = []
    old = read(D / "growth-v30/sources.json")["issuer"]
    reg = read(D / "growth-v31/sources.json")
    for c in facts:
        q = tape["q"][c]
        if c.endswith("HK"):
            h = read(D / "growth-v43/hk.json")[c]
            issuers.append(
                dict(
                    code=c,
                    date=h["date"],
                    seen=h["seen"],
                    url=h["url"],
                    title="截至9月季报/中期",
                    **event(q, h["date"].replace("-", "")),
                )
            )
            continue
        for key, r in reg.items():
            if r.get("code") == c or (
                c == "688195.SH" and key in ("1225531148", "1225619065")
            ):
                issuers.append(
                    dict(
                        code=c,
                        date=r["ann_date"],
                        seen=r["first_seen_at"],
                        url=r["source"],
                        title=r.get("title", key),
                        **event(q, r["ann_date"].replace("-", "")),
                    )
                )
        if c in ("603986.SH", "001309.SZ"):
            for key in read(D / "growth-v30/inputs.json")[c]["reports"]:
                r = old[key]
                issuers.append(
                    dict(
                        code=c,
                        date=r["ann_date"],
                        seen=r["first_seen_at"],
                        url=r["url"],
                        title=key,
                        **event(q, r["ann_date"].replace("-", "")),
                    )
                )
        for name in [
            f"growth-v420/delta/{c}-prior.json",
            f"growth-v43/evidence/{c}-2026.json",
            f"growth-v420/delta/{c}-late.json",
        ]:
            a = read(ROOT / name)
            data = a["payload"]["data"]
            receipts.append(
                dict(
                    code=c,
                    url=a["url"],
                    seen=a["seen"],
                    result=a["rc"] if "rc" in a else "cache",
                    hits=a["payload"]["hits"],
                    rows=len(data),
                )
            )
            for z in data:
                day = z["publishDate"][:10].replace("-", "")
                for year, field in [
                    (2027, "predictNextYearEps"),
                    (2028, "predictNextTwoYearEps"),
                ]:
                    rows.append(
                        dict(
                            code=c,
                            org=z["orgCode"],
                            broker=z["orgSName"],
                            id=z["infoCode"],
                            url="https://pdf.dfcfw.com/pdf/H3_"
                            + z["infoCode"]
                            + "_1.pdf",
                            date=day,
                            seen=a["seen"],
                            year=year,
                            eps=float(z[field])
                            if z[field] not in ("", None, "--")
                            else None,
                            **event(q, day),
                        )
                    )
    write("请求", receipts)
    write("公告", issuers)
    write("卖方", rows)
    write("修订", list(revisions(rows)))
    write(
        "收入原行",
        [
            r
            for r in table("growth-v411/facts/reports.csv")
            if r["ticker"] in facts and r["origin"] == "2026"
        ],
    )
    write(
        "行情",
        [
            dict(code=c, day=d, close=v, extracted=tape["at"])
            for c, q in tape["q"].items()
            for d, v in q.items()
        ],
    )
    stage = ROOT / "growth-v420"
    atomic_json(
        OUT / "运行.json",
        {
            s: {
                d: [read(p) for p in sorted((stage / s / d).glob("*.json"))]
                for d in ["hosts", "runs"]
            }
            for s in ("eight", "orders", "annual")
        },
    )


if __name__ == "__main__":
    build()
