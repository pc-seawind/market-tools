"""V2.7 R2：只读 R1 与其分页，新增一个期末边界和一个隔离的缺同业反例。"""

import argparse
import json
from pathlib import Path

from . import value_panel_model
from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_note_source import now
from .value_outlook import compute
from .value_outlook_report import write_csv
from .value_panel_compare import METRICS, comparisons, seller_coverage
from .value_panel_report import assess, describe
from .value_panel_sources import history_cursor

MIXED = "605056.SH"
PROBE = "688612.SH"
VERSION = "mt1.v2.7.1"
GAP = "中报p133工程、设备及费用款未拆；两期经营份额独立未知"


def corners(inp):
    """两个时点各自的经营份额 0/1 是边界，不是确认的分类。"""
    x = inp["facts"]
    cells = inp["h1_cells"]
    opening = cells["opening.ap_project"]["value"]
    closing = cells["ap_project"]["value"]
    h = x["history"]
    for u, v in ((0, 0), (1, 1), (1, 0), (0, 1)):
        start = h["start_wc"] - u * opening
        end = h["end_wc"] - v * closing
        change = end - start
        yield dict(
            opening_share=u,
            closing_share=v,
            opening_wc=start,
            closing_wc=end,
            delta_wc=change,
            fcff=h["fcff"] + h["delta_wc"] - change,
            project_h1=closing * (1 - v),
            sept_wc=x["gross_wc"] + closing * (1 - v),
        )


def prepare(dest, parent, old):
    delta = dest / "delta"
    source = read(parent / "inputs" / (MIXED + ".json"))
    x = source["facts"]
    both = next(
        r for r in corners(source) if r["opening_share"] == r["closing_share"] == 1
    )
    hist = dict(
        x["history"],
        start_wc=both["opening_wc"],
        end_wc=both["closing_wc"],
        fcff=both["fcff"],
        delta_wc=both["delta_wc"],
    )
    atomic_json(
        delta / "inputs" / (MIXED + ".json"),
        dict(
            hypothesis="两期混合整行经营的外界，非实报；9月延用6月拆分",
            facts=dict(
                x, history=hist, project_h1=both["project_h1"], model_version=VERSION
            ),
        ),
    )
    example = read(parent / "inputs" / (PROBE + ".json"))["facts"]
    risk = dict(example["risk_sample"], peer_beta=None, peer_n=2)
    atomic_json(
        delta / "inputs" / (PROBE + ".json"),
        dict(
            hypothesis="仅作缺样本反例，不替换真实威迈斯",
            facts=dict(example, risk_sample=risk, model_version=VERSION + "-test"),
        ),
    )
    rec = dict(
        version=VERSION,
        parent=str(parent),
        parent_at=old["published_at"],
        registered_at=now(),
        epoch=old["epoch"],
        day=old["day"],
        note_at=old["note_at"],
        frozen_at=old["frozen_at"],
        evidence_at=old["evidence_at"],
        codes=old["codes"],
        previous=old["previous"],
        external_delivery=False,
    )
    atomic_json(dest / "manifest.json", rec)
    return rec


def derive_mixed(inp, prior, changed):
    rows = []
    for row in corners(inp):
        result = changed if row["closing_share"] else prior
        mid = result["cases"]["基"]
        grid = [g["covers"] for g in mid["grid"] if g["covers"] is not None]
        rows.append(
            dict(
                row,
                q4_delta_wc=mid["flows"][0]["delta_wc"],
                q4_fcff=mid["flows"][0]["fcff"],
                bridge=mid["bridge"]["adjustment"],
                value=mid["dcf"]["value"],
                safety=mid["comparison"]["safety"],
                implied_margin=mid["reverse"]["margin"],
                covered=sum(grid),
                valid=len(grid),
                origin="补算" if row["closing_share"] else "R1复用",
            )
        )
    return dict(
        code=MIXED,
        source=inp["document"],
        cells={k: inp["h1_cells"][k] for k in ("opening.ap_project", "ap_project")},
        price=inp["facts"]["price"],
        reason=GAP,
        corners=rows,
        fcff_range=[min(r["fcff"] for r in rows), max(r["fcff"] for r in rows)],
        value_endpoints=[rows[0]["value"], rows[1]["value"]],
    )


def forecasts(parent, rec):
    rows = read(parent / "seller-rows.json")
    prior = {
        c: [r for r in group if r["origin"] != "历史补录"] for c, group in rows.items()
    }
    cut = instant(rec["evidence_at"])
    return dict(
        day=rec["day"],
        evidence_at=rec["evidence_at"],
        before=seller_coverage(prior, rec["day"], cut),
        after=seller_coverage(rows, rec["day"], cut),
    )


