"""单写汇总；源时钟不改，真实未分类余额与下一步一起给。"""

import sys
from collections import Counter
from decimal import Decimal as D
from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_v213 import table
from .value_v214_annex import compressed, excerpts
from .value_v214_projection import archived
from .value_range_report import csv_rows
from .value_v216_capital import FOCUS
from .value_v216_cases import (
    CASES,
    RECAST,
    OPEN,
    NEW_GROSS,
    DETAIL,
    reconcile,
    extra,
    recast,
)
from .value_v216_finance import difference
from .value_daily import ROOT


def count(rows):
    return dict(
        n=len(rows),
        layers=Counter(x["after"] for x in rows),
        rankable=sum(bool(x["rank_new"]) for x in rows),
        both=sum(x["both"] == "True" for x in rows),
        protected=sum(x["protected"] == "True" for x in rows),
    )


def analysis(c, r, a, proof):
    x = r["q"]
    gap = (a.get("remaining") or r["gap"]).replace(
        "；本批未配齐9月合并全文、行动及摊薄桥", ""
    )
    step = a.get("next") or r["previous_step"]
    if c in CASES:
        _, gap, step = CASES[c]
    if r["stage"] == "独立迁移":
        gap = "歌尔迁移独立保留" if c == "002241.SZ" else "旧三家迁移独立保留"
        step = "沿用三法及证伪条件，后续同口径年报及行动结算"
    if r["ap_closed"] == "True" and c not in CASES:
        gap = gap.replace("账龄/混合/未明款项，须两期采购与资本化合同", "")
        step = gap if a.get("remaining") else step
    if not x:
        return gap, "更正及季报全文、折旧与合并范围"
    if c in RECAST:
        gap = "两年分季重列已还原收入/归母，不连减异基；" + gap
        step = "追溯合并抵销分录；" + step
    if r["ap_closed"] != "True" and r["stage"] not in ("独立迁移", "旧试算只读"):
        parts = [d["ap"].get("explicit", d["ap"]["reasons"]) for d in proof["rows"][:2]]
        gap += "；两期应付期初→中期：" + str(parts[0]) + "→" + str(parts[1])
        step += "；采购、设备工程及混合款逐笔合同"
    if a.get("conflict"):
        gap = "一分亦不平：" + a["conflict"] + "；" + gap
        step = "原合并三表更正及科目勾稽；" + step
    return gap, step


def financial(root, f, b):
    qtr = {x["code"]: x for x in table(b / "quarter-final.csv")}
    archive = archived(b, "evidence")
    papers = read(root / "finance/registry.json")
    out = {}
    periods = []
    changes = []
    support = {}
    for c, r in papers.items():
        v = read(root / f"finance/results/{c}.json")
        lease_links = read(root / f"leases/results/{c}.json")
        q = r["q"]
        d = q["source"] if q else {}
        a = qtr.get(c, {})
        notes = extra(c, r, v, archive.get(c, {}))
        if c in NEW_GROSS or c in DETAIL:
            spans = NEW_GROSS[c][0] if c in NEW_GROSS else DETAIL[c]
            notes["lines"].update(
                excerpts(notes["sources"], ["H:" + s for s in spans.split()])
            )
        if c in RECAST:
            changes.extend(recast(c, q))
        if c == "601928.SH":
            notes["lines"].update(excerpts(notes["sources"], ["H:93:31-36"]))
        support[c] = dict(
            prior=r,
            latest=a,
            annex=notes,
            lease=lease_links,
            links=v,
            actions=archive.get(c, {}).get("actions"),
        )
        gap, step = analysis(c, r, a, v)
        part = []
        for raw in v["rows"]:
            row = dict(raw)
            tag = "Q" if row["day"] == "20260930" else "H"
            link = lease_links["links"][tag]
            row.update(link["rows"][row["day"]])
            if c in OPEN and row["day"] == "20251231":
                row.update(
                    note_cash=OPEN[c], cash_diff=difference(row["money_cap"], OPEN[c])
                )
            if c == "601928.SH" and tag == "H":
                row.update(
                    lease_unrecognized="49419750.12"
                    if row["day"] == "20260630"
                    else "61515423.72"
                )
            if tag == "H":
                row["lease_residual"] = reconcile(c, row)
            if c in RECAST or c == "601798.SH":
                row = {k: v for k, v in row.items() if not k.startswith("delta_")}
            part.append(dict(code=c, name=r["name"], doc=link["doc"], **row))
        periods.extend(part)
        rec = {
            k: r[k]
            for k in (
                "name",
                "code",
                "current",
                "origin",
                "protected",
                "stage",
                "models",
                "prior_shares",
                "ap_closed",
                "h1",
                "h1_seen",
            )
        }
        h = part[1]
        for x in part[:2]:
            if x["lease_residual"] is not None and D(x["lease_residual"]):
                gap += f"；{x['day']}租赁勾稽差{x['lease_residual']}元"
                step += "；核到期与租赁附注原列更正"
        rec.update(
            prior=r["quarter"],
            status="有季报" if q else "延期",
            gap=gap,
            next=step,
            doc=d.get("doc"),
            url=d.get("source"),
            ann=d.get("ann_date"),
            seen=d.get("first_seen_at"),
            received_at=lease_links["received_at"],
            cash_FY=part[0]["cash_diff"],
            cash_H1=h["cash_diff"],
            cash_Q3=part[2]["cash_diff"] if q else None,
            opening_changes=part[0]["compare_9m_opening"],
            lease_FY=part[0]["lease_residual"],
            lease_H1=h["lease_residual"],
            fixed_delta=h["fixed_delta"],
            rou_delta=h["rou_delta"],
            diluted=part[2]["diluted_eps"] if q else None,
            missing_H1=[
                k
                for k in (
                    "rou_net",
                    "use_right_asset_dep",
                    "fin_exp_int_exp",
                    "depr_fa_coga_dpba",
                    "amort_intang_assets",
                    "lt_amort_deferred_exp",
                )
                if h.get(k) is None
            ],
            **{
                k: a.get(k)
                for k in (
                    "conflict",
                    "verified",
                    "payment_scope",
                    "asof_paid",
                    "cash_leg",
                    "after_paid_only",
                )
            },
        )
        out[c] = rec
    csv_rows(f / "financial.csv", list(out.values()))
    csv_rows(f / "periods.csv", periods)
    csv_rows(f / "restated.csv", changes)
    compressed(f / "evidence.json.gz", support)
    return out, periods


