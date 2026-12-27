"""只写研究目录，原有读端显式传入才可见。"""

from collections import Counter
from pathlib import Path
from .data import atomic_json
from .research_work import read
from .value_range_report import csv_rows, originals
from .value_range_debt import quoted
from .value_v211_books import locations
from .value_v211_coverage import FOCUS, VERSION
from .value_note_source import now

COMMENT = {
    "000680.SZ": """H1 p20:48–54、21:4–43：主机62.60亿、配件及其他14.18亿，收入+22.03%/+4.13%，成本+19.05%/+0.73%，毛利率25.47%/10.65%。内外销26.32/50.47亿，收入+1.61%/+29.33%，毛利率10.42%/29.15%。两维同为76.78亿主营，另5.99亿其他收入，不交叉相加。海外贡献主营增量约96.5%（合并增量约89.8%）；未取得公司分机型台数、单价及原料桥，不能把收入增幅当销量。保留R2表头p21:11–17，22.03%非毛利；相对合并倍率1.03249137。
六月至九月应收60.96→61.72亿、库存38.54→36.99亿，应付36.05→31.84亿。六月35.71亿未拆，九月资本应付仅试0/31.55亿；占用与另付压力不能叠扣。Q3 p13:23另有长期应付0.152亿，待合同。若海外毛利回落至国内、同收入结构，机械差额50.47×(29.15%−10.42%)约9.45亿毛利，并非预测。以回款、新机结构和设备验收款核实。第二组专项联合跌破旧价，不能按主机收入推断全压覆盖。""",
    "000729.SZ": """H1 p12:6–7/37–44、14:33–36、16:27、17:7–10/36/57：销量含托管242.69万千升(+3.20%)，啤酒收入83.24亿(+5.42%)除销量约3430元/千升，同比约+2.15%，非同范围出厂价，缺密度不硬换吨。中高档占70.85%对70.11%，毛利56.30%对普通34.24%；啤酒成本41.73亿(-2.73%)，销售费用9.27亿(+4.84%)、管理8.54亿(-3.57%)。U8上半年61.41、前三季93.41万千升，Q3单季32万千升(+38%，Q3 p3:5–8)。若np指归母，前三季归母已高于全年卖方中位，不能把旺季利润率平推四季度。
H1 p43、98、104–105、115、116、128：其他应付30.75亿含应付股利0.98亿，包装物押金22.48亿、保证金3.64亿、桶柜押金1.18亿、其他2.48亿；不整体抵周转。非现等39.35亿含定存37.52亿和两项应收息。租赁到期0.40亿、长期0.50亿；原值增85,331,639.69与关联新增差一分，不抹掉，关联上期不是终止。九月少数14.99亿、其他应付31.54亿，已付10/19股利2.818539341亿仅扣一次。若淡季毛利和渠道返款不支持历史中位或托管范围变动则重审。近业三窗WACC均低于g，不输出永续值。""",
    "600309.SH": """H1 p8–10、104、127、178：聚氨酯收入449.57亿，收入减成本121.61亿；石化477.38亿，毛差32.48亿对同期−1.30亿。烟台乙烯一期1/8完成改造，匈牙利负荷随需求调节。前三季经营公告1225622854 p1–2：聚氨酯、石化、精细及新材料产/销为520/510、536/516、231/221万吨，含内部使用，收入含贸易，不能据此算外销吨价或用产量充产能。Q3纯MDI/聚合MDI/纯苯市场均价21200/17000/8358元每吨，等吨差12842/8642；纯苯同比+41.54%，非工艺单耗或公司结算价。若负荷、单耗、原料或检修改变，须重新核价差中枢。项目名义产能、可用率和外销量尚缺。半年在建301.73亿、购建承诺243.28亿，九月在建334.61亿；九月累计现金购建138.58亿，承诺不当已付。
H1 p81:39–42、137–138：35.99亿保证金及监管等非现等。九月现等442.86亿、货币差21.52亿，不能挪用六月明细。列示及混合计息债1220.13–1374.61亿，少数133.26亿。逐券见book：CP001本金7亿、1.56%、9月底含息705,684,383.56，12/21应付708,107,726.03；增量息替换原摊息，不二扣。已付/未付同时调债现，不认余现压力差0.226198元/股。未取得实付凭证；两SCP及周年付息另待核。9/11每股0.81已在九月之前。12月回购预案及贷款承诺不是成交或提款。短窗个股与行业折现率分歧大，不能把抬高的数值当成精度提高。""",
}


