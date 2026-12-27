"""V2.14 R2：只计算已核同范围分部同比的差量。"""

import csv
import gzip
import json
from collections import Counter
from pathlib import Path
from shutil import copyfile

from .value_note_statements import BS, PL, CF, FIELDS
from .value_range_report import csv_rows
from .value_v213 import table
from .value_v214_windows import windows
from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_note_source import now
from .value_v214_annex import compressed, excerpts, extra_cash
from .value_v214_pricing import run_models

VERSION = "mt1.v2.14.1"
CONFIG = Path(__file__).parents[1] / "docs/value-v214-r2"


def yoy(spec):
    if "fixed" in spec:
        return None
    if "raw" in spec:
        return float(spec["raw"].removesuffix("%"))
    return (
        float(spec["current"].replace(",", "")) / float(spec["prior"].replace(",", ""))
        - 1
    ) * 100


def reprice(root, prior):
    dest = root / "model"
    with lock(dest, blocking=False):
        registry = {
            (doc, s["segment"]): s for doc, s in read(CONFIG / "segments.json").items()
        }
        jobs = []
        for file in sorted((prior / "model/inputs").glob("*.json")):
            key = file.stem
            target = dest / "inputs" / file.name
            if target.exists():
                jobs.append(key)
                continue
            src = root / "papers" / file.name
            job = read(file)
            facts = job["facts"]
            profile = facts["x"]["profile"]
            if src.exists():
                rate = read(src)["segment_review"]["yoy_pct"]
            else:
                paper = read(Path(job["source"]))
                h = read(Path(paper["source"]))["document"]
                doc = str(h["doc"])
                spec = registry[doc, profile["segment"]]
                rate = yoy(spec)
                evidence = dict(
                    spec,
                    source=h,
                    reviewed_at=now(),
                    scope="合并 2026H1/2025H1 分部收入，人民币元；非销量",
                    excerpts=excerpts(
                        {doc: h}, [doc + ":" + span for span in spec["lines"]]
                    ),
                    yoy_pct=rate,
                )
                paper.update(
                    version=VERSION, segment_review=evidence, prior=job["source"]
                )
                if rate is not None:
                    paper["driver"]["yoy_pct"] = rate
                atomic_json(src, paper)
            if rate is None or profile.get("yoy_pct") == rate:
                continue
            profile["yoy_pct"] = rate
            # 分部只影响经营及其衍生格，PE 双锚与资本样本沿用。
            facts.update(
                model_version=VERSION,
                relative=read(prior / "model/results" / file.name)["relative"],
            )
            job.update(at=now(), prior=str(file), source=str(src))
            atomic_json(target, job)
            jobs.append(key)
        run_models(dest, jobs)


def manual_quarter(summary, path):
    """手工登记的扫描表。原空格不进入数值，别名和期别与机读季报相同。"""
    aliases = {
        "固定资产": "fixed",
        "在建工程": "construction",
        "无形资产": "intangibles",
        "所有者权益合计": "equity",
        "长期应付款": "long_payable",
        "其他非流动资产": "other_assets",
    }
    headers = {
        BS: [[5, 0, "1、合并资产负债表 单位：元 项目 期末余额 期初余额"]],
        PL: [[7, 0, "2、合并年初到报告期末利润表 单位：元 项目 本期发生额 上期发生额"]],
        CF: [
            [
                9,
                0,
                "3、合并年初到报告期末现金流量表 单位：元 项目 本期发生额 上期发生额",
            ]
        ],
    }
    q = dict(
        headers=headers,
        source=summary["source"],
        observed_at=now(),
        summary=summary,
        scope="11页扫描PDF；p5–10人工双列。行号按本页本表网格，列头为0，含分类、空项与跨页续行；未追溯。EPS元/股，其余人民币元。",
        cells={},
        prior={},
    )
    with path.open() as f:
        for row in csv.DictReader(f, delimiter="|"):
            name = row["row"]
            t = {"BS": BS, "PL": PL, "CF": CF}[row["table"]]
            key = FIELDS[t].get(name, aliases.get(name, name))
            periods = (
                ("20260930", "20251231")
                if t == BS
                else ("20260101-20260930", "20250101-20250930")
            )
            for dest, col, date in zip(
                ("cells", "prior"), ("current", "prior"), periods
            ):
                raw = row[col]
                q[dest][key] = dict(
                    page=int(row["page"]),
                    lines=[int(row["line"])],
                    table=t,
                    row=name,
                    column=date,
                    unit="元/股" if key.endswith("_eps") else "元",
                    raw=raw,
                    value=float(raw.replace(",", "")) if raw else None,
                    evidence=" | ".join([name, row["current"], row["prior"]]),
                )
    return q


