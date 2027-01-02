"""同机构同财年，目录只导航；速度单位=每30日相对变化。"""

from collections import defaultdict
from datetime import date
from statistics import median, pstdev
import re

from .growth_v428_sources import DOC, ROOT, R2, table, save, read
from .growth_v428_pdf import lines


def gap(day, prior):
    return (date.fromisoformat(day) - date.fromisoformat(prior)).days


def revisions(records, announcements):
    prior = {}
    seen = set()
    for r in sorted(records, key=lambda x: (x["date"], x["id"])):
        if r["problem"]:
            continue
        group = tuple(r[k] for k in ("code", "org", "fy", "unit", "metric"))
        if (group, r["id"]) in seen:
            continue
        seen.add((group, r["id"]))
        if group in prior:
            last, n = prior[group]
            days = gap(r["date"], last["date"])
            if days == 0:
                raise ValueError("同日需先核版本")
            a, b = last["value"], r["value"]
            sign = int(b > a) - int(b < a)
            run = sign + (n if sign * n > 0 else 0)
            change = (
                (b / a - 1)
                if a > 0 and a >= (0.1 if r["metric"] == "EPS" else 1)
                else None
            )
            news = [d for d in announcements[r["code"]] if d <= r["date"]]
            latest = max(news, default=None)
            after = gap(r["date"], latest) if latest else None
            yield dict(
                code=r["code"],
                org=r["org"],
                broker=r["broker"],
                fy=r["fy"],
                metric=r["metric"],
                unit=r["unit"],
                scope=r["scope"],
                old=last["id"],
                new=r["id"],
                prior=last["date"],
                date=r["date"],
                days=days,
                seen=max(last["seen"], r["seen"]),
                v0=a,
                v1=b,
                delta=b - a,
                sign=sign,
                streak=run,
                relative=change,
                speed=change * 30 / days if change is not None else None,
                base="负转正"
                if a < 0 < b
                else "非正/低基"
                if change is None
                else "常规",
                last_report=latest,
                lag=after,
                phase="未知"
                if latest is None
                else "追认窗"
                if after <= 7
                else "跨报表"
                if latest > last["date"]
                else "报间",
            )
        else:
            run = 0
        prior[group] = r, run


def revision_features(rows, day, year):
    latest = {}
    for x in sorted(rows, key=lambda r: r["date"]):
        if int(x["fy"]) == year and 0 <= gap(day, x["date"]) <= 180:
            latest[x["org"]] = x
    if not latest:
        return dict(pairs=0)
    v = [float(x["speed"]) for x in latest.values() if x["speed"] not in ("", None)]
    return dict(
        pairs=len(latest),
        speed=median(v) if v else None,
        dispersion=pstdev(v) if len(v) > 1 else None,
        breadth=sum(int(x["sign"]) for x in latest.values()) / len(latest),
        streak=median(int(x["streak"]) for x in latest.values()),
        pair_ids=";".join(x["new"] for x in latest.values()),
    )


def paper(key, page, n, raw):
    p = ROOT / "free" / (key + ".pdf.meta")
    meta = read(p)
    line = next(v for i, j, v in lines(key) if i == page and j == n)
    if float(raw) not in [
        float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", line.replace(",", ""))
    ]:
        raise ValueError((key, line, raw))
    return dict(pdf_seen=meta["seen"], url=meta["url"], page=page, line=n, raw=raw)


def history():
    rows = list(table(DOC / "研报取样.csv"))
    for record in (DOC / "核列.txt").read_text().splitlines():
        idx, p, n, v, *why = record.split()
        i = int(idx)
        r = rows[i - 1]
        c = r["key"][:6]
        key = r["id"]
        if p == "-":
            continue
        factor = 100 if i in (4, 5, 6) else 1
        dt = max(r["ann"], key[2:10])
        ref = paper(key, int(p), int(n), v)
        yield dict(
            scope="历史原件",
            code=c + (".SH" if c.startswith("6") else ".SZ"),
            org=r["org"],
            broker=r["broker"],
            id=key,
            fy=int(r["cut"][:4]) + 1,
            date=dt,
            seen=max(ref["pdf_seen"], r["seen"]),
            metric="营业总收入"
            if factor == 100 or i in (40, 41, 42)
            else "主营收入"
            if i in (43, 44, 45)
            else "营业收入",
            unit="CNY百万",
            factor=factor,
            value=float(v) * factor,
            problem=" ".join(why),
            **ref,
        )


