"""可见版本、全池研究序与前向观察。没有生产入口或发送器。"""

from collections import Counter
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_forward import CONTRACT, observe
from .value_note_source import now
from .value_outlook_report import fmt, mm, pct, write_csv
from .value_panel_model import margins


def assess(facts, result):
    annual = [facts["seller"][str(y)] for y in range(2026, 2029)]
    full = min(len(s["full"]) for s in annual)
    evidence = (
        "多机构三字段"
        if full >= 2
        else "单机构三字段"
        if full
        else "部分字段"
        if any(s["np"]["n"] or s["op_rt"]["n"] for s in annual)
        else "仅EPS"
        if any(s["eps"]["n"] for s in annual)
        else "无卖方"
    )
    spread = [
        s[k]["spread"]
        for s in annual
        for k in ("op_rt", "np", "eps")
        if s[k]["spread"] is not None
    ]
    main = result["cases"]["基"]
    stress = main.get("stress", {})
    grid = [c["covers"] for c in main["grid"] if c["covers"] is not None]
    missing = list(result["relative"]["gaps"])
    if main.get("condition"):
        missing.append(main["condition"])
    if not full:
        missing.append("未连续三年取得机构三字段")
    if "reason" in main:
        missing.append(main["reason"])
    if main["reverse"]["status"] != "唯一":
        missing.append("反解" + main["reverse"]["status"])
    if facts["risk_sample"]["peer_roic"] is None:
        missing.append("同行历史回报样本不足")
    if facts["code"] == "000411.SZ":
        missing.append("短融实际划付、应收回款及续借用途未闭合")
    if facts["code"] == "688612.SH":
        missing.append("单价、在手量、产能利用率缺少逐项实绩")
    d = main.get("dcf")
    tests = [x["covers"] for x in stress.values()]
    flags = []
    if d:
        if d["ev"] <= 0 or d["terminal_pv"] > d["explicit"]:
            flags.append("终值主导")
        if d["value"] <= 0:
            flags.append("权益非正")
        if len(set(grid)) > 1:
            flags.append("参数格跨价")
        if len(set(tests)) > 1:
            flags.append("单项压力跨价")
    tier = (
        "不适用"
        if not d
        else "仅β=1条件"
        if main.get("condition")
        else "缺少独立收入路径"
        if not full
        else "单源条件"
        if full == 1
        else "多源敏感"
        if flags
        else "多源对照"
    )
    return dict(
        evidence=evidence,
        full_min=full,
        peak_spread=max(spread, default=None),
        tier=tier,
        sensitivity=flags,
        missing=missing,
        valid=len(grid),
        covered=sum(grid),
        all_covered=len(grid) == 36 and all(grid),
        invalid=len(main["grid"]) - len(grid),
        stress=stress,
        relative={
            k: margins(facts["price"], result["relative"].get(k, {}).get("value"))
            for k in ("peer", "history")
        },
    )


def order_key(entry, items):
    c = entry["code"]
    if c in items:
        s = items[c]
        a = s["assessment"]
        main = s["cases"]["基"]
        test = main.get("comparison", {}).get("covers")
        band = (
            0
            if test and a["covered"] == a["valid"] == 36
            else 1
            if test
            else 2
            if a["covered"]
            else 3
            if test is not None
            else 4
        )
        return band, -a["full_min"], entry["registered_rank"]
    return (
        5
        if entry["historical"] or entry["bridge"]
        else 6
        if entry["original"]
        else 7
        if entry["group"] == "new"
        else 8,
        0,
        entry["registered_rank"],
    )


def sequence(formal, population, items):
    # 排序只为安排下一轮证伪；同档按冻结命中登记序而非代码。
    order = [r["code"] for r in sorted(population, key=lambda r: order_key(r, items))]
    k = formal["budget"]
    control = formal["order"][:k]
    research = order[:k]
    return dict(
        control=control,
        research=research,
        order=order,
        budget=k,
        overlap=[c for c in control if c in research],
        actual=formal["actual"],
        actual_new=sum(i["kind"] == "new" for i in formal["actual"]),
    )