def line_source(doc):
    return f"[{doc.get('title', doc['doc'])}]({doc['source']})，公告{doc['ann_date']}，首见{doc['first_seen_at']}"


def extra_evidence(c, risk):
    e = risk["evidence"]
    if c == "000729.SZ":
        return [
            quoted(e[k]["document"], locations(spec))
            for k, spec in (
                ("h1", "98:49-65 104:35-39 115:23-37 116:45 128:23-51"),
                ("q3", "3:5-8"),
            )
        ]
    if c == "600309.SH":
        folder = Path(e["q3"]["document"]["text"]).parents[1]
        return [
            quoted(read(folder / (uid + ".json")), locations(spec))
            for uid, spec in (
                ("1225622854", "1:14-40 2:1-18"),
                ("1225550253", "1:18-25 2:3-6"),
                ("1225724880", "2:25-38"),
                ("1225727598", "1:4-24"),
            )
        ]
    return []


def paper(dest, c, risk, results, compare):
    e = risk["evidence"]
    plus = extra_evidence(c, risk)
    rows = [z for z in results.values() if z["issuer"] == c]
    example = rows[0]
    d = example["shift"]
    path = dest / "papers" / (c + ".md")
    t = read(dest / "forward/frozen" / (c + ".json"))
    lines = [
        f"# V2.11 {t['name']} {c}｜独立条件，不排名",
        "合并，人民币。12/25原价仅回看；后见补证及本报告均非原日信息。",
        COMMENT[c],
        "## 量价、周转与证伪",
        e["scope"],
        f"2023–25各年毛利率和由全年减前三季推算的Q4率：{[(r['year'], round(100 * r['annual'], 3), round(100 * r['q4'], 3)) for r in d['sample']]}（%）；相对26年9M {d['current']:.3%}，Q4平移{100 * d['q4']:+.3f}pp、以后{100 * d['annual']:+.3f}pp。假定费用率与原分部倾斜不变，不是公司指引。",
        "收入沿用卖方原中位，并非独立命中。归母对照=模型税后经营利润+同期收入×(9M归母−9M税后经营利润)/9M收入；包含少数、融资和非经营净影响，不进DCF。卖方np未标归属，以下仅为假设np=归母的分歧试算，不能认定同口径；26Q4为全年中位减已知9M，不减EPS。原行见forward/frozen，单机构利润率逐行配对见 compare/results。卖方无周转和购建预测。",
        "|期间|收入亿|卖方np条件亿|桥接归母亿|差亿|条件/桥接利润率|经营率|增占款亿|购建亿|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for z in compare[example["code"]]["comparison"]:
        lines.append(
            f"|{z['year']}{z['basis']}|{z['revenue'] / 1e8:.3f}|{z['income'] / 1e8:.3f}|{z['implied_parent'] / 1e8:.3f}|{z['delta'] / 1e8:+.3f}|{z['margin']:.2%}/{z['implied_margin']:.2%}|{z['ebit_margin']:.2%}|{z['delta_wc'] / 1e8:.3f}|{z['capex'] / 1e8:.3f}|"
        )
    facts = read(dest / "cost/inputs" / (example["code"] + ".json"))["facts"]["x"]
    q = facts["periods"]["20260930"]
    prior = facts["periods"]["20250930"]["revenue"]
    q4 = facts["periods"]["20251231"]["revenue"] - prior
    fy = t["seller"]["2026"]
    sales = fy["op_rt"]["median"] - q["revenue"]
    lines.extend(
        [
            f"前三季收入同比{q['revenue'] / prior - 1:+.2%}。去年Q4收入{q4 / 1e8:.3f}亿，卖方全年中位对应本年Q4同比{sales / q4 - 1:+.2%}。若np是合并净利润而非归母，Q4差减改为{(fy['np']['median'] - q['n_income']) / 1e8:.3f}亿，不能直接和上表的归母桥比较。",
            "### 卖方原行（同机构同财年最新整行；不拿另一行补字段）",
            "|年|机构|报告日|本地首见（北京）|op_rt 万元|np 万元|eps 元|",
            "|---|---|---|---|---:|---:|---:|",
        ]
    )
    for year, data in t["seller"].items():
        for row in data["records"]:
            version = row["versions"][0]
            raw = version["raw"]
            amounts = "|".join(
                str(raw[k]) if raw[k] is not None else "—"
                for k in ("op_rt", "np", "eps")
            )
            lines.append(
                f"|{year}|{row['org']}|{raw['report_date']}|{version['first_seen_at']}|{amounts}|"
            )
    rel = example["relative"]
    lines.extend(
        [
            "## 对照（元/股）",
            f"12/25价{t['retrospective']['close']}；复用正常化EPS {rel['eps']:.5f}，同行{rel['peer']['n']}家锚{rel['peer']['value']:.4f}，自身{rel['history']['n']}样本锚{rel['history']['value']:.4f}。旧→新差额依次列纯折现、增量回报联动、经营；无新增期后事实入模。非目标价、非连续界。",
            "|组合|旧|纯折现Δ|联动Δ|经营Δ|新|WACC|利差bp|TV/EV|反解经营率|安全边际|联合|专项联合|同业三窗|单位β|覆盖/有效/总格|",
            "|---|" + "---:|" * 15,
        ]
    )
    for z in rows:
        a = z["effects"]
        b = z["tests"]["基档"]
        cells = z["grid"]
        choices = {
            s["cost"]: s["value"]
            for s in cells
            if s["side"] == 0 and s["rule"] == "联动" and s["g"] == b["g"]
        }
        lines.append(
            f"|{z['code']}|{a['old']:.4f}|{a['pure']:+.4f}|{a['linked']:+.4f}|{a['operations']:+.4f}|{a['new']:.4f}|{b['wacc']:.4%}|{b['spread'] * 10000:.2f}|{b['weight']:.2%}|{b['reverse']['margin']:.3%}|{b['safety']:.2%}|{z['tests']['联合']['value']:.4f}|{z['tests']['专项联合']['value']:.4f}|{choices['同业三窗']:.4f}|{choices['市场组合']:.4f}|{sum(q['covers'] is True for q in cells)}/{sum(q['value'] is not None for q in cells)}/{len(cells)}|"
        )
    lines.extend(
        [
            "### 首组短期与显性期（亿元）",
            "|期|EBIT率|NOPAT|折摊|购建|新租|增占款|FCFF|未过时段FCFF|",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in example["tests"]["基档"]["flows"]:
        amounts = "|".join(
            f"{r[k] / 1e8:.3f}"
            for k in ("nopat", "da", "capex", "lease", "delta_wc", "fcff", "future")
        )
        lines.append(
            f"|{r['year']}{'Q4' if r['year'] == 2026 else 'FY'}|{r['margin']:.2%}|{amounts}|"
        )
    lines += [
        "## 证据",
        *dict.fromkeys(line_source(u["document"]) for u in [e["h1"], e["q3"], *plus]),
        "原行、列头、净债、期后、卖方修订与缺件见同名 JSON 的 risk、extra、forward 及逐组合路径。",
    ]
    path.write_text("\n\n".join(lines).replace("|\n\n|", "|\n|") + "\n")
    atomic_json(
        path.with_suffix(".json"),
        dict(
            code=c,
            paper_at=now(),
            version=VERSION,
            risk=risk,
            extra=plus,
            forward=str(dest / "forward/frozen" / (c + ".json")),
            models={
                z["code"]: dict(
                    cost=str(dest / "cost/results" / (z["code"] + ".json")),
                    comparison=str(dest / "compare/results" / (z["code"] + ".json")),
                )
                for z in rows
            },
        ),
    )
    return "；".join(
        f"{z['code']} {z['effects']['old']:.4f}→{z['effects']['new']:.4f}，联合{z['tests']['联合']['value']:.4f}，专项联合{z['tests']['专项联合']['value']:.4f}"
        for z in rows
    )


CAPITAL_NOTES = {
    "001339.SZ": (
        "7:16-18 39:10-28",
        "7/3议案95.1730万股与差额相符，8.03元是调整价；期权注销不等于限制股已注销，另有890万份计划。查注销登记、实际付款及可行权量。",
    ),
    "000810.SZ": (
        "9:20-22 45:7-21",
        "1/12授予登记860万股已在六月内，不解释此后少9万股，查注销和解禁。",
    ),
    "002531.SZ": (
        "7:19-21 34:9-12 34:25-28",
        "定增上限为发行前30%，中报时审核中，不当已发；另核停产范围、设备和风场资本化。",
    ),
    "002999.SZ": (
        "7:19-21 32:10-22",
        "董高锁定与解锁非发行；另核专项债利息及季末采购占款。",
    ),
    "601798.SH": (
        "6:20-22 37:6-12",
        "半年股本结构未变，另查期后稀释、验收与应收回款。",
    ),
    "688183.SH": (
        "6:7-9 30:34-37 62:7-13 62:47-52",
        "6/16归属后已是837591234股，3月回购559847股不再扣；不能把之后增加22669833股当成六月归属，查发行结果、募集净额和摊薄。",
    ),
    "688580.SH": (
        "9:13-15 105:39-45",
        "半年股本结构未变，尚缺卖方EPS，另核期后激励和设备投放。",
    ),
}


def gate_note(dest, c, x, v, source):
    r = x["summary"]
    gate = x["gates"]
    raw = source[c]
    data = dict(
        code=c,
        version=VERSION,
        evidence=r["paper"],
        reviewed_at=now(),
        base=v["version"],
        sources=raw["sources"],
        table_seen=raw["fetched_by_table"],
        disclosures=gate["q3_summary"],
        shares=gate["shares"],
        seller=gate["seller"],
    )
    message = gate["action"]
    if c in CAPITAL_NOTES:
        spec, event = CAPITAL_NOTES[c]
        data["capital"] = quoted(x["document"], locations(spec))
        q = gate["q3_summary"]
        s = x["forecasts"]["2026"]["op_rt"]["median"]
        data["implied_q4_sales"] = s - q["revenue"] if s is not None else None
        message = (
            f"{event} 9M营收/归母/购建/存货(亿) "
            + "/".join(
                f"{q[k] / 1e8:.3f}"
                for k in ("revenue", "n_income_attr_p", "capex", "inventories")
            )
            + f"；摘要EPS {q['eps']}非摊薄证明。"
            + message
        )
    elif c in v["items"]:
        prior = v["items"][c]
        old = read(Path(prior["inputs"]))
        data.update(
            old=prior["inputs"], q3=old["q3"]["document"], actions=old["actions"]
        )
        message = f"原模型已有九月原件与行动底稿，基本/摊薄EPS {old['facts']['basic']}/{old['facts']['diluted']}。{prior['text']}"
    elif c in ("601928.SH", "688613.SH"):
        archive = Path(v["items"]["000529.SZ"]["inputs"]).parents[2] / "q3"
        doc = c if c == "601928.SH" else "1225650661"
        data.update(
            disclosure=read(archive / (doc + ".json")),
            actions=str(archive / (c + "-actions.json")),
        )
        message = line_source(data["disclosure"]) + "；" + "；".join(r["gaps"])
    data.update(action=message)
    atomic_json(dest / "gates" / (c + ".json"), data)
    return message


def coverage_paper(dest, c, r, v, source):
    x = read(Path(r["paper"]))
    action = gate_note(dest, c, x, v, source)
    z = x["increment"]
    title = f"V2.11补证｜{r['name']} {c}，{r['subset']}"
    detail = []
    if r["new_bridge"]:
        title += "，新增两期账面桥，不升每股"
    if r["new_conditional"]:
        title += f"，新增历史条件{r['new_conditional']}角，不作实绩"
    if "property_charge" in z:
        t = z["property_charge"]
        detail.append(
            f"投资性房地产 p{t['page']}:{t['line']} {t['evidence'].strip()}，差额{t['difference']}，匹配列{t['column'] or '无'}"
        )
    if "periods" in z:
        for k, b in z["periods"].items():
            desc = f"{k} 货币{b['money']}，现等{b['cash']}，差{b['difference']}，未勾{b['residual'] if b['residual'] is not None else '另查'}，到期{b['current_breakdown']}，少数{b['nci']}"
            if "book" in b:
                desc += f"，账面债{b['book']['debt']}，净债{b['book']['net_debt']}"
            detail.append(desc)
    h = x["gates"]["capital_h1_cny"]
    shares = r["market_shares"]
    stock = f"六月股本元 {h}；12/25股数 {shares}"
    if h is not None and shares is not None:
        stock += f"；按每股面值1元的待核差{shares - h:+,.0f}（不推定发行或注销）"
    text = title + "；" + "；".join(r["gaps"] or ["原样本单列，不计新增"])
    note = [
        text,
        line_source(x["document"]),
        f"{x['scope']} {x['currency']} / {x['unit']}，{x['periods']}。",
        *detail,
        stock,
        f"九月摘要：{'有' if r['q3_summary'] else '无'}；{action}。26–28各年同机构三项齐：{r['seller_full']}，非门槛。后续查证见 gates/{c}.json。",
        "原件、版本、缺项、卖方原行、场景及两期原值：" + r["paper"],
    ]
    (dest / "papers" / (c + ".md")).write_text("\n\n".join(note) + "\n")
    return text


def publish(dest, v, supp, unions, results, compare, registry, request, source):
    folder = dest / "papers"
    folder.mkdir(exist_ok=True)
    checks = v["recheck"]
    for c, r in supp.items():
        detail = coverage_paper(dest, c, r, v, source)
        before = checks["items"].get(c)
        checks["items"][c] = dict(
            code=c,
            version=VERSION,
            text=detail,
            workpaper=r["paper"],
            note_at=v["note_at"],
            previous=before,
        )
    checks["codes"] = list(checks["items"])
    cap = v["capital"]
    for c in checks["base_codes"] + v["condition"]["codes"]:
        path = dest / "risk" / (c + ".json")
        risk = read(path)
        msg = "；".join(
            f"{z['key']} 原WACC {z['wacc']:.4%}、TV/EV {z['terminal_weight']:.2%}"
            for z in (p["summary"] for p in risk["profiles"].values())
        )
        cap["items"][c] = dict(
            version=VERSION,
            text="V2.11资本对照｜" + msg,
            source=str(path),
            previous=cap["items"].get(c),
        )
        if c in FOCUS:
            msg = paper(dest, c, risk, results, compare)
            item = v["condition"]["items"][c]
            item.update(
                version=VERSION,
                previous_text=item["text"],
                text="V2.11每股条件｜" + msg,
                contrast=str(folder / (c + ".json")),
            )
    cap["codes"] = list(cap["items"])
    cells = []
    for c, r in supp.items():
        t = read(Path(r["paper"]))
        for num, period in enumerate(t["periods"]):
            fields = {
                k: p
                for k, p in t["cells"].items()
                if k.startswith("opening.") == bool(num)
            }
            cells.extend(
                dict(code=c, **row) for row in originals(t["document"], fields, period)
            )
    csv_rows(dest / "evidence.csv", cells)
    summary = dict(
        sets=unions,
        bridges=[c for c, t in supp.items() if t["new_bridge"]],
        historical_conditions={
            c: t["new_conditional"] for c, t in supp.items() if t["new_conditional"]
        },
        cells=dict(
            Counter(
                p.get("reason", "有效") for z in results.values() for p in z["grid"]
            )
        ),
        assigned=v["summary"]["actual"],
        requests=0,
        external_delivery=False,
    )
    items = {}
    for c, label in v["summary"]["classification"].items():
        file = dest / "forward/frozen" / (c + ".json")
        t = read(file)
        items[c] = dict(
            version=VERSION,
            code=c,
            source=str(file),
            layer=label,
            status=t["status"],
            targets=len(t["targets"]),
            text=f"V2.11观察｜{c} {label}，{len(t['targets'])}预测项；研究可见后下一实际有价日起算，旧价不计收益。",
        )
    observation = dict(registry, version=VERSION, items=items, codes=list(items))
    text = f"V2.11独立研究｜原450/431；118仅财务补{len(summary['bridges'])}家账面桥、{len(summary['historical_conditions'])}家历史条件，新增完整/可比0。三家9组合仅条件。事前观察450，未用原价起算。"
    stamp = now()
    for layer in (checks, cap, v["condition"], observation):
        layer.update(published_at=stamp, version=VERSION)
    checks["text"] = text
    v.update(
        version=VERSION,
        registered_at=request["registered_at"],
        parent_at=v["published_at"],
        published_at=stamp,
        parent=request["base"],
        text=text,
        observation=observation,
        v211=summary,
        external_delivery=False,
    )
    atomic_json(dest / "published.json", v)
    return v
