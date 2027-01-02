"""截面与分数。行业信号不取标签；归因另走结局列。"""

from collections import defaultdict
from datetime import date
import json
from math import fsum
from statistics import fmean, median

from .growth_v429_sources import DOC, ROOT, PRE, table, save, read, listings
from .growth_v427_clock import visible
from .growth_v428_worker import horizons
from .data import atomic_json

ARMS = ("D", "I", "动态", "B", "BH", "BCHR")
BASE = ("B", "BH", "BCHR")
PERIODS = ("18月", "365日", "180日")
MEASURES = ("g", "dm", "dc")


def owners():
    # 观察集直接用预注册身份，不在读表时重取上市档。
    return {
        v["code"]: set(v["control"].split(",")) - {"", "无实际控制人"}
        for v in table(DOC / "区间.csv")
        if not v["reason"]
    }


def related(a, b, ctrl):
    return a == b or {a, b} == {"000009.SZ", "920185.BJ"} or bool(ctrl[a] & ctrl[b])


def valid(row):
    return not row["problem"] and all(row.get(k) not in (None, "") for k in MEASURES)


def components(rows, ctrl):
    """按日、时距、行业和真实可见季分桶。缺少三个同行不跨桶或补零。"""
    bins = defaultdict(list)
    for r in rows:
        if valid(r):
            bins[r["day"], r["horizon"], r["sector"], r["q"]].append(r)
    for bucket in bins.values():
        for r in bucket:
            others = [p for p in bucket if p["code"] != r["code"]]
            peers = [p for p in others if not related(r["code"], p["code"], ctrl)]
            r.update(
                n_peer=len(peers),
                peers=";".join(p["code"] for p in peers),
                blocked=";".join(p["code"] for p in others if p not in peers),
            )
            if len(others) >= 3:
                r["only_self"] = fmean(
                    float(r[k]) - fmean(float(p[k]) for p in others) for k in MEASURES
                )
            if len(peers) < 3:
                continue
            for k in MEASURES:
                r["i_" + k] = fmean(float(p[k]) for p in peers)
                r["d_" + k] = float(r[k]) - r["i_" + k]
            r.update(
                I=fmean(r["i_" + k] for k in MEASURES),
                D=fmean(r["d_" + k] for k in MEASURES),
            )


def calibrated(train):
    from .growth_v427_fit import threshold, support, enough

    out = []
    for k in ("D", "I"):
        meta = dict(arm=k, **support(train))
        if not enough(train):
            out.append(dict(meta, status="训练不足"))
            continue
        info = threshold([int(t["hc"]) for t in train], [r[k] for r in train])
        out.append(dict(meta, **info))
    return out


def calibrate():
    """只在 RM 下对新增两种固定标量校准，原模型不重拟合。"""
    obs = [r for r in table(PRE / "时点.csv") if r["role"] == "训练"]
    components(
        obs,
        {
            c: set((v["control"] or "").split(",")) - {"", "无实际控制人"}
            for c, v in listings().items()
        },
    )
    byid = {(r["id"], r["horizon"]): r for r in obs}
    splits = defaultdict(list)
    for s in table(PRE / "切分.csv"):
        if s["task"] == "hc":
            r = byid[s["id"], s["horizon"]]
            if r["maturity"] < s["day"] and "D" in r:
                splits[s["day"], s["horizon"]].append(r)
    cuts, log = [], []
    for (day, h), train in sorted(splits.items()):
        path = ROOT / "cal" / (day + h + ".json")
        if not path.exists():
            atomic_json(path, calibrated(train))
        for t in read(path):
            cuts.append(dict(day=day, horizon=h, **t))
        for r in train:
            log.append(
                dict(
                    calibration=day,
                    **{
                        k: r[k]
                        for k in (
                            "id",
                            "horizon",
                            "day",
                            "sector",
                            "q",
                            "maturity",
                            "hc",
                            "peers",
                            "blocked",
                            "D",
                            "I",
                            "only_self",
                        )
                    },
                )
            )
    save("校准样本", log)
    save("新增阈值", cuts)
    print(cuts, flush=True)


