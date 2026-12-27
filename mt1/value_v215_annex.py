"""从原版索引和已收割的增量组装对照表。不回调任何估值引擎。"""

import gzip
import json
from collections import Counter
from pathlib import Path
from .data import atomic_json
from .research_work import read
from .value_note_source import now
from .value_range_report import csv_rows
from .value_v213 import table
from .value_v214_annex import compressed
from .value_v215_market import VERSION
from .value_v215_capital import origin
from .value_v215_statements import KEYS, statements


def children(path):
    return [read(p) for p in sorted(path.glob("*.json"))]


def record(root, intake, folder):
    directory = intake / "q3"
    work = []
    hosts = {}
    logs = {}
    for d in (
        "market/risk",
        "peers/risk",
        "quarter",
        "peer-statements",
        "issuers",
        "cost",
        "relever",
        "exit",
    ):
        hosts[d] = children(root / d / "hosts")
        for z in children(root / d / "results"):
            work.append(
                dict(
                    stage=d,
                    **{
                        k: z[k]
                        for k in (
                            "code",
                            "host",
                            "seconds",
                            "computed_at",
                            "received_at",
                            "version",
                        )
                    },
                )
            )
    for k in ("market", "peers"):
        logs[k] = children(root / k / "requests")
    logs["q3"] = [
        json.loads(line)
        for line in (directory / "requests.jsonl").read_text().splitlines()
    ]
    logs["runs"] = children(directory / "runs")
    logs["scans"] = children(root / "scans")
    csv_rows(folder / "work.csv", work)
    compressed(
        folder / "intake.json.gz",
        dict(
            hosts=hosts,
            log=logs,
            manifest=read(intake / "intake.json"),
            extra=read(root / "extra.json"),
            base=read(intake / "plan-q3.json"),
            peers=read(root / "peer-plan.json"),
            journal=(root / "first.journal").read_text(),
        ),
    )
    return dict(
        tasks=Counter(z["stage"] for z in work),
        hosts=Counter(z["host"] for z in work),
        requests={k: len(logs[k]) for k in ("market", "peers", "q3")},
        runs=logs["runs"],
    )


def risk_rows(row, p, cache):
    risk = read(p)
    code = row["code"]
    for period, w in risk["windows"].items():
        old = cache.get((code, period), {})
        yield dict(
            code=code,
            name=row["name"],
            listed=risk["listed"],
            period=period,
            source=str(p),
            first=w["first"],
            last=w["last"],
            start=w["start"],
            end=w["end"],
            status=status(w),
            days=w["daily"]["n"],
            weeks=w["weekly"]["n"],
            expected=w["required"],
            expected_weeks=w["weeks"],
            beta=w["daily"].get("beta"),
            se=w["daily"].get("hc1"),
            week_beta=w["weekly"].get("beta"),
            week_se=w["weekly"].get("hc1"),
            raw=w.get("raw", {}).get("beta"),
            ex_event=w.get("event_free", {}).get("beta"),
            events=w["events"],
            suspended=old.get("suspended"),
            missing=";".join(d for d in risk["missing"] if d >= w["start"]),
            zero=";".join(d for d in risk["zero"] if d >= w["start"]),
            basis="个股复权/沪深300价格；分红不对称",
        )


def status(w):
    if w["short_listing"]:
        return "上市不足"
    return "同日有缺" if w["daily"]["n"] != w["required"] else "完整"


def details(case, base, stress, t):
    a = case.get("attribution", {}) if stress == "基档" else {}
    value = t.get("value")
    rev = t.get("reverse", {})
    vals = {
        k: t.get(k)
        for k in (
            "wacc",
            "g",
            "spread",
            "roic",
            "retained",
            "explicit",
            "terminal_pv",
            "terminal_weight",
            "ev",
            "equity",
            "value",
            "covers",
            "safety",
            "upside",
            "driver",
            "loss",
            "days",
        )
    }
    return dict(
        **base,
        stress=stress,
        **vals,
        result=t.get("reason")
        or case.get("reason")
        or (
            "非正"
            if value is not None and value <= 0
            else "正值"
            if value is not None
            else "引用"
            if "alias" in case
            else "缺样本"
        ),
        reverse=rev.get("status"),
        margin=rev.get("margin"),
        check=rev.get("check"),
        residual=rev.get("residual"),
        previous=a.get("old"),
        pure=a.get("pure", {}).get("value"),
        discount=a.get("discount"),
        reinvest=a.get("reinvest"),
    )


