"""同池统计与留出检验，不参与拟合或参数选择。"""

from collections import Counter, defaultdict
from statistics import fmean
from .growth_v423_history import groupby, interval
from .growth_v424_sources import OLD, DOC, table, save
from .growth_v424_model import Fit, features, MODELS, BASE, bridge, summary
from .growth_v424_worker import stage24

LABELS = ("high", "persist", "positive", "joint", "funded", "sustain", "accel", "brake")
KEY = ("split", "window", "h")
AMOUNT = ("s", "op", "cash")


def frac(a, b):
    return a / b if b else None


def binary(rows, key):
    a = sum(r["a_" + key] for r in rows)
    p = sum(r["p_" + key] for r in rows)
    tp = sum(r["a_" + key] * r["p_" + key] for r in rows)
    n = len(rows)
    return dict(
        n=n,
        base=a / n,
        positive=a,
        predicted=p,
        tp=tp,
        fp=p - tp,
        fn=a - tp,
        tn=n - p - a + tp,
        accuracy=(n - p - a + 2 * tp) / n,
        precision=frac(tp, p),
        recall=frac(tp, a),
        fpr=frac(p - tp, n - a),
    )


def stats(rows):
    n = len(rows)
    out = dict(n=n, firms=len({i["code"] for i in rows}))
    for k in (*AMOUNT, "duration", "g", "cum", "gap", "loss"):
        diff = [r["p_" + k] - r["a_" + k] if k != "loss" else r["loss"] for r in rows]
        out[k + "_bias"], out[k + "_low"], out[k + "_high"] = interval(rows, diff)
        out[k + "_mae"] = fmean(map(abs, diff))
        if k in AMOUNT:
            out[k + "_direction"] = fmean(
                r["p_" + k + "_up"] == r["a_" + k + "_up"] for r in rows
            )
            out[k + "_scaled"] = fmean(abs(x) / r["s0"] for r, x in zip(rows, diff))
    out["duration_exact"] = fmean(r["p_duration"] == r["a_duration"] for r in rows)
    for k in ("brake_at", "accel_at"):
        out[k + "_exact"] = fmean(r["p_" + k] == r["a_" + k] for r in rows)
    return out


def cluster_diff(ref, other):
    delta = [a["loss"] - b["loss"] for a, b in zip(ref, other, strict=True)]
    avg, lo, hi = interval(ref, delta)
    obs = defaultdict(list)
    for r, d in zip(ref, delta):
        obs[r["code"]].append(d)
    total = sum(delta)
    leave = [
        (total - sum(v)) / (len(ref) - len(v))
        for v in obs.values()
        if len(v) < len(ref)
    ]
    ret = dict(
        delta=avg,
        low=lo,
        high=hi,
        equal_firm=fmean(map(fmean, obs.values())),
        loo_max=max(leave) if leave else None,
        loo_min=min(leave) if leave else None,
    )
    for k in AMOUNT:
        for scaled in (True, False):

            def err(r):
                return abs(r["a_" + k] - r["p_" + k]) / (r["s0"] if scaled else 1)

            ret[k + ("_scaled" if scaled else "_raw")] = fmean(
                err(a) - err(b) for a, b in zip(ref, other)
            )
    for k in ("high", "funded", "joint"):
        ra, rb = binary(ref, k)["recall"], binary(other, k)["recall"]
        ret[k + "_recall"] = ra - rb if ra is not None else None
    ret["pass_gate"] = int(
        len(obs) >= 20
        and hi < 0
        and ret["loo_max"] < 0
        and all(
            ret[k] is not None and ret[k] >= 0 for k in ("high_recall", "funded_recall")
        )
        and all(ret[k] <= 0 for k in ("op_scaled", "cash_scaled", "op_raw", "cash_raw"))
    )
    return ret


