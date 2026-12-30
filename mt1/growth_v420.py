"""V4.20，协调机只读取冻结登记及两只存储的已完成逐笔。"""

import csv
import json
from pathlib import Path
from statistics import mean

from . import growth_v420_worker as worker
from .value_v216 import dispatch

D = Path("docs")
OUT = D / "growth-v420"
ROOT = Path.home() / "work/data/market-tools"


def read(path):
    return json.loads(path.read_text())


def table(path):
    with (D / path).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with (OUT / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


# 20260930 库存、应收、应付、预付；A股9M收入/CFO/购建，均为元
facts = {
    "603986.SH": [
        6291974702.44,
        599663920.58,
        1814292666.42,
        140034726.38,
        20297371376.50,
        10124072228.88,
        1404275936.57,
    ],
    "001309.SZ": [
        28986149073.34,
        5137401743.7,
        5924861100.66,
        150581397.42,
        28555260110.13,
        -13690577650,
        500131017.67,
    ],
    "688195.SH": [
        169089752.21,
        310157544.82,
        129290816.29,
        4413436.89,
        743685658.76,
        177009856.84,
        499204514.32,
    ],
    "301511.SZ": [
        3028584283.95,
        3606098485.14,
        1749334555.56,
        373664224.62,
        14583133446.89,
        -1022454551.10,
        768028010.47,
    ],
    "601138.SH": [
        188940311000,
        197454569000,
        220655866000,
        461142000,
        941414498000,
        3215590000,
        14087811000,
    ],
    "688256.SH": [
        11664658998.55,
        938187585.81,
        1826545966.75,
        3044359094.99,
        9526401914.25,
        227636767.50,
        788131393.89,
    ],
    "01810.HK": [108304061000, 19088825000, 113588776000, 46686295000],
    "00992.HK": [20591289000, 19411993000, 20861808000, 2165923000],
}


def products(c):
    memory = read(D / "growth-v30/inputs.json")
    if c in memory:
        return {k: v[:2] for k, v in memory[c]["products"].items()}
    if c == "688195.SH":
        return {
            "精密光学": [334448698.40, 208240110.06],
            "光纤": [68639515.68, 44916964.30],
            "光测试": [22541014.91, 6597878.47],
            "其他": [3763511.87, 99033.50],
        }
    if c == "301511.SZ":
        return {
            "电子铜箔": [1307684185.81, 1244282447.57],
            "锂电": [7660744111.81, 6934910314.35],
            "余项": [228133509.25, 178412925.54],
        }
    if c.endswith("HK"):
        a = read(D / "growth-v43/hk.json")[c]
        return {
            k: [1000 * s, 1000 * (s - p if "op" in a else p)]
            for k, s, p in zip(
                a["segments"], a["sales"], a["op"] if "op" in a else a["cost"]
            )
        }
    return {
        "合并篮子": [557860645000, 517969798000]
        if c == "601138.SH"
        else [5995573619.61, 2682984830.53]
    }


def jobs():
    replay = table("growth-v419/逐笔.csv")
    for r in table("growth-v411/path/inputs.csv"):
        c = r["ticker"]
        x = {
            k: float(r[k])
            for k in "tax run cost_rate shares price fx bridge kf sales base_s s0".split()
        }
        expense = float(r["ex"])
        if c.endswith("HK"):
            a = read(D / "growth-v43/hk.json")[c]
            if "op" in a:
                core = sum(a["op"]) - a["hq"] - a["depr_hq"]
                expense = 1 - x["cost_rate"] - core / sum(a["sales"])
            else:
                expense = sum(a["opex"]) / sum(a["sales"])
        x.update(
            name=r["name"],
            balance=facts[c][:4],
            expense=expense,
            normal=float(r["h"]) - float(r["ex"]),
            products=products(c),
            tests=[],
            hist=[],
        )
        if c in ("001309.SZ", "603986.SH"):
            x["hist"] = read(ROOT / f"growth-v418/r2/inputs/{c}.json")["facts"]["hist"]
            for a in replay:
                if (
                    a["code"] == c
                    and a["metric"] == "cash"
                    and a["full"]
                    and a["season"]
                ):
                    x["tests"].append(
                        {
                            k: float(a[k])
                            if k in ("actual", "full", "season", "last")
                            else a[k]
                            for k in "cut origin anchor last_clock target h actual full season last".split()
                        }
                    )
        yield c, x


def publish(results):
    paths = []
    values = []
    tests = []
    hosts = []
    scores = []
    parts = []
    for c, v in results.items():
        hosts.append(
            {k: v[k] for k in ["code", "host", "computed_at", "seconds", "received_at"]}
        )
        for tag, p in v["paths"].items():
            values.append(
                dict(code=c, case=tag, **{k: b for k, b in p.items() if k != "rows"})
            )
            for r in p["rows"]:
                paths.append(dict(code=c, case=tag, **r))
        parts.extend(dict(code=c, **r) for r in v["products"])
        tests.extend(dict(code=c, **r) for r in v["replay"])
        for h in sorted({r["h"] for r in v["replay"]}):
            batch = [r for r in v["replay"] if r["h"] == h]
            for key in ["new", "full", "season", "last"]:
                scores.append(
                    dict(
                        code=c,
                        h=h,
                        model=key,
                        n=len(batch),
                        MAE=mean(abs(r[key] - r["actual"]) for r in batch),
                        sign=sum((r[key] > 0) == (r["actual"] > 0) for r in batch),
                        direction=sum(
                            (r[key] - r["last"]) * (r["actual"] - r["last"]) > 0
                            for r in batch
                        ),
                    )
                )
    write("产品", parts)
    for name, data in zip(
        ["主机", "季度", "反解", "逐笔", "期限"], [hosts, paths, values, tests, scores]
    ):
        write(name, data)


if __name__ == "__main__":
    publish(
        dispatch(
            ROOT / "growth-v420", "eight", worker, jobs(), version="mt1.growth.4.20"
        )
    )


def requirements():
    from . import growth_v420_orders

    items = []
    for code, data in facts.items():
        frozen = read(ROOT / f"growth-v420/eight/inputs/{code}.json")["facts"]
        if code == "00992.HK":
            nine = 21588000000 + 57180323000
        elif code == "01810.HK":
            nine = 315302752000
        else:
            nine = data[4]
        items.append(
            (
                code,
                dict(
                    nine=nine,
                    **{
                        k: frozen[k]
                        for k in "run cost_rate balance s0 sales base_s expense tax kf".split()
                    },
                ),
            )
        )
    result = dispatch(
        ROOT / "growth-v420",
        "orders",
        growth_v420_orders,
        items,
        version="mt1.growth.4.20.orders",
    )
    write(
        "订单门槛",
        [
            dict(code=c, host=v["host"], **r)
            for c, v in result.items()
            for r in v["rows"]
        ],
    )


def annual_check():
    from . import growth_v420_annual

    prior = table("growth-v411/joint/errors.csv")
    annual = table("growth-v411/facts/annual.csv")
    pending = []
    for c in facts:
        old = [a for a in prior if a["ticker"] == c and a["mode"] == "direct"]
        if old:
            history = {
                r["year"]: {
                    k: r[k]
                    for k in ("at_income", "at_balancesheet", "inventories", "revenue")
                }
                for r in annual
                if r["ticker"] == c and r["end"].endswith("1231")
            }
            pending.append((c, dict(annual=history, prior=old)))
    results = dispatch(
        ROOT / "growth-v420",
        "annual",
        growth_v420_annual,
        pending,
        version="mt1.growth.4.20.annual",
    )
    cases = [dict(host=v["host"], **r) for v in results.values() for r in v["rows"]]
    write("年末备货", cases)
    scores = []
    for h in ("1", "2", "3"):
        batch = [r for r in cases if r["h"] == h]
        for method in ("new", "old", "season"):
            scores.append(
                dict(
                    h=h,
                    method=method,
                    n=len(batch),
                    mape=mean(abs(r[method] / r["actual"] - 1) for r in batch),
                    up=sum(
                        (r[method] - r["season"]) * (r["actual"] - r["season"]) > 0
                        for r in batch
                    ),
                )
            )
    write("备货期限", scores)
