"""单写汇总。原始页、公司分片、风险和估值均读各自登记项。"""

from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_daily import ROOT
from .value_note_source import now
from .value_panel_model import margins
from .value_range_report import csv_rows
from .value_v213 import table
from .value_v214_assets import assets
from .value_v214_notes import VERSION
from .value_v214_pricing import quarter
from .value_v214_windows import windows

CONFIG = Path(__file__).parents[1] / "docs/value-v214"


def compressed(path, value):
    with gzip.open(path, "wt") as out:
        json.dump(value, out, ensure_ascii=False, allow_nan=False)


def excerpts(sources, lines):
    result = {}
    for spec in lines:
        key, page, span = spec.split(":")
        low, high = map(int, span.split("-"))
        result[spec] = (
            Path(sources[key]["text"])
            .read_text()
            .split("\f")[int(page) - 1]
            .splitlines()[low - 1 : high]
        )
    return result


def collect_evidence(root, intake, models):
    raw = root / "raw"
    config = read(CONFIG / "supplements.json")
    sources = {p.stem: read(p) for p in sorted((raw / "documents").glob("*.json"))}
    quarters = {}
    added = defaultdict(list)
    manual = {}
    audit = {}
    lines = []
    by = defaultdict(list)
    for key in models:
        p = read(root / "papers" / (key + ".json"))
        quarters[p["code"]] = p["q3"]
        by[p["code"]].append(key)
    for k, doc in sources.items():
        c = doc["code"]
        added[c].append(k)
        if doc["title"].endswith("三季度报告") and c not in quarters:
            path = root / "quarters" / (c + ".json")
            if not path.exists():
                atomic_json(path, quarter(doc))
            quarters[c] = read(path)
    for k, scan in config["scans"].items():
        d = read(raw / scan["index"])[k]
        sources[k] = dict(
            d, **read(raw / "pdf" / (k + ".seen")), pdf=str(raw / "pdf" / (k + ".pdf"))
        )
        added[d["code"]].append(k)
        manual[d["code"]] = dict(scan, source=sources[k])
    for r in table(intake / "finance-112.csv"):
        c = r["code"]
        h = read(Path(r["prior_paper"]))
        note = read(root / "notes/results" / (c + ".json"))
        doc = note["document"]
        sources[doc["doc"]] = doc
        q = quarters.get(c)
        new = next(
            (config["reviews"][k] for k in added[c] if k in config["reviews"]), {}
        )
        facts = (
            {
                "lines": excerpts(sources, new["lines"]),
                **{k: v for k, v in new.items() if k != "lines"},
            }
            if new
            else {}
        )
        conditions = [
            read(root / "papers" / (key + ".json"))["driver"]["fail"] for key in by[c]
        ]
        stage = "仅补证"
        if by[c]:
            stage = "独立迁移" if r["group"] != "new" else "新增条件试算"
        elif (
            r["current"] == "双齐"
            and r["long_window_cache"]
            and "extension" in Path(r["long_window_cache"]).parts
        ):
            stage = "旧试算只读"
        elif r["protected"] == "True":
            stage = "保护"
        cols = {}
        for year, data in note["periods"].items():
            cols["ap_" + year] = data.get("total")
            cols["residual_" + year] = data.get("residual")
            cols["nature_" + year] = data.get("explicit")
            cols["why_" + year] = "；".join(data["reasons"])
        if q:
            for name in (
                "capital",
                "basic_eps",
                "diluted_eps",
                "c_cash_equ_end_period",
                "money_cap",
                "minority_int",
                "non_cur_liab_due_1y",
                "long_payable",
                "lease_liab",
                "lt_eqt_invest",
                "oth_eq_invest",
            ):
                cols["q3_" + name] = q["cells"].get(name, {}).get("value")
        kind = "合并表" if q else "仅扫描摘要" if c in manual else "本轮未增季报"
        line = dict(
            r,
            stage=stage,
            models=";".join(by[c]),
            ap_closed=note["classified"],
            quarter=kind,
            added=";".join(added[c]),
            h1=doc["source"],
            h1_seen=doc["first_seen_at"],
            checked=note["received_at"],
            evidence=new.get("note"),
            condition=conditions[0] if conditions else None,
            **cols,
        )
        lines.append(line)
        audit[c] = dict(
            old=h["source"]["evidence"],
            supplement=facts,
            notes=note,
            q3=quarters.get(c) or manual.get(c),
            seller={
                y: {k: v for k, v in a.items() if k != "records"}
                for y, a in h["forecasts"].items()
            },
        )
    return lines, audit, sources


