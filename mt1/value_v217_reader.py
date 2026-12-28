"""固定增量，原观察 ID 续读；独立目录、协调端单写。"""

from pathlib import Path
from collections import Counter
from decimal import Decimal
from math import log1p, ceil
import argparse
from .research_work import lock, read
from .value_v217 import VERSION
from .data import atomic_json
from .value_v213_forward import snapshot, attach
from .value_v216_tail import scan
from .value_range_report import csv_rows

# PDF页、行号、当期；仅对可勾稽的已登记原件进行二读
LINES = {
    "1225524749": {
        "interest": (136, 24, "29,485,208.79"),
        "simplified": (136, 14, "79,568,852.23"),
    },
    "1225481429": {"simplified": (127, 41, "1,981,679.23")},
    "1225512252": {
        "financing": (105, 12, "47,474,874.41"),
        "simplified": (108, 46, "13,685,865.27"),
    },
    "1225450976": {"simplified": (115, 27, "532,515.20")},
}


def duration(w, required, perpetual):
    if required <= 0:
        return 0
    if required >= perpetual:
        return None
    return ceil(-log1p(-required / perpetual) / log1p(w))


def runway(r):
    if r.get("value") is None:
        return
    w, g, keep = r["wacc"], r["g"], r["retention"]
    # 显性期不变；2032起不扩张，维持性支出等于折旧，税后经营利润持平。
    pv = r["terminal_pv"] * (w - g) / ((1 + g) * (1 - keep) * w)
    n = duration(w, r["required_tail"], pv)
    r.update(
        flat_pv=pv,
        years_required=n,
        flat_state="有限年" if n is not None else "持平永续仍不足或仅极限相等",
    )


def detail(root, view, receipt):
    ann = root / "annex"
    finance, assets, paths, stats, proof = [], [], [], [], []
    old = Path(receipt["financial_source"]).parents[1]
    for p in sorted((root / "items/results").glob("*.json")):
        rec = read(p)
        ticker = rec["ticker"]
        if "row" in rec:
            r = rec["row"]
            f = read(root / "items/inputs" / p.name)["facts"]
            note = f["leases"]
            doc = Path(r["h1"]).stem
            if doc in LINES:
                text = read(old / "finance/inputs" / f"{ticker}.json")["facts"][
                    "texts"
                ][doc]
                for field, (page, line, amount) in LINES[doc].items():
                    raw = text.split("\f")[page - 1].splitlines()[line - 1]
                    note[field] = dict(
                        page=page,
                        line=line,
                        raw=raw,
                        value=amount.replace(",", ""),
                        unit="元",
                    )
                    r[field] = note[field]["value"]
            if "financing" in r and "outflow" in r:
                remain = Decimal(r["outflow"]) - Decimal(r["financing"])
                r["outside_financing_line"] = str(remain)
                if "simplified" in r:
                    r["after_simplified"] = str(remain - Decimal(r["simplified"]))
                    if "interest" in r:
                        r["after_interest"] = str(
                            Decimal(r["after_simplified"]) - Decimal(r["interest"])
                        )
            r["flag"] = (
                "累计购建回落，单季差额待核"
                if r["q3_capex"] and Decimal(r["q3_capex"]) < 0
                else r["bridge"]
            )
            for stage, cols in [("h1", f["h1"]), ("m9", f["m9"]), ("lease", note)]:
                for key, x in cols.items():
                    if x is not None:
                        proof.append(
                            dict(
                                code=ticker,
                                period=stage,
                                field=key,
                                url=r["url" if stage == "m9" else "h1"],
                                seen=r["seen" if stage == "m9" else "h1_seen"],
                                **x,
                            )
                        )
            finance.append(r)
            entry = view["recheck"]["items"][ticker]
            entry["cash217"] = dict(row=r, notes=note)
            entry["text"] += (
                f"；V2.17 {r['flag']}，Q3经营净流减购建差额{r['q3_after'] or '—'}元，非FCFF，未改层。"
            )
        if "paths" in rec:
            entry = view["capital"]["items"][ticker]
            for z in rec["paths"]:
                runway(z)
            block = entry.setdefault("cycle217", [])
            block.append(
                dict(profile=p.stem[2:], paths=rec["paths"], stats=rec["stats"])
            )
            for group, out in [("stats", stats), ("paths", paths)]:
                out.extend(
                    dict(code=ticker, profile=p.stem[2:], **x) for x in rec[group]
                )
            picked = [
                r
                for r in rec["paths"]
                if r["slot"] == "3Y全窗" and r["stress"] == "联合"
            ]
            desc = " / ".join(
                str(round(x["value"], 4)) if "value" in x else x["reason"]
                for x in picked
            )
            entry["text"] += (
                f"；{p.stem[2:]}三年日联合，末段换三/五年毛利中位差：{desc}。"
            )
        if "exit" in rec:
            entry = view["capital"]["items"][ticker]
            entry["exit217"] = rec["exit"]
            assets.extend(dict(code=ticker, **z) for z in rec["exit"])
            txt = "、".join(
                x["branch"]
                + "余缺"
                + str(round(float(x["headroom"]) / 10000, 2))
                + "万元"
                for x in rec["exit"]
                if x["slot"] == "3Y全窗" and x["recognized"] and not x["paid"]
            )
            entry["text"] += (
                f"；12/28只换比较价格及银行股价，三年日联合承认原余现、无新增划款：{txt}；并非成交。"
            )
    for name, data in [
        ("cash-review", finance),
        ("evidence", proof),
        ("runway", paths),
        ("asset-review", assets),
    ]:
        csv_rows(ann / (name + ".csv"), data)
    return dict(
        cash=Counter(r["flag"] for r in finance),
        leases=sum("outflow" in r for r in finance),
        matched=sum("outside_financing_line" in r for r in finance),
        stats=len(stats),
        paths=len(paths),
        values=sum("value" in r for r in paths),
        assets=len(assets),
    )


