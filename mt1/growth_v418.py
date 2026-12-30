"""冻结输入与周期描述；不向旧目录写入。"""

import csv
import json
from math import exp
from statistics import mean, median
from .growth_v418_collect import ROOT, CODES
from . import growth_v418_worker as w, growth_v412_worker as base
from .value_v216 import dispatch
from .research_work import read, lock
from .data import atomic_json


def months():
    data = {}
    for name in ["AL0", "AO0"]:
        raw = json.loads((ROOT / (name + ".new")).read_text().split("=(")[1][:-2])
        for r in raw:
            if "2013" <= r["d"] <= "2026-12-30":
                data.setdefault(r["d"][:7], {}).setdefault(name, []).append(
                    float(r["c"])
                )
    for r in data.values():
        for k in r:
            r[k] = mean(r[k])
    for name in ["2408", "8299", "2337"]:
        for r in read(ROOT / (name + ".raw"))["data"]:
            key = "%04d-%02d" % (r["revenue_year"], r["revenue_month"])
            if key in data:
                data[key][name] = r["revenue"]
                data[key][name + "_date"] = r["create_time"]
    for name in ["PALUMUSDM", "PCOALAUUSDM", "PCU3344133344131"]:
        for dt, v in list(csv.reader((ROOT / (name + ".raw")).open()))[1:]:
            if dt[:7] in data and v:
                data[dt[:7]][name] = float(v)
    return data


def cycles(data):
    out = {}
    for name in [
        "AL0",
        "AO0",
        "2408",
        "8299",
        "2337",
        "PALUMUSDM",
        "PCOALAUUSDM",
        "PCU3344133344131",
    ]:
        keys = [k for k in sorted(data) if name in data[k] and k < "2026"]
        for start, end in (
            [(0, 84), (84, 156), (0, len(keys))] if len(keys) > 84 else [(0, len(keys))]
        ):
            dates = keys[start:end]
            z, m = w.wave([data[k][name] for k in dates])
            if not m:
                continue
            for k, v in zip(dates, z):
                data[k][
                    name + ("_full" if end == len(keys) and not start else "_split")
                ] = v
            out[name + dates[0] + dates[-1]] = dict(name=name, dates=dates, **m)
    return out


def params(c, data, stats):
    def shape(name):
        falls = [
            f
            for r in stats.values()
            if r["name"] == name and len(r["dates"]) <= 84
            for f in r["falls"]
        ]
        return median(i for i, d in falls), 1 - exp(-median(d for i, d in falls))

    def avg(name, months):
        return mean(data["2026-%02d" % m][name] for m in months)

    if c in CODES[:4]:
        al, buy, external, power, coal, growth = [
            (0.92, 0.16, 0, 0.18, 0, 0.01),
            (0.68, 0.15, 0, 0.115, 0.22, 0),
            (0.80, 0, 0.11, 0.15, 0, 0.01),
            (0.48, 0, 0.14, 0.10, 0, 0.015),
        ][CODES.index(c)]
        length, depth = shape("AL0")
        return dict(
            al=al,
            buy=buy,
            external=external,
            power=power,
            coal=coal,
            growth=growth,
            al3=avg("AL0", [7, 8, 9]),
            ao3=avg("AO0", [7, 8, 9]),
            bridge=avg("AL0", [10, 11, 12]),
            ao4=avg("AO0", [10, 11, 12]),
            last=17625,
            normal=median(data[k]["AL0"] for k in sorted(data)[-36:]),
            length=length,
            depth=depth,
        )
    names = ["2408", "8299", "2337"]
    mix, rate, growth = (
        ([0.25, 0.10, 0.40], 0.45, 0.08)
        if c == CODES[4]
        else ([0.25, 0.70, 0], 0.88, 0.12)
    )
    return dict(
        mix=mix,
        pass_rate=rate,
        growth=growth,
        b=[avg(k, [10, 11]) / avg(k, [7, 8, 9]) - 1 for k in names],
        depth=[shape(k)[1] for k in names],
        length=median(shape(k)[0] for k in names),
    )