def run(root):
    if root.resolve().is_relative_to(ROOT):
        raise ValueError("仅独立研究目录")
    data = root.parent
    f = root / "annex"
    b = data / "value-a0d6-r2/annex"
    co = table(data / "value-9101-r2/annex/cohort.csv")
    stage = read(root / "manifest.json")
    fin, periods = financial(root, f, b)
    after = {"450": count(co), "431": count([x for x in co if x["group"] == "new"])}
    for r in co:
        c = r["code"]
        r["parent_rank"] = r.pop("rank_new")
        r["rank_change"] = None
        if c in fin:
            r.update(
                reason=fin[c]["gap"],
                next=fin[c]["next"],
                period=fin[c]["status"],
                prior_model=fin[c]["stage"],
            )
    csv_rows(f / "cohort.csv", co)
    phase = {}
    for c, (tag, spans) in FOCUS.items():
        doc = read(
            data
            / f"value-v2/financial/user-reset-20260911T120928Z/v25/workpapers/{c}.json"
        )["document"]
        phase[c] = dict(
            tag=tag,
            source=doc,
            raw=excerpts({"H": doc}, ["H:" + s for s in spans.split()]),
        )
    atomic_json(f / "phase.json", phase)
    windows = table(f / "windows.csv")
    paths = table(f / "cycle.csv")
    joint = table(f / "joint.csv")
    exits = table(f / "exit.csv")
    receipts = {}
    for k in ["finance", "leases", "assets", "cycle", "joint"]:
        receipts[k] = {
            s: [read(p) for p in sorted((root / k / s).glob("*.json"))]
            for s in ("hosts", "runs", "errors")
        }
        receipts[k]["items"] = [
            {i: r[i] for i in ("code", "host", "computed_at", "seconds", "received_at")}
            for r in map(read, sorted((root / k / "results").glob("*.json")))
        ]
    atomic_json(f / "devices.json", receipts)
    available = [r for r in fin.values() if r["doc"]]
    stage.update(
        after=after,
        finance=dict(
            current=Counter(r["current"] for r in available),
            prior=Counter(r["prior"] for r in available),
            periods=len(periods),
            ap=sum(x["ap_closed"] == "True" for x in available),
            q3_conflict=sum(bool(x["conflict"]) for x in available),
            lease=Counter(
                "缺格"
                if x["lease_residual"] is None
                else "相等"
                if not D(x["lease_residual"])
                else "有差"
                for x in periods
                if x["day"] != "20260930"
            ),
            due=Counter(
                "缺格"
                if x["due_residual"] is None
                else "相等"
                if not D(x["due_residual"])
                else "有差"
                for x in periods
                if x["day"] != "20260930"
            ),
        ),
        capital=dict(
            issuers=len({x["code"] for x in windows}),
            groups=len({x["key"] for x in windows}),
            slots=Counter(x["status"] for x in windows),
            values=sum(bool(x.get("value")) for x in windows),
            scenarios=Counter(x["status"] for x in paths),
        ),
        exits=Counter(x["code"] for x in exits),
        joint=Counter(x["reverse"] for x in joint),
        end_gate=read(
            data / "value-v2/financial/user-reset-20260911T120928Z/v25/rate.json"
        ),
        compiled_at=now(),
    )
    atomic_json(f / "research.json", stage)
    print(stage)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    with lock(root, blocking=False):
        if not (root / "annex/research.json").exists():
            run(root)
