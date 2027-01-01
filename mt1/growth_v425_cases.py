"""仅八股和已见反例，不向拟合提供事后记录。"""

from collections import Counter, defaultdict
from datetime import datetime
from .growth_v425_sources import DOC, PREV, ROOT, table, save, read, FREEZE

DATA = ROOT.parent
G31 = DATA / "growth-v31"
G420 = PREV.parent / "growth-v420"
DATE = "%Y%m%d"


def source(key):
    if key == "2021033000824":
        return (
            "20210330",
            "https://www1.hkexnews.hk/listedco/listconews/sehk/2021/0330/2021033000824.pdf",
            "20270101网页核对",
        )
    if key.startswith(("mi", "ln", "01810-")):
        base = (
            DATA / "growth-v420/r2"
            if "-" in key
            else G31 / "hk"
            if key[-2:] in ("25", "26")
            else DATA / "growth-v411/hk"
        )
        info = read(base / (key + ".json"))
        return (
            info["url"].split("/")[-1][:8],
            info["url"],
            info.get("seen") or info["first_seen_at"],
        )
    if key.startswith("1225"):
        r = next(r for r in table(G420 / "公告.csv") if key in r["url"])
        return r["date"].replace("-", ""), r["url"], r["seen"]
    info = read(ROOT / "paper" / (key + ".json"))
    return info["day"].replace("-", ""), info["url"], info["at"]


def timeline(rows):
    chains = defaultdict(list)
    for r in rows:
        day, url, seen = source(r["doc"])
        clock = r["known"] or day
        chains[r["code"], r["chain"]].append(
            dict(r, clock=clock, doc_day=day, seen=seen, url=url + "#page=" + r["page"])
        )
    for group in chains.values():
        prev = None
        for r in sorted(group, key=lambda r: r["clock"]):
            date = datetime.strptime(r["clock"], DATE)
            yield dict(
                r,
                since_previous=(date - prev).days if prev else None,
                at_220630="可见" if r["clock"] <= "20220630" else "后验",
                at_240630="可见" if r["clock"] <= "20240630" else "后验",
            )
            prev = date


def volume():
    # 2024年报p45/220；2025年报p44/200，原材料列用后者同页比较数，残差保留口径差
    for name, unit, old, new in [
        (
            "精密光学元组件",
            "件",
            (63522649.02, 355148338.35, 219926444.37, 56353216.99),
            (87217475.29, 459115827.08, 290445951.12, 76191653.51),
        ),
        (
            "光纤器件",
            "件",
            (1897239, 76063569.48, 47892081.06, 23535824.42),
            (2515691, 96088005.31, 63550228.21, 29498980.31),
        ),
        (
            "光测试仪器",
            "台",
            (383, 13073883.83, 9777840.88, 4440345.79),
            (972, 28472319.25, 13588222.76, 8063098.00),
        ),
    ]:
        q, s, c, m = old
        Q, S, C, M = new
        yield dict(
            name=name,
            unit=unit,
            q0=q,
            q1=Q,
            s0=s,
            s1=S,
            c0=c,
            c1=C,
            material0=m,
            material1=M,
            asp0=s / q,
            asp1=S / Q,
            vol=(Q - q) * s / q,
            price_mix=S - s * Q / q,
            mat_vol=(Q - q) * m / q,
            mat_price_mix=M - m * Q / q,
            rest_cost=(C - M) - (c - m),
            gross_delta=S - C - s + c,
            stock_doc="1222868017 p45/220 → 1225177429 p44/200",
        )


def bridges():
    for c in ("688195.SH", "688256.SH"):
        prev = None
        for r in sorted(table(PREV / "首报.csv"), key=lambda r: r["year"]):
            if r["code"] != c or r["year"] < "2021" or r["reason"]:
                continue
            b = {
                k: float(r[k])
                for k in "s cost sell admin rd fin op dep cap receipt cfo buy".split()
            }
            net = b["op"] + b["fin"]
            gross = b["s"] - b["cost"]
            profit = net - max(net, 0) * 0.2
            dw = b["cap"] - prev if prev is not None else None
            yield dict(
                code=c,
                year=r["year"],
                at=r["at"],
                **b,
                gross=gross,
                other=net - gross + b["sell"] + b["admin"] + b["rd"],
                turn=b["s"] / b["cap"],
                nopat=profit,
                investment=dw,
                economic=profit - dw if dw is not None else None,
                conversion_ex_dep=b["cfo"] - profit - b["dep"],
                cash=b["cfo"] - b["buy"],
                refs=r["refs"],
            )
            prev = b["cap"]


def cases():
    events = list(timeline(table(DOC / "事件底稿.csv")))
    save("事件", events)
    save("原件补缺", (read(p) for p in sorted((ROOT / "paper").glob("*.json"))))
    chains = {(r["chain"], r["code"]) for r in events}
    save(
        "事件覆盖",
        (
            dict(
                cut=cut,
                stage=k,
                den=len(chains),
                chains=len(
                    {
                        (r["chain"], r["code"])
                        for r in events
                        if r["clock"] <= cut and r["stage"] == k
                    }
                ),
            )
            for cut in ("20220630", "20240630", FREEZE)
            for k in sorted({r["stage"] for r in events})
        ),
    )
    save("量价", volume())
    save("经营对账", bridges())
    saves = []
    for r in table(PREV / "八股.csv"):
        s = float(r["sales_15"])
        saves.append(
            dict(
                r,
                remaining_sales=s - float(r["latest_s"]) if r["latest_s"] else None,
                remaining_cash_gt=-float(r["latest_cash"])
                if r["period"] != "26Q3单季"
                else None,
                evidence_count=Counter(x["code"] for x in events)[r["code"]],
            )
        )
    save("八股", saves)
    save(
        "旧反例",
        (
            r
            for r in table(PREV / "逐笔.csv")
            if r["code"] in ("688188.SH", "300903.SZ", "688521.SH")
            and r["window"] == "完整"
            and r["model"] == "近邻"
            and r["h"] == "3"
        ),
    )
    save(
        "旧压力",
        (
            r
            for r in table(PREV / "进出.csv")
            if r["window"] == "完整" and r["split"] == "旧压力"
        ),
    )


if __name__ == "__main__":
    cases()
