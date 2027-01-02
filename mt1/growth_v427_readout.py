"""揭盲后的解释表。只消费已发布预测，不回送训练。"""

import json
from datetime import date, timedelta
from math import sqrt
from .growth_v427_sources import ROOT, DOC, OLD, read, table, save, CUT
from .growth_v427_clock import events27, ingest, period, features
from .growth_v427_report import confusion, ci, index, nonoverlap, errors
from .growth_v427_dynamic import METHODS


def get(name):
    return table(DOC / (name + ".csv"))


def current():
    a = index(get("六股原行"), lambda r: r["ts_code"])
    hk = index(get("港股原钟"), lambda r: r["code"])
    results = []
    for o in table(OLD / "八股.csv"):
        c = o["code"]
        if c in a:
            state = {}
            for day, rows in sorted(events27(a[c], CUT).items()):
                ingest(state, rows, day)
            i = max(q for q in state if period(state, q))
            hist = {q: period(state, q) for q in range(i - 5, i + 1)}
            v = period(state, i, True)
            s, net = v["s"], v["net"]
            at = hist[i]["at"]
            versions = [
                r
                for r in get("六股续读")
                if r["id"].startswith(c) and r["method"] == "动态"
            ]
        else:
            hist = {
                int(r["i"]): dict(
                    s=float(r["s"]),
                    op=float(r["op"]),
                    cfo=float(r["q_cfo"]),
                    net=float(r["q_net"]),
                    refs=r["url"],
                )
                for r in hk[c]
            }
            i = max(hist)
            r = hk[c][-1]
            at = r["day"]
            s, net = [
                sum(hist[j][k] for j in range(i - int(r["fq"]) + 1, i + 1))
                for k in ("s", "net")
            ]
            versions = [
                v for v in get("港股路径") if v["code"] == c and v["end"] == r["end"]
            ]
        x = hist[i]
        f = features(hist, i)
        base = hist[i - 3]
        results.append(
            dict(
                code=c,
                name=o["name"],
                unit=o["unit"],
                asof=at,
                period=i,
                s=x["s"],
                g=f["g"],
                acc=f["acc"],
                margin=f["op"],
                dm=f["dop"],
                cfo=x["cfo"],
                net=x["net"],
                ytd=s,
                ytd_net=net,
                next_sales_15=1.15 * base["s"],
                next_margin_leap=base["op"] / base["s"] + 0.05,
                remain_sales=float(o["sales_15"]) - s,
                remain_net_gt=-net,
                end=versions[-1]["end"],
                fixed=";".join(v["day"] + ":" + v["decision"] for v in versions),
                g3=versions[-1]["g3"],
                cash3=versions[-1]["cash3"],
                refs=f["refs"],
            )
        )
    save("八股", results)


