"""同样本两年预测检验、经营持续与投入试验。"""

import sys
from pathlib import Path
from statistics import mean, median
from collections import Counter
from .value_v216 import dispatch
from .value_note_source import now
from .data import atomic_json
from .research_work import lock, read
from .growth_v48 import write48
from .growth_v411_panel import compact411, snapshot411
from .growth_v411_collect import V
from . import growth_v411_fit as kernel


def score411(items, measurements, base, keys, **meta):
    for metric in measurements:
        for code in keys:
            valid = [
                r
                for r in items
                if r[metric[0]] == code and r.get(metric[1]) is not None
            ]
            if not valid:
                continue
            bench = {
                (r["ticker"], r["year"]): r[base[1]]
                for r in items
                if r["method"] == base[0] and r.get(base[1]) is not None
            }
            if not bench:
                continue
            both = [r for r in valid if (r["ticker"], r["year"]) in bench]
            if not both:
                continue
            errors = [r[metric[1]] for r in both]
            cmp = [bench[r["ticker"], r["year"]] for r in both]
            diffs = [abs(e) - abs(b) for e, b in zip(errors, cmp, strict=True)]
            rec = dict(
                **meta,
                method=code,
                metric=metric[1],
                ref=base[0] + "." + base[1],
                n=len(errors),
                firms=len({r["ticker"] for r in both}),
                mae=mean(map(abs, errors)),
                md=median(map(abs, errors)),
                bias=mean(errors),
                baseline=mean(map(abs, cmp)),
                delta=mean(diffs),
                better=sum(d < 0 for d in diffs),
                worse=sum(d > 0 for d in diffs),
            )
            for field in ["ticker", "year"]:
                freeze = [
                    mean(d for d, r in zip(diffs, both, strict=True) if r[field] != v)
                    for v in {r[field] for r in both}
                    if any(r[field] != v for r in both)
                ]
                rec[field + "_lo"] = min(freeze, default=None)
                rec[field + "_hi"] = max(freeze, default=None)
            yield rec


def scores411(records, source):
    for held in [False, True]:
        for j in [1, 2, 3] if source == "annual" else [1, 2]:
            for g in ["all", "memory", "board", "optics", "server", "no_typo", "known"]:
                a = [
                    v
                    for v in records
                    if v["held"] == held
                    and v["steps"] == j
                    and (
                        g == "all"
                        or v["group"] == g
                        or g == "known"
                        and v.get("donors", 0) > 0
                        or g == "no_typo"
                        and source == "sell"
                        and "AP202211071580008031" not in v["ids"]
                    )
                ]
                if not a:
                    continue
                methods = sorted({v["method"] for v in a})
                meta = dict(source=source, held=held, horizon=j, domain=g)
                if source == "sell":
                    for m in ["s_err", "gp_err", "m_err", "cf_err"]:
                        yield from score411(
                            a, [("method", m)], ("ratio", m), methods, **meta
                        )
                else:
                    for m in ["s_err", "m_err", "gp_err", "op_err"]:
                        yield from score411(
                            a, [("method", m)], ("flat", m), methods, **meta
                        )
                    for m in ["cum_err", "cash_err", "cash_no_k", "cash_lag"]:
                        yield from score411(
                            a,
                            [("method", m)],
                            ("fit", "cum_err" if m == "cum_err" else "cash_err"),
                            methods,
                            **meta,
                        )


def run(root):
    out = root / "check"
    with lock(out, blocking=False):
        done = out / "published.json"
        if done.exists():
            print(read(done))
            return
        p, q, e, t, f = compact411(root)
        if not (out / "design.json").exists():
            atomic_json(
                out / "design.json",
                dict(
                    registered=now(),
                    version=V,
                    timing="同组非持股同行训练，排除被测公司；持股完全留出；财报滚动至次年6月30日，卖方回放至截面12月28日，剔除原清单6个并表断点。已开过历史样本，非事前实盘。",
                    sales="年度一阶：log增长对上一年log增长、毛利率对前三年中位的偏离对上年偏离，后者的两年都减同一历史中位。过原点，保持未截尾结果；1/2/3步、持平和延续比较。",
                    cash="仅测试：固定费率、正核心利润20%税率，以期初财务列估算扩张投入，验证对象为实际经营现金流减购建支出，不以此定义FCFF。核心利润不计减值、非经营或投资项。",
                    sell="取三季度后同报告连续三年成本和收入。下一年和后年与实际收入、毛利比较；第二年不增长、维持首年增速、直接用报告值。误差模拟用同公司年合并观测按事件等权；等公司另算；不从结果倒推权重。",
                ),
            )
        a = dispatch(
            out, "panel", kernel, list(snapshot411(out, p, e, t, f)), version=V
        )
        docs = {"fits": [v["fit"] for v in a.values()]}
        for k in ["back", "multi"]:
            docs[k] = [r for v in a.values() for r in v[k]]
        docs["scores"] = list(scores411(docs["back"], "annual")) + list(
            scores411(docs["multi"], "sell")
        )
        for n, records in docs.items():
            write48(out / (n + ".csv"), records)
        rec = dict(
            version=V,
            at=now(),
            hosts=Counter(r["host"] for r in a.values()),
            rows={k: len(v) for k, v in docs.items()},
        )
        atomic_json(done, rec)
        print(rec)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
