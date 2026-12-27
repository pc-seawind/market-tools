"""七家合并原表、经营及行动证据。页行从1计，原始首见不等于公告时点。"""

import json
import re
from pathlib import Path
from statistics import median
from .research_work import read
from .value_note_source import now
from .value_note_statements import (
    BS,
    FIELDS,
    TITLE,
    UNIT,
    FACTOR,
    _rows,
    _number,
    _exclude,
)
from .value_outlook_inputs import amounts
from .value_financial_facts import WC, EBIT, DEBT, NONOP, CAPEX
from .value_v212_samples import VERSION

# 半年合并分部（元）；不以母公司分部填合并同比。融资本身不转作营业收入。
DRIVERS = {
    "001339.SZ": (
        "智算业务",
        25,
        18,
        1029628160.40,
        167579575.05,
        "智算H1同比245.51%，不把83.72%毛利的产品权重连乘。Q3 p3:14备货；购建跨级、少数损益大，须核服务器交付、出租率、折旧起算及借款资本化。",
    ),
    "000810.SZ": (
        "智能终端",
        15,
        53,
        4400479711.05,
        3680023769.74,
        "终端H1同比52.45%，Q3存货与备货融资不能随销售自动释放。核终端交货、存货跌价和一年内质保实际拆分。",
    ),
    "002531.SZ": (
        "风力发电",
        14,
        39,
        613073517.79,
        248798291.86,
        "H1 p11:41-42在运2251.4MW，发电收入同比-11.57%；12/8 IR L230海工随业主进度交付。Q3 p3:52减值转回不宜持续，复核并网利用率、回租与工程清偿。",
    ),
    "002999.SZ": (
        "化肥",
        14,
        51,
        6446572345.12,
        6125205080.75,
        "H1化肥毛利4.99%，同比收入+14.99%但毛利率降0.39pp。Q3 p3:38-39旺季授信；核应收回款、化肥价差与新增长期应付款性质。",
    ),
    "601798.SH": (
        "原范围在执行订单",
        14,
        32,
        None,
        None,
        "原H1存货7.707亿；Q3 p2:30、p5:49-50、p11:17中国空分51%同控。重述9M与原H1、原FY25范围不同，须取同范围H1、FY25、并入折摊和工程验收。",
    ),
    "688183.SH": (
        "印制电路板",
        156,
        16,
        5520142280.21,
        3797264984.28,
        "H1主业与其他业务毛利不可互套。Q3 p6:18-21计划新增21.58亿元，设计44.59万㎡/年，不当已投或满产；须核良率、设备账期、项目置换与12月回购。",
    ),
    "688580.SH": (
        "磁刺激类",
        186,
        38,
        98735991.93,
        28558246.40,
        "10/28 IR L224-230：Q3营收同比-14.41%，康复单品扰动，激光射频H1约13%；不把大楼处置收益计入EBIT。若订单降速持续、毛利或设备回款恶化，单机构收入锚失效。",
    ),
}
ACTIONS = {
    "001339.SZ": dict(
        delta=-951730,
        in9=-7643124,
        options=9334000 + 1289600,
        strike=42.16,
        note="7月注销；8/1 cancel p7:24-28实付非约价相乘。H1 p39:56-59首次调整933.40万份；12652014 L218-219,231-232预留128.96万份，42.16元，附条件非已行权。12777615 L215-216过审待注册，不加钱股。",
    ),
    "000810.SZ": dict(
        delta=-90000,
        paid=622800,
        note="12/16 cancel p3:21-27，90,000股已注销，622,800元已付，H1授予在内；负少数权益照列。",
    ),
    "002531.SZ": dict(
        note="12660252 L215-219 同意注册12个月，不等于发行交割。未将授权上限计入资本或现金。"
    ),
    "002999.SZ": dict(note="锁定变化非发行；H1及9月与直接股数一致，无已核Q4送配现金。"),
    "601798.SH": dict(
        note="中国空分交割入表非发股，Q3 p1:48及合并利润表取重述比较列。"
    ),
    "688183.SH": dict(
        delta=22669833,
        in9=2519680466.29,
        gross=2529499966.14,
        fee=9819499.85,
        paid=129999518.49,
        treasury=1803545,
        note="H1 p33:7-14、99:35-36归属已含；issue p5:3-14及Q3 p6:40-42，9/7划款、9/17登记，费用不重扣。issue p13:30-33、12680823 L247-258：10/29 HDI/高多层/补流还贷进度4.68%/52.01%/100%含置换，管理额度非余额。12733921 L232仅扣截至11/30累计回购付款（不含佣金），不减总股本。",
    ),
    "688580.SH": dict(
        treasury=59605,
        options=884000 - 450000,
        strike=22,
        note="12388624 L223-225,238：6/18差异分红1.082元×95,711,683，与Q3 p12:13现金103,560,041.01相符，不再扣。H1 p206:44-48、207:6-9按授予扣已失效测稀释上界，不把预计失效当注销。12681715 L278-288已销全部募集专户，非新增现金。",
    ),
}