def publish(root, request, append=(), clearances=()):
    dest = root / "forward"
    folder = root / "annex"
    ticket = dest / "requests" / f"{request}.json"
    with lock(dest, blocking=False):
        if ticket.exists():
            return read(ticket)
        receipt = read(root / "receipt.json")
        target = dest / "reader/published.json"
        prior = dest / "history/latest.json"
        src = Path(read(prior)["source"]) if prior.exists() else Path(receipt["parent"])
        view = read(src)
        previous = view["published_at"]
        if not prior.exists():
            view["summary"]["study217"] = detail(root, view, receipt)
            view["text"] = (
                VERSION
                + " 12/25原模型不动；12/28独立资产对照，现金桥非FCFF。沿用："
                + view["text"]
            )
        tail = scan(root, view, request)
        progress = snapshot(view, dest, append, clearances=clearances)
        s = progress["summary"]
        s.update(
            version=VERSION,
            request=request,
            supplement=tail,
            metrics_n=sum(m["n"] for m in s["metrics"]),
            mape_n=sum(m["mape_n"] for m in s["metrics"]),
        )
        view.update(
            parent=str(src), parent_at=previous, reader=True, external_delivery=False
        )
        attach(view, progress)
        stamp = view["published_at"]
        s["published_at"] = stamp
        view["summary"].update(
            version=VERSION, published_at=stamp, observation=s, parent_at=previous
        )
        for section in (
            view,
            view["observation"],
            view["condition"],
            view["capital"],
            view["recheck"],
        ):
            section.update(version=VERSION, asof=s["asof"])
            if "text" in section:
                section["text"] = section["text"].replace("mt1.v2.13.0", VERSION)
            for r in section["items"].values():
                r.update(
                    version=VERSION,
                    asof=s["asof"],
                    text=r["text"]
                    .replace("mt1.v2.13.0", VERSION)
                    .replace("mt1.v2.16.1", VERSION),
                )
        anchors = []
        for c, r in progress["items"].items():
            market = r["market"]
            close = market.get("anchor_close")
            view["observation"]["items"][c]["text"] += (
                f"首个不复权收盘{close if close is not None else '—'}元。"
            )
            anchors.append(
                dict(
                    code=c,
                    anchor=market["anchor_date"],
                    close=close,
                    targets=len(r["targets"]),
                    asof=s["asof"],
                )
            )
        csv_rows(folder / f"anchors-{request}.csv", anchors)
        record = dest / "history" / f"{stamp}.json"
        atomic_json(record, view)
        atomic_json(dest / "progress.json", progress)
        atomic_json(target, view)
        if not prior.exists():
            atomic_json(root / "published.json", view)
        atomic_json(prior, dict(source=str(record)))
        atomic_json(ticket, s)
        return s


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("root", type=Path)
    cli.add_argument("request")
    cli.add_argument("--append", type=Path)
    cli.add_argument("--clearances", type=Path)
    a = cli.parse_args()
    print(
        publish(
            a.root,
            a.request,
            read(a.append) if a.append else (),
            read(a.clearances) if a.clearances else (),
        )
    )
