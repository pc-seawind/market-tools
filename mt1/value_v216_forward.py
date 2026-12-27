"""不新建观察，只显式续接原账。每次增量用独立的 request ID。"""

import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path
from .research_work import lock, read
from .value_daily import ROOT
from .data import atomic_json
from .value_note_source import now
from .value_v213 import table
from .value_v213_forward import snapshot, attach
from .value_v215_forward import disclosure_tail
from .value_v216 import VERSION, TC, ZJ
from .value_v216_tail import amend, scan
from .value_range_report import csv_rows


PARTIES = [
    (
        TC,
        "settlement",
        "已收215197800元不再加；3Y日联合认余现、仅银行税后，余7600万股需净1.493657元/股。合计差额条件1.447798元/股缺348.53万元，非另一笔确认单价。",
    ),
    (
        ZJ,
        "chain",
        "中航按创投历史15%整包；账面8.277亿非现款，合并已扣少数，98.91%仅分配税后变动；偿还往来不另加母公司应收。",
    ),
]


def market(view):
    import pyarrow.parquet as pq

    result = {}
    codes = view["observation"]["items"]
    for api in ("daily", "daily_basic"):
        p = Path.home() / ".homespace/data/market-tools" / api / (api + ".parquet")
        latest = {}
        for x in (
            pq.ParquetFile(p)
            .read(columns=["ts_code", "trade_date", "close"])
            .to_pylist()
        ):
            c = x["ts_code"]
            if c in codes and (
                c not in latest or str(x["trade_date"]) > str(latest[c]["trade_date"])
            ):
                latest[c] = x
        result[api] = dict(
            source=str(p),
            read_at=now(),
            latest=latest,
            dates=Counter(str(x["trade_date"]) for x in latest.values()),
            absent=sorted(codes.keys() - latest.keys()),
        )
    return result


def project(root, view):
    from .value_v216_r2_reader import window_text

    f = root / "annex"
    s = read(f / "research.json")
    msg = f"{VERSION} 12/25价独立对照｜450家沿用原层与名次；仅财务季报37+74，延期1。资本去重60组48家，240槽（200完整/18同日有缺/22上市不足），不合并相关窗。交易与渠道条件不作成交或目标价。"
    view.update(
        text=msg,
        version=VERSION,
        model_version=VERSION,
        summary=dict(s, new_comparable=[], external_delivery=False),
    )
    for section in ("capital", "condition", "recheck"):
        view[section].update(text=msg, version=VERSION)
    for section in [view, view["condition"], view["capital"], view["recheck"]]:
        for obj in section["items"].values():
            obj.update(
                version=VERSION,
                text=f"{VERSION} 沿用｜"
                + re.sub(r"mt1\.v2\.\d+\.\d+\s*|沿用｜", "", obj["text"]),
            )
    for row in table(f / "financial.csv"):
        obj = view["recheck"]["items"][row["code"]]
        obj["finance216"] = dict(
            row=row, source=str(f / "evidence.json.gz"), periods=str(f / "periods.csv")
        )
        obj["text"] = (
            f"{VERSION} {row['name']} 仅财务｜{row['status']} {row['doc']}；{row['gap']}。下查{row['next']}。"
        )
        if row["cash_leg"]:
            obj["text"] += (
                f"仅计已核实付一次，扣债少数后条件数{row['after_paid_only']}元，非期末余现。"
            )
    for label in ("windows", "cycle", "exit", "joint"):
        grouped = defaultdict(list)
        for i, row in enumerate(table(f / (label + ".csv")), 2):
            grouped[row["code"]].append(dict(row, csv_row=i))
        for c, rows in grouped.items():
            obj = view["capital"]["items"][c]
            obj[label + "216"] = dict(source=str(f / (label + ".csv")), rows=rows)
            if label == "windows":
                obj["text"] += "；资本原窗按组去重：" + "；".join(
                    window_text(x) for x in rows
                )
            elif label == "cycle":
                obj["text"] += f"。经营末期条件{len(rows)}项，含不适用，详 cycle.csv。"
    parties = read(f / "parties.json")
    for c, tag, note in PARTIES:
        obj = view["capital"]["items"][c]
        obj["party216"] = dict(data=parties[tag], source=str(f / "parties.json"))
        obj["text"] += "；" + note + "退出及联算见 exit.csv、joint.csv。"
    return view