# 本次七份合并底稿的人工判断，非跨期证券名单。卖方齐备与否不决定分层。
# 每项分别登记已能解释的桥、仍阻断基档的风险；可证伪但已能量化的情形另列。
REVIEWS = {
    "001339.SZ": (
        "七月注销款已入九月，按智算分部拆量；备货和购建不能当稳定周转。",
        "Q3经营净流出约18亿，交付/出租率、投产折旧与少数权益归属不足以确定正常现金流。",
    ),
    "000810.SZ": (
        "十二月注销股数与实付款可桥接，终端增长有分部依据。",
        "9M存货约61亿，去化、备货融资与到期质保拆分未明，牛档购建分摊无解。",
    ),
    "002531.SZ": (
        "仅注册未交割；两机构三字段齐备，可列隐含Q4和交付情景。",
        "海工验收和回租付款未定，信用减值转回不宜持续，剔除后与发电变化联合可转负。",
    ),
    "002999.SZ": (
        "直股与两期相符，能从化肥分部和应付重建旺季占款。",
        "价差、回款周期及新增长期应付性质未定，现有留存缺口不能按常态外推。",
    ),
    "601798.SH": (
        "仅采同控重述比较列，保留九月净债。",
        "缺中国空分同范围的H1、FY25及折摊和验收桥，不能拼接旧期。",
    ),
    "688183.SH": (
        "九月登记与扣费后募资已入表，另列十一月末累计回购实付。",
        "HDI投产良率、设备应付与专户可动用额及十二月回购未闭合，集团毛利不代表PCB。",
    ),
    "688580.SH": (
        "H1分部、9M合并经营现金流与上年Q4可接；剔除处置收益后仍有经营利润。"
        "两期与12/25直接股数相符，已付分红不重扣，剩余激励可测稀释；"
        "无少数权益，租赁及到期债已列，六月工程应付代理为零，余现不认另测。"
        "收入可用独立季节桥交叉验证，非个股策略并非准入依据。",
        None,
    ),
}


def admission(paper, review):
    support, blocker = review
    bridge = paper["bridge"]
    if bridge.get("restated"):
        layer = "仅财务"
    elif blocker:
        layer = "每股条件"
    else:
        layer = "完整基档"
    return dict(
        layer=layer,
        support=support,
        blocker=blocker,
        falsifier=paper["driver"]["fail"],
        reviewed_at=paper["reviewed_at"],
        cash_reviewed_at=paper["cash_reviewed_at"],
        prior_gate=paper["prior_gate"],
    )


def tables(text):
    lines = [
        (p, i, line)
        for p, t in enumerate(text.split("\f"), 1)
        for i, line in enumerate(t.splitlines(), 1)
        if line.strip() and not re.fullmatch(r"\s*\d+(?:\s*/\s*\d+)?\s*", line)
    ]
    titles = []
    for i, (_, _, line) in enumerate(lines):
        m = TITLE.fullmatch("".join(line.split()).replace("年初到报告期末", ""))
        if m:
            titles.append((i, m[1]))
    sheets = [{}, {}]
    headers = {}
    for j, (start, table) in enumerate(titles):
        if table not in FIELDS:
            continue
        end = titles[j + 1][0] if j + 1 < len(titles) else len(lines)
        section = lines[start:end]
        pos = next(
            i
            for i, (_, _, s) in enumerate(section[:13])
            if "项目" in "".join(s.split())
        )
        headers[table] = section[: pos + 1]
        unit = UNIT.search(
            "".join("".join(line.split()) for _, _, line in headers[table])
        )[1]
        columns = (
            ["20260930", "20251231"]
            if table == BS
            else ["20260101-20260930", "20250101-20250930"]
        )
        data = [(p, s) for p, i, s in section[pos + 1 :] if "第三季度报告" not in s]
        fields = dict(FIELDS[table])
        if table == BS:
            fields.update(
                固定资产="fixed",
                在建工程="construction",
                无形资产="intangibles",
                所有者权益合计="equity",
                长期应付款="long_payable",
                其他非流动资产="other_assets",
            )
        for side, column in enumerate(columns):
            found = {}
            for label, page, evidence, pair in _rows(data, table, False):
                raw = pair[side]
                u = "元/股" if "每股" in label else unit
                v = _number(raw)
                found[label] = dict(
                    page=page,
                    table=table,
                    column=column,
                    unit=u,
                    row=label,
                    raw=raw,
                    value=float(v * FACTOR[u]) if v is not None else None,
                    evidence=evidence,
                    lines=[
                        i
                        for p, i, line in section
                        if p == page and line in evidence.splitlines()
                    ],
                )
            _exclude(table, found)
            sheets[side].update(
                {k: found[name] for name, k in fields.items() if name in found}
            )
    return dict(headers=headers, cells=sheets[0], prior=sheets[1])


