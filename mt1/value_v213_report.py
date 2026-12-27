"""显式发布到独立目录；既有读端通过 --outlook 选择整版。"""

from collections import Counter, defaultdict
from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_daily import ROOT
from .value_joint_rank import key, compare
from .value_v212_revision import split_ranks
from .value_range_report import csv_rows, fmt
from .value_v213 import table
from .value_v213_forward import snapshot, attach
from .value_v213_market import VERSION


def risk_table(root):
    result = []
    for d in (root, root / "extension"):
        p = read(d / "plan.json")
        for c in p["order"]:
            name = f"{c}.json"
            src = d / "risk/results" / name
            z = read(src)
            a = read(d / "risk/inputs" / name)
            halt = d / "pages" / f"{c}-suspend_d.json"
            suspensions = None
            if halt.exists():
                data = read(halt)["body"]["data"]
                suspensions = {r[1] for r in data["items"] if r[2] == "S"} & set(
                    z["missing"]
                )
            for period, w in z["windows"].items():
                row = dict(
                    code=c,
                    role="原样"
                    if d == root and c in p["codes"]
                    else "同业"
                    if d == root
                    else "补算",
                    period=period,
                    listed=z["listed"],
                    short=w["short_listing"],
                    start=w["start"],
                    end=w["end"],
                    first=w["first"],
                    last=w["last"],
                    expected=w["required"],
                    days=w["daily"]["n"],
                    weeks=w["weekly"]["n"],
                    beta=w["daily"].get("beta"),
                    se=w["daily"].get("hc1"),
                    ci=w["daily"].get("interval"),
                    weekly=w["weekly"].get("beta"),
                    sen=w.get("sen"),
                    week_sen=w.get("week_sen"),
                    early=w.get("early", {}).get("beta"),
                    late=w.get("late", {}).get("beta"),
                    missing_days=sum(t >= w["start"] for t in z["missing"]),
                    zero=sum(t >= w["start"] for t in z["zero"]),
                    suspended=sum(t >= w["start"] for t in suspensions)
                    if suspensions is not None
                    else None,
                    events=w["events"],
                    panel_overlap=a["overlap"],
                    diff_total=len(a["differences"]),
                    diff_panel=sum(t[2] == "原/此次" for t in a["differences"]),
                    source=str(src),
                    host=z["host"],
                )
                result.append(row)
    return result


def detail(root):
    grid = []
    stress = []
    assets = []
    profiles = defaultdict(dict)
    for d in (root, root / "extension"):
        for src in sorted((d / "model/results").glob("*.json")):
            z = read(src)
            c, k = z["issuer"], z["code"]
            cases = {}
            for period, rates in z["windows"].items():
                for name, v in rates.items():
                    coord = dict(
                        code=c, key=k, window=period, cost=name, price=z["price"]
                    )
                    for r in v["grid"]:
                        grid.append(
                            dict(
                                coord,
                                side=r["side"],
                                g=r["g"],
                                rule=r["rule"],
                                roic=r["roic"],
                                wacc=r["wacc"],
                                computed=r["computed"],
                                value=r["value"],
                                reason=r.get("reason"),
                                safety=r["safety"],
                                covers=r["covers"],
                                terminal=r.get("terminal_weight"),
                                source=str(src),
                            )
                        )
                    for r in v.get("assets", []):
                        assets.append({**coord, **r})
                    for label, test in v.get("tests", {}).items():
                        stress.append(
                            dict(
                                coord,
                                test=label,
                                beta=v["capital"]["beta"],
                                wacc=test.get("wacc"),
                                g=test.get("g"),
                                roic=test.get("roic"),
                                tv=test.get("terminal_weight"),
                                value=test["value"],
                                safety=test["safety"],
                                covers=test["covers"],
                                flip=test.get("flip"),
                                previous=test.get("previous"),
                                reason=test.get("reason"),
                                reverse=test.get("reverse"),
                                source=str(src),
                            )
                        )
                    if name in ("全窗", "周频"):
                        cases[period + name] = dict(
                            capital=v["capital"],
                            tests=v.get("tests"),
                            effects=v.get("attribution"),
                        )
            profiles[c][k] = dict(
                source=str(src),
                host=z["host"],
                price=z["price"],
                relative=z["relative"],
                cases=cases,
            )
    for name, rows in [("grid", grid), ("stress", stress), ("assets", assets)]:
        csv_rows(root / (name + ".csv"), rows)
    computed = [z for z in grid if z["computed"]]
    valid = [z for z in computed if z["value"] is not None]
    total = dict(
        planned=len(grid),
        computed=len(computed),
        valid=len(valid),
        uncomputed=len(grid) - len(computed),
        invalid=Counter(z["reason"] for z in computed if z["value"] is None),
        nonpositive=sum(z["value"] <= 0 for z in valid),
        covers=sum(z["covers"] for z in valid),
    )
    return profiles, total