def selections(rows, h):
    yield "全部", rows
    reduced = []
    for group in groupby(rows, "code").values():
        last = 0
        for r in sorted(group, key=lambda r: r["year"]):
            if r["year"] >= last + h:
                reduced.append(r)
                last = r["year"]
    yield "不重叠", reduced
    if h != 3:
        return
    for k in (
        "stage",
        "group",
        "year",
        "a_state",
        "uncertain",
        "age",
        "jump",
        "bounce",
        "low",
        "delist",
        "p_high",
    ):
        groups = defaultdict(list)
        for r in rows:
            v = r[k]
            if k in ("uncertain", "delist"):
                v = int(bool(v))
            if k == "age":
                v = "≤3" if v <= 3 else "4–9" if v < 10 else "10+"
            groups[str(v)].append(r)
        for val, sub in groups.items():
            yield k + ":" + val, sub


def paired_report(detail):
    metrics, labels, diffs, companies = [], [], [], []
    for keys, rows in groupby([r for r in detail if r["paired"]], *KEY).items():
        header = dict(zip(KEY, keys))
        cells = groupby(rows, "code", "year")
        matrix = {key: {r["model"]: r for r in group} for key, group in cells.items()}
        main = [cell["近邻"] for cell in matrix.values()]
        for band, ref in selections(main, header["h"]):
            for model in MODELS:
                sub = [matrix[r["code"], r["year"]][model] for r in ref]
                meta = dict(header, band=band, model=model)
                metrics.append(dict(meta, **stats(sub)))
                if band in ("全部", "不重叠") or band.startswith(("stage:", "p_high:")):
                    for k in LABELS:
                        labels.append(dict(meta, label=k, **binary(sub, k)))
                if model != "近邻":
                    diffs.append(
                        dict(
                            meta,
                            n=len(ref),
                            firms=len({i["code"] for i in ref}),
                            **cluster_diff(ref, sub),
                        )
                    )
                if band == "全部":
                    for (c,), group in groupby(sub, "code").items():
                        companies.append(
                            dict(
                                meta,
                                code=c,
                                n=len(group),
                                loss=fmean(i["loss"] for i in group),
                                **{
                                    k + "_mae": fmean(
                                        abs(i["p_" + k] - i["a_" + k]) for i in group
                                    )
                                    for k in AMOUNT
                                },
                            )
                        )
    save("同池", metrics)
    save("识别", labels)
    save("配对差", diffs)
    save("按公司", companies)


def censor(manifest, detail):
    base = [r for r in detail if r["model"] == "外推"]
    cells = groupby(base, *KEY)
    for keys, rows in groupby(manifest, *KEY).items():
        measured = cells.get(keys, [])
        risk = [i for i in rows if not i["problem"] and i["status"] != "未成熟"]
        lost = len(risk) - len(measured)
        counts = Counter(
            "缺版" if i["status"].startswith("删失") else i["status"] for i in risk
        )
        for k in LABELS:
            yes = sum(i["a_" + k] for i in measured)
            yield dict(
                zip(KEY, keys),
                label=k,
                total=len(rows),
                excluded=sum(bool(i["problem"]) for i in rows),
                immature=sum(i["status"] == "未成熟" for i in rows),
                risk=len(risk),
                measured=len(measured),
                lost=lost,
                delisted=counts["退市删失"],
                event=counts["跨重组"],
                missing=counts["缺版"],
                paired=sum(i["paired"] for i in rows),
                training=sum(bool(i["train_issue"]) for i in risk),
                positive=yes,
                min_rate=frac(yes, len(risk)),
                max_rate=frac(yes + lost, len(risk)),
            )


