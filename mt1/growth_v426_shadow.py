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