def classification(row, models):
    old = row["current"]
    if old == "每股条件" or row["protected"] == "True" or not models:
        return old
    if old in ("完整基档", "资本缺格", "仅财务"):
        main = models[row["code"]]["cases"]["3Y全窗"]["tests"]
        return (
            "完整基档"
            if main and main["基档"]["value"] is not None
            else ("资本缺格" if old != "仅财务" else old)
        )
    return old


def admissions(base, row, models):
    c = row["code"]
    new = classification(row, models)
    folder = Path(base["prior"])
    path = folder / "value-a0a5/study/coverage" / f"{c}.json"
    gate = Path(base["b"]) / "admissions" / f"{c}.json"
    reasons = []
    refs = []
    if path.exists():
        summary = read(path)["summary"]
        refs.append(str(path))
        if new == "仅财务":
            reasons.extend(summary["gaps"] or [summary["subset"]])
    if gate.exists():
        h = read(gate)
        refs.append(str(gate))
        reasons.extend(s for s in (h["support"], h["blocker"], h["falsifier"]) if s)
    if models:
        k = next(iter(models))
        src = Path(models[k]["source"]).parent.parent / "inputs" / f"{k}.json"
        refs.append(str(src))
        facts = read(src)["facts"]
        profile = facts["x"]["profile"]
        reasons.extend([profile["segment"], profile.get("business") or profile["fail"]])
        if profile.get("fail") and profile.get("business"):
            reasons.append(profile["fail"])
        t = models[k]["cases"]["3Y全窗"]["tests"]
        if t and t["基档"].get("reason"):
            reasons.append(t["基档"]["reason"])
        if row["current"] == "资本缺格" and new == "完整基档":
            reasons.append("原经营及股权桥不变，仅资本窗恢复")
    if not reasons or new == "不可估":
        note = ROOT / "financial" / base["epoch"] / "v25/companies" / f"{c}.json"
        a = read(note)
        refs.append(str(note))
        reasons.extend(a["gaps"] or [a["status"]])
    if row["group"] == "financial":
        reasons.append("金融业不套工业FCFF")
    if row["protected"] == "True":
        reasons.append("保护原件不改")
    need = "年报同范围合并附注、分部量价/回款、股本行动与摊薄表"
    if row["group"] == "financial":
        need = "金融监管资本与资产质量专表"
    elif row["after_bridge"] == "False":
        need = "受限资金、到期项与有息债务附注及股本行动"
    elif row["historical"] == "False":
        need = "两期购建及采购应付分类、租入变动与现金流补充资料"
    elif row["group"] != "new":
        need = "独立样本登记与可比范围，暂不并池"
    return dict(
        code=c,
        name=row["name"],
        group=row["group"],
        protected=row["protected"],
        both=row["after_both"],
        old=row["current"],
        layer=new,
        reason="；".join(dict.fromkeys(reasons)),
        next=need,
        profiles=list(models),
        prior_rank=row["research_rank"],
        sources=refs,
    )


