"""仅对封存分数评价。公司聚类线性化区间；空分母留空。"""

from collections import Counter, defaultdict
from datetime import date
from math import sqrt
from statistics import fmean
import csv
from .growth_v427_sources import DOC, OLD, KNOWN, save, table
from .growth_v427_dynamic import METHODS


def avg(xs):
    v = list(xs)
    return fmean(v) if v else None


def index(data, k):
    out = defaultdict(list)
    for r in data:
        out[k(r)].append(r)
    return out


def ci(pairs):
    if not pairs:
        return {}
    mu = avg(v for _, v in pairs)
    sums = defaultdict(float)
    for c, v in pairs:
        sums[c] += v - mu
    n = len(sums)
    out = dict(n=len(pairs), companies=n, diff=mu)
    if n > 1:
        width = (
            1.96 * sqrt(n / (n - 1) * sum(x * x for x in sums.values())) / len(pairs)
        )
        out.update(lo=mu - width, hi=mu + width)
    return out


def confusion(rows):
    valid = [
        (int(r["hc"]), int(r["call"])) for r in rows if r["call"] not in ("", None)
    ]
    tp, fp, fn, tn = (valid.count(pair) for pair in ((1, 1), (0, 1), (1, 0), (0, 0)))
    return dict(
        total=len(rows),
        positive=sum(int(r["hc"]) for r in rows),
        n=len(valid),
        calls=tp + fp,
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        precision=tp / (tp + fp) if tp + fp else None,
        recall=tp / (tp + fn) if tp + fn else None,
        fpr=fp / (fp + tn) if fp + tn else None,
    )


def nonoverlap(data):
    last = {}
    for r in sorted(data, key=lambda x: x["id"]):
        y = int(r["cut"][:4])
        if y >= last.get(r["code"], 0) + 3:
            yield r
            last[r["code"]] = y


def parts(rows):
    yield "总体", rows
    yield "非重叠", list(nonoverlap(rows))
    for key in ("cut", "sector", "short", "proof"):
        for k, v in index(rows, lambda r: r[key]).items():
            yield key + ":" + k, v


def legacy():
    for r in table(OLD / "分类逐笔.csv"):
        if (
            r["task"] == "hc"
            and r["h"] == "3"
            and r["model"] in ("RFX", "近邻X", "BTOLA", "BTOLX")
        ):
            yield (
                r["code"] + ":" + r["cut"],
                "426" + r["model"],
                r["actual"],
                r["decision"],
            )
    for r in table(KNOWN / "逐笔.csv"):
        if r["h"] == "3" and r["model"] in ("近邻", "BTOL"):
            yield r["code"] + ":" + r["cut"], "425" + r["model"], r["a_hc"], r["p_hc"]


