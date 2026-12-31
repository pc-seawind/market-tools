"""只读已发布表。个股页的单位和项目情景从同一组登记参数取值。"""

from .growth_v423_sources import DOC, table, read
from .growth_v423_book import PROJECT

CASES = {
    "寒武纪": (
        "芯片、板卡与软件栈",
        "[NeuWare平台简介](https://www.cambricon.com/index.php?a=lists&c=index&catid=71&m=content)和[开发者课程第五章](https://developer.cambricon.com/index/curriculum/details/id/28/classid/.html)证明训练、推理和PyTorch移植可用，不证明客户必须续费。兼容性也可能降低迁出成本。25年增收但毛利率下行，不能把迁移壁垒当净提价。",
        "独立运维合同需列授权范围、卡年数、续费、服务人力和收款；捆绑卡价、免费SDK及内部适配不计。挽回量只在原验收上限内恢复架构流失；不再单列一笔续购收入。按期的净72万卡年约为35年当年交付的23%，不是观测渗透率，装机存量需另核。",
        "下一份年报查前五、发出商品转销、委外封装、存货及软件单列；若累计考核未踩线，270/595亿不再是27/28自然年度差额。",
    ),
    "腾景科技": (
        "精密件与系统集成",
        "[26半年报p20](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531148.PDF#page=20)的二维准直器阵列有客户订单、小批量推进；[p27](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531148.PDF#page=27)连接器是可靠性验证，[p28项目10](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531148.PDF#page=28)高速光引擎是设计开发。不能把前两者升级为整机验收。",
        "只计整机外部验收，不叠加内供元件；订单需核BOM替换、封装良率、质保、应收和验收批次。试价800元/只、净72万只不是披露。规模扩大时卖管费率改善，但若应付增加是拖款而非采购优势，关闭供应项。",
        "下一份年报核量产批次、分品收入和转固；原27年18亿条件还需约3226台仪器及2.66亿件精密元件，只有引擎样品不足以支持。",
    ),
    "小米集团": (
        "汽车与跨设备平台",
        "[25年报PDF p15，IoT段](https://ir.mi.com/system/files-encrypted/nasdaq_kms/assets/2026/04/28/5-29-08/Xiaomi%202025%20AR_EN.pdf#page=15)截至年末接入10.792亿台，至少五设备用户2270万，不含手机、平板、笔电。多设备不等于车主，既有互联网收入不等于汽车带来的增量。",
        "净360万付费户年相当于上述多设备用户的15.9%，并非两个群体已有交集。用分城开通前后车主与非车主同设备组核续费、折扣、净ARPU及售后；渠道内迁移扣掉，跨设备拉动硬件留存只进原线。旧线互联网年增5%不重算。",
        "下一次月交付核5万辆速度；财报查车价、质保、创新毛利及新增付费续订。若折扣挤压套餐净额或应付回落，不能按用户数推现金。",
    ),
    "工业富联": (
        "代工合同与液冷服务",
        "[R2客户口径](../growth-v420/r2/工业富联.md)前五占62.01%，并非全部AI订单。GB系列液冷组件已经在机柜组合中；客户指定供料和大客户议价都可能压低净额。",
        "限独立外部维保年约，剔除随柜质保、集团内服务和原有售后。需要分开备件、驻场、故障赔偿和年度续费。只认完工验收和外部净收款，不再抬高整柜份额。",
        "下一份年报核云客户验收、保理及前五回款。15天额外账期和扩产溢价单独消融，若不能持续缩短就不能把消融值加入基准。",
    ),
    "兆易创新": (
        "芯片设计与独立IP",
        "[12/30方案](https://pdf.dfcfw.com/pdf/H2_AN202612291833313517_1.pdf)26年新研发流片36个、27年力争至少40个，均不等于第三方授权。设计导入、低功耗和毛利改善可能只是涨价周期。",
        "只试外部被许可方按终端计费的独立版税，剔除自用、原有服务、手机容量提升和随芯片销售金额；须核授权期限、最低量、确认与封测支出。",
        "下一份年报按容量核出货、晶圆及封测单价；若流片未转付费授权或长期量产，关闭IP线。",
    ),
    "德明利": (
        "模组与主控",
        "[12/29调研](https://data.eastmoney.com/notices/detail/001309/AN202612281833231654.html)合作需验证；[TW6501产品段](https://www.twsc.com.cn/companyNews/20250828/1145730299422834688.html)是自有方案，不等于向第三方出售控制器。",
        "只认外售主控，内供、既有SSD降本与容量升级不得再算，扣蚕食原模组的毛利。供应商缩账期、颗粒涨价及存货减值可吃掉全部节省。",
        "下一份年报核主控外销数量、采购付现、半成品转销与预付，不能把Q3/Q2营收倍率当作出货实绩。",
    ),
    "德福科技": (
        "铜箔加工",
        "[25年报p10](https://pdf.dfcfw.com/pdf/H2_AN202604241821556579_1.pdf#page=10)薄型锂电箔有批量交付，不等于独立高频客户验收；[关联额度](https://pdf.dfcfw.com/pdf/H2_AN202611091831557965_1.pdf)60亿采购也不是收入。",
        "限电子箔余部之外的新客户，铜价不变，扣替代和内部采购，需分离吨加工差、报废和新线转固。负权益桥下增发可能让负数缩小，不是经营获益。",
        "下一份年报核HVLP认证、良率、应收票据及可用产能。19.5万吨为全厂，不是可额外调用的电子箔产能。",
    ),
    "联想集团": (
        "整机与托管",
        "[R2半年报取数](../growth-v420/r2/联想集团.md)第二财季ISG收入11,344,809千美元，不能将经营贡献视作毛利；[Neptune配置](https://www.lenovo.com/us/en/servers-storage/neptune/)仅证实硬件可用。",
        "托管限第三方异构集群节点年，剔除SSG原约、ISG随附服务与内部抵销；不能再计一次硬件。按美元测驻场、备件与服务赔偿，高负债率缩短缓释期。",
        "FY26/27三季度核ISG贡献、SSG新签及递延、存货和回款；若只有机会池，不能当合同和新增毛利。",
    ),
}