def rankings(root, p, rows, profiles):
    sources = read(Path(p["b"]) / "comparison.json")["sources"]
    queue = read(Path(sources["r2"]))
    formal = read(Path(sources["formal"]))
    hist = read(root.parents[1] / "value-a56f/v28/study/history.json")
    rotation = {r["code"]: r["rotation_position"] for r in queue}
    positions = dict(
        r2={r["code"]: r["queue_position"] for r in queue},
        formal={c: i for i, c in enumerate(formal["order"], 1)},
    )
    prior = {
        r["code"]: dict(rank=int(r["prior_rank"])) for r in rows if r["prior_rank"]
    }
    eligible = []
    for r in rows:
        c = r["code"]
        if r["layer"] != "完整基档":
            continue
        t = profiles[c][c]["cases"]["3Y全窗"]
        score = key(hist[c], t)
        if score is not None:
            eligible.append(dict(code=c, rank=rotation[c], score=score, rankable=True))
        else:
            r["reason"] += "；历史质量字段或全压缺格，不入可比"
    comp = dict(
        sources=sources,
        inputs=eligible,
        budget=formal["budget"],
        actual=formal["actual"],
    )
    for label, cohort in [
        ("全可比", eligible),
        ("交集", [r for r in eligible if r["code"] in prior]),
    ]:
        comp[label] = compare(
            cohort,
            formal["order"],
            sorted(positions["r2"], key=positions["r2"].get),
            formal["budget"],
        )
    split_ranks(comp, prior, positions)
    comp["version"] = VERSION
    for scope in ("全可比", "交集"):
        info = {z["code"]: z for z in comp[scope]["control"]["r2"]["rows"]}
        for r in rows:
            t = info.get(r["code"], {})
            if scope == "全可比":
                r.update(
                    rank=t.get("valuation_rank"),
                    queue=t.get("original_queue_position"),
                    restricted=t.get("prior_queue_position"),
                    queue_move=t.get("queue_delta"),
                )
            else:
                r.update(
                    common_old=t.get("prior_valuation_rank"),
                    common_new=t.get("valuation_rank"),
                    change=t.get("valuation_delta"),
                )
    return comp


