"""V2.12 R2：只补读本、分母与来源，不调用定价、排序或登记观察。"""

import csv
from collections import Counter
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_note_source import now
from .value_range_report import csv_rows
from .value_v212_evidence import REVIEWS, admission
from .value_v212_model import coordinates, no_wacc
from .value_v212_report import describe
from .value_v212_samples import REVISION, VERSION

COUNTS = (
    "planned",
    "computed",
    "valid",
    "computed_missing",
    "uncomputed",
    "missing",
    "covers",
)


def gaps(curves, job):
    return [
        no_wacc(label, curve, job["risk"], *coord)
        for label, curve in curves.items()
        if curve.get("wacc") is None
        for coord in coordinates(label, None, job["x"], job["a"])
    ]


def totals(groups):
    return {k: sum(g[k] for g in groups) for k in COUNTS}


def supplement(profile, matrix):
    curves = profile["sensitivity"]
    absent = []
    if any(t.get("wacc") is None for t in curves.values()):
        absent = gaps(curves, read(Path(profile["inputs"]))["facts"])
    pending = Counter(r["cost"] for r in absent)
    for label, n in pending.items():
        curves[label].update(computed=False, uncomputed=n)
    for side, b in profile["cases"].items():
        b["uncomputed"] = [t for t in absent if t["side"] == side]
    old = profile["grid"]
    computed = old["valid"] + old["missing"]
    counts = dict(
        old,
        planned=computed + len(absent),
        computed=computed,
        computed_missing=old["missing"],
        uncomputed=len(absent),
        missing=old["missing"] + len(absent),
    )
    reasons = Counter(profile["missing_reasons"])
    reasons.update(t["reason"] for t in absent)
    profile.update(
        version=REVISION,
        plan_source=matrix,
        computed_grid=old,
        grid=counts,
        uncomputed=absent,
        missing_reasons=dict(reasons),
    )
    return counts


def split_ranks(comp, prior, positions):
    """保留原等预算实验。共同比较只用两版都有估值的证券，不从队列位置构造旧估值。"""
    common = comp["交集"]["order"]
    old = sorted(prior[c]["rank"] for c in common)
    for scope in ("全可比", "交集"):
        for label, control in comp[scope]["control"].items():
            control["basis"] = "限集队列→本版研究序"
            for row in control["rows"]:
                code = row["code"]
                prev = prior[code]["rank"] if code in prior else None
                # 全集新旧各21，组成不同；全集仅并列展示，变动只在交集计算。
                if scope == "交集":
                    prev = 1 + old.index(prev)
                row.update(
                    scope=scope,
                    control=label,
                    original_queue_position=positions[label][code],
                    prior_queue_position=row.pop("prior"),
                    queue_position=row.pop("position"),
                    prior_valuation_rank=prev,
                    valuation_rank=row.pop("tied"),
                    valuation_delta=None,
                )
                row["queue_delta"] = row["prior_queue_position"] - row["queue_position"]
                if scope == "交集":
                    row["valuation_delta"] = prev - row["valuation_rank"]
                del row["prior_rank"], row["delta"]
    comp.update(
        version=REVISION,
        basis="original_queue_position为原队列；prior_queue_position为限集位置，queue_delta为限集位置减当前队位。全可比两期成分不同，估值名次只列两版原数；valuation_delta仅比较交集内同批名次。正数表示前移。inversions按各自对照队列计。",
    )
    return comp


def comparison(source, previous):
    archive = Path(previous["parent"]).parent
    ranked = Path(read(Path(read(archive / "manifest.json")["intake"]))["ranked"])
    formal = archive.parent.parent / "value-a56f/v28-r2/study/formal.json"
    positions = dict(
        r2={r["code"]: r["queue_position"] for r in read(ranked)},
        formal={c: i for i, c in enumerate(read(formal)["order"], 1)},
    )
    comp = read(source / "comparison.json")
    comp["sources"] = dict(
        r2=str(ranked), formal=str(formal), comparison=str(source / "comparison.json")
    )
    return split_ranks(comp, previous["items"], positions)