def extra_cash(audit, models):
    rows = []
    for k, m in models.items():
        proof = audit[m["issuer"]]["supplement"]
        if "restricted_if_unavailable" not in proof:
            continue
        # 从真实桥余额重建，不把归还专户当还债，也不冲抵拟使用额。
        amount = proof["restricted_if_unavailable"]
        for period, window in m["windows"].items():
            for method, case in window.items():
                b = case["sides"]["基"]["paths"][0]
                for test, z in case["tests"].items():
                    if "ev" not in z:
                        continue
                    equity = z["equity"] - amount
                    rows.append(
                        dict(
                            key=k,
                            period=period,
                            method=method,
                            stress=test,
                            restricted=amount,
                            ev=z["ev"],
                            old_equity=z["equity"],
                            equity=equity,
                            shares=b["shares"],
                            **margins(m["price"], equity / b["shares"]),
                        )
                    )
    return rows


def ledger(root):
    probes = []
    jobs = []
    for stage in ("notes", "cache", "model"):
        for f in sorted((root / stage / "hosts").glob("*.json")):
            for role, h in read(f).items():
                probes.append(dict(stage=stage, at=f.stem, role=role, **h))
        for f in sorted((root / stage / "results").glob("*.json")):
            job = read(f)
            jobs.append(
                dict(
                    key=f.stem,
                    stage=stage,
                    path=str(f),
                    **{
                        k: job[k]
                        for k in (
                            "host",
                            "computed_at",
                            "seconds",
                            "received_at",
                            "version",
                        )
                    },
                )
            )
    req = [
        json.loads(line)
        for line in (root / "raw/requests.jsonl").read_text().splitlines()
    ]
    return (
        jobs,
        req,
        dict(
            probes=probes,
            runs=[read(p) for p in sorted((root / "raw/runs").glob("*.json"))],
            errors=[
                dict(file=str(f), codes=read(f)["codes"])
                for f in root.glob("*/errors/*.json")
            ],
            hosts={
                k: Counter(r["host"] for r in jobs if r["stage"] == k)
                for k in ("notes", "cache", "model")
            },
            requests=len(req),
            http=Counter(r["http"] for r in req),
            bytes=sum(r["size"] for r in req),
            seconds=sum(r["elapsed"] for r in req),
        ),
    )


def build(root, parent, intake):
    if any(root.resolve().is_relative_to(x.resolve()) for x in (ROOT, parent, intake)):
        raise ValueError("须用独立研究目录")
    dest = root / "annex"
    with lock(dest, blocking=False):
        if (dest / "summary.json").exists():
            return read(dest / "summary.json")
        prior = read(parent / "forward/reader/published.json")
        cohort = {r["code"]: r for r in table(parent / "annex/cohort.csv")}
        series, patterns, groups, models, grid = windows(root, parent, cohort)
        lines, audit, docs = collect_evidence(root, intake, models)
        by = {r["code"]: r for r in lines}
        union = [
            dict(
                code=c,
                name=r["name"],
                group=r["group"],
                protected=r["protected"],
                both=r["both"],
                old=r["layer"],
                after=r["layer"],
                rank_old=r["rank"],
                rank_new=r["rank"],
                rank_change=0 if r["rank"] else None,
                stage=by[c]["stage"] if c in by else "沿用",
                reason=r["reason"],
                next=r["next"],
            )
            for c, r in cohort.items()
        ]
        items, cross = assets(root, parent, CONFIG / "lots.json")
        jobs, req, run = ledger(root)
        extra = extra_cash(audit, models)
        for name, rows in (
            ("cohort", union),
            ("finance", lines),
            ("windows", series),
            ("patterns", patterns),
            ("portfolios", groups),
            ("asset-cross", cross),
            ("grid-increment", grid),
            ("cash", extra),
            ("work", jobs),
            ("requests", req),
        ):
            csv_rows(dest / (name + ".csv"), rows)
        for name, obj in (
            ("audit", audit),
            ("lots-evidence", items),
            ("models", models),
            ("papers", {k: read(root / "papers" / (k + ".json")) for k in models}),
        ):
            compressed(dest / (name + ".json.gz"), obj)
        atomic_json(dest / "documents.json", docs)
        atomic_json(dest / "ledger.json", run)
        summary = dict(
            version=VERSION,
            reviewed_at=now(),
            parent=str(parent / "forward/reader/published.json"),
            prior_at=prior["published_at"],
            before=prior["summary"]["after"],
            after=prior["summary"]["after"],
            new_comparable=[],
            recovered=[],
            protected=[r["code"] for r in union if r["protected"] == "True"],
            current=Counter(r["current"] for r in lines),
            status=Counter(r["stage"] for r in lines),
            ap=sum(r["ap_closed"] for r in lines),
            quarter=Counter(r["quarter"] for r in lines),
            prior_grid=prior["summary"]["grid"],
            new_grid=dict(
                n=len(grid),
                valid=sum(r["value"] is not None for r in grid),
                nonpositive=sum(
                    r["value"] is not None and r["value"] <= 0 for r in grid
                ),
                covers=sum(r["covers"] is True for r in grid),
            ),
            lot_rows=Counter(r["origin"] for r in cross),
            external_delivery=False,
        )
        atomic_json(dest / "summary.json", summary)
        return summary


if __name__ == "__main__":
    import sys

    print(build(*map(Path, sys.argv[1:])))
