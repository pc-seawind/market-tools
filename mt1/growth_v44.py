"""V4.4 高增长检验。经营情景不同于同业分布，不作概率拼接。"""

import sys
from collections import Counter
from pathlib import Path
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .growth_v31 import save
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_v216 import dispatch
from . import growth_v44_worker as worker

VERSION = "mt1.growth.4.4"


def scenarios(c, a, b, f, old, mu, sellers):
    out = []

    def add(key, s, prices=(1.0,), q4=None, **extra):
        for p in prices:
            out.append(
                dict(
                    id=key,
                    sales=s,
                    q4=b["q4"] if q4 is None else q4,
                    price_factor=p,
                    **extra,
                )
            )

    if c == "301511.SZ":
        for label, scale in [("existing", 0), ("half", 0.5), ("full", 1)]:
            level = a["capacity"] + scale * a["project"]
            for d, fee, metal in [
                ("same", 0, 0),
                ("copper", 0, 10000),
                ("premium", 5000, 0),
            ]:
                add(label + "_" + d, [None] * 3, tons=[level] * 3, metal=metal, fee=fee)
        return out

    # 2028年AI服务器出货量预测不等于厂商收入，另列只作用于驱动部分的条件。
    def second(s):
        return (
            s + 0.08 * (s - f["base"] * (1 - b["engine"] / f["run"]))
            if c in ["601138.SH", "688256.SH"]
            else s
        )

    add("delivery", [old, second(old), second(old)])
    add("peer", [mu] * 3)
    for row in sellers:
        val = row["r27"]
        add("broker_" + row["broker"], [val, second(val), second(val)])
    if c == "688256.SH":
        y0, yt, ye = a["cumulative"]
        for label, start in [("incentive", y0), ("carry26", f["base"])]:
            add(
                label,
                [yt - start, ye - yt, ye - yt],
                (1.0, 0.97, 1.10),
                start - b["nine"],
            )
        for row in sellers:
            s = row["r27"]
            add(
                "combo_" + row["broker"],
                [s, ye - y0 - s, ye - y0 - s],
                q4=y0 - b["nine"],
            )
    elif c == "688195.SH":
        add("incentive", a["goals"], (1.0, 0.97, 1.10))
    return out


def run(data, out):
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        if not (out / "registration.json").exists():
            info = read(DOC / "growth-v43/anchors.json")
            inputs = read(DOC / "growth-v40/inputs.json")
            sales = read(DOC / "growth-v34/assumptions.json")
            mu = {
                a["ticker"]: float(a["sales"])
                for a in table(data / "check/expectations.csv")
            }
            forecasts = read(DOC / "growth-v31/analysts.json")
            work = {}
            for c, a in info.items():
                details = sales[c]["firm"]
                params = inputs[c]
                f = params["f"]
                cases = scenarios(
                    c,
                    a,
                    details,
                    f,
                    params["cases"]["reprice"]["sales"],
                    mu[c],
                    [k for k in forecasts if k["ticker"] == c and k["r27"]],
                )
                for s in cases:
                    key = "-".join((c, s["id"], str(s["price_factor"])))
                    work[key] = dict(
                        ticker=c, f=f, assets=a, details=details, scenarios=[s]
                    )
            atomic_json(out / "drivers.json", work)
            atomic_json(
                out / "registration.json",
                dict(
                    at=now(),
                    v=VERSION,
                    mode="独立压力；按现金能力和扩产输入约束三年经营路径，不按结果择参",
                    fiscal="自然年2027–29",
                    pricing="20261229",
                    anchor="Q3速率、26E基数、V4.2股本现金债、V4.3同行及单一发行人考核；10%/20%对照，8%/12%与15%/30%交叉",
                ),
            )
        jobs = read(out / "drivers.json")
        results = dispatch(out, "capacity", worker, list(jobs.items()), version=VERSION)
        for name in ["plan", "estimate", "baskets"]:
            save(out / (name + ".csv"), [a for v in results.values() for a in v[name]])
        stats = dict(
            at=now(),
            version=VERSION,
            paths=len(jobs),
            devices=Counter(v["host"] for v in results.values()),
        )
        atomic_json(out / "published.json", stats)
        print(stats)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
