"""V4.8–4.9 年末收入偏差拆分、同行成对偏差分布和现金条件。
同组同行：从原现金检验的149个公司年开始；不补选缺报告的公司。
"""

import json
import sys
from pathlib import Path
from collections import Counter
from statistics import mean, median
from .data import atomic_json
from .research_work import lock, read
from .growth_v31 import save
from .growth_v34 import first, DOC
from .growth_v34_bridge import table
from .value_note_source import now
from .value_v216 import dispatch
from .growth_v48_collect import income48
from . import (
    growth_v30_worker as inventory,
    growth_v37_worker as near,
    growth_v44_worker as ramp,
    growth_v46_worker as channels,
    growth_v49_worker as quality,
    growth_v48_worker as worker,
)

VERSION = "mt1.growth.4.9"
ARCHIVE = DOC / "growth-v43"


def public48(root):
    directory = root / "public"
    selected = read(directory / "selected.json")
    seen = {
        a["key"]: a
        for a in map(
            json.loads, (directory / "requests.jsonl").read_text().splitlines()
        )
    }
    manual = {a["key"]: a for a in table(ARCHIVE / "peer-pairs.csv")}
    pairs = []
    by_code = {}
    for f in selected:
        key = f["key"]
        item = manual[key]
        reported = item["current"] and item["next"]
        one = dict(
            **f,
            pdf_seen=seen[key]["at"] if seen[key]["ok"] else None,
            page=item["page"],
            line=item["line"],
            scale=item["scale"],
            note=item["note"],
            current=float(item["current"]) * int(item["scale"]) if reported else None,
            next=float(item["next"]) * int(item["scale"]) if reported else None,
        )
        pairs.append(one)
        if reported:
            by_code.setdefault((f["ticker"], f["origin"]), []).append(one)
    return pairs, by_code


def sample48(root, by_code):
    panel = read(root / "public/panel.json")
    basis = {
        (a["id"], a["year"]): a
        for a in read(root / "run/inputs.json")["cash"]
        if a["task"] == "FY"
    }
    rows = []
    for group in ["outsiders", "held"]:
        held = group == "held"
        ref = table(root / ("forecast/panel.csv" if held else "check/outsiders.csv"))
        for a in ref:
            if not held and a["task"] != "FY":
                continue
            c = a["ticker"]
            t = int(a["origin" if held else "year"])
            x = basis[c, t]
            cut = str(t) + "1228"
            raw = income48(root, c, x["group"], held)

            def field(end, limit="20261228", inc=raw["rows"]):
                return first(inc, end, limit, ["revenue"])

            nine = field(f"{t}0930", cut)
            base = x["base"]
            y0 = field(f"{t}1231")
            y1 = field(f"{t + 1}1231")
            if t == 2026:
                if y1 or y0:
                    raise ValueError("不能导入预测期实绩")
                y0 = (None, None)
                y1 = (None, None)
            reason = None
            if y0 is None:
                reason = "当年首次同日收入冲突，不计算当年基数、同比或借其校准"
                y0 = (None, None)
            if held:
                selected = int(a["selected"])
                n = int(a["firms_now"])
                p = float(a["brokerbase"]) if n else None
                q = float(a["broker"]) if n else None
                model = float(a["v41"])
                complete = a["hits"] != ""
            else:
                idx = panel[f"{c}-{t}"]
                selected = idx["selected"]
                complete = idx["complete"]
                pairs = by_code.get((c, t), [])
                n = len(pairs)
                p = mean(i["current"] for i in pairs) if n else None
                q = mean(i["next"] for i in pairs) if n else None
                model = base * (1 + float(a["old_growth"]))
            b = p if n else base
            f = q if n else model
            known = y1[1] is not None and y0[1] is not None
            dates = max(y1[0], y0[0]) if known else None
            # 不把目录不完整、命中但不可读当作已知无报告。
            usable = complete and (selected == 0 or n > 0)
            eligible = usable and known and y0[1] > nine[1] and b > nine[1] and f > 0
            rows.append(
                dict(
                    ticker=c,
                    origin=t,
                    held=held,
                    group=x["group"],
                    scope=x["scope"],
                    ambiguity=reason,
                    available=dates,
                    reported_at=raw["fetched_at"],
                    nine=nine[1],
                    nine_at=nine[0],
                    actual_base=y0[1],
                    base_at=y0[0],
                    actual=y1[1],
                    actual_at=y1[0],
                    actual_growth=y1[1] / y0[1] - 1 if known else None,
                    selected=selected,
                    used=n,
                    complete=complete,
                    covered=n > 0,
                    eligible=eligible,
                    base=base,
                    v41=model,
                    brokerbase=p,
                    broker=q,
                    s0=b,
                    s1=f,
                    newbase=p * model / base if n else None,
                    rebased=base * q / p if n else None,
                    raw_growth=f / b - 1,
                    old_growth=model / base - 1,
                )
            )
    return rows


