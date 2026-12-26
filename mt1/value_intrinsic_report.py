"""研究附页；金额原表元，计算表百万元，每股元。"""

from .value_intrinsic_data import B

METHOD = """**V2.3｜合并名义人民币，12/25 收盘条件现值，不是目标价**

仅合并表对应空白行按无列报金额处理。EBIT=营业利润+利息费−息收−其他收益−投资收益−公允变动−处置，保留减值及剩余财务费（含汇兑未细拆）。税率=所得税/税前，经营税代理不是实付税。核心WC=前六项之和−应付账+工程设备−应付票−合同负债−应付薪酬，票据视为贸易；不混入税费、现金、借款、性质混合的其他往来。FCFF=EBIT×(1−税率)+折摊−购建现金−新增使用权−ΔWC。租赁资本化：含使用权折摊及新增、债务含流动部分，不再扣租金或本金。半年为表内重构；9M折摊与新增使用权按半年×1.5、工程设备应付沿用六月，非实报9M FCFF；资产并购、工程预付和票据拆分不全。

经营沿用上表归母和收入路径。EBIT=归母/[(1−9M税率)(1−9M少数比例)]+收入×校正差；差取9M实际调整EBIT与同式还原值之差/收入。Q4购建沿用Q3单季，折摊及新增使用权各取半年一半；重啤WC季节性回到上年末，腾景在九月余额上按Q4收入/年化9M收入追加占用。后续ΔWC=收入增量×26年末WC率。Q4均布，86/92已过部分仅滚桥（扣同期税后利息，其他筹资/收购净额未识别，按无变动条件），余6/92在12/31折现；9M不再加回。

年化按9M×4/3。27–29折摊/新增使用权=半年×2×收入/年化9M收入；购建=折摊扣新增使用权+正收入增量×固定经营资产强度（九月资本五项/年化9M收入）；腾景另取不低于Q3购建年化×1、1/2、0，模拟扩产逐步退出，不是订单或承诺。30/31按50%/100%将29年增速过渡至g、净再投资/收入过渡至NOPAT率×g/ROIC，保持29年利润率，反推购建。稳态ROIC代理=年化9M NOPAT/(资本五项+正WC)，负WC不放大回报；旺季年化可能偏高。2031末TV=31年NOPAT×(1+g)×(1−g/ROIC)/(WACC−g)。各年末ACT/365；显性含短期；终值占比=折后TV/EV，可超过100%。

12/25中债10年1.5497%、30年1.9613%、AAA中票10年1.9553%；g取零增长和两条国债名义利率作压力点，非增长预测。Ke=10年国债+1月中国ERP 5.14%±国家风险溢价0.91个百分点（单位市场暴露，非实测β；本币国债含主权风险，低档剔除CRP）。Kd=max(AAA中票,9M利息费年化/期末债)；债权重=债/(债+价格×登记股数+账面少数)，WACC=Ke×权益权重+Kd×(1−税率)×债权重。非公司实际融资报价。

现金仅用现金等价物口径，差额全部排除，不等同法定受限明细。保留一个月现金经营成本=(9M收入−EBIT−折摊)/9；滚后余额不足列资金缺口，超出才加回。净债=前五项债+缺口−超额；一年内到期含流动租赁只扣一次。非经营资产按后三项账面，不含衍生套保。归母=EV−净债+非经营−账面少数。少数公允价值未知，另列用9M利润比例分配全部权益的替代值，非二次扣减；不加超额列为现金不可调拨压力。每股分母扣库存、按路径末股数无对价摊薄（对全部剩余权益一次性等效，未模拟分次配股融资）；登记列用原股数。无超额回报列仅将2032起增量ROIC设为WACC，TV=2032年NOPAT/WACC。"""


def table(header, rows):
    return "\n".join(
        "|" + "|".join(map(str, line)) + "|"
        for line in [header.split(), ["---"] * len(header.split()), *rows]
    )


def million(*values):
    return [f"{v / 1e6:.4f}" for v in values]


def row(name, r):
    return [
        name,
        *million(
            *(
                r[k]
                for k in (
                    "ebit",
                    "op_tax",
                    "nopat",
                    "da",
                    "capex",
                    "lease",
                    "delta_wc",
                    "fcff",
                )
            )
        ),
        f"{r['dps_cap']:.4f}" if "dps_cap" in r else "—",
    ]


