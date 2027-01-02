"""面向读者的统计表；从登记表重算，不再请求数据。"""

from collections import Counter
from statistics import median

from .growth_v430_sources import table, DOC, save
from .growth_v430_stats import groups, mean, HORIZONS


def load(name):
    return table(DOC / (name + ".csv"))


def split(a, k):
    return [float(x[k]) for x in a if x.get(k)]


def distributions(rows, columns):
    out = {}
    for k in columns:
        vs = split(rows, k)
        out["n_" + k] = len(vs)
        out["avg_" + k] = mean(vs)
        out["med_" + k] = median(vs) if vs else None
    return out


def summarize():
    raw = load("逐笔")
    lookup = {(x["id"], x["day"]): x for x in raw}

    def eligible(x):
        r = lookup[x["id"], x["day"]]
        return not r["problem"] and r["status"] not in ("重组删失", "退市删失")

    grades = [x for x in load("判卷") if eligible(x)]
    prices = [x for x in load("情景") if not lookup[x["id"], x["day"]]["problem"]]
    quality = []
    for x in load("时点质量"):
        r = lookup[x["id"], x["cutoff"]]
        if not r["problem"] and r["Q"]:
            quality.append(
                dict(
                    x,
                    horizon=r["horizon"],
                    high=int(float(r["G"]) >= 0.15),
                    code=r["code"],
                    sector=r["sector"],
                    ret=r["ret"],
                    hc=r["hc"],
                )
            )
    income, errors, stress, examples, losses = [], [], [], [], []
    for (day, sector, status), items in groups(raw, "day", "initial", "status").items():
        losses.append(
            dict(
                day=day,
                initial=sector,
                status=status,
                n=len(items),
                winners=sum(x["hc"] == "1" for x in items),
                active=sum(not x["problem"] for x in items),
                models=sum(bool(x["G"]) for x in items),
                prices=sum(bool(x["P"]) for x in items),
                common=sum(bool(x["sum"] and x["dynamic"] and x["D"]) for x in items),
                endpoints=sum(bool(x["ret"]) for x in items),
            )
        )
    for (h, high, coverage), items in groups(
        quality, "horizon", "high", "coverage"
    ).items():
        income.append(
            dict(
                horizon=h,
                high=high,
                coverage=coverage,
                n=len(items),
                firms=len({x["code"] for x in items}),
                net_in=sum(x["financing"] == "净流入" for x in items),
                draw=sum(x["draw"] == "消耗现金" for x in items),
                support=sum(x["external_support"] == "1" for x in items),
                no_ap=sum(v <= 0 for v in split(items, "net_ex_ap_increase")),
                ap_n=len(split(items, "net_ex_ap_increase")),
                **distributions(
                    items,
                    (
                        "Q",
                        "ap_days_change",
                        "growth_s",
                        "op_ratio",
                        "cap_ratio",
                        "hc",
                        "ret",
                        "asset_efficiency",
                        "incremental_return",
                    ),
                ),
            )
        )
    for (h, case), items in groups(prices, "horizon", "case").items():
        stress.append(
            dict(
                horizon=h,
                case=case,
                n=len(items),
                positive=sum(x > 0 for x in split(items, "P")),
                outside=sum(x["margin_flag"] == "带外" for x in items),
                missing_debt=sum(bool(x["debt_missing"]) for x in items),
                **distributions(items, ("required", "scale", "P", "terminal_fraction")),
            )
        )
    for h in HORIZONS:
        for kind in ("error", "exante", "surprise"):
            for v in ("growth", "op", "net"):
                k = kind + "_" + v
                data = [x for x in grades if x["horizon"] == h and x.get(k)]
                results = split(data, k)
                errors.append(
                    dict(
                        horizon=h,
                        measure=k,
                        n=len(data),
                        firms=len({x["code"] for x in data}),
                        positive=sum(a > 0 for a in results),
                        negative=sum(a < 0 for a in results),
                        avg=mean(results),
                        med=median(results) if results else None,
                        mae=mean([abs(a) for a in results]),
                    )
                )
                if data:
                    for sign, op in (("最低", min), ("最高", max)):
                        x = op(data, key=lambda a: float(a[k]))
                        r = lookup[x["id"], x["day"]]
                        examples.append(
                            dict(
                                measure=k,
                                direction=sign,
                                value=x[k],
                                id=x["id"],
                                name=x["name"],
                                day=x["day"],
                                sector=r["sector"],
                                horizon=h,
                                hc=r["hc"],
                                ret=r["ret"],
                                relative=r["relative"],
                            )
                        )
    for name, rows in (
        ("质量分层", income),
        ("误差", errors),
        ("极端", examples),
        ("敏感", stress),
        ("流失", losses),
    ):
        save(name, rows)
    print(Counter(x["status"] for x in load("分母")))


if __name__ == "__main__":
    summarize()