def register(dest, entry, profile, stamp):
    paper = read(Path(entry["workpaper"]))
    c = paper["code"]
    file = dest / "admissions" / (c + ".json")
    b = paper["bridge"]
    h = paper["h1_source"]
    cells = paper["q3"]["cells"]
    decision = admission(paper, REVIEWS[c])
    decision.update(
        code=c,
        name=paper["name"],
        version=REVISION,
        registered_at=stamp,
        source=str(file),
        workpaper=entry["workpaper"],
        evidence_version=paper["version"],
        scope=paper["scope"],
        h1=dict(
            url=h["source"],
            announcement=h["ann_date"],
            first_seen_at=h["first_seen_at"],
        ),
        filings={
            k: dict(
                url=v["url"], announcement=v.get("announcement"), saved_at=v["saved_at"]
            )
            for k, v in paper["sources"].items()
        },
        segment=paper["driver"],
        action=paper["action"],
        bridge=b,
        cells={
            k: cells[k]
            for k in (
                "capital",
                "basic_eps",
                "diluted_eps",
                "revenue",
                "asset_disp_income",
                "n_cashflow_act",
                "c_cash_equ_end_period",
                "inventories",
                "accounts_receiv",
            )
        },
        seller_counts=paper["stats"],
        seller_source=paper["h1"],
    )
    text = decision["support"] + (decision["blocker"] or "")
    if profile:
        ctrl = profile["driver_controls"]
        base = profile["tests"]["基档"]
        decision.update(
            result=profile["result"],
            computed_at=profile["computed_at"],
            driver_source=ctrl["source"],
            driver_received_at=ctrl["received_at"],
            base=base["value"],
            price=profile["price"],
            controls={
                k: {f: r[f] for f in ("value", "delta", "covers")}
                for k, r in ctrl["cases"].items()
            },
        )
        if "去单机构，回到季节桥" in ctrl["cases"]:
            seller = paper["sellers"]["2026"]["records"][0]
            seasonal = ctrl["cases"]["去单机构，回到季节桥"]
            trend = ctrl["cases"]["无卖方，Q3同比延续至Q4"]
            decision["anchor"] = seller
            decision["implied_q4"] = seller["op_rt"] - cells["revenue"]["value"]
            decision["anchor_flips"] = any(
                case["covers"] != base["covers"] for case in (seasonal, trend)
            )
            text += (
                f"9M经营净现金{cells['n_cashflow_act']['value'] / 1e6:.2f}百万元；剔除处置等后EBIT {b['ebit'] / 1e6:.2f}百万元。国投非个股策略无EPS，FY26收入{seller['op_rt'] / 1e6:.2f}百万元，"
                f"隐含Q4 {(seller['op_rt'] - cells['revenue']['value']) / 1e6:.2f}，上年{b['q4_25'] / 1e6:.2f}。"
                f"基档{base['value']:.6f}，撤去单机构回季节桥{seasonal['value']:.6f}（{seasonal['delta']:+.6f}），"
                f"Q3同比延续至Q4为{trend['value']:.6f}；三者均不覆盖原价{profile['price']:.2f}，不据此改序。"
            )
    decision["text"] = text
    atomic_json(file, decision)
    ref = {
        k: decision[k]
        for k in (
            "source",
            "layer",
            "registered_at",
            "support",
            "blocker",
            "falsifier",
            "text",
        )
    }
    entry.update(layer=decision["layer"], admission=ref)
    entry["text"] += " 分层依据：" + text
    return ref


def plan_text(g):
    return (
        f"计划{g['planned']}格，已算{g['computed']}（有效{g['valid']}、已算缺值{g['computed_missing']}），"
        f"无WACC未能计算{g['uncomputed']}，合计缺{g['missing']}，覆盖{g['covers']}。"
    )