def write():
    hist = table(DOC / "历史逐笔.csv")
    annual = table(DOC / "路径.csv")
    terms = table(DOC / "稳态.csv")
    inv = table(DOC / "毛利反求.csv")
    proxy = table(DOC / "优势代理.csv")
    xs = read(DOC.parent / "growth-v421/输入.json")
    for name, (title, fact, gate, next_report) in CASES.items():
        p = next(r for r in proxy if r["name"] == name)
        c = p["code"]
        x = xs[c]
        z = {k: float(v) for k, v in p.items() if k not in ("name", "code")}
        term = {r["情景"]: r for r in terms if r["公司"] == name}

        def v(state, key="原股本每股"):
            return float(term[state][key])

        def delta(state):
            return v(state) - v("422")

        def series(state):
            return [r for r in annual if r["公司"] == name and r["情景"] == state]

        project, unit, q, price, gm, rd, build, wc, lost = PROJECT[name]
        a, b = [r for r in inv if r["公司"] == name]
        currency = "美元" if c == "00992.HK" else "人民币"
        money = "港元" if c.endswith("HK") else "元"
        line = [
            f"# {name}｜{title}",
            f"冻结 {x['price']:.2f} {money}；422 {v('422'):.3f} → 暂时缓释 {v('优势'):.3f} → 条件按期 {v('按期'):.3f}。三条路径及增发后均未覆盖，判断未翻转。独立变现证据未闭合，基准不确认新项目。金额亿{currency}，股数亿，价格为上市币。",
            fact,
            gate,
            "## 历史与竞争反证",
            "同股422P实际替换差/起点收入；正数表示预测少计阶段现金。公司年相互重叠，不作独立显著性判断。",
            "|期限|可比|正差|均差|优势P相对422P现金MAE变化（亿）|",
            "|---|---:|---:|---:|---:|",
        ]
        for h in ("1", "3", "5"):

            def vals(m):
                return [
                    r
                    for r in hist
                    if r["code"] == c and r["model"] == m and r["h"] == h
                ]

            def mae(m):
                return sum(
                    abs(float(i["p_cash"]) - float(i["a_cash"])) for i in vals(m)
                ) / len(vals(m))

            dif = [float(i["pv"]) for i in vals("422P")]
            line.append(
                f"|{h}|{len(dif)}|{sum(i > 0 for i in dif)}|{sum(dif) / len(dif):+.2%}|{mae('优势P') - mae('422P'):+.3f}|"
                if dif
                else f"|{h}|0|—|—|—|"
            )
        line += [
            "",
            f"两年毛利率 {z['prev_gm']:.2%}→{z['gm']:.2%}，研发率 {z['rd']:.2%}，卖管率 {z['prev_fee']:.2%}→{z['fee']:.2%}，资本周转 {z['prev_s'] / z['prev_cap']:.2f}→{z['s'] / z['cap']:.2f}，应付/收入 {z['prev_ap']:.2%}→{z['ap']:.2%}，负债率 {z['lev']:.2%}。两期可见钟 {p['prev_at']} / {p['at']}。技术、留存、规模、供应触发依次 {p['tech']}/{p['sticky']}/{p['scale']}/{p['supply']}，第{p['duration']}年归零。并非合同优势或持久性实测。",
            f"单开每股变化：保价 {delta('仅技术'):+.4f}，留存 {delta('仅留存'):+.4f}，节费和良损 {delta('仅规模'):+.4f}，供应 {delta('仅供应'):+.4f}；缓释改为2年/7年归零 {delta('短持续'):+.4f}/{delta('长持续'):+.4f}。全部通道试至100%再衰减也只有 {v('全缓释'):.3f}。单独去原15天延收 {delta('仅去延收'):+.3f}，去扩产溢价 {delta('仅去扩产溢价'):+.3f}。用到的只是敏感度；公司数据不足以归因为系统过扣。",
            f"## {project}｜条件试算，未证独立订单",
            f"名义 {q:g}{unit} × {price:g}万{currency}；去内部10%、剩余存量20%，满额净 {v('按期', '35净付费量'):.3f}{unit}，外收 {v('按期', '35外收'):.3f}。蚕食率 {lost:.0%}，年研发 {q * price * rd:.3f}，建设 {q * price * build:.3f}，占款 {wc:.0%}，获客6%，失败退出 {q * price * 0.05:.3f}。试毛利率 {gm:.1%}，项目自偿须 {float(a['m']):.2%}；解释冻结价须 {float(b['m']):.1%}，即在35年现设毛利上再加 {float(b['额外所需毛利']):.2f} 亿且前期同比例改变。超过100%，该量价无解。",
            "|联合状态|项目累计现金首次非负|集团原股本每股|相对仅优势|项目独算差|交互|新增资金|增发亿股|增发后|稳态现金|终值PV|",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for st, solo in [("按期", "项目"), ("延期", "延迟独立"), ("退出", "失败独立")]:
            diff = v(st) - v("优势")
            line.append(
                f"|{st}|{term[st]['回本'] or '至35未回本'}|{v(st):.3f}|{diff:+.3f}|{delta(solo):+.3f}|{(0.0 if abs(diff - delta(solo)) < 1e-10 else diff - delta(solo)):+.3f}|{v(st, '新增融资'):.3f}|{v(st, '增发亿股'):.4f}|{v(st, '新增融资后每股'):.3f}|{v(st, '稳态现金'):.3f}|{v(st, '终值PV'):.3f}|"
            )
        line += [
            "",
            f"同一权益桥 {x['bridge']:.4f}，八季PV {x['explicit']:.4f}，股数 {x['shares']:.6f}，汇率 {x['fx']:.8f}，税 {x['tax']:.3%}，长端10%/2%。延期若不联动削弱优势，每股 {v('不共振延期'):.3f}。退出相对按期损失 {v('按期') - v('退出'):.3f}，不把它当作期望损失。",
            "|年|按期收入|增长|经营|净投|现金|增量回报−WACC|项目现金：按期 / 延期 / 退出|",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for r, d, f in zip(series("按期"), series("延期"), series("退出"), strict=True):
            spread = r["增量超额"]
            sr = "—" if spread == "—" else f"{float(spread):.2%}"
            cash = " / ".join(f"{float(t['项目现金']):+.3f}" for t in (r, d, f))
            line.append(
                f"|{r['年']}|{float(r['合并收入']):.2f}|{float(r['合并增长']):.2%}|{float(r['合并经营']):.2f}|{float(r['合并净投']):.2f}|{float(r['合并现金']):.2f}|{sr}|{cash}|"
            )
        line += [
            "",
            "**下一次证伪**：" + next_report,
            f"[总表](README.md) · [原值与时钟](版本原值.csv) · [422原线](../growth-v422/{name}.md) · [R2原件与分部](../growth-v420/r2/{name}.md) · [年度全部路径](路径.csv) · [公式副本](可调423.xlsx)",
        ]
        (DOC / (name + ".md")).write_text(
            "\n".join(
                ("\n" + s + "\n") if not s.startswith("|") else s for s in line if s
            )
            .strip()
            .replace("\n\n\n", "\n\n")
            + "\n"
        )


if __name__ == "__main__":
    write()