def cost48(root, rows, reports):
    costs = {a["key"]: a for a in table(ARCHIVE / "cost-pairs.csv")}
    refs = {}
    for a in reports + table(root / "forecast/reports.csv"):
        if a["key"] not in costs:
            continue
        d = costs[a["key"]]
        unit = int(d["scale"])
        refs.setdefault((a["ticker"], int(a["origin"])), []).append(
            (
                float(a["current"]),
                float(a["next"]),
                float(d["base"]) * unit,
                float(d["next"]) * unit,
            )
        )
    basis = {
        (v["id"], v["year"]): v
        for v in read(root / "run/inputs.json")["cash"]
        if v["task"] == "FY"
    }
    for a in rows:
        k = a["ticker"], a["origin"]
        x = basis[k]
        points = refs.get(k, [])
        cf = x["z"][10:12]
        now = cf[0] - cf[1] if None not in cf else None
        y0 = y1 = g0 = g1 = None
        if points:
            y0, y1, c0, c1 = map(mean, zip(*points, strict=True))
            g0 = 1 - c0 / y0
            g1 = 1 - c1 / y1
        a.update(
            gm=x["gm"],
            gm1=x["gm1"],
            cashrate=x["cashrate"],
            gross_at=x["date"],
            now_cash=now,
            cost_n=len(points),
            paired0=y0,
            paired1=y1,
            pairgm0=g0,
            pairgm1=g1,
        )


def accuracy49(rows):
    out = []
    for held in (True, False):
        for covered in (True, False):
            data = [
                a
                for a in rows
                if a["held"] == held
                and a["covered"] == covered
                and a["gp"] is not None
                and a["direct"] is not None
            ]
            for sample, xx in [
                ("all", data),
                ("matched", [a for a in data if a["matched"]]),
            ]:
                if not xx:
                    continue
                for kind, methods in [
                    (
                        "gross-profit",
                        ["history", "replace", "direct"]
                        + (["calibrated"] if sample == "matched" else []),
                    ),
                    (
                        "margin",
                        ["nine", "graw"]
                        + (["gross", "median_gm"] if sample == "matched" else []),
                    ),
                ]:

                    def err(a, k):
                        return (
                            (a[k] - a["gp"]) / a["actual"]
                            if kind == "gross-profit"
                            else a[k] - a["observed"]
                        )

                    for m in methods:
                        signed = [err(a, m) for a in xx]
                        ae = list(map(abs, signed))
                        delta = [
                            e - abs(err(a, methods[0]))
                            for e, a in zip(ae, xx, strict=True)
                        ]
                        d = [
                            mean(kept)
                            for by in ("ticker", "origin")
                            for j in sorted({t[by] for t in xx})
                            if (
                                kept := [
                                    e
                                    for e, a in zip(delta, xx, strict=True)
                                    if a[by] != j
                                ]
                            )
                        ]
                        out.append(
                            dict(
                                held=held,
                                covered=covered,
                                sample=sample,
                                kind=kind,
                                method=m,
                                n=len(xx),
                                issuers=len({p["ticker"] for p in xx}),
                                mae=mean(ae),
                                medae=median(ae),
                                bias=mean(signed),
                                wins=sum(q < 0 for q in delta),
                                delta=mean(delta),
                                drop_min=min(d, default=None),
                                drop_max=max(d, default=None),
                            )
                        )
                if sample == "matched":
                    # 仅作联合偏差路径的方向诊断，不和税后FCFF合并。
                    for method in ["poscf", "pos"]:
                        valid = [
                            a
                            for a in xx
                            if a[method] is not None
                            and a["rawcf"] is not None
                            and a["poscf"] is not None
                        ]
                        if not valid:
                            continue
                        prob = [
                            float(a["poscf"] > 0) if method == "poscf" else a["pos"]
                            for a in valid
                        ]
                        d = [
                            y - int(a["rawcf"] > 0)
                            for y, a in zip(prob, valid, strict=True)
                        ]
                        out.append(
                            dict(
                                held=held,
                                covered=covered,
                                sample=sample,
                                kind="CFO-capex",
                                method=method,
                                n=len(valid),
                                issuers=len({p["ticker"] for p in valid}),
                                bias=mean(d),
                                brier=mean(u * u for u in d),
                            )
                        )
    return out


