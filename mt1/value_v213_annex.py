"""独立交付附表。只读计算结果，含发布后追加的停牌证据，不回写读本。"""

import gzip
import json
from collections import Counter
from pathlib import Path

from .research_work import read, lock
from .value_note_source import now
from .value_range_report import csv_rows, originals
from .value_v213 import table
from .value_v213_market import VERSION
from .value_v213_report import risk_table


def cases(root, cohort):
    for d in (root, root / "extension"):
        for path in sorted((d / "model/results").glob("*.json")):
            model = read(path)
            c = model["issuer"]
            prior = cohort[c]
            rel = model["relative"]
            for window, curves in model["windows"].items():
                for method in ("全窗", "周频"):
                    x = curves[method]
                    t = x.get("tests", {})
                    base = t.get("基档", {})
                    a = x.get("attribution", {})
                    ke = x["capital"]
                    yield dict(
                        code=c,
                        name=prior["name"],
                        layer=prior["layer"],
                        key=model["code"],
                        period=window,
                        method=method,
                        n=ke["n"],
                        beta=ke.get("beta"),
                        ke=ke.get("ke"),
                        kd=ke.get("kd"),
                        debt_weight=ke.get("debt_weight"),
                        tax=ke.get("shield"),
                        wacc=ke.get("wacc"),
                        g=base.get("g"),
                        tv=base.get("terminal_weight"),
                        price=model["price"],
                        prior=base.get("previous"),
                        pure=a.get("pure", {}).get("value"),
                        discount=a.get("discount"),
                        linked=a.get("reinvest"),
                        revised_inputs=a.get("evidence"),
                        **{
                            k: t.get(k, {}).get("value")
                            for k in (
                                "基档",
                                "单压",
                                "联合",
                                "回报联动",
                                "专项",
                                "专项联合",
                            )
                        },
                        safety=base.get("safety"),
                        flip=base.get("flip"),
                        reason=base.get("reason") or ke.get("reason"),
                        reverse=base.get("reverse", {}).get("margin"),
                        peer=rel.get("peer", {}).get("value"),
                        history=rel.get("history", {}).get("value"),
                        basis=rel["basis"],
                        gaps=rel["gaps"],
                        source=str(path),
                    )


def sources(root):
    for path in sorted((root / "papers").glob("*.json")):
        record = read(path)
        for doc in record["documents"].values():
            if "半年度报告" in doc["title"]:
                cells, period = record["cells"], "20260630"
            elif "三季度报告" in doc["title"]:
                cells, period = record["q3"]["cells"], "20260930"
            else:
                continue
            for r in originals(doc, cells, period):
                # 跨行及勾稽项在旧读本中只有人工说明，补原表行标。
                if doc["doc"] == "1225489506" and r["page"] == 87:
                    line = {
                        "ap_total": "11",
                        "ap_operating": "10",
                        "ap_project": "9–11（未单列）",
                    }.get(r["field"].removeprefix("opening."))
                    if line:
                        r["line"] = line
                if doc["doc"] == "1225516247" and r["page"] == 55:
                    line = {
                        "excluded_cash.银行承兑汇票保证金": 51,
                        "excluded_cash.保函保证金": 52,
                        "excluded_total": 53,
                    }.get(r["field"])
                    if line:
                        r["line"] = line
                yield dict(code=record["code"], used=record["at"], **r)


def export(root, out):
    plan = read(root / "plan.json")
    with lock(out, blocking=False):

        def dump(name, x):
            (out / name).write_text(
                json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            )

        cohort = {r["code"]: r for r in table(root / "cohort.csv")}
        rows = risk_table(root)
        for r in rows:
            if r["role"] != "原样":
                continue
            c = r["code"]
            path = Path(plan["s"]) / "beta/results" / f"{c}.json"
            old = read(path)
            r.update(
                old_n=old["full"]["n"],
                old_beta=old["full"].get("beta"),
                old_week=old["weekly"].get("beta"),
                old_sen=old["sen"],
                old_source=str(path),
            )
        csv_rows(out / "risk.csv", rows)
        csv_rows(out / "profiles.csv", list(cases(root, cohort)))
        csv_rows(out / "fields.csv", list(sources(root)))
        for name in ("grid", "stress", "assets", "cohort"):
            data = (root / (name + ".csv")).read_bytes().replace(b"\r\n", b"\n")
            if name in ("grid", "stress"):
                (out / (name + ".csv.gz")).write_bytes(gzip.compress(data, mtime=0))
            else:
                (out / (name + ".csv")).write_bytes(data)
        for name in ("receipt.json", "comparison.json", "verification.json"):
            dump(name, read(root / name))
        for name in ("intake.json", "references.json"):
            dump(name, read(Path(plan["intake"]) / name))
        details = {}
        for path in (root / "papers").glob("*.json"):
            r = read(path)
            details[path.stem] = {
                k: r[k]
                for k in (
                    "at",
                    "history",
                    "details",
                    "assets",
                    "parent",
                    "asset_test",
                    "unit",
                )
            }
            details[path.stem]["locations"] = {
                doc: list(meta["lines"]) for doc, meta in r["documents"].items()
            }
        dump("focus.json", details)
        clocks = []
        work = []
        for d in (root, root / "extension"):
            for path in (d / "requests").glob("*.json"):
                q = read(path)
                clocks.append(
                    dict(
                        stage=d.name,
                        **q["params"],
                        **{
                            k: q.get(k)
                            for k in (
                                "api",
                                "endpoint",
                                "at",
                                "end",
                                "rc",
                                "rows",
                                "bytes",
                                "error",
                                "gap",
                            )
                        },
                    )
                )
            for phase in ("risk", "model"):
                for path in (d / phase / "results").glob("*.json"):
                    z = read(path)
                    work.append(
                        dict(
                            stage=d.name,
                            phase=phase,
                            key=path.stem,
                            **{
                                k: z[k]
                                for k in (
                                    "host",
                                    "computed_at",
                                    "received_at",
                                    "seconds",
                                    "version",
                                )
                            },
                        )
                    )
        clocks.sort(key=lambda r: r["at"])
        work.sort(key=lambda r: r["received_at"])
        csv_rows(out / "requests.csv", clocks)
        csv_rows(out / "work.csv", work)
        dump(
            "ledger.json",
            dict(
                version=VERSION,
                at=now(),
                policy=plan["policy"],
                excluded=read(root / "calendar.json")["excluded"],
                source=str(root),
                requests=Counter(c["api"] for c in clocks),
                bytes=sum(c["bytes"] for c in clocks),
                first=clocks[0]["at"],
                last=clocks[-1]["end"],
                jobs={
                    s: Counter(r["host"] for r in work if r["phase"] == s)
                    for s in ("risk", "model")
                },
                resume=read(root / "forward/progress.json")["summary"],
            ),
        )
        dump(
            "groups.json",
            {
                c: dict(
                    scope=g["scope"],
                    universe=g["universe"],
                    near=g["near"],
                    selected=g["selected"],
                    members=g["members"],
                    groups=g["groups"],
                    source=g["source"],
                )
                for c, g in plan["peers"].items()
            },
        )
        for path in out.glob("*.csv"):
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))


if __name__ == "__main__":
    import sys

    export(Path(sys.argv[1]), Path(sys.argv[2]))
