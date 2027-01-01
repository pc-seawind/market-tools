"""开发复盘表，不参加拟合和判据。只读三年主交集和已登记切分。"""

from ast import literal_eval
from itertools import takewhile
from statistics import fmean
from .growth_v424_report import binary
from .growth_v425_report import groups
from .growth_v425_sources import DOC, table, save


def availability(main):
    xs = {r["id"]: r for r in table(DOC / "领先输入.csv")}
    groups_by_cut = groups(main, "cut")
    for r in table(DOC / "训练切分.csv"):
        cut = r["cut"]
        if (cut,) not in groups_by_cut or r["t"] not in "1234":
            continue
        learn = [xs[i] for i in r["ids"].split(";")]
        cases = [xs[q["id"]] for q in groups_by_cut[cut,]]
        param = literal_eval(r["params"])
        for k in cases[0]:
            if not k.startswith(("T", "O", "L")):
                continue
            yield dict(
                cut=cut,
                t=r["t"],
                feature=k,
                used=int(k in param),
                train=len(learn),
                train_seen=sum(bool(q[k]) for q in learn),
                test=len(cases),
                test_seen=sum(bool(q[k]) for q in cases),
            )


def conversion(path, k):
    # 只算首次高增时尚未盈利/自给的公司；起步前已经正值不是拐点。
    start = next(
        (j for j in range(1, 4) if path[j]["s"] >= 1.15 * path[j - 1]["s"]), None
    )
    due = start is not None and path[start - 1][k] <= 0
    first = next((j for j in range(start, 4) if path[j][k] > 0), None) if due else None
    run = len(list(takewhile(lambda r: r[k] > 0, path[first:]))) if first else 0
    return dict(
        start=start,
        due=int(due),
        turn=int(bool(first)),
        first=first,
        lag=first - start if first else None,
        run=run,
        censored=int(bool(run) and first + run == 4),
    )


def develop():
    main = [
        dict(r, id=r["code"] + ":" + r["year"])
        for r in table(DOC / "逐笔.csv")
        if r["h"] == "3" and r["split"] == "晚" and r["common"] == "1"
    ]
    ids = {r["id"] for r in main}
    save("变量覆盖", availability([r for r in main if r["model"] == "BTOL"]))
    paths = {
        (r["code"] + ":" + r["year"], r["model"], int(r["t"])): {
            k: float(r[k]) for k in ("s", "op", "cash")
        }
        for r in table(DOC / "年度路径.csv")
        if r["code"] + ":" + r["year"] in ids and int(r["t"]) <= 4
    }
    rows = []
    for r in main:
        for k in ("op", "cash"):
            row = dict(id=r["id"], model=r["model"], target=k)
            for label, m in [("a", "实绩"), ("p", r["model"])]:
                data = conversion([paths[r["id"], m, t] for t in range(1, 5)], k)
                row.update({label + "_" + j: v for j, v in data.items()})
            rows.append(row)
    save("高增后转正", rows)
    save(
        "转正诊断",
        (
            dict(
                model=m,
                target=k,
                actual_at_risk=sum(q["a_due"] for q in g),
                predicted_at_risk=sum(q["p_due"] for q in g),
                **binary(g, "turn"),
                run_mae=fmean(abs(q["a_run"] - q["p_run"]) for q in g),
            )
            for (m, k), g in groups(rows, "model", "target").items()
        ),
    )


if __name__ == "__main__":
    develop()