def growth48(data, field):
    n = len(data)
    dif = [a[field] - a["actual_growth"] for a in data]
    return dict(
        n=n,
        companies=len({a["ticker"] for a in data}),
        bias=mean(dif),
        mae=mean(map(abs, dif)),
        medae=median(map(abs, dif)),
        up=mean((a[field] > 0) == (a["actual_growth"] > 0) for a in data),
    )


def stats48(rows):
    detail = []
    results = []
    calibration = []
    for row in rows:
        if row["actual"] is None:
            continue
        if row["covered"] and row["actual_base"] is not None:
            for label, k0, k1 in [
                ("v41", "base", "v41"),
                ("broker", "brokerbase", "broker"),
            ]:
                u, v = worker.split48(
                    row["actual_base"], row["actual"], row[k0], row[k1]
                )
                detail.append(
                    dict(
                        ticker=row["ticker"],
                        origin=row["origin"],
                        held=row["held"],
                        model=label,
                        base=u,
                        growth=v,
                        total=u + v,
                    )
                )
    for held in (True, False):
        test = [a for a in rows if a["held"] == held and a["actual"]]
        sets = [
            ("covered", [a for a in test if a["covered"]]),
            ("raw", [a for a in test if a["selected"] == 0]),
        ]
        for group, subset in sets:
            levels = (
                ["base", "v41", "broker", "newbase", "rebased"]
                if group == "covered"
                else ["base", "v41"]
            )
            for name, parts in [
                ("all", subset),
                ("matched", [a for a in subset if a["matched"]]),
                ("same", [a for a in subset if a["matched"] and a["used"] == 2]),
            ]:
                if not parts:
                    continue
                methods = (
                    levels if name == "all" else levels + ["next_mean", "next_median"]
                )
                dct = {"all": parts}
                if name == "all":
                    for tag in ("origin", "group"):
                        for key in sorted({a[tag] for a in parts}):
                            dct[str(key)] = [a for a in parts if a[tag] == key]
                for part, data in dct.items():
                    base = [abs(a["v41"] / a["actual"] - 1) for a in data]
                    for method in methods:
                        err = [a[method] / a["actual"] - 1 for a in data]
                        ae = list(map(abs, err))
                        changes = [v - u for v, u in zip(ae, base, strict=True)]
                        diag = [
                            mean(kept)
                            for by in ("ticker", "origin")
                            for key in sorted({v[by] for v in data})
                            if (
                                kept := [
                                    z
                                    for z, a in zip(changes, data, strict=True)
                                    if a[by] != key
                                ]
                            )
                        ]
                        results.append(
                            dict(
                                held=held,
                                source=group,
                                sample=name,
                                section=part,
                                model=method,
                                n=len(data),
                                issuers=len({a["ticker"] for a in data}),
                                mape=mean(ae),
                                medape=median(ae),
                                bias=mean(err),
                                wape=sum(abs(a[method] - a["actual"]) for a in data)
                                / sum(a["actual"] for a in data),
                                better=sum(v < 0 for v in changes),
                                delta=mean(changes),
                                drop_min=min(diag, default=None),
                                drop_max=max(diag, default=None),
                            )
                        )
                scoped = [a for a in parts if a["actual_growth"] is not None]
                if not scoped:
                    continue
                for choice in ["old_growth", "raw_growth"] + (
                    []
                    if name == "all"
                    else ["growth_mean", "growth_mid", "ratio_growth"]
                ):
                    calibration.append(
                        dict(
                            held=held,
                            source=group,
                            sample=name,
                            model=choice,
                            **growth48(scoped, choice),
                            band_hit=mean(
                                a["growth_low"]
                                <= a["actual_growth"]
                                <= a["growth_high"]
                                for a in scoped
                            )
                            if choice == "growth_mean"
                            else None,
                            brier=mean(
                                (a["positive_growth"] - int(a["actual_growth"] > 0))
                                ** 2
                                for a in scoped
                            )
                            if choice == "growth_mean"
                            else None,
                        )
                    )
    return results, calibration, detail