def publish(root):
    if root.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("只写独立研究")
    with lock(root, blocking=False):
        if (root / "published.json").exists():
            return read(root / "receipt.json")
        p = read(root / "plan.json")
        b = Path(p["b"])
        v = read(b / "forward/reader/published.json")
        origin = read(b / "published.json")
        extra = read(root / "extension/plan.json")
        for d, keys in (
            (root, [r["key"] for r in table(b / "profiles.csv")]),
            (root / "extension", extra["codes"]),
        ):
            for k in keys:
                if not (d / "model/results" / f"{k}.json").exists():
                    raise RuntimeError("待收割：" + k)
        csv_rows(root / "risk.csv", risk_table(root))
        profiles, total = detail(root)
        cfg = dict(p, prior=str(root.parents[1]), epoch=v["epoch"])
        rows = [
            admissions(cfg, r, profiles.get(r["code"], {}))
            for r in table(b / "cohort.csv")
        ]
        ranks = rankings(root, p, rows, profiles)
        atomic_json(root / "comparison.json", ranks)
        csv_rows(root / "cohort.csv", rows)

        def counts(rr):
            return dict(
                n=len(rr),
                layers=Counter(r["layer"] for r in rr),
                rankable=sum(r["rank"] is not None for r in rr),
                both=sum(r["both"] == "True" for r in rr),
                protected=sum(r["protected"] == "True" for r in rr),
            )

        stats = counts(rows)
        after = {"450": stats, "431": counts([r for r in rows if r["group"] == "new"])}
        recovered = [
            r["code"]
            for r in rows
            if r["old"] == "资本缺格" and r["layer"] == "完整基档"
        ]
        added = [
            r["code"] for r in rows if r["old"] == "仅财务" and r["layer"] == "完整基档"
        ]
        text = (
            f"{VERSION} 12/25冻结价事后对照，3年日频主窗｜原37家，另实算{len(extra['codes'])}家；"
            f"完整{stats['layers']['完整基档']}，可比{stats['rankable']}，资本恢复{len(recovered)}，新增{len(added)}。"
            f"新格{total['valid']}/{total['planned']}有效；旧7415格仅引用，非推荐。"
        )

        def section(items):
            return dict(version=VERSION, codes=list(items), items=items, text=text)

        research = {}
        conditions = {}
        caps = {}
        outlook = {}
        for r in rows:
            c = r["code"]
            ident = dict(code=c, version=VERSION, note_at=v["note_at"])
            research[c] = dict(
                ident,
                review=r,
                text=f"{VERSION} {r['name']} {r['layer']}｜{r['reason']}；下查{r['next']}",
            )
            if c in p["codes"] or c in extra["codes"]:
                d = root if c in p["codes"] else root / "extension"
                src = d / "risk/results" / f"{c}.json"
                windows = read(src)["windows"]
                caps[c] = dict(
                    ident,
                    source=str(src),
                    windows=windows,
                    text=f"{VERSION} 资本｜"
                    + "；".join(
                        f"{k} {z['daily']['n']}日 β {fmt(z['daily'].get('beta'))}，周β {fmt(z['weekly'].get('beta'))}"
                        for k, z in windows.items()
                    ),
                )
            if c not in profiles:
                continue
            desc = []
            for k, g in profiles[c].items():
                t = g["cases"]["3Y全窗"]["tests"]
                if not t:
                    desc.append(k + " 未取到折现样本")
                    continue
                desc.append(
                    k
                    + " "
                    + "，".join(
                        tag + fmt(t[tag]["value"])
                        for tag in ("基档", "单压", "联合", "专项联合")
                    )
                    + "，原价"
                    + fmt(g["price"])
                    + ("；" + t["基档"]["reason"] if "reason" in t["基档"] else "")
                )
            label = "不入研究序" if not r["rank"] else "研究序" + str(r["rank"])
            target = conditions if r["layer"] == "每股条件" else outlook
            target[c] = dict(
                ident,
                profiles=profiles[c],
                rank=r["rank"],
                layer=r["layer"],
                text=f"{VERSION} {r['name']} 3Y日频｜" + "；".join(desc) + "；" + label,
            )
        receipt = dict(
            version=VERSION,
            prior_model=origin["model_version"],
            prior_reader=v["published_at"],
            old_grid=origin["summary"]["sensitivity"],
            before=origin["summary"]["after"],
            after=after,
            recovered=recovered,
            new=added,
            attempted=extra["codes"],
            grid=total,
            registered=p["registered"],
            external_delivery=False,
        )
        view = dict(
            version=VERSION,
            model_version=VERSION,
            epoch=v["epoch"],
            day=v["day"],
            source=v["source"],
            note_at=v["note_at"],
            parent=str(b / "forward/reader/published.json"),
            parent_at=v["published_at"],
            text=text,
            summary=receipt,
            registered_at=p["registered"],
            frozen_at=v["frozen_at"],
            macro=v["macro"],
            external_delivery=False,
            observation_start=v["observation_start"],
            observation=origin["observation"],
            capital=section(caps),
            condition=section(conditions),
            recheck=section(research),
            items=outlook,
            codes=list(outlook),
        )
        dest = root / "forward"
        initial = snapshot(view, dest)
        attach(view, initial)
        receipt.update(published_at=view["published_at"], initial=initial["summary"])
        atomic_json(dest / "initial.json", initial)
        atomic_json(root / "receipt.json", receipt)
        atomic_json(root / "published.json", view)
        return receipt


if __name__ == "__main__":
    import sys

    print(publish(Path(sys.argv[1])))
