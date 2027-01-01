"""开发独算：从行指针取原币金额，复建新增组、依登记训练参数重排邻居、复算经营结果。"""

import math
from statistics import fmean


def extra(a, b, x, fit):
    # B 用登记向量（含424阶段）；T/O/L 不取模型导出值。
    def ratio(p, k):
        if p.get(k) is not None:
            return p[k] / p["s"]

    def delta(k):
        if a.get(k) is not None and b.get(k) is not None:
            return ratio(b, k) - ratio(a, k)

    s = b["s"]
    ds = s - a["s"]
    res = dict(
        x,
        Tdev=ratio(b, "r_and_d"),
        Tdr=delta("rd"),
        Tcollect=delta("receipt"),
        Tdev_change=delta("r_and_d"),
        Tsales=ds / a["rd"] if a.get("rd") else None,
        Tgross=(ds - b["cost"] + a["cost"]) / a["rd"] if a.get("rd") else None,
    )
    for k in (
        "advance",
        "contract_assets",
        "cip_one",
        "fix_assets_one",
        "pre",
        "ar",
        "inv",
        "buy",
    ):
        if k not in ("pre", "ar", "inv", "buy"):
            res["O" + k] = ratio(b, k)
        res["Od_" + k] = delta(k) if a.get("basis" + k) == b.get("basis" + k) else None
    pivot, parts, margins = fit
    z = math.log(s) - pivot
    c, v, zero = parts[int(z > 0)]
    gm = next((v for k, v in margins.items() if x[k]), None)
    res.update(
        Ostock_cash=delta("wc"),
        Ldturn=s / b["cap"] - a["s"] / a["cap"],
        Ldf=delta("fees"),
        Lslope=(b["op"] - a["op"]) / ds if ds else None,
        Lscale=1 - (b["cost"] + b["fees"]) / s,
        Ldep=ratio(b, "dep"),
        Lsell=ratio(b, "sell"),
        Ladmin=ratio(b, "admin"),
        Lddep=delta("dep"),
        Lhinge=max(0, z),
        Ldist=z - zero if zero is not None else None,
        Lnormal=c + v * z if c is not None else None,
        Lbe=(s - b["cost"] - b["op"]) / s / gm if gm and gm > 0 else None,
    )
    for k in (
        "invest_income",
        "fv_value_chg_gain",
        "asset_disp_income",
        "oth_income",
        "impairment",
        "credit",
    ):
        res["L" + k] = ratio(b, k)
    return res


def measure425(rows):
    s = rows[-1]["s"]
    op = rows[-1]["op"]
    cf = [r["cfo"] - r["buy"] for r in rows[1:]]
    high = s >= rows[0]["s"] * 1.15**3
    good = all(y["op"] * 0.8 > 0.1 * x["cap"] for x, y in zip(rows, rows[1:]))
    return dict(
        s=s,
        op=op,
        cash=cf[-1],
        high=high,
        positive=sum(cf) > 0,
        hc=high and sum(cf) > 0,
        joint=high and good and sum(cf) > 0,
        persist=good,
        funded=min(sum(cf[:n]) for n in (1, 2, 3)) >= 0,
        stall=op < 0 or s < rows[0]["s"],
    )


def calculate(x, flow=None, perpetuity=None):
    results = []
    vectors = x["raw"]
    for case in x["cases"]:
        path = []
        for step in x["steps"]:

            def normalized(ident):
                terms = extra(*vectors[ident], step["scale"])
                return [
                    (terms[k] if terms[k] is not None else fill) / sd
                    for k, (fill, _, sd) in step["params"].items()
                ]

            cur = normalized(case["id"])

            def dist(ident):
                return sum((i - j) ** 2 for i, j in zip(cur, normalized(ident)))

            selected = sorted(step["members"], key=dist)[:12]
            donors = [step["members"][i] for i in selected]
            s = case["s"] * math.prod(
                p["s"] / vectors[k][1]["s"] for k, p in zip(selected, donors)
            ) ** (1 / 12)
            projected = {
                k: s * fmean(p[k] / p["s"] for p in donors)
                for k in ("op", "cap", "cfo", "buy")
            }
            path.append(dict(s=s, neighbors=";".join(selected), **projected))
        a = measure425(case["actual"])
        p = measure425(path)
        loss = sum(abs(p[k] - a[k]) for k in ("s", "op", "cash")) / (3 * case["s"])
        results.append(
            dict(id=case["id"], group=case["group"], path=path, a=a, p=p, loss=loss)
        )
    return dict(code=x["code"], cases=results)