def publish(source, dest):
    source, dest = source.resolve(), dest.resolve()
    if (
        dest.is_relative_to(ROOT)
        or dest.is_relative_to(source)
        or source.is_relative_to(dest)
    ):
        raise ValueError("须在原研究及正式目录之外独立发布")
    with lock(dest, blocking=False):
        output = dest / "published.json"
        if output.exists():
            return read(dest / "receipt.json")
        parent = source / "published.json"
        view = read(parent)
        if view["version"] != VERSION or view.get("reader"):
            raise ValueError("从 V2.12 首发补录")
        parent_at = view["published_at"]
        stamp = now()
        previous = read(Path(view["parent"]))
        comp = comparison(source, previous)
        by_code = {r["code"]: r for r in comp["全可比"]["control"]["r2"]["rows"]}
        common = {r["code"]: r for r in comp["交集"]["control"]["r2"]["rows"]}
        atomic_json(dest / "comparison.json", comp)
        with (source / "cohort.csv").open(encoding="utf-8-sig") as f:
            cohort = {row["code"]: row for row in csv.DictReader(f)}
        cap = view["capital"]
        check = view["recheck"]
        profiles, companies, absent = [], [], []
        reasons = Counter()
        for c, capital in cap["items"].items():
            row = cohort[c]
            material = view["condition"]["items"].get(c) or view["items"].get(c)
            if c in cap["added_codes"]:
                ref = register(
                    dest,
                    check["items"][c],
                    material["profiles"][c] if material else None,
                    stamp,
                )
                capital["admission"] = ref
                row.update(current=ref["layer"], admission=ref["source"])
                if material:
                    material["admission"] = ref
                else:
                    capital["text"] += " 仅财务，" + ref["blocker"]
                    continue
            matrix = str(dest / "matrix" / (c + ".json"))
            group, desc = [], []
            for key, p in material["profiles"].items():
                g = supplement(p, matrix)
                fields = {k: g[k] for k in COUNTS}
                profiles.append(
                    dict(
                        code=c,
                        name=row["name"],
                        layer=row["current"],
                        key=key,
                        **fields,
                        source=p["result"],
                        plan_source=matrix,
                    )
                )
                group.append(g)
                absent.extend(
                    dict(code=c, key=key, **t, source=p["result"])
                    for t in p["uncomputed"]
                )
                capital["profiles"][key].update(
                    sensitivity=g, plan_source=matrix, uncomputed=p["uncomputed"]
                )
                reasons.update(p["missing_reasons"])
                why_missing = {
                    t["cost"]: f"{t['detail']}（n={t['sample_n']}）"
                    for t in p["uncomputed"]
                }
                explanation = "；".join(f"{k}：{why}" for k, why in why_missing.items())
                desc.append(describe(key, p, plan_text(g)) + explanation)
            counts = totals(group)
            companies.append(
                dict(
                    code=c,
                    name=row["name"],
                    layer=row["current"],
                    profiles=len(group),
                    **counts,
                    source=matrix,
                )
            )
            row.update(counts)
            capital.update(sensitivity=counts, plan_source=matrix)
            capital["text"] += "。" + plan_text(counts)
            material.update(
                source=matrix, prior_matrix=material["source"], sensitivity=counts
            )
            material["text"] = (
                f"{REVISION} {row['name']} {row['current']}｜" + "；".join(desc)
            )
            if "rank" not in material:
                material["text"] += " 条件不入序。"
            elif c in by_code:
                rank = by_code[c]
                material.update(comparison=rank, common_comparison=common.get(c))
                material["text"] += f" 研究名次{rank['valuation_rank']}。"
                if rank["prior_valuation_rank"] is None:
                    material["text"] += (
                        f"无旧估值名次，估值变动留空。原队列{rank['original_queue_position']}，"
                        f"限集队列{rank['prior_queue_position']}→{rank['queue_position']}，非估值升降。"
                    )
            if "admission" in material:
                material["text"] += " 分层依据：" + material["admission"]["text"]
            book = {
                k: material[k]
                for k in (
                    "base",
                    "cash_stress",
                    "sensitivity",
                    "source",
                    "prior_matrix",
                )
            }
            if "admission" in material:
                book["admission"] = material["admission"]
            atomic_json(
                Path(matrix),
                dict(book, version=REVISION, code=c, values=material["profiles"]),
            )
        counts = totals(companies)
        csv_rows(dest / "cohort.csv", list(cohort.values()))
        csv_rows(dest / "profiles.csv", profiles)
        csv_rows(dest / "companies.csv", companies)
        csv_rows(dest / "uncomputed.csv", absent)
        with (source / "sensitivity.csv").open(encoding="utf-8-sig") as f:
            planned = [dict(r, computed=True) for r in csv.DictReader(f)]
        csv_rows(dest / "sensitivity.csv", planned + absent)
        # 观察不是本轮重发的预测。只读首发冻结件，续接输出落在新目录。
        obs = view["observation"]
        prior_progress = dest / "forward/inherited.json"
        atomic_json(prior_progress, read(Path(obs["registry"]) / "progress.json"))
        obs.update(
            inherited_progress=str(prior_progress),
            source_registry=obs["registry"],
            registry=str(dest / "forward"),
            model_version=VERSION,
        )
        published = now()
        for layer in (cap, check, view["condition"], obs, view):
            layer.update(version=REVISION, published_at=published)
            for item in layer["items"].values():
                if item["version"] == VERSION:
                    item.update(
                        version=REVISION,
                        published_at=published,
                        text=item["text"].replace(VERSION, REVISION),
                    )
        view.update(
            parent=str(parent),
            parent_at=parent_at,
            model_version=VERSION,
            revision_registered_at=stamp,
        )
        additions = Counter(cohort[c]["current"] for c in cap["added_codes"])
        view["text"] = check["text"] = (
            f"{REVISION} 事后研究｜原30家41组，另7家中完整新增{additions['完整基档']}、仅条件{additions['每股条件']}、仅财务{additions['仅财务']}。"
            f"新产业资本缺格；有效基档{view['summary']['after']['450']['layers']['完整基档']}，可比{len(by_code)}，共同{len(common)}。"
            + plan_text(counts)
            + "复用原价、模型与观察起点，未改队列。"
        )
        summary = view["summary"]
        summary.update(
            sensitivity=counts,
            comparison=str(dest / "comparison.json"),
            missing_reasons=dict(reasons),
            planned_source=str(dest / "sensitivity.csv"),
            computed_source=str(source / "sensitivity.csv"),
            uncomputed_source=str(dest / "uncomputed.csv"),
            admissions={c: cohort[c]["admission"] for c in cap["added_codes"]},
        )
        receipt = dict(
            summary,
            version=REVISION,
            model_version=VERSION,
            parent=str(parent),
            projection=str(output),
            published_at=published,
            external_delivery=False,
            model_runs=0,
            requests=0,
        )
        atomic_json(dest / "receipt.json", receipt)
        atomic_json(output, view)
        return receipt


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    result = publish(args.source, args.dest)
    print(result["published_at"], result["sensitivity"])