def describe(i, r, name):
    x = i["facts"]
    p = x["profile"]
    a = r["assumptions"]
    s = r["cases"]["基"]
    risk = i["risk_sample"]
    ass = r["assessment"]
    prices = "/".join(
        fmt(case.get("dcf", {}).get("value")) for case in r["cases"].values()
    )
    comp = s.get("comparison", {})
    rev = s["reverse"]
    anchors = "/".join(
        fmt(ass["relative"][key]["value"]) for key in ("peer", "history")
    )
    text = (
        f"V2.7 {name}｜12/25 {x['price']}；熊/基/牛 {prices} 元；同行/历史 {anchors}；"
        f"安全边际 {pct(comp.get('safety'))}，空间 {pct(comp.get('upside'))}；"
        f"{ass['evidence']}，{ass['tier']}；参数覆盖 {ass['covered']}/{len(s['grid'])}，"
        f"有效 {ass['valid']}，不适用 {ass['invalid']}。"
    )
    if s.get("condition"):
        text += s["condition"] + "。"
    body = [
        f"## {name} {r['code']} · {risk['industry']}",
        text,
        f"[中报 p{p['page']}]({i['document']['source']}) {p['segment']} {mm(p['sales'])}；{p['business']} "
        f"[季报]({i['q3']['document']['source']}) 9M 销售 {mm(x['sales'])}，调整EBIT {mm(x['ebit'])}，直接股数 {x['shares']:,}。"
        f"证伪：{p['fail']}",
        f"同业β {fmt(x['risk_sample']['peer_beta'])}（{x['risk_sample']['peer_n']}家），个股120/60日 {fmt(risk['beta'])}/{fmt(risk['short'])}；"
        f"同行FY25回报 {pct(risk['peer_roic'])}（可见{len(risk['capital'])}家）。"
        f"Ke {pct(a['ke'])}；税前Kd {pct(a['kd'])}；债重 {pct(a['debt_weight'])}；税 {pct(a['tax'])}；WACC {pct(a['wacc'])}。"
        f"反解：{rev['status']} {pct(rev.get('margin'))}，正算 {fmt(rev.get('check'))}。",
        f"相对：{r['relative']['basis']}；最大年度字段分歧 {pct(ass['peak_spread'])}；"
        + "；".join(ass["sensitivity"] + ass["missing"]),
    ]
    if "flows" in s:
        b = s["bridge"]
        body.extend(
            [
                f"现金 {mm(b['balance'])} − 留存 {mm(b['reserve'])} + 非经营 {mm(b['nonop'])} "
                f"− 债 {mm(b['debt'])} − 少数 {mm(b['nci'])} = {mm(b['adjustment'])}；"
                f"终值占比 {pct(s.get('dcf', {}).get('terminal_weight'))}。",
                "|基档|收入|EBIT率|折摊|购建|租赁|Δ周转|净投入|价格日后FCFF|现值|",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for t in s["flows"]:
            v = t["future"] / (1 + a["wacc"]) ** (t["days"] / 365)
            body.append(
                "|"
                + "|".join(
                    [
                        "Q4" if t["year"] == 2026 else str(t["year"]),
                        mm(t["sales"]),
                        pct(t["margin"]),
                        *(
                            mm(t[k])
                            for k in (
                                "da",
                                "capex",
                                "lease",
                                "delta_wc",
                                "reinvestment",
                                "future",
                            )
                        ),
                        mm(v),
                    ]
                )
                + "|"
            )
    if s.get("waterfall"):
        body.append(
            "\n顺序替换（元/股）："
            + " → ".join(f"{k} {fmt(v)}" for k, v in s["waterfall"].items())
        )
    body.extend(
        [
            "\n"
            + "；".join(f"{k} {fmt(v['value'])}" for k, v in ass["stress"].items()),
            *[
                f"- [{k}]({v['source']}) {v['review']}"
                for k, v in i["reviewed"].items()
            ],
        ]
    )
    return text, "\n".join(body)


def follow(dest, asof, root=ROOT):
    """显式只读既有收盘档案。首日无价、缺交易日及未成熟均使用原观察协议。"""
    with lock(dest / "follow", blocking=False):
        rec = read(dest / "observation.json")
        since = rec["registered_at"][:10]
        if asof <= since or instant(asof + "T15:00:00+08:00") > instant(now()):
            raise ValueError("仅接续登记后的已收盘日")
        target = dest / "follow" / (asof + ".json")
        if target.exists():
            return read(target)
        sessions = [
            read(p)
            for p in sorted((root / "sessions").glob("*.json"))
            if since < p.stem <= asof
        ]
        out = {
            c: observe(
                c, rec["registered_at"], asof, sessions, sw=sw, contract=rec["contract"]
            )
            for c, sw in rec["industry"].items()
        }
        atomic_json(target, out)
        return out


def publish(base, rec):
    pop = read(base / "cohort.json")
    formal = read(base / "formal.json")
    names = {e["code"]: e["name"] for e in pop}
    items, sections = {}, []
    table = [
        [
            "代码",
            "名称",
            "分层",
            "证据",
            "最大分歧",
            "收盘",
            "熊",
            "基",
            "牛",
            "安全边际",
            "空间",
            "终值占比",
            "同行",
            "历史",
            "覆盖",
            "有效",
            "不适用",
            "反解",
            "统一EBIT率",
            "缺口",
        ]
    ]
    pressure = [["代码", "单项压力", "每股", "安全边际", "空间", "覆盖"]]
    sellers = [
        [
            "代码",
            "财年",
            "机构",
            "日期",
            "更新时间",
            "当地首见",
            "归档",
            "收入万元",
            "净利万元",
            "EPS元",
            "版本",
            "整行冲突",
            "来源",
        ]
    ]
    for code in rec["codes"]:
        inp = base / "inputs" / (code + ".json")
        i = read(inp)
        x = i["facts"]
        r = read(base / "results" / (code + ".json"))
        a = assess(x, r)
        s = r["cases"]["基"]
        r.update(
            assessment=a,
            note_at=rec["note_at"],
            evidence_at=rec["evidence_at"],
            inputs=str(inp),
        )
        text, body = describe(i, r, names[code])
        items[code] = dict(r, text=text)
        sections.append(body)
        comp = s.get("comparison", {})
        table.append(
            [
                code,
                names[code],
                a["tier"],
                a["evidence"],
                a["peak_spread"],
                x["price"],
                *(t.get("dcf", {}).get("value") for t in r["cases"].values()),
                comp.get("safety"),
                comp.get("upside"),
                s.get("dcf", {}).get("terminal_weight"),
                *(a["relative"][k]["value"] for k in ("peer", "history")),
                a["covered"],
                a["valid"],
                a["invalid"],
                s["reverse"]["status"],
                s["reverse"].get("margin"),
                "；".join(a["missing"]),
            ]
        )
        for k, v in a["stress"].items():
            pressure.append(
                [code, k, v["value"], v["safety"], v["upside"], v["covers"]]
            )
        for year, y in i["reports"].items():
            for o in y["records"]:
                for idx, v in enumerate(o["versions"], 1):
                    row = v["raw"]
                    sellers.append(
                        [
                            code,
                            year,
                            o["org"],
                            row["report_date"],
                            row["create_time"],
                            v["first_seen_at"],
                            v["origin"],
                            row["op_rt"],
                            row["np"],
                            row["eps"],
                            idx,
                            o["conflict"],
                            v["source"],
                        ]
                    )
    seq = sequence(formal, pop, items)
    atomic_json(base / "comparison.json", seq)
    ranks = {c: j for j, c in enumerate(seq["order"], 1)}
    pool = [
        [
            "代码",
            "名称",
            "行业",
            "正式",
            "登记",
            "研究",
            "命中",
            "分层",
            "原件",
            "历史",
            "桥",
            "条件历史",
            "原因",
            "缺口",
            "底稿",
        ]
    ]
    for r in pop:
        c = r["code"]
        if c in items:
            items[c].update(rank=r["rank"], research_rank=ranks[c])
        pool.append(
            [
                c,
                r["name"],
                r["industry"],
                r["rank"],
                r["registered_rank"],
                ranks[c],
                "/".join(r["routes"]),
                r["group"],
                r["original"],
                r["historical"],
                r["bridge"],
                r["conditional_only"],
                r["reason"],
                "；".join(r["gaps"]),
                r["evidence"],
            ]
        )
    for key, rows in [
        ("population", pool),
        ("summary", table),
        ("stress", pressure),
        ("seller", sellers),
    ]:
        write_csv(base / (key + ".csv"), rows)
    count = sum("dcf" in r["cases"]["基"] for r in items.values())
    summary = (
        f"V2.7｜事后研究，{len(pop)}家原四路，旧{len(rec['previous'])}、新增{len(items) - len(rec['previous'])}，"
        f"基档DCF {count}；等预算{seq['budget']}重合{len(seq['overlap'])}，实际新指派{seq['actual_new']}，无改派。"
    )
    (base / "report.md").write_text(
        "\n\n".join(
            [
                "# V2.7 逐股复算（百万元人民币、元/股）",
                summary,
                f"12/25价格，证据截至{rec['evidence_at']}，情景不是概率。经营压力和权益桥条件分别替换，不相加。",
                *sections,
            ]
        )
        + "\n"
    )
    start = base / "observation.json"
    if not start.exists():
        sw = read(Path(rec["source"]) / "receipt.json")["sw"]
        atomic_json(
            start,
            dict(
                registered_at=now(),
                contract=CONTRACT,
                comparison=seq,
                industry={r["code"]: sw[r["code"]] for r in pop},
                anchor_date=None,
                status="待登记日后首个有成交收盘，未计算收益",
                source=str(base / "manifest.json"),
            ),
        )
    result = dict(
        rec,
        hosts=Counter(r["host"] for r in items.values()),
        dcf=count,
        text=summary,
        external_delivery=False,
        observation=str(start),
        published_at=now(),
    )
    atomic_json(base / "published.json", dict(result, items=items))
    return result
