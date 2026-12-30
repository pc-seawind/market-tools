"""二年后零增长辨识：单独看市场价格依赖毛利扩张还是收入增长。"""

if __package__:
    import sys
    from pathlib import Path
    from collections import Counter
    from .growth_v417 import read, write48, base, dispatch
    from . import growth_v417_reverse as back
    from .growth_v417_reverse import flat417


def calculate(x, flow=None, perpetuity=None):
    out = []
    for row in x["sample"]:
        a = dict(row, kind="gross")
        g1, g2 = a["g27"], a["g28"]
        b1, b2 = min(g1, g1 / 2), min(g2, g2 / 2)
        d = dict(ticker=a["ticker"])
        for label, m in (("ttm", a["gm"]), ("history", a["h"])):
            for typ, r1, r2, w, days in [
                ("link", g1, g2, 0.1, 0),
                ("mid", b1, b2, 0.1, 0),
                ("delay", b1, b2, 0.12, 30),
            ]:
                t = flat417(a, r1, r2, m, w, days)
                d[typ + "_" + label] = t["v"] if t else None
        out.append(d)
    return dict(code=x["code"], out=out)


if __name__ == "__main__" and __package__:
    from . import growth_v417_cross as worker

    root = Path(sys.argv[1])
    import csv

    screen = {
        z["ticker"]: z
        for z in csv.DictReader((root / "screen.csv").open(encoding="utf-8-sig"))
    }
    firms = []
    for row in read(root / "prepared.json")["firms"]:
        v = screen[row["ticker"]]
        if v["g27"] and v["g28"]:
            firms.append(dict(row, g27=float(v["g27"]), g28=float(v["g28"])))
    jobs = [
        (f"stable{k:05d}", dict(sample=firms[k : k + 100]))
        for k in range(0, len(firms), 100)
    ]
    results = dispatch(
        root, "stable", base, jobs, layers=(back, worker), version="growth.v4.17.1"
    )
    print(Counter(z["host"] for z in results.values()))
    write48(root / "stable.csv", [t for z in results.values() for t in z["out"]])
