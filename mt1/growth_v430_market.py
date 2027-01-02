"""端点截面复用429，另取估值日、早组端点。只对登记代码取行。"""

from collections import defaultdict
from pathlib import Path
import sys

from .growth_v429_market import FIELDS, INDEX
from .growth_v428_worker import horizons
from .growth_v430_sources import (
    ROOT,
    ARCHIVE,
    lock,
    YEARS,
    codes,
    read,
    save,
    table,
    DOC,
)
from .growth_v430_collect import pages, receipt, atomic_json, now


def windows(dates):
    for y in YEARS[:-1]:
        end = str(y + 3) + "1231"
        for h, clock in horizons(end).items():
            if h == "180日":
                continue
            yield dict(
                year=y,
                end=end,
                horizon=h,
                day=clock,
                price=max(d for d in dates if d <= clock),
                begin=min(d for d in dates if d > clock),
                finish=max(d for d in dates if d <= end),
            )


def cache():
    path = ROOT / "cache.json"
    if path.exists():
        return
    pool = set(codes())
    base = Path.home() / ".homespace/cache/market-tools"
    records, complete = {}, []
    dates = set()
    for api, cols in [("index_daily", "close"), *FIELDS.items()]:
        want = ["ts_code", "trade_date", *cols.split(",")]
        for p in sorted((base / api).glob("*.json")):
            obj = read(p)
            d = obj["data"]
            if not d or not set(want) <= set(d["fields"]):
                continue
            ix = [d["fields"].index(k) for k in want]
            rows = d["items"]
            if (
                api != "index_daily"
                and len(rows) > 2000
                and not d["has_more"]
                and len({line[ix[1]] for line in rows}) == 1
                and rows[0][ix[1]] in dates
            ):
                complete.append([api, rows[0][ix[1]]])
            for n, line in enumerate(rows, 1):
                c, day = line[ix[0]], line[ix[1]]
                if api == "index_daily":
                    if c != INDEX or not "20190601" <= day <= "20251231":
                        continue
                elif c not in pool or day not in dates:
                    continue
                records.setdefault(
                    (api, c, day),
                    dict(
                        api=api,
                        request=obj["request_id"],
                        row=n,
                        source=f"{api}/{p.name}",
                        **dict(zip(want, [line[j] for j in ix])),
                    ),
                )
        if api == "index_daily":
            win = list(windows({d for _, _, d in records}))
            dates = {w[k] for w in win for k in ("price", "begin", "finish")}
    atomic_json(
        path,
        dict(at=now(), windows=win, complete=complete, rows=list(records.values())),
    )
    print(win, complete)


def market(online):
    cached = read(ROOT / "cache.json")
    wins = cached["windows"]
    rows = cached["rows"]
    pool = set(codes())
    req = []
    present = {(r["api"], r["ts_code"], r["trade_date"]) for r in rows}
    for day in sorted({w[k] for w in wins for k in ("price", "begin", "finish")}):
        for api, cols in FIELDS.items():
            if [api, day] in cached["complete"]:
                continue
            name = api + "-" + day
            old = ARCHIVE / "source" / (name + "-0.json")
            plan = [
                (name, api, dict(trade_date=day, fields="ts_code,trade_date," + cols))
            ]
            for p, d in [(old, read(old))] if old.exists() else pages(plan, online):
                req.append(dict(receipt(p, d), reuse=int(p == old)))
                for i, r in enumerate(d["rows"], 1):
                    c = r["ts_code"]
                    if c in pool and (api, c, day) not in present:
                        rows.append(
                            dict(
                                api=api,
                                request=d["request_id"],
                                row=i,
                                source=str(p.relative_to(ROOT.parent)),
                                **r,
                            )
                        )
    save("行情请求", req)
    save("市场原值", rows)
    save("端点", wins)


def observations():
    obs = defaultdict(dict)
    for r in table(DOC / "市场原值.csv"):
        target = obs[r["ts_code"], r["trade_date"]]
        if r["api"] == "suspend_d":
            if r["suspend_type"] == "S":
                target["halt"] = True
        else:
            for k in ("close", "vol", "adj_factor", "total_share", "pe_ttm", "ps_ttm"):
                if r[k]:
                    target[k] = float(r[k])
    return obs


if __name__ == "__main__":
    if sys.argv[1] == "cache":
        cache()
    elif sys.argv[1] == "collect":
        with lock(ROOT, blocking=True):
            market(True)