def reliability(cases):
    """另估整段经验频率，不把逐年路径分类当概率。"""
    pools = defaultdict(list)
    held = []
    for o in cases:
        m = o["meta"]
        if m["problem"] or m["missing"]:
            continue
        v = features(o["a"], o["b"], o["z"])
        for key, obs in o["obs"].items():
            if obs["status"] != "可比":
                continue
            r = dict(
                id=o["id"],
                code=m["code"],
                split=m["split"],
                year=m["year"],
                cut=m["cut"],
                features=v,
                label=obs["label"],
                truth=summary(o["a"], o["b"], obs["path"], key[0]),
            )
            if m["layer"] == "原库":
                pools[key].append(r)
            else:
                held.append((key, r))
    fits = {}
    scored = []
    for key, r in held:
        cut = r["cut"]
        if (key, cut) not in fits:
            pool = [i for i in pools[key] if i["label"] < cut]
            fits[key, cut] = (
                Fit(pool, "近邻")
                if len(pool) >= 12 and len({i["code"] for i in pool}) >= 6
                else None
            )
        fit = fits[key, cut]
        if not fit:
            continue
        selected = fit.select(r["features"])
        for k in ("high", "persist", "positive", "joint", "funded"):
            p = fmean(i["truth"][k] for i in selected)
            base = fmean(i["truth"][k] for i in fit.rows)
            a = r["truth"][k]
            scored.append(
                dict(
                    split=r["split"],
                    window="完整" if key[0] else "年报",
                    h=key[1],
                    code=r["code"],
                    year=r["year"],
                    label=k,
                    cut=cut,
                    latest=max(i["label"] for i in fit.rows),
                    n=len(fit.rows),
                    neighbors=";".join(i["id"] for i in selected),
                    a=a,
                    p=p,
                    base=base,
                    brier=(p - a) ** 2,
                    null=(base - a) ** 2,
                )
            )
    save("经验频率", scored)
    for keys, rows in groupby(scored, *KEY, "label").items():
        for band, lower, u in [
            ("全", 0, 2),
            ("[0,.2)", 0, 0.2),
            ("[.2,.5)", 0.2, 0.5),
            ("[.5,1]", 0.5, 2),
        ]:
            sub = [i for i in rows if lower <= i["p"] < u]
            if sub:
                yield dict(
                    zip((*KEY, "label"), keys),
                    band=band,
                    n=len(sub),
                    firms=len({r["code"] for r in sub}),
                    **{
                        k: fmean(r[k] for r in sub)
                        for k in ("a", "p", "base", "brier", "null")
                    },
                )


def diagnosis(cases, detail):
    """按实际与预测的各自桥年拆累计现金差。缺明细时只给实有差，不补分解。"""
    idx = {(o["meta"]["code"], o["meta"]["year"]): o for o in cases}
    for r in detail:
        if r["model"] != "近邻" or r["h"] != 3:
            continue
        o = idx[r["code"], r["year"]]
        s = int(r["window"] == "完整")
        p = o["fit"]["paths"]["近邻"][: s + 3]
        a = o["obs"][s, 3]["path"]
        row = {
            k: r[k]
            for k in (
                *KEY,
                "code",
                "year",
                "group",
                "stage",
                "paired",
                "p_high",
                "a_high",
                "p_joint",
                "a_joint",
                "p_funded",
                "a_funded",
                "a_state",
                "a_g",
                "p_g",
                "a_cum",
                "p_cum",
                "s0",
            )
        }
        row["error"] = r["p_cum"] - r["a_cum"]
        row["wrong"] = ";".join(k for k in LABELS if r["a_" + k] != r["p_" + k])
        if all("wc" in b and "nopat" in b for b in a):

            def parts(path):
                sums = Counter()
                for b, y in zip(([o["b"]] + path)[s:], path[s:]):
                    br = bridge(b, y)
                    sums.update(
                        dict(
                            税后=y["nopat"],
                            转换=br["conversion"],
                            库存=b["inv"] - y["inv"],
                            应收=b["ar"] - y["ar"],
                            预付=b["pre"] - y["pre"],
                            应付=y["ap"] - b["ap"],
                            购建=-y["buy"],
                        )
                    )
                return sums

            diff = parts(p)
            diff.subtract(parts(a))
            row.update(diff)
            row["largest"] = max(diff, key=lambda k: abs(diff[k]))
        yield row


