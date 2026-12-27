"""研究包和原公司包共读同一版本，只有协调端写入。"""

from collections import Counter
import csv

from .data import atomic_json
from .research_work import read
from .review_time import instant
from .value_note_source import now

METHOD = """
## 如何复算

**时间和单位。** 价格固定在12/25收盘。原V2命中、风险、四路轮取不变，不推送、不下单。公告、逐件本地首见、V2.5登记、研究观察和计算时间不互换。三季报的窄表可在冻结前看到，完整季报是后来取得；不把晚见的原件、股数或估值补回12/25。inputs/逐股保留原列、单位、页序、逐表时钟、研报全版本和冻结前后两套覆盖；results/保留每个折现格。正文金额百万元人民币，价格及EPS为元/股；计算JSON金额为元、股数为股，原字段另注。

**预测。** [report_rc字段](https://tushare.pro/document/2?doc_id=292)：op_rt和np万元×10000，EPS元，A股人民币口径，接口未另列币种。np未标明是否归母，不用于现金流或计算股数。去空白机构×财年按报告日、供应商更新时间、实际首见取最新整行，同刻冲突不合并；空名不计。分歧为(最大−最小)/|中位|，单家或中位为零留空。逐年最低三字段覆盖定组，非同一家连续覆盖保证，非市场一致预期。无卖方只指本地窗口。机构名称和原数见seller.csv。

**规模与分部。** 熊/基/牛分别取多家收入最低/中位/最高，不强求三年同一作者；单家基档用原收入，外档取它和历史边界较低/较高者。历史集为2024、2025全年同比及2026前三季同比。无收入锚：Q4用去年同季×(1+前三季同比)，2027–28用历史增速中位，外档用极值；EPS-only不转成收入。Q4=全年−已披露9M。2029–31增速从2028同比每年向g靠近原差的1/3（2029留2/3，2030留1/3，2031为g）。分部用中报原列拆重点项和其余：收入占比的赔率每期乘(1+分部同比)/(1+集团H1同比)，Q4、27、28各一步，之后不再扩大；未披露分部同比则保持占比。毛利差=(分部毛利率−H1综合毛利率)/(1−H1分部占比)，成本未知则不加结构效应。不是分部订单预测。

**现金。** 调整EBIT=营业利润+利息费用−利息收入−其他收益−投资收益−公允变动−资产处置收益。9M实际调整率加分部占比变化×毛利差（假设费用率不变），外档另±较大者：H1到9M调整率变化、9M同比毛利率变化，均取绝对值。经营税用9M所得税/税前利润，负税率改用中报披露的15%条件，经营亏损不预认税盾。中报四项折摊、使用权净新增除H1销售作强度，不将半年翻倍。Q4现金购建按(9M购建−H1购建)/(9M收入−H1收入)；27–29购建=max(折摊−租赁新增,0)+正收入增量×(固定资产+无形资产)/TTM收入。在建未视作已投产，未测未来订单或专属建设预算。营运资本按V2.5六项经营资产减四项流动经营负债、加回工程设备应付，9M缺明细沿用六月额；Q4变动=该占TTM比例×(全年收入−TTM)，以后乘年收入变化。净再投资=购建+租赁新增−折摊+ΔWC。30/31将其中50%/100%替换成正NOPAT×g/增量ROIC，按原购建和租赁比例分摊回两项。FCFF=EBIT−经营税−净再投资。未知9M折摊、租赁新增及工程款不拼成9M实报FCFF。

**价格日。** 统一假设季内均匀，已过86/92的(Q4 FCFF−9M利息费/3×(1−税率))只滚入9月末现金及等价物；扣已知期后净付款，留存一个月经营支出=(9M收入−调整EBIT−按收入强度估算的折摊)/9。不足作融资缺口。只折现6/92的Q4 FCFF；其余按12月31日ACT/365。权益调整=现等滚动余额−留存+交易性金融资产+长期股权投资+其他权益工具−短借−长借−应付债券−一年内到期非流动负债−非流动租赁−少数权益。9月债务拆分按表列，流动租赁不再加；其他非流动金融资产单列不加。以9月更新六月边界，不叠加两座桥。9月后未知净融资、收购、分派和资产变动未建模；按存量账面可变现、无额外税费，负少数也保留。分母用价格日直接总股本，非库存股净额或预测加权股；按9M基本/稀释EPS乘总股数是压力条件，不能证明已完全摊薄。已知期权另测行权收款。

**折现。** 人民币名义；复用V2.3的[中债12/25](https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/more?locale=cn_zh)国债10年1.5497%、30年1.9613%、AAA中票10年1.9553%，[Damodaran 1/5 中国](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/ctryprem.html) ERP 5.14%、CRP 0.91%。两份原登记均为12/26 17:35:32+08:00。Ke=10年国债+ERP，压力±CRP，非公司实测β。Kd=max(AAA,9M利息费×4/3÷9月有息债)。区别于V2.3市值权重，避免报价反馈：D/(D+合并账面权益)为债权重，WACC=Ke×权益权重+Kd×债权重×(1−经营税率)。g取0/10年/30年国债利率，只作名义增长坐标，不是利率决定行业增速。V2.1周期行业基档让增量ROIC回归中格WACC，其他按存量效率=9M调整率×TTM收入×(1−经营税率)/(固定+无形+使用权+正营运资本)，不支持增长时单列；两种回报条件交叉考察。周期分组、分部毛利差与公司资本占用决定稳态条件，不把国债收益率当公司实测增速。计算格固定中格增量回报或存量代理，再改变折现率。[稳态再投资](https://pages.stern.nyu.edu/~adamodar/pdfiles/valn2ed/ch12.pdf)率=g/ROIC；2031末终值=NOPAT31×(1+g)×(1−g/ROIC)/(WACC−g)，仅正利润且折现率和增量回报都高于非负g。终值占比用折后终值/EV，可超过100%。

**相对与反解。** 申万三级剔自身正PE中位（至少3家）和此前三年正PE中位（至少250日）分别乘V2.1正常化归母/直接总股数。原区间缺失者仅列最新TTM归母条件，不修补旧估值；同业口径宽，正值筛选有偏。反解固定各情景收入、Q4桥、税率、股数、WACC、g、ROIC和显性期非稳态投入，将2027起EBIT率统一为m，过渡和终值按新NOPAT同步变。价格=截距+斜率×m，(0,100%] 内解并正算；斜率为零且同价才多解，越界无解。反解利润率不是实现概率。

**分层不打分。** 基档缺正终值→待补证；缺完整收入路径→探索；其余若单机构、任一年度字段极差超过中位一半、旧窗口缺失、终值现值大于显性期、折现格跨现价或条件权益非正则为敏感条件，否则多源对照。50%仅为披露分歧的研究标记，不过滤原值。先核三季报后的分配、期权和债务期限，再查年报现金流附注、在建转固与分项回款；终值主导时先用新订单和资本效率证伪，不作目标价或综合排序。
"""


