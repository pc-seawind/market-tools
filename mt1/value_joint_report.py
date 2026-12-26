"""V2.8 单写研究读端：观察登记独立于原报告、推荐与指派。"""

from collections import Counter
from pathlib import Path
from .data import atomic_json
from .research_work import read
from .value_joint import VERSION, counts
from .value_joint_rank import compare, ranks
from .value_note_source import now
from .value_outlook_report import fmt, pct, mm, write_csv
from .value_panel_report import assess


def describe(name, inp, result, baseline, h, position):
    x = inp["facts"]
    c = x["code"]
    p = x["profile"]
    a = baseline["assumptions"]
    main = baseline["cases"]["基"]
    met = assess(x, baseline)
    t = result.get("tests", {})
    addresses = inp["document"], inp["q3"]["document"]
    lines = [
        f"## {name} {c}｜{x['industry']}｜12/25 {x['price']} 元",
        f"[中报 p{p['page']}]({addresses[0]['source']}#page={p['page']}) {p['segment']}；{p['business']} [三季报]({addresses[1]['source']})。证伪：{p['fail']}",
        f"首见 {addresses[0]['first_seen_at']} / {addresses[1]['first_seen_at']}。9M经营利润率 {pct(a['margin'])}；H1核算 FCFF {mm(x['history']['fcff'])} 百万元。12/25股本 {x['shares']}；{p.get('change', '行动与股本详见输入原件')}。",
        f"FY23–25 ROIC(%) {h.get('roic')}；经营现金全正 {h.get('cash_positive')}；24、25、26前三季同比 {' / '.join(map(pct, h.get('growth', [])))}。同业历史齐 {h.get('peer_n')}，中位ROIC(%) {fmt(h.get('peer_roic'))}，增长下沿中位 {pct(h.get('peer_floor'))}。",
        f"预测：{met['evidence']}；三档DCF "
        + " / ".join(
            fmt(z.get("dcf", {}).get("value")) for z in baseline["cases"].values()
        )
        + f"；同业/历史相对锚 {fmt(met['relative']['peer']['value'])}/{fmt(met['relative']['history']['value'])}；统一利润率反解 {main['reverse']['status']} {pct(main['reverse'].get('margin'))}。",
        f"基档原36格覆盖/有效/无效 {met['covered']}/{met['valid']}/{met['invalid']}；缺项：{'；'.join(met['missing']) or '—'}。",
    ]
    if not t:
        return lines + [result["reason"]]
    lines += [
        f"公司压力幅度：{pct(t['专项联合'].get('loss'))} EBIT率降幅，另按所列专项调整。"
        if result["specific"] != "自身历史率差替代"
        else f"公司压力替代降幅 {pct(main['path']['margin_stress'])}（H1至9M经营率差、9M毛利率同比差取绝对值较大者）。",
        f"基档 WACC {pct(a['wacc'])}，税 {pct(a['tax'])}，g {pct(main['dcf']['g'])}，稳态增量回报 {pct(a['steady'])}，终值/EV {pct(main['dcf']['terminal_weight'])}。专项：{result['specific']}；联合研究位 {position or '—'}。",
        "",
        "|场景|元/股|覆盖|1−P/V|V/P−1|终值/EV|",
        "|---|---:|---|---:|---:|---:|",
    ]
    for label, item in t.items():
        tv = item.get("dcf", main["dcf"] if label == "基档" else {}).get(
            "terminal_weight"
        )
        lines.append(
            f"|{label} {item.get('driver', '')}|{fmt(item['value'])}|{flag(item['covers'])}|{pct(item['safety'])}|{pct(item['upside'])}|{pct(tv)}|"
        )
        if item.get("reason"):
            lines[-1] = lines[-1].replace(label, label + "·" + item["reason"])
    j = t["联合"]
    if "dcf" in j:
        d, b = j["dcf"], j["bridge"]
        lines += [
            "",
            f"回款占款 {mm(b['ar_step'])} 百万元；其余联合条件不变时覆盖上限 {fmt(j['threshold_days'])} 天（负数表示零天也不足）。权益桥 {mm(b['adjustment'])}，显性 {mm(d['explicit'])}，终值现值 {mm(d['terminal_pv'])}。联合 WACC {pct(d['wacc'])}，g/增量回报 {pct(d['retained'])}。",
            "",
            "|联合，百万元|销售|EBIT|NOPAT|ΔWC|净投入|FCFF|折现天|计价现值|",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for f in j["flows"]:
            lines.append(
                "|"
                + ("Q4" if f["year"] == 2026 else str(f["year"]))
                + "|"
                + "|".join(
                    mm(f[k])
                    for k in (
                        "sales",
                        "ebit",
                        "nopat",
                        "delta_wc",
                        "reinvestment",
                        "fcff",
                    )
                )
                + f"|{f['days']}|{mm(f['pv'])}|"
            )
    lines += ["", "|沪深300日窗|个股n/β|同行n/β|", "|---|---|---|"]
    for w in x["windows"].values():
        lines.append(
            f"|{w['start']}–{w['end']}|{w['n']}/{fmt(w['beta'])}|{w['peer_n']}/{fmt(w['median'])}|"
        )
    lines += [
        "",
        f"年化利息/本金 {pct(result['cost']['annual_interest'])}，同口径去杠杆样本 {len(x['levered'])}；行业再杠杆联合 {fmt(result.get('peer_joint', {}).get('value'))}。",
        "",
        "|条件|β|债权重|Ke|Kd|WACC|只换折现|增量回报联动|",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, z in result["cost"]["parameters"].items():
        lines.append(
            "|"
            + label
            + " "
            + z.get("reason", "")
            + "|"
            + fmt(z.get("beta"))
            + "|"
            + "|".join(pct(z.get(k)) for k in ("debt_weight", "ke", "kd", "wacc"))
            + "|"
            + fmt(z.get("fixed"))
            + "|"
            + fmt(z.get("linked"))
            + "|"
        )
    return lines


def flag(x):
    return {True: "是", False: "否", None: "—"}[x]


def publish(dest, m):
    parent = Path(m["parent"])
    formal = read(dest / "formal.json")
    queue = read(parent / "r1-queue.json")["order"]
    h = read(dest / "history.json")
    results = {c: read(dest / "results" / (c + ".json")) for c in m["codes"]}
    pop = ranks(read(dest / "cohort.json"), h, results)
    name = {r["code"]: r["name"] for r in pop}
    old12 = read(parent / "comparison.json")["operating"]["order"]
    pools = {
        "450": pop,
        "431": [r for r in pop if r["group"] == "new"],
        "金融": [r for r in pop if r["group"] == "financial"],
        "原9": [r for r in pop if r["code"] in m["old9"]],
        "原15": [r for r in pop if r["code"] in m["before"]],
        "原12": [r for r in pop if r["code"] in old12],
        "新增": [r for r in pop if r["code"] in m["new"]],
        "扩展研究": [r for r in pop if r["included"]],
        "扩展基档": [r for r in pop if "tests" in results.get(r["code"], {})],
        "可比": [r for r in pop if r["rankable"]],
    }
    for route in formal["routes"]:
        pools[route] = [r for r in pop if route in r["routes"]]
    summary = {}
    for k, rows in pools.items():
        cases = [
            results[r["code"]]["tests"]
            for r in rows
            if "tests" in results.get(r["code"], {})
        ]
        summary[k] = {
            stage: counts([r[stage] for r in rows])
            for stage in ("before", "queue", "union")
        }
        summary[k].update(
            current=counts(rows),
            study=sum(r["included"] for r in rows),
            rankable=sum(r["rankable"] for r in rows),
            dcf=len(cases),
            pressure={
                label: dict(
                    valid=sum(t[label]["value"] is not None for t in cases),
                    covered=sum(t[label]["covers"] is True for t in cases),
                )
                for label in (
                    "基档",
                    "原经营",
                    "单压",
                    "联合",
                    "专项",
                    "专项联合",
                    "全压下沿",
                )
            },
        )
    groups = {
        k: compare(pools[k], formal["order"], queue, formal["budget"])
        for k in ("450", "原12", "扩展研究", "扩展基档", "可比")
    }
    groups["原12量值"] = compare(
        pools["原12"], formal["order"], old12, formal["budget"]
    )
    ordered = groups["450"]["order"]
    positions = {c: i for i, c in enumerate(ordered, 1)}
    atomic_json(dest / "coverage.json", summary)
    atomic_json(dest / "comparison.json", groups)
    atomic_json(dest / "ranked.json", pop)
    opportunities = [
        r["code"]
        for r in pop
        if r["group"] == "new"
        and not r["included"]
        and h[r["code"]].get("quality")
        and h[r["code"]]["sustained"]
    ]
    atomic_json(dest / "uncovered.json", opportunities)
    write_csv(
        dest / "population.csv",
        [
            [
                "代码",
                "名称",
                "行业",
                "组",
                "路线",
                "双齐",
                "状态",
                "原因",
                "缺项",
                "研究位置",
                "底稿",
                "经营增长均过但未入模",
            ]
        ]
        + [
            [
                r["code"],
                r["name"],
                r["industry"],
                r["group"],
                "/".join(r["routes"]),
                r["historical"] and r["bridge"],
                r["bucket"],
                r["reason"],
                "；".join(r["gaps"]),
                positions[r["code"]],
                r["evidence"],
                r["code"] in opportunities,
            ]
            for r in pop
        ],
    )
    write_csv(
        dest / "changes.csv",
        [["范围", "对照", "代码", "名称", "原位", "本位", "并列", "变动"]]
        + [
            [
                k,
                b,
                z["code"],
                name[z["code"]],
                z["prior"],
                z["position"],
                z["tied"],
                z["delta"],
            ]
            for k, group in groups.items()
            for b, side in group["control"].items()
            for z in side["rows"]
        ],
    )
    items = {}
    pressure = [
        ["代码", "名称", "场景", "定价", "每股", "覆盖", "安全边际", "空间", "缺因"]
    ]
    doc = []
    for c in ordered:
        if c not in results:
            continue
        data = read(dest / "inputs" / (c + ".json"))
        x = data["facts"]
        res = results[c]
        base = x["saved"] if "saved" in x else res["extension"]
        lines = describe(
            name[c],
            data,
            res,
            base,
            h[c],
            positions[c] if c in groups["可比"]["order"] else None,
        )
        doc.extend(["", *lines])
        tests = res.get("tests", {})
        for label, z in {**base["cases"]["基"].get("stress", {}), **tests}.items():
            pressure.append(
                [
                    c,
                    name[c],
                    label,
                    x["price"],
                    z["value"],
                    flag(z["covers"]),
                    z["safety"],
                    z["upside"],
                    z.get("reason"),
                ]
            )
        text = f"V2.8研究｜{name[c]}：" + (
            "；".join(
                f"{k} {fmt(tests[k]['value'])}"
                for k in ("基档", "单压", "联合", "专项联合")
            )
            + f"；联合边际 {pct(tests['联合']['safety'])}。"
            + x["profile"]["fail"]
            if tests
            else res["reason"]
        )
        items[c] = dict(
            code=c,
            version=VERSION,
            model_version=VERSION,
            note_at=m["note_at"],
            evidence_at=m["evidence_at"],
            text=text,
            rank=positions[c],
            inputs=str(dest / "inputs" / (c + ".json")),
            result=str(dest / "results" / (c + ".json")),
        )
    write_csv(dest / "pressure.csv", pressure)
    table = summary["扩展研究"]
    count = table["pressure"]["联合"]
    text = (
        f"V2.8独立研究：冻结450，明确入研 {table['study']}，基档 {table['dcf']}，联合压力覆盖 {count['covered']}/{count['valid']}。"
        f"未入模但历史质量、增长同过 {len(opportunities)} 家。非预测、无指派。"
    )
    (dest / "report.md").write_text(
        "\n".join(
            [
                "# 12/25 旁路研究",
                text,
                "12/25 是计价日，非研究可见日。联合为利润率−1pp、回款+30天、折现+1pp同时发生；稳态增量回报固定，联动另列。Q4行按全季，只有6/92折现；已过86/92入桥。全压下沿要求各格都有值。金额除每股外为百万元。",
                *doc,
            ]
        )
        + "\n"
    )
    obs = dest / "observation.json"
    if not obs.exists():
        prior = read(parent / "observation.json")
        atomic_json(
            obs,
            dict(
                registered_at=now(),
                parent_observation=prior["registered_at"],
                contract=prior["contract"],
                industry=prior["industry"],
                source=str(dest / "manifest.json"),
                comparison=groups,
                anchor_date=None,
                status="事前登记，无收益",
            ),
        )
    stamp = now()
    atomic_json(
        dest / "published.json",
        dict(
            m,
            items=items,
            text=text,
            published_at=stamp,
            observation=str(obs),
            hosts=Counter(z["host"] for z in results.values()),
        ),
    )
    return dict(text=text, published_at=stamp)
