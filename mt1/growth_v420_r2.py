"""R2 新分支，沿用已完成旧结果。"""

from pathlib import Path

from . import growth_v418_r2_worker as old
from . import growth_v420_r2_testpath as testpath
from .growth_v418_r2 import prepare
from .growth_v420 import ROOT, dispatch, facts, read
from .growth_v420_r2_collect import A, R, cols

OUT = Path("docs/growth-v420/r2")


def histories():
    panel = {}
    for k in cols:
        data = read(R / f"{k}.json")
        panel[k] = read(R / f"base-{k}.json") + [
            dict(a, url=data["url"], seen=data["seen"])
            for a in data["body"]["result"]["data"]
        ]
    for code, start in zip(A, [2021, 2023, 2020, 2020]):
        sample = dict(
            hist=[dict(i=i) for i in range(4 * start, 8107)], source="", a={}, prices={}
        )
        yield code, dict(hist=prepare(code, sample, panel, {})["hist"])


def quarterly():
    return dispatch(
        R,
        "quarter",
        old,
        histories(),
        layers=(testpath,),
        version="mt1.growth.4.20.r2.quarter",
    )


def drivers(c, x):
    """收入权重、成本权重分开，联想用增量分部经营贡献对接集团。"""
    from .growth_v420 import D

    s = x["run"] / 4
    cost = s * x["cost_rate"]
    part = x["products"]
    total_s = sum(a for a, b in part.values())
    total_c = sum(b for a, b in part.values())
    base = {k: (s * a / total_s, cost * b / total_c) for k, (a, b) in part.items()}
    focus = set()
    if c == "688256.SH":
        focus = set(base)
        g = (27e9 / x["run"], 59.5e9 / x["run"])
    elif c == "688195.SH":
        focus = set(base)
        g = (1.8e9 / x["run"], 2.7e9 / x["run"])
    elif c == "301511.SZ":
        focus = {"电子铜箔", "锂电"}
        g = (195000 / (46000 * 4),) * 2
    elif c == "601138.SH":
        base = {
            "前五": (s * 0.6201, cost * 0.6201),
            "其余": (s * 0.3799, cost * 0.3799),
        }
        focus = {"前五"}
        g = (1.285,) * 2
    elif c in ("001309.SZ", "603986.SH"):
        focus = {"固态硬盘"} if c == "001309.SZ" else {"存储芯片"}
        previous = read(ROOT / f"growth-v418/r2/inputs/{c}.json")["facts"]["hist"][-2]
        g = (s / previous["sales"],) * 2
    elif c == "01810.HK":
        h = read(D / "growth-v43/hk.json")[c]
        revenue, amt = base.pop("汽车、AI及创新")
        ratio = h["automotive"] * 1000 / revenue
        base["汽车"] = (revenue * ratio, amt * ratio)
        base["创新其余"] = (revenue * (1 - ratio), amt * (1 - ratio))
        focus = {"汽车"}
        g = (50000 * 3 / h["autos"],) * 2
    elif c == "00992.HK":
        h = read(D / "growth-v43/hk.json")[c]
        a = h["sales"][1] * 1000
        b = a * (1 - x["expense"]) - h["op"][1] * 1000
        base = {"ISG": (a, b), "其余净额含抵销": (s - a, cost - b)}
        focus = {"ISG"}
        g = (h["sales"][1] / (h["sales_h1"][1] - h["sales"][1]),) * 2
    return {
        k: dict(
            sales=a,
            cost=b,
            exposed=k in focus,
            **{"27": g[0] if k in focus else 1, "28": g[1] if k in focus else 1},
        )
        for k, (a, b) in base.items()
    }


def business():
    from . import growth_v420_r2_worker

    def stream():
        for c in facts:
            x = read(ROOT / f"growth-v420/eight/inputs/{c}.json")["facts"]
            yield (
                c,
                dict(
                    parts=drivers(c, x),
                    **{
                        k: x[k]
                        for k in "run cost_rate expense tax kf normal shares fx bridge price sales base_s balance".split()
                    },
                ),
            )

    return dispatch(
        R,
        "business",
        growth_v420_r2_worker,
        stream(),
        version="mt1.growth.4.20.r2.business",
    )