def progress(folder):
    attempts = [read(p) for p in sorted(folder.glob("attempt-2026-12-27*.json"))]
    return dict(
        checked_at=now(),
        attempts=attempts,
        used=len(attempts),
        cap=3,
        new_calls=0,
        windows=[
            history_cursor(folder, a, b)
            for a, b in (
                ("20261130", "20261209"),
                ("20261118", "20261129"),
                ("20261109", "20261117"),
            )
        ],
    )


def isolate_probe(dest, parent, rec, raw):
    path = dest / "counterexample" / "published.json"
    if path.exists():
        return
    inp = read(parent / "inputs" / (PROBE + ".json"))
    x = read(dest / "delta" / "inputs" / (PROBE + ".json"))["facts"]
    inp.update(facts=x, risk_sample=dict(inp["risk_sample"], **x["risk_sample"]))
    raw["assessment"] = assess(x, raw)
    text, _ = describe(inp, raw, "威迈斯（反例）")
    raw.update(text="仅缺同业回归测试，非真实样本。" + text, note_at=rec["note_at"])
    atomic_json(
        path,
        dict(
            rec,
            codes=[PROBE],
            test_only=True,
            items={PROBE: raw},
            version=VERSION + "-test",
            text=raw["text"],
            published_at=now(),
        ),
    )


def tables(dest, groups, rows, book, cohort):
    names = {e["code"]: e["name"] for e in cohort}
    ranks = [
        ["集合", "代码", "名称", "正式子序", "研究子序", "相对预算", "依据", "缺项"]
    ]
    for label, group in groups.items():
        for row in group["rows"]:
            c = row["code"]
            ranks.append(
                [
                    label,
                    c,
                    names[c],
                    row["formal"],
                    row["research"],
                    row["move"],
                    row["reason"],
                    "；".join(row["missing"]),
                ]
            )
    write_csv(dest / "ranks.csv", ranks)
    safety = [
        [
            "代码",
            "名称",
            "层",
            "基档",
            "共同压力下限",
            "含专项下限",
            "共同压力项",
            "专项计入后压力项",
            "基档序",
            "共同压力序",
            "含专项序",
            "最大分歧",
            "覆盖",
            "有效",
            "无效",
            "单项跨价",
            "敏感性",
            "缺项",
        ]
    ]
    for r in rows:
        c = r["code"]
        safety.append(
            [
                c,
                names[c],
                r["tier"],
                *(r[k] for k in METRICS),
                r["common_driver"],
                r["operating_driver"],
                *(
                    rank["position"] if (rank := r[k + "_rank"]) else None
                    for k in METRICS
                ),
                *(
                    r[k]
                    for k in ("spread", "covered", "valid", "invalid", "stress_cross")
                ),
                "；".join(r["flags"]),
                "；".join(r["missing"]),
            ]
        )
    write_csv(dest / "safety.csv", safety)
    coverage = [
        [
            "版本",
            "代码",
            "名称",
            "原始触及行",
            "指定年度Q4行",
            "有效机构年",
            "三年完整下限",
            "2026齐",
            "2027齐",
            "2028齐",
        ]
    ]
    for k in ("before", "after"):
        for c, r in book[k]["issuers"].items():
            coverage.append(
                [
                    k,
                    c,
                    names[c],
                    r["raw"],
                    r["annual"],
                    r["org_years"],
                    r["full_min"],
                    *("；".join(v) for v in r["full"].values()),
                ]
            )
    write_csv(dest / "seller-coverage.csv", coverage)


