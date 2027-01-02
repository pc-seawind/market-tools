"""开发独算，不由运行程序导入。以登记原值重建365日主实验D及同业交换。"""

from collections import defaultdict
from decimal import Decimal as D
from math import isclose
from statistics import mean
from .growth_v429_sources import table, save, DOC

FIELDS = ("revenue", "operate_profit", "n_cashflow_act", "c_pay_acq_const_fiolta")


def sheet(facts, cut, first):
    cells = defaultdict(lambda: defaultdict(dict))
    for r in facts:
        ann = r["ann_date"]
        if not ann or r["report_type"] not in (("1",) if first else ("1", "4")):
            continue
        clock = max(ann, r["f_ann_date"], r["end_date"])
        if clock <= cut:
            for k in FIELDS:
                if r[k] != "":
                    cells[r["end_date"], k][clock][D(r[k])] = r["ref"]
    out = {}
    for key, days in cells.items():
        d = min(days) if first else max(days)
        if len(days[d]) == 1:
            out[key] = next(iter(days[d].items()))
    return out


def amounts(values, end, quarter=False):
    prev = {"0331": None, "0630": "0331", "0930": "0630", "1231": "0930"}[end[4:]]
    a = [values[end, k] for k in FIELDS]
    if quarter and prev:
        b = [values[end[:4] + prev, k] for k in FIELDS]
        return [u[0] - v[0] for u, v in zip(a, b)], {v[1] for v in a + b}
    return [v[0] for v in a], {v[1] for v in a}


def ratios(x, y):
    return [
        y[0] / x[0] - 1,
        y[1] / y[0] - x[1] / x[0],
        (y[2] - y[3]) / y[0] - (x[2] - x[3]) / x[0],
    ]


def check(x, y):
    assert isclose(float(x), float(y), rel_tol=1e-9, abs_tol=1e-10), (x, y)