def scan_update(lines, audit):
    for row in lines:
        if row["quarter"] != "仅扫描摘要":
            continue
        item = audit[row["code"]]
        path = CONFIG / (item["q3"]["source"]["doc"] + ".psv")
        q = item["q3"] = manual_quarter(item["q3"], path)
        cells = q["cells"]
        row.update(
            quarter="合并表",
            checked=q["observed_at"],
            gap="两期应付仍含未分性款项，需采购与资本化合同；期后行动、摊薄及受限资金桥未齐",
            evidence=f"11页扫描原件{path.stem} p5–10合并双列，九月累计购建{cells['c_pay_acq_const_fiolta']['raw']}元、期末现等{cells['c_cash_equ_end_period']['raw']}元；长期应付款空栏。",
        )
        for key in row:
            if key.startswith("q3_"):
                row[key] = cells[key[3:]]["value"]
        for key in (
            "c_pay_acq_const_fiolta",
            "n_cashflow_act",
            "revenue",
            "n_income_attr_p",
        ):
            row["q3_" + key] = cells[key]["value"]
        row.update(
            q3_source=q["source"]["source"], q3_first_seen=q["source"]["first_seen_at"]
        )


def delta(prior, series, models, papers):
    old = {
        (r["key"], r["period"], r["method"], r["stress"]): r
        for r in table(prior / "windows.csv")
    }
    for r in series:
        key = r["key"]
        if key not in models:
            continue
        before = old[key, r["period"], r["method"], r["stress"]]
        driver = models[key]["driver"]
        evidence = papers[key]["segment_review"]
        yield dict(
            key=key,
            period=r["period"],
            method=r["method"],
            stress=r["stress"],
            segment=evidence["segment"],
            yoy_pct=evidence["yoy_pct"],
            tilt=driver["tilt"],
            mix=driver["rows"][0]["mix_effect"],
            mode=evidence.get("fixed", "收入结构修订"),
            old=before["value"],
            new=r["value"],
            old_state=before["state"],
            state=r["state"],
            reason=r["reason"],
            old_margin=before["margin"],
            margin=r["margin"],
            check=r["check"],
        )


def write_cohort(src, dest, lines):
    revised = {r["code"]: r["gap"] for r in lines if r.get("q3_source")}
    union = table(src / "cohort.csv")
    for r in union:
        if r["code"] in revised:
            r["reason"] = revised[r["code"]]
    csv_rows(dest / "cohort.csv", union)


def assemble(root, prior):
    src = prior / "annex"
    dest = root / "annex"
    with lock(dest, blocking=False):
        if (dest / "summary.json").exists():
            return
        summary = read(src / "summary.json")
        parent = Path(summary["parent"]).parents[2]
        cohort = {r["code"]: r for r in table(parent / "annex/cohort.csv")}
        changed = sorted((root / "model/results").glob("*.json"))
        series, patterns, groups, models, grid = windows(
            prior, parent, cohort, replacements=changed
        )
        papers = {k: read(root / "papers" / (k + ".json")) for k in models}
        lines = table(src / "finance.csv")
        with gzip.open(src / "audit.json.gz") as f:
            audit = json.load(f)
        scan_update(lines, audit)
        for r in lines:
            if r["models"]:
                sample = papers[r["models"].split(";")[0]]["segment_review"]
                r.update(
                    segment=sample["segment"],
                    yoy_pct=sample["yoy_pct"],
                    mix_basis=sample.get("fixed", sample.get("column")),
                    mix_seen=sample["reviewed_at"],
                )
                audit[r["code"]]["segment_review"] = sample
        keys = [p.stem for p in changed]
        cash = [r for r in table(src / "cash.csv") if r["key"] not in keys]
        cash.extend(extra_cash(audit, {k: models[k] for k in keys}))
        work = [
            dict(
                key=k,
                **{
                    field: models[k][field]
                    for field in (
                        "host",
                        "computed_at",
                        "seconds",
                        "received_at",
                        "version",
                    )
                },
            )
            for k in keys
        ]
        for name, rows in (
            ("windows", series),
            ("patterns", patterns),
            ("portfolios", groups),
            ("grid-increment", grid),
            ("cash", cash),
            ("finance", lines),
            ("work", work),
            ("delta", list(delta(src, series, models, papers))),
        ):
            csv_rows(dest / (name + ".csv"), rows)
        for name, obj in (("audit", audit), ("models", models), ("papers", papers)):
            compressed(dest / (name + ".json.gz"), obj)
        write_cohort(src, dest, lines)
        for name in ("asset-cross.csv", "lots-evidence.json.gz", "documents.json"):
            copyfile(src / name, dest / name)
        summary.update(
            version=VERSION,
            reviewed_at=now(),
            prior=str(prior / "final-continuation/published.json"),
            supplement=str(prior / "supplement/review.json"),
            requests=0,
            quarter=Counter(r["quarter"] for r in lines),
            changed=keys,
            reused=sorted(set(models) - set(keys)),
            new_grid=dict(
                n=len(grid),
                revised=sum(r["key"] in keys for r in grid),
                valid=sum(r["value"] is not None for r in grid),
                nonpositive=sum(
                    r["value"] is not None and r["value"] <= 0 for r in grid
                ),
                covers=sum(r["covers"] is True for r in grid),
            ),
        )
        atomic_json(dest / "summary.json", summary)


if __name__ == "__main__":
    import sys

    root, prior = map(Path, sys.argv[1:])
    if any(root.resolve().is_relative_to(x.resolve()) for x in (ROOT, prior)):
        raise ValueError("使用独立研究目录")
    reprice(root, prior)
    assemble(root, prior)