def publish(dest, parent, old, rec):
    delta = dest / "delta" / "results"
    changed = read(delta / (MIXED + ".json"))
    example = read(delta / (PROBE + ".json"))
    isolate_probe(dest, parent, rec, example)
    mixed = derive_mixed(
        read(parent / "inputs" / (MIXED + ".json")), old["items"][MIXED], changed
    )
    atomic_json(dest / "mixed.json", mixed)
    cohort = read(parent / "cohort.json")
    entry = next(r for r in cohort if r["code"] == MIXED)
    entry.update(
        historical=False,
        conditional_only=True,
        eligible=False,
        included=False,
        reason="混合项条件，不纳入明确样本",
        status="条件历史",
        gaps=entry["gaps"] + [GAP],
    )
    atomic_json(dest / "cohort.json", cohort)
    formal = read(parent / "formal.json")
    queue = read(parent / "comparison.json")
    strict = {c: r for c, r in old["items"].items() if c != MIXED}
    groups, rows = comparisons(formal, queue, cohort, old["items"], strict)
    book = forecasts(parent, rec)
    atomic_json(dest / "seller-coverage.json", book)
    atomic_json(dest / "formal.json", formal)
    atomic_json(dest / "r1-queue.json", queue)
    atomic_json(dest / "comparison.json", groups)
    atomic_json(dest / "safety.json", rows)
    tables(dest, groups, rows, book, cohort)
    safety = {r["code"]: r for r in rows}
    items = {}
    for c, item in strict.items():
        a = item["assessment"]
        s = safety.get(c)
        label = "基档不适用；不列边际序。"
        rank = None
        if s and s["base_rank"]:
            rank = s["base_rank"]["position"]
            floor = "—" if s["operating"] is None else f"{s['operating']:.2%}"
            label = f"证据层{a['evidence']}，分层后基档边际序{rank}，含专项经营下限{floor}；全矩阵覆盖{a['covered']}/36，无效格{a['invalid']}，非概率。"
        items[c] = dict(
            item,
            version=VERSION,
            model_version=item["version"],
            assessment=dict(a, all_covered=a["covered"] == a["valid"] == 36),
            eligible=True,
            r1_rank=item["research_rank"],
            research_rank=rank,
            safety_order=s,
            text="R2｜" + label + " 原测算：" + item["text"],
        )
    lo, hi = mixed["fcff_range"]
    items[MIXED] = dict(
        code=MIXED,
        version=VERSION,
        rank=entry["rank"],
        note_at=rec["note_at"],
        condition_only=True,
        eligible=False,
        research_rank=None,
        conditional=mixed,
        text=f"V2.7 R2 咸亨仅条件，V2.5原值保留不作已核。{GAP}。半年FCFF边界{lo:.2f}至{hi:.2f}元；"
        f"9月延用6月，基档条件端点{mixed['value_endpoints'][0]:.6f}/{mixed['value_endpoints'][1]:.6f}元，不进明确序。",
    )
    obs = dest / "observation.json"
    if not obs.exists():
        prior = read(parent / "observation.json")
        atomic_json(
            obs,
            dict(
                registered_at=now(),
                parent_observation=prior["registered_at"],
                source=str(dest / "manifest.json"),
                industry=prior["industry"],
                contract=prior["contract"],
                comparison={
                    k: {
                        tag: v[tag]
                        for tag in ("control", "research", "order", "budget")
                    }
                    for k, v in groups.items()
                },
                safety=rows,
                anchor_date=None,
                status="独立事前登记，待登记日后的实际成交收盘，未计算收益",
            ),
        )
    summary = dict(
        rec,
        coverage=dict(
            old["coverage"],
            historical=sum(r["historical"] for r in cohort),
            eligible=len(strict),
            conditional_only=sum(r["conditional_only"] for r in cohort),
            dual=sum(r["historical"] and r["bridge"] for r in cohort),
        ),
        strict_codes=list(strict),
        conditional=[MIXED],
        dcf=groups["strict_dcf"]["size"],
        hosts={MIXED: changed["host"], "counterexample": example["host"]},
        overlap={k: len(v["overlap"]) for k, v in groups.items()},
        observation=str(obs),
        actual_new=queue["actual_new"],
        published_at=now(),
    )
    a, b = book["before"], book["after"]
    text = (
        f"V2.7 R2｜450家原证伪序交集{summary['overlap']['pool']}/10受覆盖影响；"
        f"R1共同16/13家分别交{summary['overlap']['r1_study']}/{summary['overlap']['r1_dcf']}家。"
        f"咸亨条件另列；明确{len(strict)}家、基档DCF {summary['dcf']}。"
        f"原始触及{a['raw_issuers']}→{b['raw_issuers']}；有效预测{a['valid_issuers']}→{b['valid_issuers']}，分页未完。"
        f"实际新增{summary['actual_new']}；只读、未投递。"
    )
    atomic_json(dest / "published.json", dict(summary, text=text, items=items))
    return summary


def batch(dest, parent):
    parent = parent.resolve()
    dest = dest.resolve()
    if dest.is_relative_to(ROOT) or dest.is_relative_to(parent.parent):
        raise ValueError("须使用原研究与生产目录之外的新版本目录")
    with lock(dest, blocking=False):
        manifest = dest / "manifest.json"
        if manifest.exists() and read(manifest)["parent"] != str(parent):
            raise ValueError("不可跨母版重入")
        if (dest / "published.json").exists():
            return dict(
                reused=True, published_at=read(dest / "published.json")["published_at"]
            )
        old = read(parent / "published.json")
        rec = read(manifest) if manifest.exists() else prepare(dest, parent, old)
        cursor = dest / "cursor.json"
        if not cursor.exists():
            atomic_json(cursor, progress(parent.parent / "seller"))
        compute(dest / "delta", [MIXED, PROBE], extension=value_panel_model)
        return publish(dest, parent, old, rec)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("dest", type=Path)
    cli.add_argument("--parent", type=Path, required=True)
    print(json.dumps(batch(**vars(cli.parse_args())), ensure_ascii=False))