def run():
    from collections import defaultdict
    from ast import literal_eval
    from .growth_v425 import receipt
    from .growth_v425_sources import ROOT, DOC, PREV, table, save, lock
    from .growth_v424_worker import REQUIRED, DETAIL, OPTIONAL
    from .growth_v425_dispatch import dispatch
    from . import growth_v425_audit as worker

    source = {r["id"]: r for d in [PREV, DOC] for r in table(d / "原始版本.csv")}
    fields = REQUIRED | DETAIL | OPTIONAL

    def point(r, yr):
        p = {}
        for ref in (r["refs"] + ";" + r.get("extra_refs", "")).strip(";").split(";"):
            k, key = ref.split(":", 1)
            row = source[key]
            assert row["clock"] <= (r.get("cut") or r["at"])
            p[k] = float(row[fields.get(k, k)]) / 1e8
        p["cap"] = p["assets"] - p["bank"] - p["ap"]
        for alias, src in [
            (
                "advance",
                "contract_liab"
                if yr >= 2020 or "contract_liab" in p
                else "adv_receipts",
            ),
            ("cip_one", "cip_total" if "cip_total" in p else "cip"),
            (
                "fix_assets_one",
                "fix_assets_total" if "fix_assets_total" in p else "fix_assets",
            ),
        ]:
            p["basis" + alias] = src
            p[alias] = p.get(src)
        if "sell" in p and "admin" in p:
            p["fees"] = p["sell"] + p["admin"]
        if {"inv", "ar", "pre"} <= p.keys():
            p["wc"] = p["ar"] + p["inv"] + p["pre"] - p["ap"]
        return p

    def key(r):
        return r["code"] + ":" + r["year"]

    def main(r):
        return r["split"] == "晚" and r["h"] == "3" and r["model"] == "BTOL"

    anchors = {
        (key(r), r["offset"]): point(r, int(r["year"]) - int(r["offset"] == "a"))
        for r in table(DOC / "截面.csv")
        if r["offset"] != "z"
    }
    real = {
        key(r): point(r, int(r["year"]))
        for r in table(DOC / "首报.csv")
        if not r["reason"]
    }
    base = {
        r["id"]: {k: float(v) if v else None for k, v in r.items() if k.startswith("B")}
        for r in table(DOC / "领先输入.csv")
    }
    plans = {(r["cut"], int(r["t"])): r for r in table(DOC / "训练切分.csv")}
    checks = {
        key(r): r for r in table(DOC / "逐笔.csv") if main(r) and r["common"] == "1"
    }
    annual = {
        (key(r), int(r["t"])): r
        for r in table(DOC / "年度路径.csv")
        if r["model"] == "BTOL" and key(r) in checks
    }
    batches = defaultdict(list)
    for ident, r in checks.items():
        batches[r["cut"], r["group"]].append(ident)

    def amount(ident, t):
        code, y = ident.split(":")
        return {
            k: real[code + ":" + str(int(y) + t)][k]
            for k in ("s", "op", "cfo", "buy", "cap")
        }

    def jobs():
        for i, ((cut, group), keys) in enumerate(batches.items()):
            pool = set(keys)
            steps = []
            for t in range(1, 5):
                r = plans[cut, t]
                ids = r["ids"].split(";")
                pool.update(ids)
                steps.append(
                    dict(
                        params=literal_eval(r["params"]),
                        scale=literal_eval(r["scale"]),
                        members={k: amount(k, t) for k in ids},
                    )
                )
            raw = {k: [anchors[k, "a"], anchors[k, "b"], base[k]] for k in sorted(pool)}
            cases = [
                dict(
                    group=group,
                    id=k,
                    s=raw[k][1]["s"],
                    actual=[amount(k, t) for t in range(1, 5)],
                )
                for k in keys
            ]
            yield f"{cut}-{i}", dict(raw=raw, steps=steps, cases=cases)

    with lock(ROOT, blocking=False):
        data = dispatch(ROOT, "audit", worker, jobs(), version="425.audit.1")
        receipt("audit", data)
        lines = []
        summary = []
        rows = [item for d in data.values() for item in d["cases"]]
        for d in data.values():
            for item in d["cases"]:
                ident = item["id"]
                for t, p in enumerate(item["path"], 1):
                    orig = annual[ident, t]
                    assert p["neighbors"] == orig["neighbors"], (ident, t)
                    for k in ("s", "op", "cap", "cfo", "buy"):
                        assert math.isclose(p[k], float(orig[k]), abs_tol=1e-8), (
                            ident,
                            t,
                            k,
                        )
                    lines.append(
                        dict(
                            id=ident,
                            group=item["group"],
                            t=t,
                            host=d["host"],
                            loss=item["loss"],
                            cash=p["cfo"] - p["buy"],
                            delta=p["cfo"] - p["buy"] - float(orig["cash"]),
                            **p,
                        )
                    )
                for side in ("a", "p"):
                    for k, v in item[side].items():
                        assert math.isclose(
                            v, float(checks[ident][side + "_" + k]), abs_tol=1e-8
                        )
                assert abs(item["loss"] - float(checks[ident]["loss"])) < 1e-8
        for band in ["交集"] + sorted({"group=" + r["group"] for r in rows}):
            subset = [
                r for r in rows if band == "交集" or band == "group=" + r["group"]
            ]
            s = dict(
                band=band, n=len(subset), loss_mae=fmean(r["loss"] for r in subset)
            )
            for k in ("s", "op", "cash"):
                s[k + "_mae"] = fmean(abs(r["a"][k] - r["p"][k]) for r in subset)
            z = next(
                r for r in table(DOC / "误差.csv") if main(r) and r["band"] == band
            )
            assert all(
                math.isclose(v, float(z[k]), abs_tol=1e-8)
                for k, v in s.items()
                if k != "band"
            )
            for r in table(DOC / "识别.csv"):
                k = r["label"]
                if main(r) and r["band"] == band and k in subset[0]["a"]:
                    for v in ("tp", "fp", "tn", "fn"):
                        count = sum(
                            ("t" if q["a"][k] == q["p"][k] else "f")
                            + ("p" if q["p"][k] else "n")
                            == v
                            for q in subset
                        )
                        assert count == int(r[v])
                        s[k + "_" + v] = count
            summary.append(s)
        assert len(summary) >= 3
        save("独算逐年", lines)
        save("独算汇总", summary)


if __name__ == "__main__" and __package__:
    run()