def main():
    raw = defaultdict(list)
    for r in table(DOC / "原行.csv"):
        raw[r["ts_code"]].append(r)
    prices = {}
    for r in table(DOC / "市场原值.csv"):
        for k in ("close", "adj_factor"):
            if r[k]:
                prices[r["ts_code"], r["trade_date"], k] = D(r[k])
    limits = {
        r["day"]: D(r["limit"])
        for r in table(DOC / "新增阈值.csv")
        if r["arm"] == "D" and r["status"] == "正式"
    }
    ctrl = {
        x["code"]: set(x["control"].split(",")) - {"", "无实际控制人"}
        for x in table(DOC / "区间.csv")
    }

    def independent(a, b):
        return a != b and not ctrl[a] & ctrl[b] and {a, b} != {"000009.SZ", "920185.BJ"}

    observations = table(DOC / "时点归因.csv")
    original = {
        (r["day"], r["code"], r["mode"]): r
        for r in table(DOC / "逐笔.csv")
        if r["arm"] == "D"
    }
    costs = {
        (r["day"], r["selected"]): r
        for r in table(DOC / "换位.csv")
        if r["arm"] == "D" and r["mode"] == "K" and r["horizon"] == "365日"
    }
    checked, exchanges = [], []
    for w in table(DOC / "端点.csv"):
        if w["horizon"] != "365日":
            continue
        day = w["day"]
        start, stop = w["begin"], w["finish"]
        inputs, outputs = {}, {}
        allrows = {r["code"]: r for r in observations if r["day"] == day}
        for c, r in allrows.items():
            if not r["problem"] and r["q"]:
                state = sheet(raw[c], day, False)
                q = r["q"]
                prior = str(int(q[:4]) - 1) + q[4:]
                x, xa = amounts(state, prior, True)
                y, ya = amounts(state, q, True)
                inputs[c] = ratios(x, y), x, y, sorted(xa | ya)
            if r["status"] == "成熟" and r["sector"]:
                first = sheet(raw[c], "20261229", True)
                a = [
                    amounts(first, str(int(r["origin"][:4]) + j) + "1231")
                    for j in range(4)
                ]
                path = [x[0] for x in a]
                cash = sum(x[2] - x[3] for x in path[1:])
                share = path[3][0] / path[0][0]
                y = int(share >= D("1.15") ** 3 and cash > 0)
                assert int(r["hc"]) == y and min(x[0] for x in path) > 0
                assert int(r["super30"]) == int(y and share >= D("1.30") ** 3)
                outputs[c] = dict(
                    label=y,
                    bridge=path[0][0],
                    final=path[3][0],
                    cash=cash,
                    value=share - D("1.15") ** 3,
                    post=ratios(path[0], path[-1]),
                    annual_refs=";".join(",".join(sorted(x[1])) for x in a),
                )
        scores = {}
        bycode = {}
        for c, (v, x, y, refs) in inputs.items():
            r = allrows[c]
            peers = [
                p
                for p in inputs
                if allrows[p]["sector"] == r["sector"]
                and allrows[p]["q"] == r["q"]
                and independent(c, p)
            ]
            if len(peers) < 3:
                assert not r["D"]
                continue
            assert set(peers) == set(r["peers"].split(";"))
            sector = [mean(inputs[p][0][j] for p in peers) for j in range(3)]
            scores[c] = mean(v) - mean(sector)
            check(scores[c], r["D"])
            check(mean(sector), r["I"])
            check(int(scores[c] > limits[day]), original[day, c, "阈值"]["pick"])
            detail = dict(
                day=day,
                code=c,
                sector=r["sector"],
                q=r["q"],
                qrefs=";".join(refs),
                prior=x,
                current=y,
                signal=v,
                industry=sector,
                peer_n=len(peers),
                D=scores[c],
                limit=limits[day],
                threshold=int(scores[c] > limits[day]),
            )
            if c in outputs:
                details = outputs[c]
                detail.update(details)
                other = [
                    p
                    for p in outputs
                    if independent(c, p) and allrows[p]["sector"] == r["sector"]
                ]
                if len(other) >= 3:
                    for j, k in enumerate(("growth", "op_change", "cf_change")):
                        delta = details["post"][j] - mean(
                            outputs[p]["post"][j] for p in other
                        )
                        check(delta, r["relative_" + k])
                        detail[k + "_relative"] = delta
            if not r["gap"]:
                a, b = [
                    prices[c, d, "close"] * prices[c, d, "adj_factor"]
                    for d in (start, stop)
                ]
                index = (
                    prices["000300.SH", stop, "close"]
                    / prices["000300.SH", start, "close"]
                    - 1
                )
                detail.update(
                    start=start,
                    finish=stop,
                    adjusted0=a,
                    adjusted1=b,
                    ret=b / a - 1,
                    index_ret=index,
                )
                check(detail["ret"], r["ret"])
                check(detail["ret"] - index, r["excess"])
            bycode[c] = detail
        order = sorted(scores, key=lambda c: (-scores[c], c))
        k = len(order) // 10
        for rank, c in enumerate(order, 1):
            rec = original[day, c, "K"]
            assert int(rec["rank"]) == rank and int(rec["pick"]) == int(rank <= k)
            record = bycode[c]
            cell = ""
            if c in outputs:
                cell = (("TN", "FN"), ("FP", "TP"))[rank <= k][record["label"]]
                assert cell == rec["cell"]
            checked.append(dict(record, rank=rank, K=k, cell=cell))
        left = order[k:]
        for a in sorted(order[:k], key=lambda c: (scores[c], c)):
            b = next(
                (
                    c
                    for c in left
                    if bycode[c]["sector"] == bycode[a]["sector"] and independent(c, a)
                ),
                None,
            )
            if b:
                left.remove(b)
                pair = costs[day, a]
                assert pair["alternative"] == b
                meta = dict(
                    day=day, sector=bycode[a]["sector"], selected=a, alternative=b
                )
                for label, col in [("value", "op_value"), ("ret", "ret")]:
                    if label in bycode[a] and label in bycode[b]:
                        meta[col] = bycode[b][label] - bycode[a][label]
                        check(meta[col], pair[col])
                exchanges.append(meta)
    assert (
        len(exchanges) == len(costs)
        and len({x["sector"] for x in exchanges if "ret" in x and "op_value" in x}) >= 2
    )
    save("独算", checked)
    save("独算换位", exchanges)
    print(len(checked), len(exchanges))


if __name__ == "__main__":
    main()