def render(pack):
    a = pack["intrinsic_research"]
    lines = ["V2.3 取得时钟：" + "；".join(f"{k}={v}" for k, v in a["seen"].items())]
    if a["gaps"]:
        return lines + ["V2.3 不可计算：" + "；".join(a["gaps"])]
    beer = pack["code"] == B
    lines += [
        METHOD,
        "；".join(f"[{k}]({v})" for k, v in a["links"].items()),
        "12/25收盘和股数：V2.1 r2/raw/daily_basic，total_share 万股×10000。经营：V2.2 sample.json。以下合并原表人民币元（股数及每股另标）：",
        *[
            a["labels"][k]
            + "："
            + "/".join(f"{x:.2f}" if k != "dps" else str(x) for x in v)
            for k, v in a["raw"].items()
        ],
        "下表百万元，每股元。年初/六月/九月核心WC："
        + "/".join(
            million(a["half"]["start_wc"], a["half"]["end_wc"], a["nine"]["end_wc"])
        ),
        "派息上限=max(0,min(归母,(FCFF−年化9M税后利息)×归母占比))/当期有效股数；假定债务滚续，不等于母公司法定可分利润。",
    ]
    if beer:
        sub = a["subsidiary_h1"]
        lines.append(
            f"中报p132：{sub['name']}少数持股{sub['minority_stake']:.2%}，半年归少数损益{sub['minority_profit']:,.2f}元，向少数宣派{sub['minority_declared']:,.2f}元。"
            f"p46、156：该子公司向母公司分红{sub['dividend_to_parent']:,.2f}元，与母公司投资收益现金流入相符。"
            "比例限该子公司，不是集团分配系数；内部上划合并抵销，不另加。集团9M归母损益比例仅估现金份额，未来上划时间、限制和母公司可分配额未知。"
        )
        lines.append(
            "股权稳态：按新增权益不赚超额回报，增量ROE固定取中档Ke=6.6897%（条件而非实测，改变Ke只改变折现）。"
            "32年EPS、计划DPS、可归母现金分别取31年对应值×(1+g)。盈利上限=EPS×(1−g/增量ROE)，现金上限沿用归母现金代理，不重复扣留存。"
            "维持计划需ROE=g/(1−计划DPS/EPS)，无留存且正增长无有限解；零增长不要求留存。增量ROE不足时从32年下调派息，之后按g增长。"
        )
        lines.append(
            "6月派息已在九月现金内；12月已派单扣。DDM独立不相加：2027起按1.20:1.30拆至6/18与12/18，年度DPS=min(2.50×(1+g)^(年−2027),同期上限)，同期全年能力代理而非董事会承诺。32年起首年取计划DPS、权益盈利上限和现金上限三者最小，两笔首年现值×(1+Ke)/(Ke−g)。账面少数可能严重低估子公司权益，参看利润分配列及DDM。"
        )
    else:
        lines.append(
            "工程设备应付年初=13989641.68+22265242.76，六月=30639725.41+15252113.62。5月已派不再计入；转增非融资。拟注销101700股已回购，登记股数不提前改写；熊档每年2%为V2.2无对价压力而非已发行，真实未来对价未知。购建与营运占用可压低派息至零。"
        )
    for name, c in a["cases"].items():
        base = c["scenarios"][1]
        b = base["bridge"]
        ref = pack["growth_research"]["cases"][name]["grid"][6]["pv"]
        old = pack.get("post_freeze", pack["relative_frozen"])["relative"]
        anchor = f"{old['mid']['value']:.2f}" if old else "—"
        lines += [
            f"**{name}** V2.1正常化中档 {anchor}；V2.2中倍数12%不派息退出 {ref:.2f}；V2.3中格 {base['grid'][1]['per_share']:.2f}。前两者按归母倍数，后者扣再投资并单列少数，折现率亦不同。",
            f"债权重 {c['wd']:.5%}，Kd {c['kd']:.5%}，ROIC {base['roic']:.5%}，强度 {base['intensity']:.5f}，WC率 {base['wc_rate']:.5%}，校正差 {base['spread']:.5%}。",
            "现金等价物/排除/已过净流/已派扣减/滚后/保留/超额/缺口/债/净债/非经营/少数："
            + "/".join(
                million(
                    *(
                        b[k]
                        for k in (
                            "cash",
                            "excluded",
                            "elapsed",
                            "paid",
                            "balance",
                            "reserve",
                            "surplus",
                            "funding",
                            "debt",
                            "net_debt",
                            "nonop",
                            "nci",
                        )
                    )
                )
            ),
            f"登记/扣库存/末股数：{b['shares']:.0f}/{b['outstanding']:.0f}/{b['end_shares']:.2f}；6天FCFF {base['stub'] / 1e6:.5f}。",
        ]
        flows = [
            row("H1", a["half"]),
            row("9M估", a["nine"]),
            row("Q4整季", base["q4"]),
        ]
        flows += [row(r["year"], r) for r in base["rows"][:3]]
        grid = []
        for f in c["scenarios"]:
            flows.extend(row(f"{r['year']} g{f['g']:.4%}", r) for r in f["rows"][3:])
            for v in f["grid"]:
                d = v.get("ddm")
                grid.append(
                    [
                        f"{f['g']:.4%}",
                        f"{v['ke']:.4%}",
                        f"{v['wacc']:.5%}",
                        *million(
                            *(v[k] for k in ("explicit", "tv", "tv_pv", "ev", "equity"))
                        ),
                        f"{v['terminal_weight']:.2%}"
                        if v["terminal_weight"] is not None
                        else "—",
                        *[
                            f"{v[k]:.3f}"
                            for k in (
                                "registered",
                                "per_share",
                                "profit_split",
                                "no_surplus",
                                "no_moat",
                            )
                        ],
                        f"{d['pv']:.3f}" if d else "—",
                    ]
                )
        lines += [
            table("期 EBIT 税 NOPAT 折摊 购建 使用权 ΔWC FCFF 派息上限", flows),
            table(
                "g Ke WACC 显性PV TV TV现值 EV 归母 TV占比 登记 每股 按利润分 不加超额 无超额回报 DDM",
                grid,
            ),
        ]
        if beer:
            lines.append(
                table(
                    "g 中Ke下27至31年DPS 32年EPS 计划DPS 所需ROE 盈利上限 现金上限 ROE约束 32年DPS 终值现值",
                    [
                        [
                            f"{f['g']:.4%}",
                            "/".join(f"{r['dps']:.4f}" for r in d["annual"]),
                            f"{d['next_eps']:.4f}",
                            f"{d['planned']:.4f}",
                            f"{d['required_roe']:.3%}"
                            if d["required_roe"] is not None
                            else "无有限解",
                            f"{d['earning_cap']:.4f}",
                            f"{d['cash_cap']:.4f}",
                            "是" if d["roe_binding"] else "否",
                            f"{d['next_dps']:.4f}",
                            f"{d['terminal_pv']:.4f}",
                        ]
                        for f in c["scenarios"]
                        for d in [f["grid"][1]["ddm"]]
                    ],
                )
            )
    return lines
