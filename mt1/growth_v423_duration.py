"""从已封存的披露路径做条件统计，不再拟合或调用预测。"""

from statistics import mean, median
from .growth_v423_worker import tax23, signals
from .growth_v423_sources import save


def observations(items):
    for item in items:
        meta = item["meta"]
        if meta["layer"] != "主" or not item["path"]:
            continue
        a, b = item["prev"], item["anchor"]
        flags = signals(a, b)
        p = b
        sustained = True
        consecutive = True
        age = 0
        for t, row in enumerate(item["path"], 1):
            change = row["cap"] - p["cap"]
            spread = (
                (tax23(row["op"]) - tax23(p["op"])) / change - 0.10
                if change > 0
                else None
            )
            rent = tax23(row["op"]) - 0.10 * p["cap"]
            if change <= 0:
                consecutive = False
            if sustained and spread is not None and spread > 0:
                age += 1
            else:
                sustained = False
            yield dict(
                code=meta["code"],
                cut=meta["cut"],
                h=meta["h"],
                t=t,
                industry=meta["group"],
                stage="快" if b["s"] / a["s"] >= 1.15 else "慢",
                debt="高" if b["lev"] >= 0.6 else "低",
                **flags,
                at=row["at"],
                sales=row["s"],
                operating=row["op"],
                cash=row["cash"],
                capital=row["cap"],
                investment=change,
                spread=spread,
                rent=rent,
                rent_rate=rent / b["s"],
                complete=consecutive,
                run=age if consecutive else None,
            )
            p = row


def duration(items, interval, groupby):
    rows = list(observations(items))
    save("实际超额", rows)
    out = []
    for (h, t), sample in groupby(rows, "h", "t").items():
        cuts = {"全部": sample}
        for key in ("industry", "stage", "debt", "tech", "sticky", "scale", "supply"):
            for (v,), sub in groupby(sample, key).items():
                cuts[key + ":" + str(v)] = sub
        for label, sub in cuts.items():
            pos = [r["spread"] for r in sub if r["spread"] is not None]
            complete = [r for r in sub if r["complete"]]
            value, lo, hi = interval(sub, [r["rent_rate"] for r in sub])
            out.append(
                dict(
                    h=h,
                    t=t,
                    split=label,
                    n=len(sub),
                    firms=len({r["code"] for r in sub}),
                    rent=value,
                    lo=lo,
                    hi=hi,
                    positive_invest=len(pos),
                    median_spread=median(pos) if pos else None,
                    above=sum(a > 0 for a in pos),
                    all_positive_invest=len(complete),
                    still_above=sum(r["run"] == t for r in complete),
                    mean_run=mean(r["run"] for r in complete) if complete else None,
                )
            )
    save("优势持续", out)