def anchors(annual):
    snapshots = []
    paths = index(
        (r for r in get("动态") if r["id"] in annual and r["method"] in METHODS),
        lambda r: r["id"],
    )
    for k, rows in paths.items():
        meta = annual[k]
        end = date.fromisoformat(meta["end"])
        for lead in (1095, 730, 365, 180):
            limit = (end - timedelta(days=lead)).strftime("%Y%m%d")
            known = [r for r in rows if r["day"] <= limit]
            if not known:
                continue
            last = known[-1]["day"]
            record = {r["method"]: r["decision"] for r in known if r["day"] == last}
            snapshots.append(
                dict(
                    id=k,
                    code=meta["code"],
                    hc=meta["hc"],
                    lead=lead,
                    limit=limit,
                    at=last,
                    **record,
                )
            )
    save("定距逐笔", snapshots)
    stats = []
    for lead, group in index(snapshots, lambda r: r["lead"]).items():
        matched = [r for r in group if all(r[m] for m in METHODS)]
        for m in METHODS:
            rs = [dict(r, call=r[m]) for r in matched]
            effects = {}
            for label, h in [("rec", "1"), ("fp", "0")]:
                diff = ci(
                    [
                        (r["code"], int(r[m]) - int(r["仅替换"]))
                        for r in matched
                        if r["hc"] == h
                    ]
                )
                effects.update({label + "_" + k: v for k, v in diff.items()})
            stats.append(
                dict(days=lead, method=m, pool=len(group), **confusion(rs), **effects)
            )
    save("定距", stats)
    leads = index([r for r in get("领先") if r["role"] == "独立"], lambda r: r["id"])
    pairs = []
    for k, rs in leads.items():
        hit = {r["method"]: r["days"] for r in rs}
        if all(m in hit for m in METHODS):
            pairs.append(
                dict(
                    id=k,
                    hc=rs[0]["hc"],
                    **hit,
                    extra=int(hit["动态"]) - int(hit["仅替换"])
                    if hit["动态"] and hit["仅替换"]
                    else None,
                )
            )
    save("同窗领先", pairs)
    rem = [r for r in get("剩余逐版") if r["role"] == "独立"]
    first = {r["id"] for r in nonoverlap([rs[0] for rs in leads.values()])}
    out = []
    for level, part in [
        ("总体", rem),
        ("非重叠", [r for r in rem if r["id"] in first]),
        *index(rem, lambda r: r["sector"]).items(),
        *index(rem, lambda r: "短史" + r["short"]).items(),
    ]:
        for metric in ["s", "op", "net"]:
            for base in ("季节", "仅替换"):
                out.append(
                    dict(
                        level=level,
                        metric=metric,
                        base=base,
                        points=len({r["id"] for r in part}),
                        **errors(
                            part,
                            lambda r: float(r["动态_" + metric]),
                            lambda r: float(r[base + "_" + metric]),
                            metric,
                            lambda r: float(r["scale"]),
                        ),
                    )
                )
    save("增量", out)


def detail():
    cases = get("赢家逐笔")
    annual = {
        r["id"]: r
        for r in cases
        if r["mode"] == "影子" and r["model"] == "全模型" and r["role"] == "独立"
    }
    anchors(annual)
    truth = {r["id"]: r for r in get("实绩年")}
    prof = {r["id"]: r for r in get("可见")}
    lead = {r["id"]: r for r in get("领先") if r["method"] == "动态"}
    ns = {r["id"]: r for r in get("近邻结局") if r["old"] == "0"}
    errors_list = []
    for k, r in annual.items():
        if r["hc"] == "0" and r["call"] == "0":
            continue
        errors_list.append(
            dict(
                r,
                kind="FN" if r["call"] == "0" else "TP" if r["hc"] == "1" else "FP",
                **{
                    key: prof[k][key]
                    for key in ["name", "stage", "g", "acc", "dg2", "cash2", "line"]
                },
                **{key: truth[k][key] for key in ["g3", "cash3"]},
                nearest=ns[k]["nearest"],
                success=ns[k]["success"],
                dynamic_first=lead[k]["first"] if k in lead else None,
            )
        )
    save("反例", errors_list)
    extra = []
    for name in ("全模型", "基础", "加速", "轨迹", "近邻代理"):
        sample = [
            r
            for r in cases
            if r["model"] == name and r["role"] == "独立" and r["mode"] == "影子"
        ]
        for excluded in ((), ("002594.SZ",), ("002594.SZ", "600066.SH")):
            sub = [r for r in sample if r["code"] not in excluded]
            extra.append(
                dict(
                    model=name,
                    excluded=";".join(excluded),
                    firms=len({r["code"] for r in sub}),
                    **confusion(sub),
                )
            )
    save("边界敏感", extra)
    old = {
        (r["id"].split(":")[0] + ":" + str(int(r["id"].split(":")[1]) + 1) + "0630"): r
        for r in table(OLD / "影子逐笔.csv")
        if r["model"] == "RFX" and r["task"] == "hc" and r["h"] == "3"
    }
    main = {
        r["id"]: r
        for r in cases
        if r["role"] == "回放" and r["model"] == "全模型" and r["mode"] == "影子"
    }
    compare = []
    for r in cases:
        k = r["id"]
        if k not in main or not r["model"].startswith(("425", "426")):
            continue
        compare.append(dict(r, new_shadow=main[k]["call"]))
        if r["model"] == "426RFX" and k in old and old[k]["actual"] == r["hc"]:
            compare.append(
                dict(
                    r,
                    model="426RFX",
                    mode="影子",
                    call=old[k]["decision"],
                    new_shadow=main[k]["call"],
                )
            )
    save("旧法同池", compare)
    coverage = []
    for role, rs in index(
        [r for r in prof.values() if not r["problem"]], lambda r: r["role"]
    ).items():
        for sample, rows in [
            ("时点", rs),
            (
                "成熟年",
                [
                    r
                    for r in rs
                    if r["id"] in truth and truth[r["id"]]["status"] == "成熟"
                ],
            ),
        ]:
            for col in [
                "evidence",
                "top5",
                "cert",
                "rd",
                "ar",
                "receipt",
                "fv",
                "invest",
            ]:
                valid = [r for r in rows if r[col]]
                coverage.append(
                    dict(
                        role=role,
                        sample=sample,
                        field=col,
                        total=len(rows),
                        present=len(valid),
                        companies=len({r["code"] for r in valid}),
                    )
                )
    save("覆盖", coverage)