def save(name, rows):
    import csv

    with (OUT / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def collect_tables():
    import html
    import json

    from .data import atomic_json
    from .growth_v420_orders import delay_path

    notices = []
    requests = []
    for p in sorted(R.glob("*.json")):
        if p.stem.startswith("base-"):
            continue
        d = read(p)
        requests.append(
            dict(
                key=p.stem,
                url=d["url"],
                seen=d["seen"],
                result=d["status"] if "status" in d else d["ok"],
            )
        )
        if p.stem not in facts:
            continue
        b = d["body"]
        if p.stem.endswith("HK"):
            for a in json.loads(b["result"]):
                notices.append(
                    dict(
                        code=p.stem,
                        date=a["DATE_TIME"],
                        title=html.unescape(a["TITLE"]),
                        url="https://www1.hkexnews.hk" + a["FILE_LINK"],
                        seen=d["seen"],
                    )
                )
        else:
            for a in b["data"]["list"]:
                notices.append(
                    dict(
                        code=p.stem,
                        date=a["notice_date"][:10],
                        title=a["title"],
                        url="https://data.eastmoney.com/notices/detail/"
                        + p.stem[:6]
                        + "/"
                        + a["art_code"]
                        + ".html",
                        seen=d["seen"],
                    )
                )
    save("目录", notices)
    save("请求", requests)
    save(
        "缓存来源",
        [
            dict(
                table=k,
                code=a["SECUCODE"],
                end=a["REPORT_DATE"],
                seen=a["seen"],
                url=a["url"],
            )
            for k in cols
            for a in read(R / f"base-{k}.json")
        ],
    )
    for field, name in [
        ("rows", "季度回放"),
        ("scores", "期限"),
        ("skipped", "不可回放"),
    ]:
        save(
            name,
            [
                dict(code=c, **a)
                for c in A
                for a in read(R / f"quarter/results/{c}.json")[field]
            ],
        )
    save(
        "公告时钟",
        [
            dict(code=c, **a)
            for c in A
            for a in read(R / f"quarter/inputs/{c}.json")["facts"]["hist"]
        ],
    )
    hk_codes = [c for c in facts if c.endswith("HK")]
    save(
        "港股季度",
        [
            dict(code=c, **a)
            for c in hk_codes
            for a in read(R / f"hk/inputs/{c}.json")["facts"]["hist"]
        ],
    )
    for field, name in [("rows", "港股回放"), ("scores", "港股期限")]:
        save(
            name,
            [
                dict(code=c, **a)
                for c in hk_codes
                for a in read(R / f"hk/results/{c}.json")[field]
            ],
        )
    hosts = []
    runs = {}
    for stage in ("quarter", "business", "hk"):
        if not (R / stage).exists():
            continue
        runs[stage] = {
            k: [read(p) for p in sorted((R / stage / k).glob("*.json"))]
            for k in ("runs", "hosts")
        }
        for p in sorted((R / stage / "results").glob("*.json")):
            d = read(p)
            hosts.append(
                dict(
                    stage=stage,
                    **{
                        k: d[k]
                        for k in (
                            "code",
                            "host",
                            "computed_at",
                            "seconds",
                            "received_at",
                        )
                    },
                )
            )
    save("主机", hosts)
    atomic_json(OUT / "运行.json", runs)
    parts = []
    paths = []
    sums = []
    drivers_in = []
    delays = []
    yearly = []
    for c in facts:
        x = read(R / f"business/inputs/{c}.json")["facts"]
        for k, v in x["parts"].items():
            drivers_in.append(dict(code=c, part=k, **v))
        flat = read(ROOT / f"growth-v420/eight/results/{c}.json")["paths"]["基准"]
        business_cases = read(R / f"business/results/{c}.json")["paths"]
        for tag, case in business_cases.items():
            parts.extend(dict(code=c, case=tag, **a) for a in case["detail"])
            paths.extend(dict(code=c, case=tag, **a) for a in case["rows"])
            sums.append(
                dict(
                    code=c,
                    case=tag,
                    **{k: v for k, v in case.items() if k not in ("detail", "rows")},
                    price=x["price"],
                    vs_flat=case["value"] - flat["value"],
                    vs_old=case["value"] - business_cases["旧线"]["value"],
                    **{
                        y + key: sum(a[k] for a in case["rows"][i : i + 4])
                        for y, i in [("27", 0), ("28", 4)]
                        for key, k in [("收入", "sales"), ("现金", "free")]
                    },
                )
            )
        orders = read(ROOT / f"growth-v420/orders/results/{c}.json")["rows"]
        items = list(delay_path(orders, [0] + [15] * 8))
        delays.extend(dict(code=c, **a) for a in items)
        for y, i in [(27, 1), (28, 5)]:
            batch = items[i : i + 4]
            yearly.append(
                dict(
                    code=c,
                    year=y,
                    base=sum(a["net"] for a in batch),
                    opening=items[i - 1]["extra_ar"],
                    closing=batch[-1]["extra_ar"],
                    sustained=sum(a["sustained"] for a in batch),
                )
            )
    for n, r in [
        ("产品", parts),
        ("驱动", drivers_in),
        ("经营", paths),
        ("对照", sums),
        ("持续延收", delays),
        ("跨年", yearly),
    ]:
        save(n, r)
    pairs = []
    from .growth_v420_market import event

    quotes = read(ROOT / "growth-v420/quotes.json")["q"]
    for c, key, date, fy, vals in [
        ("00992.HK", "ln", "20261014", 2027, [100129, 113349, 125912]),
        ("01810.HK", "mi", "20261102", 2026, [437686, 462494, 517984]),
    ]:
        a = read(R / f"{key}.json")
        b = read(Path("docs/growth-v43/notes-hk.json"))[c]
        first = event(quotes[c], date)
        last = event(quotes[c], b["date"].replace("-", ""))
        for j, n in enumerate(["origin", "next", "later"]):
            pairs.append(
                dict(
                    code=c,
                    org=b["broker"],
                    year=fy + j,
                    end=b["period"],
                    unit=b["unit"],
                    old_date=date,
                    old_seen=a["seen"],
                    old_url=a["url"],
                    old_sales=vals[j],
                    date=b["date"],
                    seen=b["read_bj"],
                    url=b["url"],
                    sales=b[n],
                    change=b[n] / vals[j] - 1,
                    start=first["post"],
                    end_price_day=last["post"],
                    p0=first["p1"],
                    p1=last["p1"],
                    move=last["p1"] / first["p1"] - 1,
                )
            )
    save("港股修订", pairs)


def hk_history(c):
    import re
    from datetime import datetime

    mi = c == "01810.HK"
    out = []
    for i in range(2023 * 4 + (0 if mi else 1), 8107):
        y, q = divmod(i, 4)
        if i == 8106:
            path = ROOT / ("growth-v31/hk/mi26" if mi else "growth-v31/hk/ln26")
        elif mi and q == 3 or not mi and q == 0:
            key = y % 100 - (0 if mi else 1)
            path = (
                ROOT
                / ("growth-v411/hk" if key < 25 else "growth-v31/hk")
                / (("mi" if mi else "ln") + str(key))
            )
        else:
            path = R / (c[:5] + "-" + str(y + (q == 3)) + ("05", "08", "11", "02")[q])
        meta = read(path.with_suffix(".json"))
        lines = path.with_suffix(".txt").read_text().splitlines()
        ann = meta.get("ann")
        if ann:
            ann = datetime.strptime(ann[:10], "%d/%m/%Y").strftime("%Y%m%d")
        else:
            ann = meta["url"].split("/")[-1][:8]
        refs = []

        def num(pattern, decimal=False):
            for n, l in enumerate(lines, 1):
                if not re.match(pattern, l.strip(), re.I):
                    continue
                found = re.search(
                    r"\(?[0-9][0-9,]*\.\d\)?"
                    if decimal
                    else r"\(?\d{1,3}(?:,\d{3})+\)?",
                    l,
                )
                if found:
                    refs.append(n)
                    token = found[0]
                    return (
                        (-1 if token.startswith("(") else 1)
                        * float(token.strip("()").replace(",", ""))
                        * (1e6 if decimal else 1000)
                    )
            raise ValueError((path, pattern))

        inv = num("Inventories +")
        ar = num("Trade (?:and notes )?receivables +")
        if mi:
            cf = num("Net cash .*operating activities", True)
            op = num("Operating profit", True)
            if i < 8097:
                cap = num("Capital expenditures +", True)
            else:
                n = next(
                    n
                    for n, l in enumerate(lines)
                    if l.strip() == "Capital expenditures"
                )
                cap = num(
                    "Total +"
                    + re.escape(
                        next(
                            l for l in lines[n + 1 : n + 7] if l.startswith("Total")
                        ).split()[1]
                    ),
                    True,
                )
        else:
            cf = num("Net cash generated from operating activities")
            cap = -sum(
                num(k)
                for k in [
                    "Purchase of property, plant and equipment",
                    "Payment for construction-in-progress",
                    "Payment for intangible assets",
                ]
            )
            op = num(r"Operating (?:profit|\(loss\)/profit) +3 +")
        fiscal = not mi and q != 1
        prev = out[-1] if fiscal else None
        cfo = cf - prev["raw_cfo"] if prev else cf
        capex = cap - prev["raw_capex"] if prev else cap
        if not mi and q == 0:
            op -= sum(a["op"] for a in out[-3:])
        out.append(
            dict(
                i=i,
                q=f"{y}Q{q + 1}",
                ann=ann,
                seen=meta["seen"] if "seen" in meta else meta["first_seen_at"],
                url=meta["url"],
                lines=str(refs),
                inv=inv,
                ar=ar,
                op=op,
                raw_cfo=cf,
                raw_capex=cap,
                cfo=cfo,
                capex=capex,
                cash=cfo - capex,
                break_before=(not mi and i == 8101) or (mi and i == 8095),
            )
        )
    return out


def hk():
    from . import growth_v420_r2_hk

    return dispatch(
        R,
        "hk",
        growth_v420_r2_hk,
        [(c, dict(hist=hk_history(c))) for c in facts if c.endswith("HK")],
        version="mt1.growth.4.20.r2.hk",
    )


if __name__ == "__main__":
    quarterly()
    business()
    hk()
    collect_tables()