def visible_view(projection, epoch, day, at):
    if (
        projection["epoch"] != epoch
        or projection["day"] != day
        or instant(at) < instant(projection["published_at"])
    ):
        return None
    return projection


def visible_layers(projection, epoch, day, code, at):
    """同一发布时钟；补证和估值按各自的名单关联。"""
    view = visible_view(projection, epoch, day, at)
    layers = {}
    if view is not None:
        if code in view["codes"]:
            layers["outlook_research"] = view["items"][code]
        if "recheck" in view and code in view["recheck"]["codes"]:
            layers["recheck_research"] = view["recheck"]["items"][code]
    for section in ("condition", "capital"):
        if view is not None and section in view and code in view[section]["items"]:
            layers[section + "_research"] = view[section]["items"][code]
    # V2.9 的 observation 是存档路径，不是逐股发布层。
    if view is not None and isinstance(view.get("observation"), dict):
        if code in view["observation"]["items"]:
            layers["observation_research"] = view["observation"]["items"][code]
    return layers


def visible(projection, epoch, day, code, at):
    return visible_layers(projection, epoch, day, code, at).get("outlook_research")


def fmt(x, scale=1):
    return "—" if x is None else f"{x / scale:,.4f}"


def mm(x):
    return fmt(x, 1e6)


def pct(x):
    return "—" if x is None else f"{x:.3%}"