def publish(root, request, append=(), clearances=(), *, revision=False):
    if root.resolve().is_relative_to(ROOT) or not re.fullmatch(
        r"[a-zA-Z0-9_-]+", request
    ):
        raise ValueError("须用独立目录及单一请求名")
    version = VERSION
    parent = root.parent / "value-a0d6-r2"
    if revision:
        from . import value_v216_r2_reader

        version = value_v216_r2_reader.VERSION
        parent = root.parent / "value-82e7"
    dest = root / "forward"
    with lock(dest, blocking=False):
        first = root / "published.json"
        path = dest / "reader/published.json"
        ticket = dest / "runs" / (request + ".json")
        if ticket.exists():
            return read(ticket)["published_at"]
        start = request == "first"
        target = first if start else path
        src = (
            parent / "forward/reader/published.json"
            if start
            else path
            if path.exists()
            else first
        )
        if start and first.exists():
            raise FileExistsError(first)
        view = read(src)
        if start:
            if revision:
                view = value_v216_r2_reader.project(
                    root, view, {c: note for c, _, note in PARTIES}
                )
            else:
                view = project(root, view)
        if view["version"] != version:
            raise ValueError("仅续接本版")
        prior = view["published_at"]
        if not start and path.exists():
            src = dest / "history" / (prior + "-view.json")
        view.update(reader=True, parent=str(src), parent_at=prior)
        if request == "close" and "low" not in view["summary"]["capital"]:
            amend(root, view)
        supplement = (
            scan(root, view, request) if "low" in view["summary"]["capital"] else None
        )
        quotes = market(view)
        filings = disclosure_tail(view)
        progress = snapshot(view, dest, append, clearances=clearances)
        s = progress["summary"]
        s.update(
            version=version,
            request=request,
            supplement=supplement,
            disclosures=filings,
            quotes={
                k: {a: b for a, b in x.items() if a != "latest"}
                for k, x in quotes.items()
            },
            metrics_n=sum(m["n"] for m in s["metrics"]),
            mape_n=sum(m["mape_n"] for m in s["metrics"]),
            vintage=Counter(
                e["vintage"] for r in progress["items"].values() for e in r["errors"]
            ),
        )
        attach(view, progress)
        stamp = view["published_at"]
        s["published_at"] = stamp
        view["summary"].update(published_at=stamp, observation=s, parent_at=prior)
        view["recheck"]["text"] = view["recheck"]["text"].replace(
            "mt1.v2.13.0", version
        )
        for section in (
            view,
            view["recheck"],
            view["condition"],
            view["capital"],
            view["observation"],
        ):
            section.update(version=version, asof=s["asof"])
            for obj in section["items"].values():
                obj.update(
                    version=version,
                    asof=s["asof"],
                    text=obj["text"].replace("mt1.v2.13.0", version),
                )
        target_rows = []
        for c, r in progress["items"].items():
            for z in r["targets"]:
                end, scope, basis, metric, unit = z["key"]
                target_rows.append(
                    dict(
                        code=c,
                        **z,
                        end_date=end,
                        scope=scope,
                        basis=basis,
                        metric=metric,
                        unit=unit,
                        visible_at=s["visible_at"],
                        read_at=s["asof"],
                        published_at=stamp,
                    )
                )
        csv_rows(root / "annex" / ("targets-" + request + ".csv"), target_rows)
        atomic_json(dest / "history" / (stamp + ".json"), progress)
        atomic_json(dest / "history" / (stamp + "-view.json"), view)
        atomic_json(dest / "progress.json", progress)
        atomic_json(
            root / "annex" / ("snapshot-" + request + ".json"),
            dict(summary=s, market=quotes, source=str(src), prior=prior),
        )
        atomic_json(root / "annex/summary.json", view["summary"])
        atomic_json(target, view)
        atomic_json(ticket, s)
        return stamp


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("request")
    p.add_argument("--append", type=Path)
    p.add_argument("--clearances", type=Path)
    a = p.parse_args()
    print(
        publish(
            a.root,
            a.request,
            read(a.append) if a.append else (),
            read(a.clearances) if a.clearances else (),
        )
    )