def frozen():
    coeff = {}
    for t in table(PRE / "参数.csv"):
        if t["task"] == "hc" and t["fold"] == "全" and t["arm"] in BASE:
            coeff[t["day"], t["arm"]] = (
                json.loads(t["params"]),
                json.loads(t["coef"]),
                float(t["intercept"]),
            )
    limits = {
        (t["day"], t["arm"]): t
        for t in table(PRE / "阈值.csv") + table(DOC / "新增阈值.csv")
        if t["arm"] in (*BASE, "D", "I")
    }
    return coeff, limits


def predict(r, coef):
    params, weights, bias = coef
    terms = []
    for (k, (med, mu, sd)), w in zip(params.items(), weights, strict=True):
        x = med if r.get(k) in ("", None) else float(r[k])
        terms.append(w * (x - mu) / sd)
    return min(1.0, max(0.0, bias + fsum(terms)))


def call(score, info):
    if info["status"] == "正式" and score is not None:
        return int(score > float(info["limit"]))


def score(r, coeff, limits):
    d = r["day"]
    if not r["problem"]:
        r["call_动态"] = r["动态"]
        r["动态"] = min(r["dyn_g"] - 0.15, r["dyn_cash"])
        for k in BASE:
            r[k] = predict(r, coeff[d, k])
        for k in (*BASE, "D", "I"):
            r["call_" + k] = call(r.get(k), limits[d, k])
    r["common"] = int(all(r.get(k) is not None for k in ARMS))


def attach(r, months, donors):
    d = r["day"]
    key = {
        "LED": "phone",
        "安防设备": "phone",
        "其他电子Ⅲ": "pc",
        "锂电池": "auto",
        "锂电专用设备": "auto",
        "电池化学品": "auto",
    }.get(r["sector"], "ic")
    usable = [
        x
        for x in months
        if x["series"] == key
        and 0 <= (date.fromisoformat(d) - date.fromisoformat(x["ann"])).days <= 120
    ]
    if usable:
        x = max(usable, key=lambda t: t["month"])
        r.update(
            series=key,
            month=x["month"],
            monthly=float(x["pct"]) / 100,
            release=x["ann"],
            vintage=x["version"],
        )
    chosen = [
        x
        for x in donors
        if x["code"] != "600104.SH" and x["day"] == d and x["q"] == r.get("q")
    ]
    r["chain"] = ";".join(x["code"] for x in chosen)
    for src, dst in [("g", "donor_sales"), ("cap_g", "donor_cap")]:
        values = [float(x[src]) for x in chosen if x[src] != ""]
        if values:
            r[dst] = median(values)
    r["R_pairs"] = 0  # 428 原件登记与429独立名单无交集


def testing():
    interval = defaultdict(list)
    for r in table(DOC / "区间.csv"):
        interval[r["code"]].append(r)
    donors = table(PRE / "外链.csv")
    months = table(PRE / "月表.csv")
    coeff, limits = frozen()
    cohort, rows = [], []
    for job in table(DOC / "分片.csv"):
        c = job["code"]
        item = read(ROOT / "cohort/results" / (c + ".json"))
        bykey = {(r["id"], r["horizon"]): r for r in item["obs"]}
        for a in item["audit"]:
            a["name"] = interval[c][0]["name"]
            a["delist"] = interval[c][0]["delist_date"]
            a["end"] = str(int(a["origin"][:4]) + 3) + "1231"
            if a["status"] != "成熟":
                a.pop("hc", None)
            cohort.append(a)
            if a["origin"] > "20220630":
                continue
            for h, day in horizons(a["end"]).items():
                r = dict(a, horizon=h, day=day, problem=a["status"])
                obs = bykey.get((a["id"], h))
                if obs:
                    r.update(
                        {
                            k: v
                            for k, v in obs.items()
                            if k not in a
                            and k != "hc"
                            and not k.startswith(
                                ("q_", "rest_", "季节", "仅替换", "冻结", "动态_")
                            )
                        }
                    )
                    r["problem"] = obs["problem"]
                r["origin_sector"] = a.get("sector")
                groups = [
                    x["sector"]
                    for x in interval[c]
                    if x.get("list_date") and visible(x, day)
                ]
                r["sector"] = groups[0] if len(groups) == 1 else None
                if not r["sector"]:
                    r["problem"] = r["problem"] or "预测日区间外/冲突"
                if r.get("withdraw") and r["withdraw"] <= day:
                    r["problem"] = "交割"
                if not r["problem"]:
                    attach(r, months, donors)
                rows.append(r)
    components(rows, owners())
    for r in rows:
        score(r, coeff, limits)
    return cohort, rows