def route(entry):
    labels = []
    for k, r in entry["routes"].items():
        if k == "repair":
            signals = [
                "股息率高于历史与同业" if key == "dv_ttm" else key + "低于历史与同业"
                for key in r["discounts"]
            ]
            labels.append("修复：" + "/".join(signals) + "且有盈利、回报或现金支持")
        elif k == "growth":
            labels.append("成长：三年收入与扣非递增、资本回报为正、净利率不低于起点")
        elif k == "expectation":
            labels.append(
                f"预期：上修{len(r['upward_revisions'])}，独立外推高于{len(r['above_individual_reports'])}份"
            )
        else:
            labels.append("周期：" + r["basis"])
    return "；".join(labels)


def action_note(i):
    if "action_review" not in i:
        return ""
    review = i["action_review"]
    text = f"。期后索引{review['total']}件，待核或未决{review['pending']}件（未识别{review['unknown']}）；"
    if not review["updated"]:
        return text + "沿用前版计算，未核不等于无行动。"
    changes = []
    for e in review["records"]:
        if e.get("recognized"):
            msg = f"{e['event']}实付{mm(e['paid'])}百万元"
            if e.get("asset_swap"):
                msg += "，等额换仓按成本列权利，非自由现金"
            changes.append(msg)
        if "offer" in e:
            changes.append("定增只作发行与项目重合条件，不入基档")
    return text + "；".join(changes) + "。"


