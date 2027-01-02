"""开发期独算：仅读原行、月表、模型参数与预测，不调用模型或427时序实现。"""

from collections import defaultdict
from decimal import Decimal
import json
from statistics import median
from math import isclose
from .growth_v428_sources import DOC, R2, table, save

FLOW = ["revenue", "operate_profit", "n_cashflow_act", "c_pay_acq_const_fiolta"]
END = ["0331", "0630", "0930", "1231"]
ANCHORS = ["000063.SZ", "002241.SZ", "601231.SH"]
CASES = ["002387.SZ", "603005.SH", "688138.SH"]
DAY = "20240101"


def quarter_index(d):
    return (int(d[:4]) - 2021) * 4 + END.index(d[4:])


def ledger(rows, day, first=False):
    number = Decimal if first else float
    cells = defaultdict(lambda: defaultdict(dict))
    for x in rows:
        if (
            not x["clock"]
            or max(x["end_date"], x["clock"]) > day
            or x["end_date"][4:] not in END
        ):
            continue
        if first and x["report_type"] != "1":
            continue
        i = quarter_index(x["end_date"])
        for k in FLOW + [
            "inventories",
            "accounts_receiv",
            "c_fr_sale_sg",
            "contract_liab",
        ]:
            if x[k]:
                cells[i][k].setdefault(x["clock"], {})[number(x[k])] = x["ref"]
    result = {}
    refs = {}
    for i, cols in cells.items():
        result[i] = {}
        ref = []
        for k, hist in cols.items():
            v = hist[(min if first else max)(hist)]
            if len(v) == 1:
                val, key = next(iter(v.items()))
                result[i][k] = val / 100_000_000
                ref.append(key)
        refs[i] = ",".join(ref)
    return result, refs


def single(cells, i):
    x = cells.get(i, {})
    p = cells.get(i - 1, {}) if i % 4 else dict.fromkeys(FLOW + ["c_fr_sale_sg"], 0)
    if not all(k in x and k in p for k in FLOW):
        return None
    s, op, cf, buy = (x[k] - p[k] for k in FLOW)
    return [s, op, cf - buy]