def year_report(x, y, paths):
    views = {
        k: {
            a: x[k][a]
            for a in ("id", "code", "role", "cut", "sector", "short", "proof")
        }
        | dict(hc=r["hc"], end=r["end"])
        for k, r in y.items()
        if r["status"] == "成熟" and x[k]["role"] != "训练"
    }
    results = []
    reliable = []

    def add(k, m, mode, call):
        results.append(dict(views[k], model=m, mode=mode, call=call))

    for r in table(DOC / "年预测.csv"):
        k = r["id"]
        if k not in views:
            continue
        for mode, key in [("正式", "decision"), ("影子", "shadow")]:
            add(k, r["model"], mode, r[key])
        if r["score"]:
            for kind in ["score", "prob"]:
                if r[kind]:
                    p = float(r[kind])
                    rate = float(r["rate"])
                    truth = int(y[k]["hc"])
                    reliable.append(
                        dict(
                            views[k],
                            model=r["model"],
                            kind=kind,
                            bin=min(3, int(p * 4)),
                            value=p,
                            rate=rate,
                            brier=(truth - p) ** 2,
                            prior=(truth - rate) ** 2,
                        )
                    )
    for k, m, a, d in legacy():
        if k in views and a == y[k]["hc"]:
            add(k, m, "正式", d)
    for r in paths:
        k = r["id"]
        if k in views and r["day"] == x[k]["cut"] and r["method"] in ("季节", "冻结"):
            add(k, r["method"], "正式", r.get("decision"))
    save("赢家逐笔", results)
    counts = []
    pairs = []
    for (mode, role), rows in index(results, lambda r: (r["mode"], r["role"])).items():
        groups = index(rows, lambda r: r["model"])
        main = {
            r["id"]: int(r["call"])
            for r in groups["全模型"]
            if r["call"] not in ("", None)
        }
        for method, entries in groups.items():
            tag = dict(mode=mode, role=role, model=method)
            for level, part in parts(entries):
                counts.append(
                    dict(
                        tag,
                        level=level,
                        companies=len({r["code"] for r in part}),
                        pos_firms=len({r["code"] for r in part if r["hc"] == "1"}),
                        **confusion(part),
                    )
                )
                sample = [
                    r for r in part if r["id"] in main and r["call"] not in ("", None)
                ]
                left = [dict(r, call=main[r["id"]]) for r in sample]
                rec = ci(
                    [
                        (r["code"], main[r["id"]] - int(r["call"]))
                        for r in sample
                        if r["hc"] == "1"
                    ]
                )
                fp = ci(
                    [
                        (r["code"], main[r["id"]] - int(r["call"]))
                        for r in sample
                        if r["hc"] == "0"
                    ]
                )
                pairs.append(
                    dict(
                        tag,
                        level=level,
                        **confusion(sample),
                        **{"full_" + k: v for k, v in confusion(left).items()},
                        **{"rec_" + k: v for k, v in rec.items()},
                        **{"fp_" + k: v for k, v in fp.items()},
                    )
                )
    save("识别", counts)
    save("配对", pairs)
    calibration = []
    for keys, rs in index(
        reliable, lambda r: (r["role"], r["model"], r["kind"])
    ).items():
        for level, rows in [("总体", rs), *index(rs, lambda r: r["bin"]).items()]:
            calibration.append(
                dict(
                    role=keys[0],
                    model=keys[1],
                    kind=keys[2],
                    level=level,
                    **{
                        k: avg(float(r[k]) for r in rows)
                        for k in ("value", "rate", "hc", "brier", "prior")
                    },
                    **ci([(r["code"], r["brier"] - r["prior"]) for r in rows]),
                )
            )
    save("校准", calibration)
    links = index(table(DOC / "邻居.csv"), lambda r: (r["id"], r["old"]))
    save(
        "近邻结局",
        (
            dict(
                views[k],
                old=old,
                support=len(group),
                success=sum(int(r["hc"]) for r in group),
                failure=sum(1 - int(r["hc"]) for r in group),
                nearest=group[0]["neighbor"],
                nearest_wrong=int(group[0]["hc"] != views[k]["hc"]),
            )
            for (k, old), group in links.items()
            if k in views
        ),
    )


def errors(cases, model, base, metric, scale=lambda r: 1):
    err = [(model(r) - float(r[metric])) / scale(r) for r in cases]
    alt = [(base(r) - float(r[metric])) / scale(r) for r in cases]
    return dict(
        mae=avg(map(abs, err)),
        bias=avg(err),
        baseline_mae=avg(map(abs, alt)),
        over=sum(v > 0 for v in err),
        under=sum(v < 0 for v in err),
        **ci([(r["code"], abs(e) - abs(b)) for r, e, b in zip(cases, err, alt)]),
    )


def quarter_report(x):
    preds = {(r["id"], r["h"]): r for r in table(DOC / "季预测.csv")}
    near = []
    for r in table(DOC / "实绩季.csv"):
        k = r["id"]
        label = preds.get((k, r["h"]))
        if not label:
            continue
        near.append(
            r
            | {col: x[k][col] for col in ("role", "sector", "short", "cut")}
            | {"ridge_" + c: v for c, v in label.items() if c not in ("id", "h", "key")}
        )
    save("季对照", near)
    scores = []
    for (role, h), rows in index(near, lambda r: (r["role"], r["h"])).items():
        matched = [r for r in rows if r["status"] == "成熟" and r["pred_dg"]]
        for level, part in [
            ("总体", matched),
            *index(matched, lambda r: r["sector"]).items(),
            *index(matched, lambda r: "短史" + r["short"]).items(),
        ]:
            for method in ("pred", "ridge", "season"):
                for k in (
                    "dg",
                    "dm",
                    "cf",
                    "cash",
                    "accel",
                    "leap",
                    "stall",
                    "convert",
                    "persistent",
                    "sustained_g",
                    "sustained_cf",
                ):
                    score = dict(
                        role=role,
                        h=h,
                        level=level,
                        method=method,
                        target=k,
                        eligible=len(rows) if level == "总体" else None,
                    )
                    if k not in ("dg", "dm", "cf", "cash"):
                        score.update(
                            confusion(
                                [
                                    dict(
                                        hc=r[k],
                                        call=int(float(r[method + "_" + k]) >= 0.5),
                                    )
                                    for r in part
                                ]
                            )
                        )
                    score.update(
                        errors(
                            part,
                            lambda r: float(r[method + "_" + k]),
                            lambda r: float(r["season_" + k]),
                            k,
                        )
                    )
                    scores.append(score)
    save("近端", scores)


