"""训练阶段结束后、留出推断前：封存额外的纯排序诊断，不提供主决策。"""

from .growth_v425_report import groups
from .growth_v426_sources import DOC, table, save


def thresholds():
    for (pool, cut, t, k, m), rows in groups(
        table(DOC / "折外.csv"), "pool", "cut", "t", "task", "algorithm"
    ).items():
        neg = sorted(
            (float(r["score"]) for r in rows if r["actual"] == "0"), reverse=True
        )
        pos = len(rows) - len(neg)
        if len(neg) >= 15 and pos >= 8:
            q = neg[len(neg) // 10]
            yield dict(
                pool=pool,
                cut=cut,
                h=int(t) - 1,
                task=k,
                model=m + pool,
                pos=pos,
                neg=len(neg),
                threshold=q,
                fp=sum(v > q for v in neg),
            )


if __name__ == "__main__":
    save("影子阈值", thresholds())


def diagnostics(classes, details, expected, seen_models):
    """不修改主表。原分影子计数只用盲前封存的阈值。"""
    from .growth_v426_report import (
        counts,
        pairing,
        classify_pair,
        strata,
        reduce_windows,
    )

    q = {
        (r["cut"], int(r["h"]), r["task"], r["model"]): float(r["threshold"])
        for r in table(DOC / "影子阈值.csv")
    }
    output, stats, pairs, miss = [], [], [], []
    pts = {(r["id"], r["h"], r["model"]): r for r in details}
    for (ident, h, k), g in groups(classes, "id", "h", "task").items():
        items = []
        for r in g:
            if r["status"] == "训练率":
                continue
            m = r["model"]
            if r["status"] == "点路径":
                items.append(dict(r))
            else:
                threshold = q.get((r["cut"], h, k, m))
                if threshold is not None:
                    items.append(
                        dict(r, threshold=threshold, decision=int(r["raw"] > threshold))
                    )
        needed = seen_models if g[0]["split"] == "已见" else expected
        common = int(set(needed) <= {r["model"] for r in items})
        for row in items:
            row["common"] = common
            output.append(row)
            if (
                common
                and k in ("hc", "stall", "high")
                and h == 3
                and row["decision"] != row["actual"]
            ):
                p = pts[ident, h, row["model"]]
                miss.append(
                    dict(
                        row,
                        side="FN" if row["actual"] else "FP",
                        **{
                            key: p[key]
                            for key in (
                                "op",
                                "cum",
                                "implied",
                                "s_bridge",
                                "a_op",
                                "a_cum",
                                "a_implied",
                                "a_s_bridge",
                            )
                        },
                        direct=p.get("direct"),
                    )
                )
    for (split, h, k), rows in groups(output, "split", "h", "task").items():
        for band, block in strata(rows, "common"):
            for (name,), sample in groups(block, "model").items():
                tag = dict(split=split, h=h, task=k, band=band, model=name)
                stats.append(dict(tag, **counts(sample)))
                if name[:2] not in ("RF", "GB") or band == "可用":
                    continue
                for ref in (
                    ("BTOLA", "BTOLX", name[:2] + "A")
                    if name.endswith("X")
                    else ("BTOLA",)
                ):
                    matched = pairing(block, name, ref)
                    pairs.append(dict(tag, ref=ref, **classify_pair(matched)))
                    if band == "交集":
                        pairs.append(
                            dict(
                                tag,
                                ref=ref,
                                band="不重叠",
                                **classify_pair(reduce_windows(matched, h)),
                            )
                        )
                        if (
                            h == 3
                            and split == "晚"
                            and k == "hc"
                            and name == "RFX"
                            and ref == "BTOLA"
                        ):
                            save(
                                "影子逐股剔除",
                                (
                                    dict(
                                        omit=c,
                                        **classify_pair(
                                            [r for r in matched if r["code"] != c]
                                        ),
                                    )
                                    for c in sorted({r["code"] for r in matched})
                                ),
                            )
    save("影子误判", miss)
    save("影子识别", stats)
    save("影子配对", pairs)
    save(
        "影子逐笔",
        (
            dict(
                id=r["id"],
                split=r["split"],
                h=r["h"],
                task=r["task"],
                model=r["model"],
                actual=r["actual"],
                decision=r["decision"],
                common=r["common"],
            )
            for r in output
        ),
    )