def jobs48(root, rows):
    jobs = []
    cached = table(root / "forecast/outcomes.csv")
    for c in sorted({r["ticker"] for r in rows}):
        stage = [v for v in rows if v["ticker"] == c]
        group = stage[0]["group"]
        train = [v for v in rows if v["group"] == group and not v["held"]]
        payload = dict(ticker=c, panel=train, points=stage)
        if stage[0]["held"]:
            inp = read(root / "forecast/blend/inputs" / (c + "-2026.json"))["facts"]
            payload["borrowed"] = [
                dict(
                    mode=a["scenario"],
                    **{
                        k: float(a[k]) if a[k] else None
                        for k in (
                            "units",
                            "sales",
                            "core",
                            "cash",
                            "wc",
                            "cost",
                            "tons",
                        )
                    },
                )
                for a in cached
                if a["ticker"] == c
            ]
            payload.update(
                {
                    k: inp[k]
                    for k in ("f", "details", "assets", "storage", "cached")
                    if k in inp
                }
            )
        jobs.append((c, payload))
    hk = table(root / "hknew/hk.csv")
    cap = table(root / "hknew/hkvalue.csv")
    inputs = table(DOC / "growth-v40/bridges.csv")
    for ticker, case, claim in [
        ("01810.HK", "issuer_dec_same", "reported"),
        ("00992.HK", "issuer_sep_sep", "issue28"),
    ]:
        r = next(a for a in hk if a["case"] == case)
        b = next(
            a
            for a in cap
            if a["case"] == case and a["claim"] == claim and float(a["w"]) == 0.10
        )
        f = next(a for a in inputs if a["ticker"] == ticker)
        line = dict(
            ticker=ticker,
            mode="raw",
            sales=float(r["sales"]),
            core=float(r["core"]),
            cash=float(r["cash"]),
            net=float(r["net"]),
            claim=claim,
        )
        jobs.append(
            (
                ticker,
                dict(
                    ticker=ticker,
                    points=[],
                    seed=[line],
                    f=dict(
                        price=float(b["price"]),
                        shares=float(b["shares"]),
                        fx=float(f["fx"]),
                        bridge=float(b["bridge"]),
                    ),
                ),
            )
        )
    return jobs


def write48(path, rows):
    # 个别条件的空值有明确缺因，保留完整列集。
    names = dict.fromkeys(k for row in rows for k in row)
    save(path, [dict(names, **v) for v in rows])


def run(root):
    out = root / "distribution"
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        receipt = read(root / "public/oversize.json")
        reports, links = public48(root)
        save(out / "peer-reports.csv", reports)
        rows = sample48(root, links)
        cost48(root, rows, reports)
        save(out / "sources.csv", rows)
        jobs = jobs48(root, rows)
        data = dispatch(
            out,
            "peers",
            inventory,
            jobs,
            layers=(near, ramp, channels, quality, worker),
            version=VERSION,
        )
        tables = {
            k: [a for s in data.values() for a in s[k]]
            for k in (
                "calibration",
                "samples",
                "summary",
                "operating",
                "burden",
                "gross",
                "gross_samples",
                "margin_bridge",
                "price_bridge",
            )
        }
        tables["accuracy"], tables["growth"], tables["attribution"] = stats48(
            tables["calibration"]
        )
        tables["gross_score"] = accuracy49(tables["gross"])
        for k, content in tables.items():
            write48(out / (k + ".csv"), content)
        r = dict(
            version=VERSION,
            at=now(),
            peer=receipt,
            devices=Counter(a["host"] for a in data.values()),
            tables={k: len(v) for k, v in tables.items()},
        )
        atomic_json(out / "published.json", r)
        print(r)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