def independent(rows, code):
    cells, ids = ledger(rows, "20210630")
    v = {i: single(cells, i) for i in range(-5, 1)}
    g = v[0][0] / v[-4][0] - 1
    prev = v[-1][0] / v[-5][0] - 1
    trend = min(0.5, max(-0.5, g + (g - prev) / 2))
    for j in range(1, 16):
        decay = 2 ** (-((j - 1) // 4))
        y = v[j - 4]
        s = y[0] * (1 + trend * decay)
        v[j] = [s] + [
            s * (y[k] / y[0] + decay * (v[0][k] / v[0][0] - v[-4][k] / v[-4][0]) / 2)
            for k in (1, 2)
        ]
    known = {0}
    trail = []
    for d in sorted({x["clock"] for x in rows if "20210630" < x["clock"] <= DAY}):
        cells, refs = ledger(rows, d)
        active = {i: single(cells, i) for i in range(16) if single(cells, i)}
        delta = {
            i: [x - y for x, y in zip(a, v[i])]
            for i, a in active.items()
            if i not in known or a != v[i]
        }
        known.update(active)
        for j in range(16):
            if j in known:
                v[j] = active[j]
            else:
                for i, a in delta.items():
                    if j > i:
                        v[j] = [
                            x + y / 2 ** ((j - i + 3) // 4) for x, y in zip(v[j], a)
                        ]
        trail.append(
            dict(
                code=code,
                day=d,
                delta=json.dumps(delta),
                known=sorted(known),
                next=v[13],
            )
        )
    return [v[i] for i in range(16)], trail


def main():
    data = defaultdict(list)
    for d in [DOC, R2]:
        for r in table(d / "原行.csv"):
            if r["ts_code"] in CASES + ANCHORS:
                data[r["ts_code"]].append(r)
    caps = []
    sales = []
    for c in ANCHORS:
        a, _ = ledger(data[c], DAY)
        caps.append(
            (a[10][FLOW[3]] - a[9][FLOW[3]]) / (a[6][FLOW[3]] - a[5][FLOW[3]]) - 1
        )
        sales.append(single(a, 10)[0] / single(a, 6)[0] - 1)

    def pick(name):
        return next(
            x
            for x in table(DOC / (name + ".csv"))
            if x["day"] == DAY
            and x["arm"] == "BCHR"
            and x["task"] == "hc"
            and x.get("fold", "全") == "全"
        )

    model = pick("参数")
    cut = float(pick("阈值")["limit"])
    monthly = {
        r["series"]: r for r in table(DOC / "月表.csv") if r["month"] == "202311"
    }
    paths = []
    checked = []
    for c in CASES:
        key = c + ":20210630"
        record = next(
            x for x in table(DOC / "时点.csv") if x["id"] == key and x["day"] == DAY
        )
        official = next(
            x
            for x in table(DOC / "逐笔.csv")
            if x["id"] == key and x["day"] == DAY and x["arm"] == "BCHR"
        )
        a, refs = ledger(data[c], DAY)
        path, detail = independent(data[c], c)
        paths.extend(detail)
        x = single(a, 10)
        y = single(a, 6)
        initial, src = ledger(data[c], "20210630")
        s = initial[-1]["revenue"]
        month = monthly["phone" if c == CASES[0] else "ic"]
        f = dict(
            scale=s,
            g=x[0] / y[0] - 1,
            margin=x[1] / x[0],
            cf=x[2] / x[0],
            dm=x[1] / x[0] - y[1] / y[0],
            dc=x[2] / x[0] - y[2] / y[0],
            ar=a[10]["accounts_receiv"] / x[0],
            inv=a[10]["inventories"] / x[0],
            dyn_g=(sum(t[0] for t in path[12:]) / sum(t[0] for t in path[:4]))
            ** (1 / 3)
            - 1,
            dyn_cash=sum(t[2] for t in path[4:]) / s,
            donor_cap=median(caps),
            donor_sales=median(sales),
            liability=a[10]["contract_liab"] / x[0],
            receipt=(a[10]["c_fr_sale_sg"] - a[9]["c_fr_sale_sg"]) / x[0],
            monthly=float(month["pct"]) / 100,
        )
        params = json.loads(model["params"])
        contrib = {
            k: (f[k] - avg) / sd * coef
            for (k, (_, avg, sd)), coef in zip(
                params.items(), json.loads(model["coef"]), strict=True
            )
        }
        score = min(1, max(0, float(model["intercept"]) + sum(contrib.values())))
        raw, loc = ledger(data[c], "20261229", True)
        annual = [raw[i]["revenue"] for i in (3, 7, 11, 15)]
        cash = [raw[i][FLOW[2]] - raw[i][FLOW[3]] for i in (7, 11, 15)]
        assert min(annual) > 0
        hc = int(annual[-1] >= annual[0] * Decimal("1.15") ** 3 and sum(cash) > 0)
        g3 = float(annual[-1] / annual[0]) ** (1 / 3) - 1
        q2 = list(map(float, single(raw, 13)))
        assert hc == int(official["hc"]) and int(score > cut) == int(official["call"])
        assert isclose(score, float(official["score"]), abs_tol=1e-9)
        assert all(isclose(f[k], float(record[k]), abs_tol=1e-9) for k in f)
        assert all(
            isclose(v, w, abs_tol=1e-8)
            for row, t in zip(path, json.loads(record["path"]))
            for v, w in zip(row, t)
        )
        checked.append(
            dict(
                code=c,
                scale_refs=src[-1],
                current=refs[10] + ";" + refs[9],
                prior=refs[6] + ";" + refs[5],
                s=x[0],
                op=x[1],
                net=x[2],
                month=month["url"],
                product=month["product"],
                **f,
                contribution=json.dumps(contrib),
                score=score,
                cut=cut,
                call=int(score > cut),
                actual_refs=";".join(loc[i] for i in (3, 7, 11, 15)),
                annual=list(map(float, annual)),
                g3=g3,
                cash=list(map(float, cash)),
                cash3=float(sum(cash)),
                hc=hc,
                q2=q2,
                q2_net_error=float(official["q_net"]) - q2[2],
            )
        )
    save("独算", checked)
    save("独算批次", paths)
    print([(x["code"], x["score"], x["cash3"]) for x in checked])


if __name__ == "__main__":
    main()
