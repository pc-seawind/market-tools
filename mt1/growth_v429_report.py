"""协调端单写。汇总已发布模型与429独立数据，不调用投资写入。"""

from collections import Counter, defaultdict
from .growth_v429_sources import save, ROOT, read
from .growth_v429_signal import testing, owners, related
from .growth_v429_results import enrich_results
from .growth_v429_budget import by, freeze, join, contrast, metrics, uniform
from .growth_v429_stats import paired, summary, cost, stress


def flow(rows):
    for sector, group in {"全部": rows, **by(rows, "sector")}.items():
        for year, block in {"合计": group, **by(group, "origin")}.items():
            mature = [r for r in block if r["status"] == "成熟"]
            pos = [r for r in mature if r["hc"]]
            eligible = [r for r in block if r["sector"]]
            yield dict(
                sector=sector or "未入区间",
                origin=year,
                points=len(block),
                firms=len({r["code"] for r in block}),
                entries=len(eligible),
                entry_firms=len({r["code"] for r in eligible}),
                short=sum(bool(r.get("short")) for r in block),
                mature_firms=len({r["code"] for r in mature}),
                positive=len(pos),
                winners=len({r["code"] for r in pos}),
                super_firms=len({r["code"] for r in pos if r["super30"]}),
                **Counter(x["status"] for x in block),
            )


def periods(rows):
    return {"合计": rows, **by(rows, "day")}.items()


def report(items, swaps):
    totals, intervals, details, baseline = [], [], [], []
    for h, hset in by(items, "horizon").items():
        for d, block in periods(hset):
            arms = defaultdict(dict)
            for mode, subset in by(block, "mode").items():
                for arm, rows in by(subset, "arm").items():
                    meta = dict(horizon=h, day=d, mode=mode, arm=arm)
                    common = [r for r in rows if r["common"]]
                    arms["K" if mode == "K" else "阈值及机械"][arm] = common
                    totals.append(dict(meta, scope="共同", **metrics(common)))
                    if mode != "K":
                        totals.append(dict(meta, scope="全体", **metrics(rows)))
                    elif arm == "D" and d != "合计":
                        baseline.append(dict(horizon=h, day=d, **uniform(common)))
                    for sector, pool in by(common, "sector").items():
                        details.append(dict(meta, sector=sector, **metrics(pool)))
            for mode, groups in arms.items():
                for arm in ("I", "B", "BH", "BCHR", "动态"):
                    for ref in ("D", "BH"):
                        if ref == arm:
                            continue
                        for info in paired(groups[ref], groups[arm]):
                            intervals.append(
                                dict(
                                    horizon=h,
                                    day=d,
                                    mode=mode,
                                    arm=ref,
                                    ref=arm,
                                    **info,
                                )
                            )
    save("集合", totals)
    save("分业集合", details)
    save("基率等额期望", baseline)
    save("公司配对区间", intervals)
    costs, dist = [], []
    for h, hset in by(swaps, "horizon").items():
        for d, block in periods(hset):
            for mode, subset in by(block, "mode").items():
                for arm, rows in by(subset, "arm").items():
                    for k in ("op_value", "ret", "profit_delta", "cash_scale"):
                        meta = dict(horizon=h, day=d, mode=mode, arm=arm, value=k)
                        for group, pool in by(rows, "type").items():
                            dist.append(
                                dict(meta, group=group, **summary([p[k] for p in pool]))
                            )
                        for pct in (25, 30, 35):
                            costs.append(dict(meta, **cost(rows, k, pct)))
    save("换位分布", dist)
    save("临界", costs)


def coverage(rows):
    for day, block in by(rows, "day").items():
        for sector, group in {"全体": block, **by(block, "origin_sector")}.items():
            ready = [r for r in group if r["common"]]
            scored = [r for r in ready if r["status"] == "成熟"]
            yield dict(
                day=day,
                horizon=block[0]["horizon"],
                origin_sector=sector or "未开点",
                total=len(group),
                mature=sum(x["status"] == "成熟" for x in group),
                positive=sum(x.get("hc") == 1 for x in group),
                common=len(ready),
                judged=len(scored),
                winners=sum(x["hc"] for x in scored),
                super30=sum(x["super30"] for x in scored),
                sparse=sum(not r["problem"] and not r["common"] for r in group),
                **Counter(r["problem"] for r in group if r["problem"]),
            )


def edges(items, ctrl):
    """所有可能的单次等额替代；不可跨行相加。"""
    for hset in by(items, "day").values():
        for subset in by(hset, "mode").values():
            for block in by(subset, "arm").values():
                for pool in by(block, "sector").values():
                    for a in (r for r in pool if r["pick"] == 1):
                        for b in pool:
                            if b["pick"] == 0 and not related(
                                a["code"], b["code"], ctrl
                            ):
                                row = contrast(a, b)
                                yield dict(
                                    **{
                                        k: row[k]
                                        for k in (
                                            "day",
                                            "horizon",
                                            "mode",
                                            "arm",
                                            "sector",
                                            "selected",
                                            "alternative",
                                            "sel_cell",
                                            "alt_cell",
                                            "type",
                                            "op_value",
                                            "ret",
                                            "ret_low",
                                            "ret_high",
                                        )
                                    },
                                    primary=int(a.get("peer") == b["code"]),
                                )


def main():
    cohort, rows = testing()
    ctrl = owners()
    items, matched = freeze(rows, ctrl)
    quotes = enrich_results(cohort, rows)
    join(items, rows)
    swaps = [contrast(a, b) for a, b in matched]
    save("分母", cohort)
    save("覆盖", coverage(rows))
    save("备选边", edges(items, ctrl))
    save("流失", flow(cohort))
    save("时点归因", rows)
    save("证券", quotes)
    save("逐笔", items)
    save("换位", swaps)
    report(items, swaps)
    save(
        "压力",
        (
            dict(horizon=h, **x)
            for h, group in by(rows, "horizon").items()
            for x in stress(group, ctrl)
        ),
    )
    save(
        "资源",
        (
            dict(
                task=p.name.split(".")[0],
                request=d["request_id"],
                state=d["state"],
                **{
                    k: d["result"][k]
                    for k in ("host", "unit", "returncode", "cleanup_pending")
                },
            )
            for p in sorted((ROOT / "rm").glob("*.receipt.json"))
            for d in [read(p)]
        ),
    )
    print(len(cohort), len(rows), len(items), len(swaps))


if __name__ == "__main__":
    main()
