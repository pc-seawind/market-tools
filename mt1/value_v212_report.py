"""一份矩阵投影到读端与清单。比较集先定公司，再用原排序和原预算。"""

import csv
from collections import Counter, defaultdict
from pathlib import Path
from .data import atomic_json
from .research_work import read
from .value_note_source import now
from .value_joint_rank import key, compare
from .value_range_matrix import envelope
from .value_range_report import csv_rows
from .value_v212_samples import VERSION
from .value_v212_forward import freeze


def fmt(v):
    return "—" if v is None else f"{v:.6f}"


def compact(t):
    return {k: v for k, v in t.items() if k not in ("flows", "pv", "parts", "paths")}


def projection(dest, k, z):
    path = dest / "inputs" / (k + ".json")
    job = read(path)["facts"]
    old = job.get("old")
    base = z["tests"]["基档"]
    ref = dict(
        version=VERSION,
        computed_at=z["computed_at"],
        source=str(dest / "results" / (k + ".json")),
        inputs=str(path),
        host=z["host"],
        issuer=z["issuer"],
        price=z["price"],
        received_at=z["received_at"],
        model_version=z["version"],
        operations=z["operations"],
        specific=z["specific"],
        effects=z["effects"],
        relative=z["relative"],
        assumptions=z["costs"]["全窗"],
        tests=z["tests"],
        paths=base.get("paths", []),
        cases={
            name: dict(t, grid=[r for r in z["grid"] if r["side"] == name])
            for name, t in z["sides"].items()
        },
        grid=envelope(z["grid"]),
        missing_reasons=dict(Counter(t["reason"] for t in z["grid"] if "reason" in t)),
        previous={
            name: t for name, t in old.items() if name not in ("flows", "relative")
        }
        if old
        else None,
    )
    ref["result"] = ref["source"]
    if not old:
        evidence = dest / "drivers/results" / (k + ".json")
        data = read(evidence)
        ref["driver_controls"] = dict(
            source=str(evidence),
            reason=data["reason"],
            received_at=data["received_at"],
            cases={n: compact(t) for n, t in data["cases"].items()},
        )
    ref["sensitivity"] = {
        n: {
            **{j: v for j, v in t.items() if j not in ("pure", "linked")},
            **{j: compact(t[j]) for j in ("pure", "linked") if j in t},
        }
        for n, t in z["costs"].items()
    }
    return ref


def describe(k, p, coverage=None):
    t = p["tests"]
    b = t["基档"]
    u = p["grid"]
    prior = p["previous"]
    prior_text = f"R2 {fmt(prior['value'])}→" if prior else "新增"
    verdict = "无解" if b["covers"] is None else ("覆盖" if b["covers"] else "不覆盖")
    other = (
        "；".join(
            f"余现不认{label} {fmt(r['value'])}"
            for label, r in zip(["未付", "已付"], b.get("payments", []))
        )
        if len(p["paths"]) == 2
        else ""
    )
    return (
        f"{k} {prior_text}基档 {fmt(b['value'])}，WACC {fmt(b['wacc'])}，{verdict} {fmt(p['price'])}，"
        f"边际 {fmt(b['safety'])}，单压 {fmt(t['单压']['value'])}，联合 {fmt(t['联合']['value'])}，"
        f"专项 {fmt(t['专项']['value'])}，专项联合 {fmt(t['专项联合']['value'])}，"
        + (coverage or f"敏感性 有效{u['valid']}/缺{u['missing']}/覆盖{u['covers']}。")
        + b.get("reason", "")
        + other
        + (
            "；经营对照："
            + "；".join(
                f"{label} {fmt(t['value'])}"
                for label, t in p["driver_controls"]["cases"].items()
            )
            if "driver_controls" in p
            else ""
        )
    )


def matrix(dest, c, profiles):
    source = dest / "matrix" / (c + ".json")
    vals = list(profiles.values())
    counts = {
        label: sum(p["grid"][label] for p in vals)
        for label in ("valid", "missing", "covers")
    }
    tests = [p["tests"]["基档"] for p in vals]
    payments = {
        k: {
            label: dict(row, assumed_paid=row["paid"])
            for label, row in zip(
                ("不认剩余现等·假设未付", "不认剩余现等·假设已付"),
                p["tests"]["基档"]["payments"],
            )
        }
        for k, p in profiles.items()
        if len(p["paths"]) == 2
    }
    book = dict(
        version=VERSION,
        code=c,
        base=envelope(tests),
        sensitivity=counts,
        cash_stress=payments,
        values=profiles,
        source=str(source),
    )
    atomic_json(source, book)
    book["profiles"] = book.pop("values")
    return book


