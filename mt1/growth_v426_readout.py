"""揭盲后诊断；只读表，不回流模型。"""

from collections import Counter
import math
from statistics import fmean, pstdev
from .growth_v426_sources import DOC, KNOWN, ROOT, save, table, read, SECTORS, BASICS
from .growth_v425_report import groups
from .growth_v426_report import diff_interval, pin, counts
from .data import atomic_json
from pathlib import Path


def bridge():
    results = []
    rows = [r for r in table(DOC / "点估逐笔.csv") if r["common"] == "1"]
    for (split, h, model), sample in groups(rows, "split", "h", "model").items():
        for name, rule in [
            ("全部", lambda r: True),
            ("高增", lambda r: float(r["a_implied"]) >= 0.15),
            ("赢家", lambda r: float(r["a_implied"]) >= 0.15 and float(r["a_cum"]) > 0),
            ("收缩", lambda r: float(r["a_implied"]) < 0),
        ]:
            sub = [r for r in sample if rule(r)]
            if not sub:
                continue
            end = [math.log(float(r["s"]) / float(r["a_s"])) / int(h) for r in sub]
            den = [
                -math.log(float(r["s_bridge"]) / float(r["a_s_bridge"])) / int(h)
                for r in sub
            ]
            gross = [b + c for b, c in zip(end, den)]
            x = [float(r["implied"]) for r in sub]
            y = [float(r["a_implied"]) for r in sub]
            line = dict(
                split=split,
                h=h,
                model=model,
                band=name,
                n=len(sub),
                end_log=fmean(end),
                bridge_log=fmean(den),
                net_log=fmean(gross),
                bridge_dominant=sum(abs(a) > abs(b) for a, b in zip(den, end)),
                over_bridge=sum(d < 0 for d in den),
                obs=fmean(y),
                sd=pstdev(y),
                implied=fmean(x),
                imp_sd=pstdev(x),
                imp_down=sum(i < 0 for i in x),
                imp_high=sum(i >= 0.15 for i in x),
                cash_pos=sum(float(r["cum"]) > 0 for r in sub),
            )
            if sub[0]["direct"]:
                z = [float(r["direct"]) for r in sub]
                line.update(
                    direct=fmean(z),
                    direct_sd=pstdev(z),
                    direct_down=sum(i < 0 for i in z),
                    direct_high=sum(i >= 0.15 for i in z),
                    **diff_interval(
                        sub,
                        [abs(d - a) - abs(i - a) for i, d, a in zip(x, z, y)],
                        "direct_minus_implied_mae",
                    ),
                )
            results.append(line)
    save("增长分解", results)


def quant_delta():
    stats = []
    for (split, t, k, pool), sample in groups(
        [r for r in table(DOC / "分位逐笔.csv") if r["actual"]],
        "split",
        "t",
        "target",
        "pool",
    ).items():

        def loss(r, prefix):
            return fmean(
                pin(float(r["actual"]), float(r[prefix + str(q)]), q / 100)
                for q in (10, 50, 90)
            ) / (float(r["s0"]) if k in ("s", "op", "cash") else 1)

        diff = [loss(r, "q") - loss(r, "e") for r in sample]
        stats.append(
            dict(
                split=split,
                t=t,
                target=k,
                pool=pool,
                n=len(sample),
                **diff_interval(sample, diff, "pin_delta"),
            )
        )
    save("分位配对", stats)