def current():
    a = DOC.parent / "growth-v420"
    loc = {
        "群益证券": [(2, 10), (2, 10)],
        "华鑫证券": [(3, 31), (3, 13)],
        "金元证券": [(1, 57), (1, 54)],
        "国金证券": [(2, 38), (2, 39)],
        "中邮证券": [(3, 15), (2, 9)],
        "国信证券": [(1, 62), (1, 62)],
    }
    ids = {r["prior"]: 0 for r in table(a / "修订.csv")}
    ids.update({r["current"]: 1 for r in table(a / "修订.csv")})
    for r in table(a / "卖方.csv"):
        key = r["id"]
        issue = "仅目录" if key not in ids else ""
        ref = {"url": r["url"]}
        if key in ids:
            ref = paper(key, *loc[r["broker"]][ids[key]], r["eps"])
            if r["broker"] == "群益证券":
                issue = "表列美元与正文元矛盾"
            elif r["broker"] in ("国金证券", "国信证券"):
                issue = "摊薄股本可比性未证"
        yield dict(
            scope="本次EPS",
            code=r["code"],
            org=r["org"],
            broker=r["broker"],
            id=key,
            fy=int(r["year"]),
            date=max(key[2:10], r["date"]),
            seen=max(r["seen"], ref.get("pdf_seen", "")),
            metric="EPS",
            unit="冲突" if r["broker"] == "群益证券" else "CNY/股",
            value=float(r["eps"]) if r["eps"] else None,
            problem=issue,
            **ref,
        )
    for r in table(a / "r2/港股修订.csv"):
        for prefix in ["old_", ""]:
            url = r[prefix + "url"]
            yield dict(
                scope="本次港股",
                code=r["code"],
                org=r["org"],
                broker=r["org"],
                id=url.split("/")[-1],
                url=url,
                fy=int(r["year"]),
                end=r["end"],
                date=r[prefix + "date"].replace("-", ""),
                seen=r[prefix + "seen"],
                unit=r["unit"],
                metric="Net turnover",
                value=float(r[prefix + "sales"]),
                problem="",
                page=1,
                line=(58 if r["code"] == "00992.HK" else 67)
                if prefix
                else "Key Financials",
            )


def main():
    records = list(history()) + list(current())
    ann = defaultdict(set)
    for f in [R2 / "六股原行.csv", R2 / "原行.csv", DOC / "原行.csv"]:
        for r in table(f):
            if r["clock"] and r["report_type"] == "1" and r["revenue"]:
                ann[r["ts_code"]].add(max(r["end_date"], r["clock"]))
    for r in table(R2 / "港股原钟.csv"):
        ann[r["code"]].add(r["day"])
    rev = list(revisions(records, ann))
    save("预测原值", records)
    save("修订", rev)
    coverage = []
    for r in table(R2 / "八股.csv"):
        c = r["code"]
        for fy in [2027, 2028]:
            rr = [x for x in records if x["code"] == c and x["fy"] == fy]
            pairs = [x for x in rev if x["code"] == c and x["fy"] == fy]
            coverage.append(
                dict(
                    code=c,
                    fy=fy,
                    rows=len(rr),
                    institutions=len({x["org"] for x in rr}),
                    comparable=len([x for x in rr if not x["problem"]]),
                    dm=r["dm"],
                    report=r["asof"],
                    **revision_features(pairs, "20270102", fy),
                )
            )
    save("八股修订", coverage)
    save("免费取数", (read(p) for p in sorted((ROOT / "free").glob("*.meta"))))
    print(len(records), len(rev))


if __name__ == "__main__":
    main()
