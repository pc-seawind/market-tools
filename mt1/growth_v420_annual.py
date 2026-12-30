"""年末备货覆盖：若存货随下一年销售同比例扩张，保持上一年库存销售比。"""


def calculate(x, flow=None, perpetuity=None):
    out = []
    h = x["annual"]
    for a in x["prior"]:
        year = int(a["year"])
        cut = a["cut"]
        prev = h.get(str(year - 1))
        now = h[str(year)]
        if (
            prev is None
            or max(
                prev["at_income"],
                prev["at_balancesheet"],
                now["at_income"],
                now["at_balancesheet"],
                a["last"],
            )
            > cut
        ):
            continue
        target = h[str(year + int(a["horizon"]))]
        s = float(now["revenue"])
        # 一次性水平变动，不把库存增幅做多年复利
        out.append(
            dict(
                code=x["code"],
                year=year,
                cut=cut,
                anchor_seen=max(now["at_income"], now["at_balancesheet"]),
                h=a["horizon"],
                target_seen=target["at_income"],
                actual=float(target["revenue"]),
                season=s,
                old=float(a["s"]),
                new=s * float(now["inventories"]) / float(prev["inventories"]),
                old_stock=prev["inventories"],
                stock=now["inventories"],
            )
        )
    return dict(code=x["code"], rows=out)