def sources_for_code(c, intake, extra, ann):
    t = c[:6]
    items = [
        json.loads(line)
        for f in ["raw.jsonl", "supplement.jsonl"]
        for line in (intake / f).read_text().splitlines()
    ]
    items.extend(read(p) for p in sorted(extra.glob(t + "*.json")))
    sources = {r["id"]: r for r in items if r["id"].startswith(t)}
    dates = {
        "001339-cancel": "2026-08-01",
        "000810-cancel": "2026-12-16",
        "688183-issue": "2026-09-19",
        "002531-IR": "2026-12-08",
        t: ann,
        t + "-Q3": ann,
    }
    filings = {}
    for k, r in sources.items():
        if "index" in k:
            html = Path(r["raw"]).read_text("gb18030")
            for d, key, name in re.findall(
                r"(2026-..-..)&nbsp;.*?&id=(\d+)'>([^<]+)", html
            ):
                dates[t + "-" + key] = d
                if "2026-10-01" <= d <= "2026-12-25":
                    filings[key] = dict(title=name, announcement=d, source=k)
    for k, r in sources.items():
        r.update(announcement=dates.get(k))
        if k in dates and (extra / (k + ".txt")).exists():
            r.update(text=str(extra / (k + ".txt")))
    return sources, filings


def cash_lines(path):
    # 同一份季报可能另有母公司表，只取先列的合并现金流量表。
    lines = {}
    for page, text in enumerate(path.read_text().split("\f"), 1):
        for i, s in enumerate(text.splitlines(), 1):
            for k, label in [
                ("change", "现金及现金等价物净增加额"),
                ("opening", "期初现金及现金等价物余额"),
                ("closing", "期末现金及现金等价物余额"),
            ]:
                if label in s:
                    raw = re.findall(r"-?[0-9,]+\.\d+", s)
                    lines[k] = dict(
                        page=page,
                        line=i,
                        unit="元",
                        label=label,
                        raw=raw,
                        value=float(_number(raw[0])),
                        prior=float(_number(raw[1])),
                        row=s,
                    )
                    if k == "closing":
                        return lines
    raise ValueError(f"缺合并现金变动表 {path}")