def action_lines(i, res):
    review = i["action_review"]
    lines = ["### 期后行动 · " + ("本轮修订" if review["updated"] else "沿用原测算")]
    for e in review["records"]:
        if "page" in e:
            text = (
                f"[{e['doc']}]({e['source']}) p{e['page']} {e['stage']}：{e['reason']}"
            )
            if e["pending"]:
                text += " 待核：" + e["pending"] + "。"
            lines.append(text)
    if not review["updated"]:
        lines.append("仅更新索引分类；原件与模型时钟沿用上版。未核结算不自动入账。")
    profile = i["facts"]["profile"]
    if "offer" in profile:
        plan = profile["offer"]
        projects = "；".join(
            f"{name} {mm(total)}/{mm(proceeds)}"
            for name, total, proceeds in plan["projects"]
        )
        lines.extend(
            [
                f"三个项目总额/拟募（百万元）：{projects}。另补流 {mm(plan['working'])}，只在募集总额 {mm(plan['gross'])} 内计一次。"
                "不把补流重复当新增WC或盈利，未假设新项目带来额外收入。实际项目总额含预备费及铺底资金，并非全属固定资产。",
                f"仅条件：按公司测算日 {plan['date']} 收款，零发行费，发行股数取原上限及其一半，均假设募足。"
                "价格为募集额/新增股数；只有满足实际底价及最终股数约束时才可行。按发行后同权且发行前不分配，"
                "把新增净现金按原WACC折到价格日再除以发行后股本，不是加权EPS。限制股已登记，期权另测，不与定增叠加。",
                "按24个月把支出平分至2027/28年末，允许先投后置换。最大重合逐年抵扣 min(拟募项目额/2,模型扩张购建)，"
                "不抵维持购建；全增量假设完全不重合，总额全增量另压自筹缺口。未另扣已建模投入、置换或折旧；只测付款压力，非项目NPV。",
            ]
        )
    for label, case in res["cases"].items():
        alternatives = case.get("action_cases", [])
        if not alternatives:
            continue
        br = case["bridge"]
        lines.append(
            f"**{label}档**｜直接股数 {br['shares']:,}；基准净付款 {mm(br['paid'])}，留存 {mm(br['reserve'])}，可用余现 {mm(br['surplus'])}，非经营 {mm(br['nonop'])}。"
        )
        table = [
            "|条件|分母（股）|权益调整差额（百万元）|DCF元/股|隐含EBIT率|正算差额元|",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for z in alternatives:
            title = z["kind"]
            if title == "换仓":
                title += f"：赎回 {mm(z['redeemed'])}，回收 {pct(z['recovery'])}，余现 {mm(z['surplus'])}，缺口 {mm(z['funding'])}，非经营 {mm(z['nonop'])}"
            elif title == "定增":

                def pair(key):
                    return "/".join(mm(n) for n in z[key])

                title += f"：{z['basis']}，发行价 {fmt(z['issue_price'])}，收款PV {mm(z['proceeds_pv'])}；27/28扩张 {pair('expansion')}，重合 {pair('overlap')}，额外 {pair('extra')}，支出PV {mm(z['extra_pv'])}"
            rev = z["reverse"]
            check = f"{rev['residual']:.3g}" if "residual" in rev else rev["status"]
            table.append(
                f"|{title}|{z['shares']:,}|{mm(z['delta'])}|{fmt(z.get('value'))}|{pct(rev.get('margin'))}|{check}|"
            )
        lines.append("\n".join(table))
    return lines


def edition_note(m):
    counts = m["action_counts"]
    coverage = "；".join(
        f"{len(g['stocks'])}家公司：原索引及短窗 {g['primary']}，合并去重 {g['unique']}/{g['expected']}"
        + ("，补自已有季度索引 " + "/".join(g["recovered"]) if g["recovered"] else "")
        for g in m["index_coverage"]
    )
    return (
        f"**期后行动修订**。上版 {m['parent_at']}。{coverage}。保留上轮 {m['prior_requests']} 次请求及 {len(m['prior_failures'])} 条页限异常。"
        f"本轮更新 {len(m['updated'])} 家，沿用 {len(m['reused_codes'])} 家。"
        f"未决或待核 {sum(i['pending'] for i in counts.values())} 件（含未逐件核文及同日留档），不是已确认待付款笔数。"
        "actions.csv / pending.csv 按公告ID列索引与全文首见、事项、累计覆盖关系和待核原因。\n\n"
        "基档只认已登记结算。金融资产换仓先从现金扣款，再按成本在非经营项列一次。付款在9月末后且价格日前，"
        "两期银行日未知不另折现；0/50/100%回收与赎回等额旧理财筹资交叉对照，赎回须同时冲减旧资产。"
        "回购未注销保留直接总股本；扣库存股只列条件。负稳态仍不输出永续值。"
    )


def summary_line(i, res, entry):
    main = res["cases"]["基"]
    rel = res["relative"]
    prices = "/".join(fmt(k.get("dcf", {}).get("value")) for k in res["cases"].values())
    return (
        f"V2.6｜{i['note']['name']} 原轮取#{entry['rank']}（{route(entry)}），"
        f"{res['coverage']}，{res['confidence']['tier']}；熊/基/牛DCF {prices}，"
        f"同行 {fmt(rel.get('peer', {}).get('value'))}、历史 {fmt(rel.get('history', {}).get('value'))}"
        f"（{rel['basis']}），收盘 {i['facts']['price']}，基档反解EBIT率 {pct(main['reverse'].get('margin'))}。"
        + "；".join(res["confidence"]["reasons"] + main["gaps"])
        + action_note(i)
    )


def distribution(s, scale):
    if not s["n"]:
        return "0｜—"
    fields = "/".join(fmt(s[k], scale) for k in ("low", "median", "high"))
    return f"{s['n']}｜{fields}｜{pct(s['spread'])}"


def company(i, res, entry):
    x = i["facts"]
    p = x["profile"]
    a = res["assumptions"]
    h = x["history"]
    q = i["q3"]["document"]
    b = i["note"]["bridge"]
    rel = res["relative"]
    main = res["cases"]["基"]
    lines = [
        f"## {i['note']['name']} · {x['code']} · {x['industry']}",
        summary_line(i, res, entry),
        f"中报p{p['page']}：{p['segment']}收入 {mm(p['sales'])}（H1占比{pct(p['sales'] / x['h1_sales'])}），{p['business']} **证伪：**{p['fail']}",
        f"V2.5中报 {i['note']['at']}；[全文]({i['document']['source']}) {i['document']['ann_date']} 公告，{i['document']['first_seen_at']} 首见。"
        f" [三季报]({q['source']}) {q['ann_date']} 公告，{q['first_seen_at']} 首见。"
        f" 窄表首见："
        + "、".join(k + " " + v for k, v in i["source_times"].items())
        + f"。{res['host']} 计算 {res['computed_at']}。",
        f"H1：收入 {mm(x['h1_sales'])}，调整EBIT {mm(h['ebit'])}，历史经营税 {mm(h['op_tax'])}，"
        f"FCFF={mm(h['nopat'])}+{mm(h['da'])}−{mm(h['capex'])}−{mm(h['lease'])}−({mm(h['delta_wc'])})={mm(h['fcff'])}。"
        f"9M：收入 {mm(x['sales'])}，归母 {mm(x['periods']['20260930']['n_income_attr_p'])}，调整EBIT {mm(x['ebit'])}（{pct(a['margin'])}），"
        f"账面有效税率 {pct(x['tax'])}，现金购建 {mm(x['capex'])}，实际FCFF缺项。经营税条件 {pct(a['tax'])}。"
        + p.get("tax_basis", ""),
        "|财年|收入 家数｜低/中/高｜分歧|净利 同口径|EPS 同口径|齐套机构|",
        "|---|---|---|---|---|",
    ]
    for year, s in i["reports"].items():
        lines.append(
            f"|{year}|{distribution(s['op_rt'], 1e6)}|{distribution(s['np'], 1e6)}|{distribution(s['eps'], 1)}|{','.join(s['full']) or '—'}|"
        )
    lines.extend(
        [
            "",
            f"六月债/现等/少数/非经营：{mm(b['debt'])}/{mm(b['cash'])}/{mm(b['nci'])}/{mm(b['nonop'])}。"
            f"9月货币资金 {mm(x['money'])}，只取现等 {mm(x['cash'])}；债 {mm(x['debt'])}，少数 {mm(x['nci'])}，"
            f"非经营 {mm(x['nonop'])}，另列不加 {mm(x['outside'])}。WC未剔工程 {mm(x['gross_wc'])}，六月工程 {mm(x['project_h1'])}，条件WC {mm(a['wc'])}。",
            f"9月股本 {i['q3']['cells']['capital']['value']:,.0f} 元；价格日总股本 {x['shares']:,} 股，{i['share_source']['first_seen_at']} 首见；9M基本/稀释EPS {x['basic']}/{x['diluted']}。"
            + p["change"]
            + " "
            + "；".join(
                f"[{t['doc']}]({t['source']}) {t['ann_date']} 公告，{t['first_seen_at']} 首见"
                for t in i["actions"]
            ),
            f"债权重 {pct(a['debt_weight'])}，Ke {pct(a['ke'])}，Kd {pct(a['kd'])}，WACC {pct(a['wacc'])}。"
            f"{x['relative']['adapter']}：{a['steady_rule']}，稳态增量回报 {pct(a['steady'])}，存量代理 {pct(a['roic_proxy'])}。"
            f"毛利差 {pct(main['path']['segment_margin_gap'])}，外档调整 ±{pct(main['path']['margin_stress'])}，WC/TTM {pct(a['wc_rate'])}，固定及无形/TTM {pct(a['asset_rate'])}。",
            f"V2.1截面 {i['relative_original']['snapshot']}；历史覆盖 {i['relative_original']['history_start']} 至 {i['relative_original']['history_end']}。"
            f"{rel['basis']} {mm(rel['profit'])}，{fmt(rel['eps'])}元/股。"
            + "；".join(
                f"{label} {rel[k]['n']}个正样本，中位PE {fmt(rel[k]['pe'])} → {fmt(rel[k]['value'])}元"
                for label, k in [
                    (x["relative"]["industry"], "peer"),
                    ("自身历史", "history"),
                ]
                if k in rel
            )
            + f"。同行−历史 {fmt(rel.get('difference'))}，同行−基档DCF {fmt(rel.get('peer_minus_dcf'))}。"
            + "；".join(rel["gaps"]),
        ]
    )
    for label, s in res["cases"].items():
        d = s.get("dcf")
        rev = s["reverse"]
        br = s["bridge"]
        lines.extend(
            [
                f"### {label}档 · 全年收入桥 {mm(s['flows'][0]['annual'])} − 9M {mm(x['sales'])} = Q4 {mm(s['flows'][0]['sales'])}",
                "|期间|收入|其中重点项|EBIT率|经营税|折摊|购建|租赁|ΔWC|FCFF|价后流量|来源|",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        for f in s["flows"]:
            lines.append(
                "|"
                + "|".join(
                    [
                        str(f["year"]) if f["year"] != 2026 else "26Q4",
                        mm(f["sales"]),
                        mm(f["core_sales"]),
                        pct(f["margin"]),
                        *(
                            mm(f[k])
                            for k in (
                                "op_tax",
                                "da",
                                "capex",
                                "lease",
                                "delta_wc",
                                "fcff",
                                "future",
                            )
                        ),
                        f["basis"],
                    ]
                )
                + "|"
            )
        lines.extend(
            [
                "",
                f"9月现等 + 已过净流 {mm(br['elapsed'])} − 期后净付款 {mm(br['paid'])} − 留存 {mm(br['reserve'])}；"
                f"可用 {mm(br['surplus'])}，缺口 {mm(br['funding'])}。权益调整 {mm(br['adjustment'])}。",
            ]
        )
        if d:
            lines.append(
                f"显性现值 {mm(d['explicit'])} + 终值现值 {mm(d['terminal_pv'])}（占EV {pct(d['terminal_weight'])}）"
                f"= EV {mm(d['ev'])}，权益 {mm(d['equity'])}，**{fmt(d['value'])}元/股**。"
                f"g {pct(d['g'])}，再投资率 {pct(d['retained'])}，折现与稳态{len(s['grid'])}格 {fmt(min(s['range']))} 至 {fmt(max(s['range']))}元。"
            )
        if s["gaps"]:
            lines.append("；".join(s["gaps"]))
        lines.append(
            f"反解 {rev['status']}：P={rev['intercept']:.8f}+{rev['slope']:.8f}×m。"
            + (
                f"m={rev['margin']:.7%}，正算 {rev['check']:.8f}，与收盘差 {rev['residual']:.3g}元。"
                if "check" in rev
                else ""
            )
        )
    if "alternatives" in main:
        labels = {
            "no_nonop": "不加非经营项",
            "zero_spare_cash": "无可用余现",
            "zero_reserve": "留存为零",
            "ex_treasury": "剔已识别库存股",
            "exercise": "全部行权含现金",
            "eps_ratio_value": "EPS比例摊薄",
            "nci_by_profit": "按9M利润分配",
            "all_payables_operating": "应付全经营",
            "q4_capex_at_9m_rate": "购建改用9M强度",
        }
        lines.append(
            "基档单项压力（元/股，不叠加）："
            + "；".join(
                f"{title} {fmt(main['alternatives'][k])}"
                for k, title in labels.items()
                if k in main["alternatives"]
            )
            + "。"
        )
    if "action_review" in i:
        lines.extend(action_lines(i, res))
    return "\n\n".join(lines).replace("|\n\n|", "|\n|")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerows(rows)


def publish(base, m):
    entries = read(base / "cohort.json")
    counts, hosts = Counter(), Counter()
    fresh = Counter()
    fcff = roots = grids = 0
    items, parts = {}, []
    population = [
        [
            "轮取",
            "命中登记序",
            "代码",
            "名称",
            "行业",
            "分组",
            "命中",
            "依据",
            "风险",
            "V2.5",
            "V2.6",
            "仅条件历史",
        ]
    ]
    sellers = [
        [
            "代码",
            "年度",
            "机构",
            "报告日",
            "供应商更新",
            "首见",
            "收入万元",
            "净利万元",
            "EPS元",
            "标题",
            "原件",
            "版本序",
            "同刻冲突",
        ]
    ]
    lines = [
        "|轮取|公司|覆盖|收盘|熊/基/牛 DCF|同行/历史|基档隐含EBIT率|终值占比|用途|",
        "|---:|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for entry in entries:
        c = entry["code"]
        population.append(
            [
                entry["rank"],
                entry["registered_rank"],
                c,
                entry["name"],
                entry["industry"],
                entry["group"],
                "/".join(entry["routes"]),
                route(entry),
                entry["risk"]["status"],
                entry["status"],
                int(entry["included"]),
                int(entry["conditional_only"]),
            ]
        )
        if not entry["included"]:
            continue
        i = read(base / "inputs" / (c + ".json"))
        r = read(base / "results" / (c + ".json"))
        x = i["facts"]
        for year, y in i["reports"].items():
            for org in y["records"]:
                for number, v in enumerate(org["versions"], 1):
                    t = v["raw"]
                    sellers.append(
                        [
                            c,
                            year,
                            org["org"],
                            t["report_date"],
                            t["create_time"],
                            v["first_seen_at"],
                            t["op_rt"],
                            t["np"],
                            t["eps"],
                            t["report_title"],
                            v["source"],
                            number,
                            org["conflict"],
                        ]
                    )
        counts[r["coverage"]] += 1
        hosts[r["host"]] += 1
        if c in m.get("updated", m["codes"]):
            fresh[r["host"]] += 1
        main = r["cases"]["基"]
        fcff += int("dcf" in main)
        roots += sum("check" in v["reverse"] for v in r["cases"].values())
        grids += sum(len(v["grid"]) for v in r["cases"].values())
        prices = "/".join(
            fmt(s.get("dcf", {}).get("value")) for s in r["cases"].values()
        )
        anchors = "/".join(
            fmt(r["relative"].get(k, {}).get("value")) for k in ("peer", "history")
        )
        lines.append(
            f"|{entry['rank']}|{entry['name']} {c}|{r['coverage']}|{x['price']}|{prices}|{anchors}|"
            f"{pct(main['reverse'].get('margin'))}|{pct(main.get('dcf', {}).get('terminal_weight'))}|{r['confidence']['tier']}|"
        )
        parts.append(company(i, r, entry))
        items[c] = dict(
            r,
            text=summary_line(i, r, entry),
            rank=entry["rank"],
            note_at=m["note_at"],
            evidence_at=m["evidence_at"],
            inputs=str(base.resolve() / "inputs" / (c + ".json")),
        )
        if "action_review" in i:
            items[c].update(
                version=m["version"],
                calculation_version=r["version"],
                action_review=i["action_review"],
            )
    total = len(items)
    partial = f"、部分字段{counts['部分字段']}" if counts["部分字段"] else ""
    summary = (
        f"V2.6｜{m['day']}冻结{m['total']}家，原轮取顺序；V2.5新增历史及桥齐备{total}家，排除仅条件历史{m['conditional_excluded']}家。"
        f"有预测{total - counts['无卖方']}家（多机构三字段{counts['多机构三字段']}、单机构三字段{counts['单机构三字段']}、仅EPS {counts['仅EPS']}{partial}），"
        f"无卖方对照{counts['无卖方']}家。基档条件DCF {fcff}家，反解正算{roots}格，折现敏感性{grids}格。不是推荐或目标价。"
    )
    if "action_counts" in m:
        summary += f" 期后行动增量：重算{len(m['updated'])}家，复用{len(m['reused_codes'])}家，未核事项不等于无行动。"
    published_at = now()
    report = [
        "# 前瞻估值研究 · " + m["version"],
        summary,
        "\n".join(lines),
        "同行与历史为并列锚。缺归母窗口或跨期亏损的公司仅列TTM条件。负数表示按假设企业价值不足以覆盖索取权，不是负股价预测。",
        f"冻结 {m['frozen_at']}；V2.5 {m['note_at']}；证据截至 {m['evidence_at']}；模型登记 {m['registered_at']}；隔离输出 {published_at}。"
        f"新增巨潮请求 {m['requests']}，未成功登记 {len(m['failures'])}；无行情或卖方新增请求。执行："
        + str(dict(fresh))
        + "。",
        *([edition_note(m)] if "action_counts" in m else []),
        METHOD,
        *parts,
    ]
    write_csv(base / "population.csv", population)
    write_csv(base / "seller.csv", sellers)
    (base / "report.md").write_text("\n\n".join(report) + "\n")
    receipt = dict(
        m,
        hosts=hosts,
        executed_hosts=fresh,
        counts=counts,
        dcf=fcff,
        closed=roots,
        grids=grids,
        text=summary,
        published_at=published_at,
        external_delivery=False,
    )
    atomic_json(base / "published.json", dict(receipt, items=items))
    return receipt