def cohort(archive, results, papers, mapping):
    with (archive / "cohort.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    root = archive.parent.parent
    formal = read(root / "value-a56f/v28-r2/study/formal.json")
    hist = read(root / "value-a56f/v28/study/history.json")
    original = read(
        Path(read(Path(read(archive / "manifest.json")["intake"]))["ranked"])
    )
    rotation = {r["code"]: r["rotation_position"] for r in original}
    valid = []
    for row in rows:
        c = row["code"]
        layer = papers[c]["layer"] if c in papers else row["layer"]
        keys = mapping.get(c, [])
        score = None
        if layer == "完整基档":
            if results[c]["tests"]["基档"]["value"] is None:
                layer = "资本缺格"
            else:
                score = key(hist[c], results[c])
        row.update(profiles=keys, current=layer, comparison=score is not None)
        if score is not None:
            valid.append(dict(code=c, score=score, rank=rotation[c], rankable=True))
    added = [r["code"] for r in rows if r["comparison"] and r["rankable"] == "False"]
    contrasts = {}
    if added:
        previous = [
            r["code"] for r in sorted(original, key=lambda t: t["queue_position"])
        ]
        for label, subset in [
            ("全可比", valid),
            ("交集", [r for r in valid if r["code"] not in added]),
        ]:
            contrasts[label] = compare(
                subset, formal["order"], previous, formal["budget"]
            )
        contrasts.update(
            score_inputs=valid,
            added=added,
            budget=formal["budget"],
            actual=formal["actual"],
            basis="同一截面，沿用历史质量/增长与原压力键；只读V2四路及R2母版队列按共同集合取前N，r2对新增者不是旧估值名次。",
        )
    return rows, contrasts


def diagnostics(dest, k, z):
    j = read(dest / "inputs" / (k + ".json"))["facts"]
    t = z["tests"]
    b = t["基档"]
    e = z["effects"]
    old = j.get("old", {})
    risk = j["risk"]
    curve = z["costs"]

    def linked(key):
        return curve[key].get("linked", {}).get("value")

    a = curve["全窗"]
    group = [r["linked"]["covers"] for r in curve.values() if "linked" in r]
    label = "敏感" if True in group and False in group else "有效格同向"
    if None in group:
        label += "，有不可持续格"
    return dict(
        code=z["issuer"],
        key=k,
        layer=j["layer"],
        price=z["price"],
        old=old.get("value"),
        old_w=old.get("wacc"),
        old_g=old.get("g"),
        old_tv=old.get("terminal_weight"),
        n=risk["full"]["n"],
        beta=a["beta"],
        se=risk["full"]["hc1"],
        low=risk["full"]["interval"][0],
        high=risk["full"]["interval"][1],
        weekly=risk["weekly"].get("beta"),
        sen=risk["sen"],
        debt=a["debt"],
        market=a["equity"],
        kd=a["kd"],
        tax=a["shield"],
        wacc=b["wacc"],
        g=b["g"],
        spread_bp=b["spread"] * 10000,
        tv=b.get("terminal_weight"),
        pure_delta=e.get("pure"),
        reinvest_delta=e.get("reinvestment"),
        value=b["value"],
        safety=b["safety"],
        covers=b["covers"],
        flipped=b.get("flipped"),
        issue=b.get("reason"),
        robust=linked("稳健"),
        peer=linked("行业"),
        pooled=linked("收缩"),
        week=linked("周频"),
        sensitivity=label,
        delayed_delta=e.get("delayed", {}).get("delta"),
        op_control_delta=e.get("margin_delta"),
        paid_delta=e.get("evidence_delta"),
        single=t["单压"]["value"],
        joint=t["联合"]["value"],
        special=t["专项"]["value"],
        special_joint=t["专项联合"]["value"],
        low_case=t["全压下沿"]["value"],
        required=b.get("reverse", {}).get("margin"),
        check=b.get("reverse", {}).get("check"),
        host=z["host"],
        result=str(dest / "results" / (k + ".json")),
    )


def material(dest, rows, papers, results, v, rank):
    sections = {name: {} for name in ("condition", "capital", "recheck", "outlook")}
    # 未涉及的补证保留原版本和原件，不把历史诊断换标为本版资本口径。
    prior = v["recheck"]["items"]
    for row in rows:
        c = row["code"]
        ks = row["profiles"]
        name = row["name"]
        common = dict(code=c, version=VERSION, note_at=v["note_at"])
        if ks or c in papers:
            risk_path = dest / "beta/results" / (c + ".json")
            risk = read(risk_path)
            sections["capital"][c] = dict(
                common,
                source=str(risk_path),
                full=risk["full"],
                weekly=risk["weekly"],
                sen=risk["sen"],
                industry=risk["industry"],
                scope=risk["scope"],
                profiles={
                    k: dict(
                        source=str(dest / "results" / (k + ".json")),
                        base=compact(results[k]["tests"]["基档"]),
                        assumptions=results[k]["costs"]["全窗"],
                        sensitivity=envelope(results[k]["grid"]),
                    )
                    for k in ks
                },
                text=f"{VERSION} 资本｜{name} β={fmt(risk['full']['beta'])}，HC1={fmt(risk['full']['hc1'])}，Sen={fmt(risk['sen'])}；{risk['scope']}",
            )
        if c in papers:
            p = papers[c]
            b = p["bridge"]
            path = str(dest / "papers" / (c + ".json"))
            sections["recheck"][c] = dict(
                common,
                workpaper=path,
                source=path,
                bridge=b,
                action=p["action"],
                reviewed_at=p["reviewed_at"],
                cash_reviewed_at=p["cash_reviewed_at"],
                sources=p["sources"],
                layer=p["layer"],
                text=f"{VERSION} 补证｜{name} {p['layer']}，9月现等 {b['cash']:,.2f}元，债 {b['debt']:,.2f}元，12/25直接 {b['market']['shares']}股。"
                + p["action"]["note"]
                + p["reason"],
            )
        elif c in prior:
            if ks:
                sections["recheck"][c] = dict(
                    common,
                    workpaper=prior[c]["workpaper"],
                    evidence_version=prior[c]["version"],
                    source=prior[c]["workpaper"],
                    text=f"{VERSION} {name} 沿原经营证据，权益桥与支付压力见本版矩阵。",
                )
            else:
                sections["recheck"][c] = prior[c]
        if ks:
            profiles = {k: projection(dest, k, results[k]) for k in ks}
            book = matrix(dest, c, profiles)
            if book["cash_stress"] and c in sections["recheck"]:
                sections["recheck"][c]["cash_stress"] = book["cash_stress"]
            desc = "；".join(describe(k, p) for k, p in profiles.items())
            text = f"{VERSION} {name} {row['current']}｜{desc}"
            if row["current"] == "每股条件":
                sections["condition"][c] = dict(book, text=text + "。条件不入序。")
            else:
                sections["outlook"][c] = dict(
                    book,
                    note_at=v["note_at"],
                    rank=rank.get(c),
                    text=text + f" 研究名次{rank.get(c, '—')}。",
                )
        elif c in v["items"]:
            sections["outlook"][c] = v["items"][c]
    return sections


def publish(dest, manifest, v, keys, *, observation_start=None):
    archive = Path(v["parent"]).parent
    results = {k: read(dest / "results" / (k + ".json")) for k in keys}
    papers = {c: read(dest / "papers" / (c + ".json")) for c in v["v211"]["bridges"]}
    mapping = defaultdict(list)
    for k, z in results.items():
        mapping[z["issuer"]].append(k)
    rows, comparison = cohort(archive, results, papers, mapping)
    atomic_json(dest / "comparison.json", comparison)
    rank = (
        {
            r["code"]: r["tied"]
            for r in comparison["全可比"]["control"]["formal"]["rows"]
        }
        if comparison
        else {}
    )
    for r in rows:
        r.update(research_rank=rank.get(r["code"]))
    csv_rows(dest / "cohort.csv", rows)
    lines = [diagnostics(dest, k, z) for k, z in results.items()]
    csv_rows(dest / "diagnostics.csv", lines)
    csv_rows(
        dest / "sensitivity.csv",
        [
            dict(key=k, **{a: b for a, b in compact(t).items() if a != "reverse"})
            for k, z in results.items()
            for t in z["grid"]
        ],
    )
    csv_rows(
        dest / "stress.csv",
        [
            dict(key=k, test=n, **compact(t))
            for k, z in results.items()
            for n, t in z["tests"].items()
        ],
    )
    sets = {
        n: dict(
            layers=dict(Counter(r["current"] for r in group)),
            rankable=sum(r["comparison"] for r in group),
            protected=sum(r["protected"] == "True" for r in group),
            both=sum(r["after_both"] == "True" for r in group),
        )
        for n, group in [
            ("450", rows),
            ("431", [r for r in rows if r["group"] == "new"]),
        ]
    }
    csv_rows(
        dest / "bridges.csv",
        [
            dict(
                code=c,
                name=p["name"],
                layer=p["layer"],
                reason=p["reason"],
                **p["bridge"],
                action=p["action"]["note"],
                paper=str(dest / "papers" / (c + ".json")),
            )
            for c, p in papers.items()
        ],
    )
    csv_rows(
        dest / "sources.csv",
        [dict(code=c, **s) for c, p in papers.items() for s in p["sources"].values()],
    )
    sections = material(dest, rows, papers, results, v, rank)
    obs = freeze(
        dest, rows, results, read(archive / "forward/measurements.json")["items"]
    )
    stamp = now()
    # 仅修订读端时，原版本的目标与收益起点保持不变。
    start = observation_start or stamp
    obs.update(visible_at=start, published_at=stamp)
    for records in sections.values():
        for r in records.values():
            if r["version"] == VERSION:
                r.update(published_at=stamp)
    chapter = {
        k: dict(version=VERSION, published_at=stamp, codes=list(items), items=items)
        for k, items in sections.items()
    }
    full = chapter.pop("outlook")
    bases = [r["code"] for r in rows if r["current"] == "完整基档"]
    summary = (
        f"{VERSION} 事后独立研究｜12/25价，原30家41组，新增伟思医疗基档、5家仅条件、蓝科仅财务；"
        f"新产业WACC≤g，本资本口径有效基档{len(bases)}、共同可比{len(rank)}。未改正式队列与观察。"
    )
    chapter["recheck"].update(
        text=summary,
        base_codes=bases,
        outlook_codes=full["codes"],
        rankable_codes=list(rank),
    )
    chapter["capital"].update(
        diagnostic_codes=[c for c in mapping if c not in papers],
        added_codes=list(papers),
        modeled_codes=list(mapping),
    )
    summary_data = dict(
        before=v["v211"]["sets"],
        after=sets,
        profiles=len(keys),
        issuers=len(mapping),
        newly_comparable=comparison.get("added", []),
        observation=obs["counts"],
        comparison=str(dest / "comparison.json"),
        driver_receipt=str(dest / "drivers/receipt.json"),
        observation_start=start,
    )
    view = dict(
        manifest,
        **chapter,
        epoch=v["epoch"],
        source=v["source"],
        note_at=v["note_at"],
        evidence_at=max(p["cash_reviewed_at"] for p in papers.values()),
        published_at=stamp,
        observation_start=start,
        observation=obs,
        items=full["items"],
        codes=full["codes"],
        text=summary,
        summary=summary_data,
        external_delivery=False,
    )
    receipt = dict(
        summary_data,
        version=VERSION,
        published_at=stamp,
        projection=str(dest / "published.json"),
        external_delivery=False,
        requests=0,
        models={},
    )
    for part in ("beta", "results"):
        values = (
            results.values()
            if part == "results"
            else [
                read(dest / "beta/results" / (c + ".json")) for c in sections["capital"]
            ]
        )
        tally = defaultdict(list)
        for t in values:
            tally[t["host"]].append(t["seconds"])
        receipt["models"][part] = {
            k: dict(n=len(s), seconds=sum(s)) for k, s in tally.items()
        }
    atomic_json(dest / "receipt.json", receipt)
    atomic_json(dest / "published.json", view)
    return receipt