def receipts():
    devices = []
    for p in sorted((ROOT / "pit/hosts").glob("*.json")):
        for label, h in read(p).items():
            devices.append(
                dict(
                    at=p.stem,
                    device=label,
                    **{k: v for k, v in h.items() if k != "leases"},
                    locks=len(h["leases"].splitlines()),
                )
            )
    save("设备", devices)
    save("执行", [read(p) for p in sorted((ROOT / "pit/runs").glob("*.json"))])
    save(
        "准入",
        [
            dict(
                task=p.stem.split(".")[0],
                request=d["request_id"],
                state=d["state"],
                **{
                    k: d["result"][k]
                    for k in ["host", "unit", "returncode", "cleanup_pending"]
                },
            )
            for p in sorted((ROOT / "rm").glob("*.receipt.json"))
            for d in [read(p)]
        ],
    )
    save(
        "原件请求",
        [
            json.loads(line)
            for line in (ROOT / "paper/requests.jsonl").read_text().splitlines()
        ],
    )
    save(
        "区间请求",
        [
            dict(n=len(d["rows"]), **{k: v for k, v in d.items() if k != "rows"})
            for p in sorted((ROOT / "frame").glob("*.json"))
            for d in [read(p)]
        ],
    )


def evidence_pairs():
    """补证后严格限最近财年；只列距离和结果，不给新分。原训练集尺度不变。"""
    obs = {r["id"]: r for r in get("可见")}
    truth = {r["id"]: r for r in get("实绩年")}
    facts = {}
    for r in get("补充因子"):
        k = r["code"] + ":" + str(int(r["year"]) + 1) + "0630"
        if k in truth and truth[k]["status"] == "成熟" and r["clock"] <= obs[k]["cut"]:
            facts[k] = r
    links = []
    for part in get("切分"):
        if part["key"] not in ("20210630:合并", "20220630:合并"):
            continue
        day = part["key"][:8]
        train = [k for k in part["ids"].split(";") if k in facts]
        moments = json.loads(part["params"])
        for k, v in facts.items():
            x = obs[k]
            if x["role"] != "独立" or x["cut"] != day:
                continue
            for t in train:
                y = obs[t]
                if y["code"] == x["code"] or truth[t]["maturity"] >= day:
                    continue
                diffs = {
                    col: (float(x[col]) - float(y[col])) / moments[col][2]
                    for col in "log_s g op net buy rd inv ar turn receipt".split()
                    if col in moments and x[col] and y[col]
                }
                a = sum(z * z for z in diffs.values()) / len(diffs) + int(
                    x["stage"] != y["stage"]
                ) / (1 + len(diffs))
                gap = float(v["top5"]) - float(facts[t]["top5"])
                links.append(
                    dict(
                        id=k,
                        neighbor=t,
                        observed=v["clock"],
                        known=facts[t]["clock"],
                        maturity=truth[t]["maturity"],
                        operating=sqrt(a),
                        top5_delta=gap,
                        distance=sqrt(a + gap * gap),
                        common_tech=v["stage"]
                        if v["stage"] == facts[t]["stage"]
                        else None,
                        changes=json.dumps(diffs),
                        hc=truth[t]["hc"],
                        trail=truth[t]["trail"],
                        target=truth[k]["hc"],
                    )
                )
    save("补证邻居", sorted(links, key=lambda r: (r["id"], r["distance"])))


if __name__ == "__main__":
    current()
    evidence_pairs()
    detail()
    receipts()
