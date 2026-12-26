"""并列证据、每股条件、资本研究与母版完整结果，互斥分母另列。"""

import csv
from collections import Counter
from pathlib import Path

from .data import atomic_json
from .research_work import read
from .value_note_source import now
from .value_range_evidence import VERSION
from .value_range_peers import SCOPE
from .value_range_residual import note
from .value_recheck_report import groups
from .value_recheck_tables import number

LAYER_NAMES = ("完整基档", "每股条件", "仅财务", "不可估")
METHOD = (
    "12/25人民币收盘价不回写；条件不排名。历史初末独立，未拆项非负且各端受合计约束；"
    "未来只在9月应付占比=中报分类占比、年度及季节桥可延续时成立；年末购建、租入、折摊、营运资本及增量回报随原模型联动。"
    "原值增加含重估时新增租入仅给条件；不由历史FCFF推未来。现金留一个月经营支出，现金不足计融资缺口；"
    "非经营账面可回收、期后无其他净融资或股权变化是假设，非逐户确证。原价覆盖按条件值≥原价，安全边际仅正值定义1−价/值。"
    "列举有限格全部有效结果，不把熊牛、角点、压力或离散极差称为估值界。"
)


def fmt(v):
    return "—" if v is None else f"{v:,.4f}"


def pct(v):
    return "—" if v is None else f"{v:.2%}"


def classification(rows, bases, matrices):
    labels = {}
    for row in rows:
        c = row["code"]
        labels[c] = (
            LAYER_NAMES[0]
            if c in bases
            else LAYER_NAMES[1]
            if c in matrices
            else LAYER_NAMES[2]
            if row["historical"] or row["bridge"]
            else LAYER_NAMES[3]
        )
    return labels


def evidence_refs(doc):
    return {
        k: doc[k]
        for k in ("doc", "title", "source", "ann_date", "first_seen_at", "pdf", "text")
        if k in doc
    }


def originals(doc, cells, period):
    pages = Path(doc["text"]).read_text().split("\f")
    for key, r in cells.items():
        if not r.get("page"):
            continue
        line = r.get("line")
        if not line and r.get("evidence"):
            match = [
                i
                for i, t in enumerate(pages[r["page"] - 1].splitlines(), 1)
                if t.strip() == r["evidence"].strip().splitlines()[0].strip()
            ]
            if len(match) == 1:
                line = match[0]
        yield dict(
            field=key,
            period=period,
            scope="合并",
            **evidence_refs(doc),
            **{
                k: r.get(k)
                for k in (
                    "page",
                    "table",
                    "column",
                    "row",
                    "unit",
                    "raw",
                    "value",
                    "excluded",
                    "evidence",
                )
            },
            line=line,
        )