def paper(entry, intake, extra, raw, relative):
    c = entry["code"]
    h = read(Path(entry["h1_path"]))
    gate = read(Path(entry["prior_gate"]))
    path = intake / "text" / (entry["q3_pdf"] + ".txt")
    q = tables(path.read_text())
    sources, notices = sources_for_code(c, intake, extra, entry["ann_date"])
    action = ACTIONS[c]
    a = amounts(q["cells"])
    previous = amounts(q["prior"])
    h1 = amounts(h["cells"])
    periods = {z["end_date"]: z for z in raw["periods"]}
    hist = read(Path(h["source"]["evidence"]))["history"]
    profile, page, line, sales, cost, fail = DRIVERS[c]
    pages = Path(h["document"]["text"]).read_text().split("\f")
    driver = dict(
        segment=profile,
        page=page,
        line=line,
        sales=sales,
        cost=cost,
        fail=fail,
        evidence=pages[page - 1].splitlines()[line - 1 : line + 2],
    )
    opening = h["increment"]["periods"]
    long = a["long_payable"] if c in ("002531.SZ", "002999.SZ") else 0
    debt = sum(a[k] for k in DEBT) + long
    gross_wc = sum(a[k] for k in WC[:6]) - sum(a[k] for k in WC[6:])
    project = h1["ap_project"]
    ebit = a["operate_profit"] + a["fin_exp_int_exp"] - sum(a[k] for k in EBIT[2:])
    cash = a["c_cash_equ_end_period"]
    bridge = dict(
        capital_h1=h1["capital"],
        capital_9m=a["capital"],
        market=gate["shares"],
        basic=a["basic_eps"],
        diluted=a["diluted_eps"],
        h1_basic=h1["basic_eps"],
        h1_diluted=h1["diluted_eps"],
        delta=a["capital"] - h1["capital"],
        after=gate["shares"]["shares"] - a["capital"],
        cash=cash,
        excluded=a["money_cap"] - cash,
        post_9m_paid=action.get("paid", 0),
        cash_before_operations=cash - action.get("paid", 0),
        debt=debt,
        debt_items={k: a[k] for k in DEBT},
        extra_long=long,
        net=debt - cash,
        nonop=sum(a[k] for k in NONOP),
        nci=a["minority_int"],
        ebit=ebit,
        wc_gross=gross_wc,
        classification="到期总行一次，含可能质保及应计；天顺/天禾另加非流动长期应付，六月明细不当九月实数；现等外差额不推为全受限。口径外非流动金融资产不认。",
    )
    sellers = h["forecasts"]
    stats = {
        y: dict(
            raw=sum(len(t["versions"]) for t in s["records"]),
            orgs=len(s["records"]),
            full=s["full"],
            comparisons=[
                dict(
                    org=t["org"],
                    sales=t["op_rt"],
                    np=t["np"],
                    eps=t["eps"],
                    conflict=t["conflict"],
                    q4_sales=t["op_rt"] - a["revenue"]
                    if y == "2026" and t["op_rt"] is not None
                    else None,
                    q4_np_if_parent=t["np"] - a["n_income_attr_p"]
                    if y == "2026" and t["np"] is not None
                    else None,
                )
                for t in s["records"]
            ],
        )
        for y, s in sellers.items()
    }
    result = dict(
        version=VERSION,
        code=c,
        reviewed_at=now(),
        scope="合并，人民币元/股/元每股",
        name=h["summary"]["name"],
        sources=sources,
        notices=notices,
        h1=entry["h1_path"],
        h1_source=h["document"],
        h1_cells=h["cells"],
        h1_history=hist,
        h1_bridge=opening,
        prior_gate=entry["prior_gate"],
        q3=dict(q, text=str(path), cash_lines=cash_lines(path)),
        action=action,
        cash_reviewed_at=now(),
        driver=driver,
        bridge=bridge,
        sellers=sellers,
        stats=stats,
        quote=raw["current"],
        annual_sources=raw["sources"],
        clocks=raw["fetched_by_table"],
        periods=periods,
    )
    if c == "601798.SH":
        bridge.update(
            restated=True,
            restated_9m25=previous["revenue"],
            old_9m25=periods["20250930"]["revenue"],
        )
    else:
        bridge.update(
            project_proxy=project,
            wc=gross_wc + project,
            wc_h1=hist["end_wc"],
            ap_ratio=project / h1["ap_total"],
            project_scaled=a["acct_payable"] * project / h1["ap_total"],
            q3={
                k: a[k] - h1[k]
                for k in ("revenue", "n_income_attr_p", CAPEX, "n_cashflow_act")
            },
            q4_25=periods["20251231"]["revenue"] - previous["revenue"],
            prior9=previous["revenue"],
            wc_change=gross_wc + project - hist["end_wc"],
        )
        result["relative"] = relative
    decision = admission(result, REVIEWS[c])
    result.update(layer=decision["layer"], reason=fail, admission=decision)
    return result


def issuer(p, raw, rates):
    c = p["code"]
    b = p["bridge"]
    a = amounts(p["q3"]["cells"])
    driver = dict(p["driver"], payments=[b["post_9m_paid"]])
    for k in ("options", "strike", "treasury"):
        if k in p["action"]:
            driver[k] = p["action"][k]
    sample = [
        dict(code=peer, roic=r["roic"] / 100)
        for peer, z in raw.items()
        if peer != c and z["sw"].get("l3_code") == raw[c]["sw"]["l3_code"]
        for r in z["periods"]
        if r["end_date"] == "20251231" and r.get("roic") is not None
    ]
    return dict(
        code=c,
        day="2026-12-25",
        price=p["quote"]["close"],
        profile=driver,
        market_equity=p["quote"]["total_mv"] * 10000,
        shares=b["market"]["shares"],
        periods=p["periods"],
        history=p["h1_history"],
        h1_sales=p["h1_cells"]["revenue"]["value"],
        project_h1=b["project_proxy"],
        sales=a["revenue"],
        ttm=a["revenue"] + b["q4_25"],
        ebit=b["ebit"],
        tax=a["income_tax"] / a["total_profit"],
        capex=a[CAPEX],
        gross_wc=b["wc_gross"],
        debt=b["debt"],
        equity=a["equity"],
        cash=b["cash"],
        money=a["money_cap"],
        nonop=b["nonop"],
        nci=b["nci"],
        interest=a["fin_exp_int_exp"],
        productive=a["fixed"] + a["intangibles"],
        rou=a["use_right_assets"],
        basic=b["basic"],
        diluted=b["diluted"],
        rates=rates,
        seller={
            y: {k: v for k, v in t.items() if k != "records"}
            for y, t in p["sellers"].items()
        },
        relative=p["relative"],
        risk_sample=dict(
            peers=sample,
            peer_roic=median(t["roic"] for t in sample) if len(sample) >= 3 else None,
        ),
    )