def capital(root, intake, folder, m):
    v = Path(m["prior_r1"]).parent / "value-eb76/v213"
    cache = {(r["code"], r["period"]): r for r in table(v / "annex/risk.csv")}
    with gzip.open(Path(m["prior_r2"]) / "papers.json.gz") as fp:
        papers = json.load(fp)
    rows = []
    windows = []
    refs = {}
    old = read(v.parents[1] / "value-ca71/study/published.json")["recheck"]["items"]
    proven = {}
    securities = {}
    portfolio = []
    sectors = read(root / "peers/plan.json")["peers"]
    risks = []
    for row in table(intake / "capital-22.csv"):
        c = row["code"]
        for key in row["keys"].split(";"):
            inp, source, p = origin(row, key, root, m)
            job = read(inp)["facts"]
            x = job["x"]
            prev = read(source)
            short = "缓存短段" in prev["windows"]
            extra = root / "cost/results" / (key + ".json")
            changes = read(extra)["windows"] if extra.exists() else {}
            peer = read(root / "relever/results" / (key + ".json"))
            risk = read(p)
            if c not in securities:
                risks.extend(risk_rows(row, p, cache))
                arg = read(p.parent.parent / "inputs" / p.name)
                securities[c] = dict(
                    result=risk,
                    sources=arg["sources"],
                    input=str(p.parent.parent / "inputs" / p.name),
                )
            name = row["name"]
            layer = row["layer"]
            paper = papers.get(key, {})
            if not paper:
                workpaper = Path(old[c]["workpaper"])
                paper = read(workpaper)
                if "q3" not in paper:
                    paper["q3"] = next(
                        read(root / d / "results" / (c + ".json"))
                        for d in ("issuers", "peer-statements")
                        if (root / d / "results" / (c + ".json")).exists()
                    )
                field_source = str(workpaper)
            else:
                field_source = str(Path(m["prior_r2"]) / "papers.json.gz")
            q = paper["q3"]
            proven[c] = dict(
                source=q.get("source") or paper.get("sources"),
                headers=q["headers"],
                cells=q["cells"],
                prior=q["prior"],
                workpaper=field_source,
            )

            refs[key] = dict(
                source=str(source),
                input=str(inp),
                recorded=prev["computed_at"],
                actions=paper.get("action"),
                bridge=paper.get("bridge"),
                profiles=x["profile"],
                assumptions=prev["assumptions"],
                relative=prev["relative"],
                statements=q.get("source"),
                specific=prev["specific"],
                segment=paper.get("segment_review"),
            )
            base = dict(code=c, name=name, key=key, layer=layer, price=x["price"])
            portfolio.append(
                dict(
                    **base,
                    industry=sectors[c]["industry"],
                    **{
                        k: x[k]
                        for k in (
                            "shares",
                            "market_equity",
                            "basic",
                            "diluted",
                            "money",
                            "cash",
                            "debt",
                            "nci",
                            "interest",
                            "nonop",
                            "gross_wc",
                        )
                    },
                    tax=prev["assumptions"]["tax"],
                    project=x["project_h1"],
                    rates=x["rates"],
                    exclusion=x["money"] - x["cash"],
                    payments=x["profile"].get("payments"),
                    fail=x["profile"].get("fail") or row["prior_gap"],
                    next=row["evidence_next"],
                    prior=str(source),
                    fields=field_source,
                    **{
                        "q3_" + k: q["cells"][k]["value"]
                        for k in KEYS
                        if k in q.get("cells", {})
                    },
                )
            )
            for period, w in risk["windows"].items():
                tag = "上市以来" if short and w["short_listing"] else period
                for method in ("全窗", "周频"):
                    raw = changes if short else prev["windows"]
                    if w["short_listing"] and short and period == "5Y":
                        continue
                    point = raw[tag][method]
                    t = point["tests"]
                    path = point["sides"]["基"].get("paths", [])
                    fit = w["daily" if method == "全窗" else "weekly"]
                    hdr = dict(
                        **base,
                        period=tag,
                        method=method,
                        sample=status(w),
                        n=fit["n"],
                        origin=str(extra if short else source),
                    )
                    windows.append(
                        dict(
                            hdr,
                            **point["capital"],
                            **{k: z.get("value") for k, z in t.items()},
                            reason=t["基档"].get("reason"),
                            paths=path,
                        )
                    )
                    cases = {method: point}
                    if not short and method == "全窗":
                        for k in ("无盾", "仅AAA"):
                            if k in raw[tag]:
                                cases[k] = raw[tag][k]
                    cases.update(
                        {
                            k: z
                            for k, z in changes.get(tag, {}).items()
                            if k.startswith(method + "·")
                        }
                    )
                    cases.update(
                        {
                            k: z
                            for k, z in peer["windows"].get(tag, {}).items()
                            if k.startswith(method + "·")
                        }
                    )
                    for scenario, case in cases.items():
                        cap = case.get("capital", {})
                        r = dict(
                            hdr,
                            scenario=scenario,
                            alias=case.get("alias"),
                            scenario_n=cap.get("n", case.get("n")),
                            beta=cap.get("beta"),
                            kd=cap.get("kd"),
                            shield=cap.get("shield"),
                            rate=cap.get("wacc"),
                        )
                        if "·" in scenario:
                            r.update(
                                origin=str(root / "relever/results" / (key + ".json"))
                                if "再杠杆" in scenario
                                else str(extra)
                            )
                        for stress, z in case.get("tests", {"基档": {}}).items():
                            rows.append(details(case, r, stress, z))
    csv_rows(folder / "capital.csv", portfolio)
    csv_rows(folder / "risk.csv", risks)
    csv_rows(folder / "windows.csv", windows)
    csv_rows(folder / "stress.csv", rows)
    compressed(
        folder / "refs.json.gz", dict(keys=refs, stocks=securities, statements=proven)
    )
    compressed(
        folder / "peers.json.gz",
        dict(
            plan=read(root / "peers/plan.json"),
            registry=read(root / "peer-statements/registry.json"),
            members=read(root / "relever/evidence.json"),
            samples={
                z["facts"]["code"]: {
                    p: {k: t["fit"] for k, t in r.items()}
                    for p, r in z["facts"]["tasks"].items()
                }
                for z in children(root / "relever/inputs")
            },
        ),
    )
    compressed(
        folder / "increment.json.gz",
        dict(
            cost=children(root / "cost/results"),
            relever=children(root / "relever/results"),
        ),
    )
    return dict(
        issuers=len(securities),
        keys=len(refs),
        samples=Counter(r["sample"] for r in windows),
        peer=Counter(
            r["result"]
            for r in rows
            if "再杠杆" in r["scenario"] and r["stress"] == "基档"
        ),
    )


def assemble(root, intake):
    folder = root / "annex"
    folder.mkdir(exist_ok=True)
    m = read(intake / "intake.json")
    q = statements(root, intake, folder)
    holdings = capital(root, intake, folder, m)
    exits = [r for z in children(root / "exit/results") for r in z["rows"]]
    csv_rows(folder / "exit.csv", exits)
    compressed(folder / "proof.json.gz", read(root / "exit/proof.json"))
    logs = record(root, intake, folder)
    summary = dict(
        version=VERSION,
        parent=m["parent"],
        parent_at=m["parent_at"],
        before=m["parent_counts"],
        after=m["parent_counts"],
        new_comparable=[],
        recovered=[],
        external_delivery=False,
        quarter=q,
        capital=holdings,
        exits=len(exits),
        references=sum(bool(z["reference"]) for z in exits),
        **logs,
        reviewed_at=now(),
    )
    atomic_json(folder / "summary.json", summary)
    print(holdings, logs["tasks"], logs["hosts"], logs["requests"])


if __name__ == "__main__":
    import sys

    assemble(*map(Path, sys.argv[1:]))