def phases(cases):
    for o in cases:
        obs = o["obs"][0, 1]
        if obs["status"] != "可比":
            continue
        m = o["meta"]
        nxt = stage24(o["b"], obs["path"][0], o["a"])["stage"]
        for model in ("不变", "近邻", "生命周期"):
            path = o["fit"]["paths"].get(model)
            p = m["stage"] if model == "不变" else path[0]["phase"] if path else None
            yield dict(
                split=m["split"],
                code=m["code"],
                year=m["year"],
                prior=m["last_stage"],
                stage=m["stage"],
                flags=m["uncertain"],
                actual=nxt,
                model=model,
                predicted=p,
                wrong=int(nxt != p) if p else None,
            )


def regression(detail):
    old = {
        (r["code"], int(r["year"]), int(r["h"]), r["model"]): r
        for r in table(OLD / "历史逐笔.csv")
        if r["layer"] == "主" and r["model"] in BASE
    }
    new = {
        (r["code"], r["year"], r["h"], r["model"]): r
        for r in detail
        if r["window"] == "年报"
    }
    for key, v in old.items():
        row = dict(
            zip(("code", "year", "h", "model"), key),
            old_state=v["a_state"],
            old_g=float(v["a_g"]),
        )
        n = new.get(key)
        if n:
            row.update(state=n["a_state"], paired=n["paired"])
            for k in ("a_s", "a_cash", "a_g", "p_s", "p_cash", "p_g"):
                row[k + "_diff"] = n[k] - float(v[k])
        yield row


def report(cases, manifest, detail):
    paired_report(detail)
    save("删失界", censor(manifest, detail))
    save("校准", reliability(cases))
    save("归因", diagnosis(cases, detail))
    trans = list(phases(cases))
    save("阶段转移", trans)
    save(
        "阶段混淆",
        (
            dict(zip(("split", "stage", "model", "actual", "predicted"), k), n=len(g))
            for k, g in groupby(
                trans, "split", "stage", "model", "actual", "predicted"
            ).items()
        ),
    )
    save("旧主复核", regression(detail))
    save("覆盖敏感性", supplementary())


def supplementary():
    """揭盲后的覆盖敏感性。只读逐笔结果，不重新择邻、调参或改主分母。"""
    keys = {
        (r["code"], r["year"], r["h"])
        for r in table(OLD / "历史逐笔.csv")
        if r["layer"] == "主" and r["model"] == "外推"
    }
    groups = defaultdict(list)
    for row in table(DOC / "逐笔.csv"):
        code = row["code"]
        r = {k: float(row[k]) for k in ("loss", "s0")}
        for k in (
            *AMOUNT,
            "g",
            "duration",
            "cum",
            "gap",
            *LABELS,
            "s_up",
            "op_up",
            "cash_up",
            "accel_at",
            "brake_at",
        ):
            for prefix in ("a_", "p_"):
                v = row[prefix + k]
                r[prefix + k] = float(v) if v else None
        r.update(code=code, year=row["year"], model=row["model"])
        if (
            row["window"] == "年报"
            and row["paired"] == "1"
            and (code, row["year"], row["h"]) in keys
        ):
            groups["423严格交集", row["h"]].append(r)
        if (row["split"], row["window"], row["h"]) == ("新增晚", "完整", "3") and row[
            "model"
        ] != "生命周期":
            groups["不要求阶段均值", "3"].append(r)
            if row["stage"] == "技术验证":
                groups["技术验证", "3"].append(r)
    for (band, h), rows in groups.items():
        models = (
            MODELS
            if band == "423严格交集"
            else tuple(k for k in MODELS if k != "生命周期")
        )
        cells = groupby(rows, "code", "year")
        pools = [
            {r["model"]: r for r in group}
            for group in cells.values()
            if len(group) == len(models)
        ]
        for model in models:
            sub = [cell[model] for cell in pools]
            out = dict(band=band, h=h, model=model, **stats(sub))
            for label in LABELS:
                out.update({label + "_" + k: v for k, v in binary(sub, label).items()})
            if model != "近邻":
                out.update(
                    {
                        "vs_" + k: v
                        for k, v in cluster_diff(
                            [cell["近邻"] for cell in pools], sub
                        ).items()
                    }
                )
            yield out