def class_ledger():
    # 评价表只计成熟实绩。另存未到期/删失时已封存的分类输出，不推定正负。
    index = {(r["id"], r["h"]): r for r in table(DOC / "进出.csv")}
    pending = []
    for entry in table(DOC / "预测封存.csv"):
        if entry["kind"] == "已见":
            continue
        key = entry["id"]
        for r in read(ROOT / "predictions" / (key + ".json"))["classes"]:
            m = index[key, str(r["h"])]
            if m["status"] != "可比":
                pending.append(
                    dict(
                        id=key,
                        cut=m["cut"],
                        maturity=m["maturity"],
                        excluded=m["status"],
                        **r,
                    )
                )
    save("未计分类", pending)
    rows = table(DOC / "分类逐笔.csv")
    labels = {
        (r["id"], r["h"], r["task"]): int(r["actual"])
        for r in rows
        if r["model"] == "外推"
    }
    scored = {(r["id"], r["h"], r["task"], r["model"]): r for r in rows if r["raw"]}
    output = []
    plans = table(DOC / "阈值.csv")
    for (split, cut, h), members in groups(index.values(), "split", "cut", "h").items():
        obs = [r for r in members if r["status"] == "可比"]
        for plan in plans:
            if (
                cut != plan["cut"]
                or int(plan["t"]) != int(h) + 1
                or (split == "已见" and plan["pool"] != "A")
            ):
                continue
            task, model = plan["task"], plan["algorithm"] + plan["pool"]
            keys = [(r["id"], h, task) for r in obs]
            active = [scored[k + (model,)] for k in keys if k + (model,) in scored]
            decisions = [
                dict(r, decision=int(r["decision"]), actual=int(r["actual"]))
                for r in active
                if r["decision"]
            ]
            pos = [r for r, k in zip(obs, keys, strict=True) if labels[k]]
            diff = [
                (float(r["raw"]) - int(r["actual"])) ** 2
                - (float(r["rate"]) - int(r["actual"])) ** 2
                for r in active
            ]
            output.append(
                dict(
                    split=split,
                    cut=cut,
                    h=h,
                    task=task,
                    model=model,
                    status=plan["status"],
                    origins=len(members),
                    observed=len(obs),
                    obs_pos=len(pos),
                    obs_neg=len(obs) - len(pos),
                    obs_pos_firms=len({r["code"] for r in pos}),
                    scores=len(active),
                    **counts(decisions),
                    **diff_interval(active, diff, "raw_brier_minus_rate"),
                )
            )
    save("分类支持", output)


def provenance():
    from .growth_v426_sources import ARCH

    rows = []
    for p in [
        *sorted((ARCH.parent / "value-v2/evidence/raw/2026-12-29").glob("sw-*.json")),
        *(ROOT / "frame" / (s + ".json") for s in SECTORS),
    ]:
        d = read(p)
        rows.append(
            dict(
                api=d["api"],
                request=d["request_id"],
                params=d["params"],
                seen=d["fetched_at"],
                rows=len(d["rows"]),
                page=p.name,
                url="https://tushare.pro/document/2?doc_id=335",
                access="补退出" if p.parent.name == "frame" else "缓存",
            )
        )
    for key in BASICS:
        data = read(
            Path.home() / ".homespace/cache/market-tools/stock_basic" / (key + ".json")
        )
        rows.append(
            dict(
                api="stock_basic",
                request=data["request_id"],
                rows=len(data["data"]["items"]),
                fields=data["data"]["fields"],
                page=key + ".json",
                url="https://tushare.pro/document/2?doc_id=25",
                access="原上市退市缓存",
            )
        )
    save("名单页", rows)
    save("八股", table(KNOWN / "八股.csv"))
    results = []
    for p in sorted((ROOT / "rm").glob("*.receipt.json")):
        d = read(p)
        s = read(p.with_name(p.name.replace(".receipt", "")))
        results.append(
            dict(
                task=s["task"],
                stage=s["args"][0],
                deadline=s["deadline"],
                binding=s["candidates"][0]["binding"],
                receipt=d,
            )
        )
    log = dict(
        cpu=results,
        runs=[read(p) for p in sorted((ROOT / "runs").glob("*.json"))],
        source_errors=[read(p) for p in sorted((ROOT / "errors").glob("*.json"))],
    )
    atomic_json(DOC / "运行.json", log)


def cohorts():
    entries = []
    for (split, h), rows in groups(table(DOC / "进出.csv"), "split", "h").items():
        for by in ("year", "group", "short", "jump", "low", "stage", "status"):
            for (band,), g in groups(rows, by).items():
                entries.append(
                    dict(
                        split=split,
                        h=h,
                        group_by=by,
                        band=band,
                        n=len(g),
                        firms=len({r["code"] for r in g}),
                        matched=sum(int(r["point_common"]) for r in g),
                        **Counter(r["status"] for r in g),
                    )
                )
    save("分层", entries)


if __name__ == "__main__":
    bridge()
    quant_delta()
    cohorts()
    class_ledger()
    provenance()
