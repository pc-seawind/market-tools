"""开发期登记来源、历史首见与缺口；只读卖方库，不调用实时研报。"""

from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
from .growth_v430_sources import ROOT, DOC, codes, read, table, save
from .growth_v430_collect import receipt
from .growth_v428_sources import BASICS


def main():
    root = ROOT.parent
    cache = Path.home() / ".homespace/cache/market-tools"
    identity = []
    for p in [
        *sorted((root / "value-v2/evidence/raw/2026-12-29").glob("sw-*.json")),
        *sorted((ROOT / "frame").glob("*.json")),
    ]:
        identity.append(receipt(p, read(p)))
    for key in BASICS:
        p = cache / "stock_basic" / (key + ".json")
        d = read(p)
        identity.append(
            dict(
                page=f"stock_basic/{p.name}",
                request=d["request_id"],
                api="stock_basic",
                fields=",".join(d["data"]["fields"]),
                n=len(d["data"]["items"]),
                url="https://api.tushare.pro",
            )
        )
    save("名单请求", identity)
    cache_counts = Counter()
    for p in sorted((cache / "report_rc").glob("*.json")):
        data = read(p)["data"]
        if data:
            i = data["fields"].index("ts_code")
            cache_counts.update(r[i] for r in data["items"])
    with closing(
        sqlite3.connect(f"file:{root}/value-v2/evidence/forecasts.db?mode=ro", uri=True)
    ) as db:
        rows = []
        for c in codes():
            for w in read(ROOT / "cache.json")["windows"]:
                d = w["day"]
                r = db.execute(
                    """select min(first_seen_at),count(*),
                            count(case when replace(substr(first_seen_at,1,10),'-','')<=? then 1 end)
                            from reports where code=? and fiscal_year=?""",
                    (d, c, int(w["end"][:4])),
                ).fetchone()
                rows.append(
                    dict(
                        code=c,
                        day=d,
                        end=w["end"],
                        cache_rows=cache_counts[c],
                        first_seen=r[0],
                        db_rows=r[1],
                        visible=r[2],
                    )
                )
        save("机构查档", rows)
    print(
        len(rows),
        sum(x["visible"] for x in rows),
        sum(cache_counts[c] for c in codes()),
    )


if __name__ == "__main__":
    main()
