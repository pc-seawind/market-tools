"""只读冻结截面和已缓存原始卖方表；纯函数也可按代码分片。"""
from datetime import datetime
from pathlib import Path
import json

CUT = datetime.fromisoformat("2026-12-25T08:47:57.313329+00:00")


def visible(row):
    created = row["create_time"]
    return (datetime.fromisoformat(row["seen"]) <= CUT
            and row["report_date"] <= "20261225"
            and (not created or datetime.fromisoformat(created + "+08:00") <= CUT))


def audit(price, rows):
    latest = {}
    for row in rows:
        org = "".join((row["org_name"] or "").split())
        period = row["quarter"]
        if not org or period not in ("2027Q4", "2028Q4", "2029Q4") or not visible(row):
            continue
        key = org, period[:4]
        rank = (row["report_date"], row["create_time"] or "", row["seen"])
        if key not in latest or rank > latest[key][0]:
            latest[key] = rank, row
    out = {"price": price is not None and price > 0}
    common = None
    for year in ("2027", "2028", "2029"):
        annual = {o: r for (o, y), (_, r) in latest.items() if y == year}
        pos = {o for o, r in annual.items() if r["eps"] is not None and r["eps"] > 0}
        out[year] = dict(orgs=len(annual), positive_eps=len(pos),
                         eps=sum(r["eps"] is not None for r in annual.values()),
                         revenue_profit=sum(r["op_rt"] is not None and r["np"] is not None
                                            for r in annual.values()),
                         pe=out["price"] and bool(pos))
        common = pos if common is None else common & pos
    out["same_org_pe"] = out["price"] and bool(common)
    return out


def inputs(root):
    pool = json.loads((root / "value-f559/research/companies.json").read_text())
    raw = root / "value-v2/evidence/raw"
    prices = {r["ts_code"]: r["close"] for r in
              json.loads((raw / "2026-12-25/market.json").read_text())["rows"]
              if r["trade_date"] == "20261225"}
    rows = {c: [] for c in [*pool, "688195.SH"]}
    for file in sorted((raw / "report_rc").glob("2026-12-*.json")):
        doc = json.loads(file.read_text())
        for r in doc["rows"]:
            item = dict(r, seen=doc["fetched_at"], source=file.name)
            if r["ts_code"] in rows and visible(item):
                rows[r["ts_code"]].append(item)
    return {c: (prices.get(c), rows[c]) for c in pool}, rows