def csv_rows(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(
            fp, fieldnames=list(dict.fromkeys(k for row in rows for k in row))
        )
        writer.writeheader()
        writer.writerows(rows)


def recheck(dest, m, c, r, old, at):
    key = c + ".json"
    n = note(dest, c)
    ck = read(dest / "checks" / key)
    prior = read(Path(n["source"]))
    doc = n["document"]
    sources = [evidence_refs(doc)]
    b = n["bridge"]
    proof = n.get("proof", {})
    cases = n["cases"]
    gaps = list(dict.fromkeys([*n["gaps"], *prior["differences"]]))
    hist = n["history"]
    lines = [
        f"合并中报 p{n['cells']['acct_payable']['page']}；6月列示净债 {b['net_debt']:,.2f} 元（五项减现等，非可分配余额）"
    ]
    stage = "账面桥"
    if n["protected"]:
        stage = "原条件保护"
        lines.append("保留原条件，不补成实绩")
    if cases:
        values = [u["fcff"] for u in cases]
        if hist:
            stage = "新增历史"
            lines.append(f"H1 FCFF {hist['fcff']:,.2f} 元（披露分类判断）")
        else:
            stage = "历史条件"
            lines.append(
                f"H1 FCFF {len(cases)}角 {min(values):,.2f} 至 {max(values):,.2f} 元；非每股估值"
            )
    if "breakdown" in proof:
        parts = proof["breakdown"]
        lines.append(
            "资本应付元 "
            + " → ".join(
                f"{t} {parts[t]['project_min']:,.2f}~{parts[t]['project_max']:,.2f}"
                for t in ("期初", "期末")
            )
        )
    if "roll" in proof and "gap" in proof["roll"]:
        gaps.append(proof["roll"]["gap"])
    extra = {}
    if hist:
        # 工程款若有日常维修，初末可分别退出购建；设备购置仍保留。
        (project,) = [item for item in proof["ap_rows"] if item["row"] == "工程款"]
        close, opening = map(lambda v: float(number(v)), project["raw"])
        checks = [
            dict(open_reclassified=o, end_reclassified=e, fcff=hist["fcff"] - o + e)
            for o in (0, opening)
            for e in (0, close)
        ]
        extra.update(reclassification=checks)
        lines.append(
            f"仅工程款改作日常的独立复核 {min(z['fcff'] for z in checks):,.2f} 至 {max(z['fcff'] for z in checks):,.2f} 元"
        )
        gaps.append("补资本项目合同、检修与验收付款台账")
    if "index_limit" in ck:
        extra["index_limit"] = ck["index_limit"]
        gaps.append(ck["index_limit"]["text"])
    if "loan" in ck:
        loan = float(number(ck["loan"]["h1"]["lines"][0]["raw"][0]))
        revised = dict(
            b,
            debt=round(b["debt"] + loan, 2),
            net_debt=round(b["net_debt"] + loan, 2),
            loan=loan,
        )
        extra.update(financing_bridge=revised)
        lines.append(
            f"p125/157 长期应付拆借补入后6月净债 {revised['net_debt']:,.2f} 元；9月仅另试"
        )
    lines.extend(n["resolved"])
    if "q3" in ck:
        sources.append(evidence_refs(ck["q3"]["document"]))
        lines.append(
            f"9月至价格日股本差 {ck['delta']:+,.0f} 股，已证注销 {ck['retired']:,} 股"
        )
        if ck["action"]:
            sources.append(evidence_refs(ck["action"]["document"]))
        if ck.get("gap"):
            gaps.append(ck["gap"])
        if "base" in ck:
            lines.append(ck["base"]["facts"]["profile"]["business"])
            gaps.append("核9月资本应付、受限及非经营项、期后净付款和稀释")
    elif not n["protected"]:
        gaps.append("本批未配齐9月合并全文、行动及摊薄桥")
    full = [len(ck["forecast"][str(year)]["full"]) for year in range(2026, 2029)]
    lines.append(
        "26–28三项齐机构 "
        + "/".join(map(str, full))
        + ("；本地无预测" if not ck["seller_present"] else "")
    )
    lines.append("未决及下一证据：" + "；".join(gaps))
    path = dest / ("supplement" if "updated_at" in n else "notes") / key
    return dict(
        code=c,
        name=r["name"],
        version=VERSION,
        stage=stage,
        period=n["period"],
        note_at=at,
        reviewed_at=n.get("updated_at", n["reviewed_at"]),
        evidence_at=m["cut"],
        workpaper=str(path),
        prior=n["source"],
        sources=sources,
        checks=str(dest / "checks" / key),
        bridge=b,
        h1_resolved=bool(hist),
        cases=len(cases),
        gaps=gaps,
        full=full,
        protected=n["protected"],
        old=old,
        **extra,
        text=f"V2.10补证｜{r['name']} {c}：" + "；".join(lines),
    )


def focus_row(dest, m, c, old):
    path = dest / "focus" / (c + ".json")
    f = read(path)
    b = f["bounds"]
    sources = [*old["sources"], evidence_refs(f["supplement"]["document"])]
    text = [
        old["review"] if isinstance(old["review"], str) else old["review"]["review"],
        f["review"],
        f"9月底固定债 {b['fixed']:,.2f} 元，到期内 {b['due']:,.2f}、其他流动 {b['other']:,.2f}、长期应付 {b['long']:,.2f}",
        f"现等 {b['cash']:,.2f}，与货币资金差 {b['difference']:,.2f}；非经营计入 {b['nonop']:,.2f}，桥外 {b['outside']:,.2f}，少数 {b['claims']:,.2f}",
    ]
    if f["book"]:
        k = f["book"]
        sources.append(evidence_refs(k["notice"]))
        text.append(
            f"p33中票票面 {k['long_face']:,.2f} 元与9月应付债券相等，连续组合下年付后累计息 {k['long_accrual']:,.2f} 元内含于到期内。"
            f"CP001 3/25起息，9/30日终本息 {k['cp']:,.2f} 在其他流动内，余 {b['unallocated_current']:,.2f}；"
            f"12/21应付 {k['notice']['total_due']:,.2f}，实际未证；不假定续存的净债下沿 {b['without_continuity'][0]:,.2f}。"
            + k["status"]
        )
    else:
        text.append("电科等股东发行的可交换债不并入；未由股东融资推定上市公司债务。")
    text.extend(
        [
            f"9月合并账面净债分类 {b['net'][0]:,.2f} 至 {b['net'][1]:,.2f} 元",
            b["scope"],
            f["remaining"],
        ]
    )
    return dict(
        old,
        version=VERSION,
        stage="九月分类",
        focus=str(path),
        bounds=b,
        sources=sources,
        evidence_at=m["cut"],
        next_evidence=f["remaining"],
        text=f"V2.10补证｜{old['name']} {c}：" + "；".join(text),
    )


def condition(dest, c):
    path = dest / "matrix" / (c + ".json")
    data = read(path)
    rows = list(data["values"].values())
    z = rows[0]
    sens = data["sensitivity"]
    pair = z["relative"]
    msg = [f"12/25价 {fmt(z['price'])}；有限格同序，非估值界"]
    for label in ("基档", "联合", "专项", "专项联合", "全压下沿"):
        msg.append(
            label + "元/股 " + "/".join(fmt(q["tests"][label]["value"]) for q in rows)
        )
    msg.append(
        "基档安全边际 " + "/".join(pct(q["tests"]["基档"]["safety"]) for q in rows)
    )
    msg.append(
        f"基档覆盖 {data['base']['covers']}/{len(rows)}；全格覆盖 {sens['covers']}/{sens['valid']}，无效 {sens['missing']}；"
        f"同行/自身锚 {fmt((pair.get('peer') or {}).get('value'))}/{fmt((pair.get('history') or {}).get('value'))}"
    )
    msg.append(
        "反解利润率 "
        + "/".join(
            pct(t["margin"]) if "margin" in t else t["status"]
            for t in [q["cases"]["基"]["reverse"] for q in rows]
        )
    )
    msg.append(
        z["assumptions"]["discount_basis"]
        + "；9月应付按中报比例；偿付、现金留存及非经营变现须另核"
    )
    extra = {}
    if "segment_update" in data:
        extra["segment_update"] = data["segment_update"]
        msg.append(data["segment_update"]["text"])
    if "index_limit" in data:
        extra["index_limit"] = data["index_limit"]
        msg.append(data["index_limit"]["text"])
    branches = {
        k: {name: t for name, t in row["tests"].items() if "assumed_paid" in t}
        for k, row in data["values"].items()
    }
    if any(branches.values()):
        extra["cash_stress"] = branches
        msg.append(
            "CP001 实际清算未知；假设已付时债与现金等额减少，基档不变。不认剩余现等只扣各支尚余金额，已付支因此少扣兑付额，不再扣本息"
        )
        for key, tests in branches.items():
            msg.append(
                data["values"][key]["scenario"]
                + "："
                + "，".join(
                    f"{label} {r['value']:.6f}元/股（剩余现等{r['surplus']:,.2f}元，{'覆盖' if r['covers'] else '不覆盖'}，安全边际{pct(r['safety'])}）"
                    for label, r in tests.items()
                )
            )
    return dict(
        version=VERSION,
        code=c,
        source=str(path),
        base=data["base"],
        sensitivity=sens,
        **extra,
        text=f"V2.10每股条件｜{c}：" + "；".join(msg),
    )


def capital(dest, c):
    path = dest / "peers/results" / (c + ".json")
    res = read(path)
    d = res["original"]["dcf"]
    text = [
        SCOPE[c],
        f"原 WACC {pct(d['wacc'])}，终值占比 {pct(d['terminal_weight'])}，{fmt(d['value'])} 元/股",
    ]
    for name, g in res["stages"].items():
        line = (
            name
            + " 60/120/180日有效 "
            + " / ".join(str(g[t]["n"]) for t in ("60", "120", "180"))
        )
        mid = g["120"]
        if mid["beta"] is not None:
            fixed = mid["fixed"]
            line += f"，120日再杠杆β {fmt(mid['beta'])}，WACC {pct(mid['parameters']['再杠杆']['wacc'])}，原增量回报下 {fmt(fixed['value'])} 元/股，终值 {pct(fixed.get('dcf', {}).get('terminal_weight'))}，联压 {fmt(mid['stress']['value'])}"
        else:
            line += "，" + mid["reason"]
        text.append(line)
    return dict(
        version=VERSION,
        code=c,
        source=str(path),
        inputs=str(dest / "peers/inputs" / path.name),
        text=f"V2.10资本成本｜{c}：" + "；".join(text),
    )


def layers(dest, m, matrices):
    model = Path(m["model"])
    old = read(Path(m["parent"]) / "published.json")
    rows = read(model / "ranked.json")
    results = {c: read(Path(old["items"][c]["result"])) for c in old["codes"]}
    before = groups(rows, results)
    bases = old["recheck"]["base_codes"]
    items = dict(old["recheck"]["items"])
    for row in rows:
        c = row["code"]
        if c in m["codes"]:
            e = items[c] = recheck(dest, m, c, row, items.get(c), old["note_at"])
            if e["h1_resolved"]:
                row.update(historical=True, complete=True)
        if c in m["priority"]:
            items[c] = focus_row(dest, m, c, items[c])
    classes = classification(rows, bases, matrices)
    labels = {
        g: dict(
            Counter(
                classes[r["code"]] for r in rows if g == "450" or r["group"] == "new"
            )
        )
        for g in ("450", "431")
    }
    summary = dict(
        before=before,
        after=groups(rows, results),
        partitions=labels,
        classification=classes,
        old_conditions=[r["code"] for r in rows if r["conditional_only"]],
        actual=read(model / "formal.json")["actual"],
        historical_added=[c for c in m["codes"] if items[c]["h1_resolved"]],
        historical_conditional=[c for c in m["codes"] if items[c]["cases"] > 1],
        protected=[c for c in m["codes"] if items[c]["protected"]],
        historical_corners=sum(
            items[c]["cases"] for c in m["codes"] if items[c]["cases"] > 1
        ),
        earlier=[c for c in m["codes"] if items[c]["old"]],
        scope=m["codes"],
        matrices=matrices,
        no_local_forecast=[
            c
            for c in m["codes"]
            if not read(Path(items[c]["checks"]))["seller_present"]
        ],
        complete_forecast=[
            c
            for c in m["codes"]
            if min(items[c]["full"]) >= 2 and not items[c]["protected"]
        ],
    )
    return old, items, summary, rows


def report_files(dest, view, rows, *, retained=()):
    papers = dest / "papers"
    papers.mkdir(exist_ok=True)
    register = list(retained)
    codes = []
    for r in rows:
        c = r["code"]
        layers = [
            view[k]["items"][c]
            for k in ("recheck", "condition", "capital")
            if c in view[k]["items"]
        ]
        if c in view["items"]:
            layers.append(view["items"][c])
        if not layers:
            continue
        codes.append(c)
        body = [
            f"# {r['name']} {c}",
            "母版12/25冻结 "
            + view["frozen_at"]
            + "；补证截止 "
            + view["evidence_at"]
            + "；研究登记 "
            + view["registered_at"],
            METHOD,
            *[v["text"] for v in layers],
        ]
        item = view["recheck"]["items"].get(c)
        if item:
            body.extend(
                [
                    "## 逐件来源（公告日／本地首见）",
                    *[
                        f"- {doc['ann_date']} / {doc['first_seen_at']} {doc['source']}"
                        for doc in item["sources"]
                    ],
                ]
            )
            body.append("底稿 " + item["workpaper"])
        if c in view["condition"]["items"]:
            d = read(Path(view["condition"]["items"][c]["source"]))
            body.append(
                "## 离散组合（压力、无效原因、股数及逐年流量见 matrix 和所引 result）"
            )
            for k, z in d["values"].items():
                base = z["cases"]["基"]
                body.extend(
                    [
                        f"### {k} {z['scenario']}",
                        f"9月资本应付条件 {z['project9']:,.2f} 元；WACC {pct(z['assumptions']['wacc'])}，增量ROIC {pct(base['roic'])}，g {pct(base['g'])}，再投资率 {pct(base['retained'])}，终值/EV {pct(base['terminal_weight'])}",
                        "；".join(
                            t + ":" + fmt(h.get("value")) + (h.get("reason") or "")
                            for t, h in {**z["cases"], **z["tests"]}.items()
                        ),
                        z["result"],
                    ]
                )
        name = c + ".json"
        proof = []
        if item and "checks" in item:
            n = read(Path(item["workpaper"]))
            ck = read(Path(item["checks"]))
            proof.extend(originals(n["document"], n["cells"], "2026H1/年初"))
            if "segment_update" in ck:
                update = ck["segment_update"]
                cell = update["row"]
                proof.append(
                    dict(
                        **evidence_refs(n["document"]),
                        field="segment_yoy",
                        table="分产品（表头见第11–17行）",
                        page=cell["page"],
                        line=cell["line"],
                        evidence=cell["evidence"],
                        row=cell["evidence"].split()[0],
                        column=update["column"],
                        raw=cell["raw"][3],
                        value=update["yoy_pct"],
                        unit="%",
                        period="2026H1/2025H1",
                        scope="合并",
                    )
                )
            if "q3" in ck:
                q = ck["q3"]
                proof.extend(originals(q["document"], q["cells"], "2026Q3/9M"))
            for t in n.get("proof", {}).get("ap_rows", []):
                proof.append(
                    dict(
                        **evidence_refs(n["document"]),
                        field="应付",
                        page=t["page"],
                        line=t["line"],
                        raw=t["raw"],
                        row=t["row"],
                        column="期末/期初",
                        unit="元",
                        period="20260630/20251231",
                        scope="合并",
                        evidence=t["evidence"],
                    )
                )
        if item and "focus" in item:
            f = read(Path(item["focus"]))
            q = read(Path(f["inputs"]))
            proof.extend(originals(q["document"], q["h1_cells"], "2026H1/年初"))
            proof.extend(originals(q["q3"]["document"], q["q3"]["cells"], "2026Q3/9M"))
            if f["book"]:
                for b in f["book"]["issues"]:
                    body.append(
                        f"- p33:{b['line']} {b['security']} {b['start']}→{b['expiry']} 本金{b['face']:,.2f}，票面{b['rate_pct']}%，计息{b['days']}天，计算息{b['calculated_interest']:,.2f}；{b['status']}"
                    )
        if proof:
            csv_rows(papers / (c + ".csv"), proof)
        body.append(
            "发布时刻见同版 published.json 的 published_at；原价口径与晚见披露不得回填。"
        )
        (papers / (c + ".md")).write_text("\n\n".join(body) + "\n")
        atomic_json(papers / name, dict(code=c, layers=layers))
        register.append(
            dict(
                code=c,
                name=r["name"],
                group=r["group"],
                classification=view["summary"]["classification"][c],
                stage=item and item["stage"],
                protected=r["conditional_only"],
                history=r["historical"],
                bridge=r["bridge"],
                corners=item and item.get("cases"),
                full=item and item.get("full"),
                marked=r["marked"],
                evidence=item and item["workpaper"],
                forecast=item and item.get("checks"),
                condition=c in view["condition"]["codes"],
                capital=c in SCOPE,
                complete=c in view["codes"],
                gaps=item and item.get("gaps"),
                pack=str(papers / name),
            )
        )
    if retained:
        order = {c: i for i, c in enumerate(view["replay_codes"])}
        register.sort(key=lambda row: order[row["code"]])
    csv_rows(dest / "register.csv", register)
    return codes


def publish(dest, m, matrices):
    old, items, summary, rows = layers(dest, m, matrices)
    text = (
        f"V2.10隔离｜97家含保护{len(summary['protected'])}，另92家：新增披露口径历史{len(summary['historical_added'])}，历史条件{len(summary['historical_conditional'])}。每股条件{len(matrices)}家（含另核两家），资本对照{len(SCOPE)}；原入研26、基档22、可比21不变。"
        + METHOD
    )

    def section(records):
        return dict(version=VERSION, items=records, codes=list(records))

    view = dict(
        old,
        version=VERSION,
        parent=m["parent"],
        parent_at=m["parent_at"],
        parent_registered_at=old["registered_at"],
        evidence_at=m["cut"],
        registered_at=now(),
        summary=summary,
        text=text,
        actual_new=[],
        recheck=dict(old["recheck"], **section(items), text=text),
        condition=section({c: condition(dest, c) for c in matrices}),
        capital=section({c: capital(dest, c) for c in SCOPE}),
    )
    view["replay_codes"] = report_files(dest, view, rows)
    view["published_at"] = now()
    for key in ("condition", "capital", "recheck"):
        view[key]["published_at"] = view["published_at"]
    atomic_json(dest / "published.json", view)
    return view
