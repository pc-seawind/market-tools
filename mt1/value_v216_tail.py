"""只沿已登记来源查同期间/新版本；窄表与卖方均不自动当作兑现。"""

import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from .research_work import read
from .value_v213 import table
from .value_v214_annex import compressed
from .value_note_source import now


def read_tail(data, items, start):
    catalog = data / "financial/user-reset-20260911T120928Z/catalog.json"
    registered = read(catalog)["issuers"]
    sources = {}
    for c in items:
        for api in ["income", "cashflow", "balancesheet"]:
            for entry in registered[c][api]:
                for p in entry["paths"]:
                    sources[p] = (c, api)
    index = []
    candidates = []
    for p, (c, api) in sources.items():
        page = read(Path(p))
        rows = page["rows"]
        index.append(
            dict(
                code=c,
                api=api,
                source=p,
                first_seen=page["fetched_at"],
                more=page["has_more"],
                rows=len(rows),
                period=max((x["end_date"] for x in rows), default=None),
                ann=max(
                    (x["ann_date"] for x in rows if x.get("ann_date")), default=None
                ),
            )
        )
        for i, x in enumerate(rows):
            if x["end_date"] >= "20261231":
                candidates.append(
                    dict(source=p, row=i, first_seen=page["fetched_at"], data=x)
                )
    path = data / "evidence/forecasts.db"
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        sellers = [
            dict(code=c, org=o, year=y, date=d, first_seen=v, source=p)
            for c, o, y, d, v, p in db.execute(
                "select code,org,fiscal_year,report_date,first_seen_at,source from reports where fiscal_year>=2026"
            )
            if c in items
        ]
    finally:
        db.close()
    from .review_time import instant

    summary = dict(
        catalog=str(catalog),
        pages=Counter(x["api"] for x in index),
        by_period=Counter(str(x["period"]) for x in index),
        page_more=sum(bool(x["more"]) for x in index),
        target_rows=len(candidates),
        seller_db=str(path),
        reports=len(sellers),
        latest_report=max((x["date"] for x in sellers), default=None),
        reports_since=sum(instant(x["first_seen"]) > instant(start) for x in sellers),
        read_at=now(),
    )
    return dict(summary=summary, pages=index, unpaired=candidates, reports=sellers)


def amend(root, view):
    folder = root / "annex"
    low = defaultdict(list)
    for x in table(folder / "low.csv"):
        low[x["code"]].append(x)
    evidence = read(folder / "phase-links.json")
    for c, phase in evidence.items():
        item = view["capital"]["items"][c]
        item["phase216"] = phase
        item["text"] += "；半年经营：" + phase["phase"] + "。"
        if c in low:
            item["low216"] = dict(source=str(folder / "low.csv"), rows=low[c])
            item["text"] += (
                "低资本成本补充（包括沿用失败）："
                + str(dict(Counter(x["status"] for x in low[c])))
                + "。"
            )
    view["summary"]["capital"]["low"] = Counter(
        x["status"] for rows in low.values() for x in rows
    )


def scan(root, view, request):
    from .value_daily import ROOT

    record = read_tail(ROOT, view["observation"]["items"], view["observation_start"])
    compressed(root / "annex" / ("tail-" + request + ".json.gz"), record)
    return record["summary"]