def dynamic(x, y, paths):
    rem = []
    lead = []
    end = []
    for k, rows in index(paths, lambda r: r["id"]).items():
        if y[k]["status"] != "成熟":
            continue
        info = {
            a: x[k][a]
            for a in ("id", "code", "cut", "sector", "short", "role", "scale")
        }
        info.update(hc=y[k]["hc"], end=y[k]["end"])
        for d, versions in index(rows, lambda r: r["day"]).items():
            comparison = {
                r["method"]: r
                for r in versions
                if r["method"] in METHODS and r["status"] == "有效"
            }
            if not all(m in comparison for m in METHODS):
                continue
            if (
                d != info["cut"]
                and comparison["动态"]["outcome"] == "到期"
                and comparison["动态"]["reason"] in ("新报", "修订")
            ):
                a = comparison["动态"]
                rec = dict(info, day=d, nq=int(a["remain"]))
                for metric in ("s", "op", "net"):
                    rec[metric] = a["actual_" + metric]
                    rec.update(
                        {
                            m + "_" + metric: r["remain_" + metric]
                            for m, r in comparison.items()
                        }
                    )
                rem.append(rec)
        for m in METHODS:
            valid = [
                r
                for r in rows
                if r["method"] == m and r["status"] == "有效" and int(r["remain"]) > 0
            ]
            if not valid:
                continue
            hit = next((r for r in valid if r["decision"] == "1"), None)
            lead.append(
                dict(
                    info,
                    method=m,
                    first=hit["day"] if hit else "",
                    call=int(hit is not None),
                    days=(
                        date.fromisoformat(info["end"]) - date.fromisoformat(hit["day"])
                    ).days
                    if hit
                    else None,
                )
            )
            for p in (valid[0], valid[-1]):
                end.append(
                    dict(
                        info,
                        method=m,
                        day=p["day"],
                        call=p["decision"],
                        g3=p["g3"],
                        real=y[k]["g3"],
                        profit=p["profit"],
                        cash3=p["cash3"],
                        sales=p["sales"],
                    )
                )
    save("剩余逐版", rem)
    save("领先", lead)
    save("首末", end)
    stats = []
    for (role, method), rs in index(lead, lambda r: (r["role"], r["method"])).items():
        stats.append(
            dict(
                role=role,
                model=method,
                days=avg(r["days"] for r in rs if r["days"] and r["hc"] == "1"),
                **confusion(rs),
            )
        )
    save("早报", stats)
    scores = []
    for role, rows in index(rem, lambda r: r["role"]).items():
        for at, part in [("全部", rows), *index(rows, lambda r: r["nq"]).items()]:
            for m in METHODS:
                for k in ("s", "op", "net"):
                    scores.append(
                        dict(
                            role=role,
                            remain=at,
                            model=m,
                            metric=k,
                            **errors(
                                part,
                                lambda r: float(r[m + "_" + k]),
                                lambda r: float(r["仅替换_" + k]),
                                k,
                                lambda r: float(r["scale"]),
                            ),
                        )
                    )
    save("剩余误差", scores)


def main():
    x = {r["id"]: r for r in table(DOC / "可见.csv")}
    y = {r["id"]: r for r in table(DOC / "实绩年.csv")}
    with (DOC / "动态.csv").open(encoding="utf-8-sig") as f:
        paths = [
            {k: v for k, v in r.items() if k not in ("path", "surprise")}
            for r in csv.DictReader(f)
        ]
    year_report(x, y, paths)
    dynamic(x, y, paths)
    quarter_report(x)
    counts = []
    for name, rows in [
        ("入口", x.values()),
        ("年度", y.values()),
        ("季度", table(DOC / "实绩季.csv")),
    ]:
        keys = Counter(
            (
                x[r["id"]]["role"],
                x[r["id"]].get("sector", ""),
                r.get("h", ""),
                r.get("status") or r.get("problem") or r.get("year_problem") or "可见",
            )
            for r in rows
        )
        counts.extend(
            dict(stage=name, role=a, sector=b, h=h, status=k, n=n)
            for (a, b, h, k), n in keys.items()
        )
    save("分母", counts)


if __name__ == "__main__":
    main()