def history(c, tables):
    rows = {}
    for k, fields in [
        (
            "INCOME",
            dict(
                sales="OPERATE_INCOME", cost="OPERATE_COST", profit="PARENT_NETPROFIT"
            ),
        ),
        ("CASHFLOW", dict(cfo="NETCASH_OPERATE", capex="CONSTRUCT_LONG_ASSET")),
        ("BALANCE", dict(inv="INVENTORY", ar="ACCOUNTS_RECE")),
    ]:
        prev = {}
        for r in sorted(tables[k], key=lambda v: v["REPORT_DATE"]):
            if r["SECUCODE"] != c:
                continue
            dt = r["REPORT_DATE"][:10]
            i = int(dt[:4]) * 4 + int(dt[5:7]) // 3 - 1
            a = rows.setdefault(i, dict(i=i, q=w.quarter(i)))
            a[k + "_notice"] = r["NOTICE_DATE"][:10]
            a[k + "_update"] = r["UPDATE_DATE"][:10]
            if k == "INCOME":
                a["visible"] = max(
                    a[k + "_notice"],
                    a[k + "_update"],
                    rows[i - 1]["visible"] if i % 4 and i - 1 in rows else "",
                )
                a["tax"] = (
                    r["INCOME_TAX"] / r["TOTAL_PROFIT"] if dt == "2026-09-30" else None
                )
                a["share"] = (
                    r["PARENT_NETPROFIT"] / r["NETPROFIT"]
                    if dt == "2026-09-30"
                    else None
                )
            for dest, src in fields.items():
                v = r[src]
                if k != "BALANCE" and i % 4:
                    prior = prev.get((i - 1, src))
                    a[dest] = v - prior if v is not None and prior is not None else None
                else:
                    a[dest] = v
                prev[i, src] = v
    return [a for i, a in sorted(rows.items()) if c != "002379.SZ" or i >= 2026 * 4]


def job(c, r, data, stats, tables):
    hist = history(c, tables)
    t = hist[-1]
    a = {
        k: float(r[k])
        for k in "s0 gm h ex variable kf kd ki units excess debt price g27 g28 n0 pe".split()
    }
    a.update(
        q3=t["sales"],
        q3_gm=1 - t["cost"] / t["sales"],
        tax=t["tax"],
        share=t["share"],
        name=r["name"],
        date=r["date"],
    )
    p = params(c, data, stats)
    adj = {
        r["trade_date"]: r["adj_factor"] for r in read(ROOT / (c + ".adj.json"))["rows"]
    }
    px = {
        r["trade_date"]: dict(close=r["close"], factor=adj[r["trade_date"]])
        for r in read(ROOT / (c + ".json"))["rows"]
    }
    prices = {
        int(k[:4]) * 4 + int(k[4:6]) // 3 - 1: v["close"] * v["factor"]
        for k, v in px.items()
        if int(k[4:6]) % 3 == 0
    }
    name = "AL0" if "al" in p else "2337" if c == CODES[4] else "8299"
    d = {}
    clock = {}
    for i in range(2013 * 4, 2026 * 4 + 3):
        vals = [data[f"{i // 4}-{i % 4 * 3 + j:02d}"][name] for j in (1, 2, 3)]
        d[i] = mean(vals)
        if name != "AL0":
            clock[i] = max(
                data[f"{i // 4}-{i % 4 * 3 + j:02d}"][name + "_date"] for j in (1, 2, 3)
            )
    return dict(
        a=a,
        p=p,
        clock=clock,
        hist=[
            v
            for v in hist
            if v["i"] >= min(prices) and v.get("sales") and v.get("profit") is not None
        ],
        d=d,
        prices=prices,
        px=px,
        source=name,
    )


def main():
    with lock(ROOT, blocking=False):
        panel = ROOT / "panel.json"
        if not panel.exists():
            data = months()
            stats = cycles(data)
            tables = {
                k: read(ROOT / (k + ".json"))["result"]["data"]
                for k in ("INCOME", "CASHFLOW", "BALANCE")
            }
            raw = {
                r["ticker"]: r
                for r in csv.DictReader(
                    (ROOT.parent / "growth-v417/screen.csv").open(encoding="utf-8-sig")
                )
            }
            jobs = {c: job(c, raw[c], data, stats, tables) for c in CODES}
            atomic_json(panel, dict(months=data, cycles=stats, jobs=jobs))
        dispatch(
            ROOT,
            "six",
            base,
            read(panel)["jobs"].items(),
            layers=(w,),
            version="growth.v4.18",
        )


if __name__ == "__main__":
    main()
