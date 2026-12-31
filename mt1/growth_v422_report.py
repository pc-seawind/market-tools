"""只在协调端发布。"""

import csv
import json
from shutil import copyfile
from statistics import mean
from .growth_v422 import DATA, DOC, OLD, read, PARAM, worker, HEADERS

NOTES = {
    "寒武纪": (
        "万张等效卡",
        "芯片→双芯卡→八卡服务器仅改变包装；以[X8规格](证据.md)作物理换算，不认定当前篮子就是X8。下一代以同精度、同模型、同延时吞吐翻倍为测试条件；SDK算子覆盖、CNCL多卡效率、迁移成本影响云厂准入。国产替代只从封闭池转入新客或新区域，云商自研另挤出。",
        "年报查委外封装、发出商品转销、前五与回款。拿不到客户模型吞吐及验收，先研究软件迁移而非外推峰值。",
    ),
    "腾景科技": (
        "万件",
        "800G→1.6T，用八路100G→八路200G作等效设计，不让速率翻倍变成件数翻倍。光引擎样品不等于散件订单，硅光、CPO和FAU方案可能替掉离散件；独立件池仅取原精密光学两成，不能另加模块或OCS整机收入。",
        "年报查分品产销、转固和良率；先核客户BOM、认证和量产批次，若独立件减少应降单耗。",
    ),
    "小米集团": (
        "万辆",
        "SU7类基准→YU7类高配组合，不是按车型还原实际销量；两档以Q3混合净价为底，13%价差约等于25.35/22.48−1，仅作高配门槛（起售价与净收入不可直接比）。不把车型换购当新增车主。电池、智驾和折扣决定增量毛利。",
        "先跟月交付，再查年报汽车净价、创新分部毛利与应付；手机库存、IoT渠道及互联网变现不随车量同步放大。",
    ),
    "工业富联": (
        "万台代工当量",
        "GB200→GB300液冷机柜集成，沿用八卡等效系统。前五仅切四分之一；新机柜折旧系统单位，不加卡数。自制或供料改净结算会重置收入基数。",
        "年报核云客户机柜验收、保理和现金；先查合同总额法是否持续，再看份额。",
    ),
    "兆易创新": (
        "万套手机存储当量",
        "手机存储设计包→更高密度低功耗包；GD25UF仅作1.2V技术参照，不证明手机定点。容量年增10%已进TAM，不再加容量溢价；加价只考察规格认证。晶圆和封测约束交付，MCU不跟存储价。",
        "年报核设计导入、代工采购和存货减值；区分国产定点和周期提价。",
    ),
    "德明利": (
        "万块基准容量SSD",
        "PC SSD→更高容量及新主控方案（TW6501为国产控制器参考，不等于全线采用）；每机一盘，容量年增12%已折进基准块，价差只给主控性能；企业级不再计入。颗粒采购与渠道去库可反向。",
        "年报核主控认证、颗粒预付、半成品和转销，优先重建单位容量毛利。",
    ),
    "德福科技": (
        "万吨",
        "5/6μm锂电铜箔→4.5μm薄型高强箔；单位GWh耗箔由500吨试减至425吨，电子箔不并入。铜价固定，报价增减全作吨加工差，不用铜价上涨解缺口。",
        "年报核加工费、断带良率、HVLP认证与新增产线；19.5万吨为历史全厂，不是锂电可用量。优先查资本占用。",
    ),
    "联想集团": (
        "万台系统当量",
        "ISG传统部署→八卡等效液冷集群（SR780a V3参照）；项目转化取决于GPU配额和现场验收，ODM直采流失。余部按净额含抵销，服务附着不重复加。",
        "FY26/27 Q3核ISG贡献、存货和服务回款；优先查大项目交付而非机会池。",
    ),
}


def save(name, rows):
    with (DOC / (name + ".csv")).open("w", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writerow({key: HEADERS.get(key, key) for key in rows[0]})
        w.writerows(rows)


def dump(name, obj):
    (DOC / (name + ".json")).write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    )


def replay(xs):
    root = OLD.parent / "growth-v420"
    rows = (
        read(root / "逐笔.csv")
        + read(root / "r2/季度回放.csv")
        + read(root / "r2/港股回放.csv")
    )
    out = []
    for c, x in xs.items():
        for h in range(1, 9):
            batch = [
                a
                for a in rows
                if a["code"] == c
                and int(a["h"]) == h
                and a["last_clock"].replace("-", "") <= a["cut"].replace("-", "")
            ]
            m = dict(公司=x["name"], 期限=h, 样本=len(batch))
            for k in ["new", "season", "last", "model"]:
                if k == "model" and batch and "full" in batch[0]:
                    m[k] = (
                        mean(abs(float(r["full"]) - float(r["actual"])) for r in batch)
                        / 1e8
                    )
                    continue
                m[k] = (
                    mean(abs(float(r[k]) - float(r["actual"])) for r in batch) / 1e8
                    if batch
                    else None
                )
            out.append(m)
    save("同样本现金MAE", out)


def receipt(stage, results):
    root = DATA / stage
    return {
        **{
            k: [json.loads(p.read_text()) for p in sorted((root / k).glob("*.json"))]
            for k in ["runs", "hosts", "errors"]
        },
        "items": {
            c: {
                k: r[k]
                for k in ["host", "version", "computed_at", "received_at", "seconds"]
            }
            for c, r in results.items()
        },
    }


def industry(name, r):
    q = r["量"]
    if name == "寒武纪":
        return f"若全按X8配置，需{2 * q:.2f}万芯片、{q / 8:.2f}万台八卡服务器，三者不能相加。新品相对未折价的旧代基准的性能/价格 {r['性价比']:.2f} 倍。"
    if name == "腾景科技":
        return f"对应{q / 8:.1f}万端口，每端口元件{8 * r['均价'] * 1e4:.2f}元，非光模块ASP。"
    if name == "德福科技":
        return f"吨加工差相对基价变动{(r['均价'] - r['基价']) * 1e4:.1f}元；锂电单项超原全厂{max(0, q - 19.5):.2f}万吨。"
    if name == "小米集团":
        return f"汽车毛利代理{r['核心毛利']:.1f}亿、毛利率{r['核心毛利'] / r['核心']:.1%}，余部收入{r['余收']:.1f}亿。"
    return f"单位合格收入{r['均价']:.5g}万，核心毛利代理{r['核心毛利']:.1f}亿。"


def publish(xs, results, audits, cols, extra):
    DOC.mkdir(exist_ok=True)
    book = DOC / "代际422.xlsx"
    copyfile(DATA / "副本.xlsx", book)
    dump(
        "运行",
        dict(
            r1=receipt("r1", results),
            audit=receipt("audit", audits),
            mix=receipt("mix", extra),
        ),
    )
    dump(
        "情景",
        dict(
            参数=PARAM,
            路径=worker.CASES,
            反解={**worker.PATHS, "小众高配": (0.55, 1.15)},
        ),
    )
    replay(xs)
    yearly = []
    summary = []
    inverse = []
    checks = []
    tv = []
    mix = []
    parts = read(OLD / "分部.csv")
    for c, x in xs.items():
        name = x["name"]
        unit, note, next_step = NOTES[name]
        price = x["price"]
        z = results[c]
        cases = z["cases"]
        v = {k: a["value"] for k, a in cases.items()}
        base = v["关闭"]
        main = v["演进"]
        effect = {k: v[k] - base for k in ["代际", "市场", "竞争", "投入", "终值"]}
        summary.append(
            dict(
                公司=name,
                收盘=price,
                原值=base,
                **{k: v[k] for k in ["演进", "突破", "挤压", "延迟"]},
                覆盖=main / price,
                **effect,
                交互=main - base - sum(effect.values()),
            )
        )
        end = cases["演进"]["rows"][-1]
        lines = [
            f"# {name}｜{unit} · 价格万报表币 · 金额亿报表币",
            note,
            f"\n2035演进：余收{end['余收']:.2f}亿，核心毛利{end['核心毛利']:.2f}亿，集团锚差（含余部）{end['余部毛利调节']:+.2f}亿。"
            "锚差含集团与核心成本口径差，并非实际余部毛利。核心毛利＋集团锚差＋反解降本额＝收入−成本；降本已计入成本，不重复扣减。",
            f"\n12/29 {price:.2f}，V421 {base:.2f} → 演进 {main:.2f}（覆盖{main / price:.1%}）。价差贡献："
            + "、".join(f"{k}{d:+.2f}" for k, d in effect.items())
            + f"、交互{summary[-1]['交互']:+.2f}。各项为每股增减，不是概率。\n",
            "|路径|每股|对价差|资金峰值|八折增发亿股|募资后每股|终值PV|",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for k, a in {**cases, **z["inverse"]}.items():
            if not a:
                continue
            for r in a["rows"]:
                yearly.append(
                    dict(
                        公司=name,
                        路径=k,
                        单位=unit,
                        **r,
                        净增TAM=r["TAM"] - r["原TAM"],
                        净增SAM=r["SAM"] - r["原SAM"],
                        新市场可及=r["产品增量"] * r["单耗因子"] * x["access"]
                        - r["抵销"],
                        反解降本额=r["收入"] * a.get("delta", 0),
                    )
                )
            roic = x["return35"] + worker.CASES.get(k, {}).get(
                "B13", -0.01
            ) * worker.CASES.get(k, {}).get("B6", 1)
            profit = a["rows"][-1]["NOPAT"]
            tv.append(
                dict(
                    公司=name,
                    路径=k,
                    年=2036,
                    NOPAT=profit,
                    g=0.02,
                    ROIC=roic,
                    再投=profit * 0.02 / roic,
                    稳态现金=profit * (1 - 0.02 / roic),
                    终值PV=a["tv"],
                    每股=a["value"],
                    缺口=a["gap"],
                    增发=a["issue"],
                    募资后=a["diluted"],
                )
            )
            if k in ["关闭", "演进", "突破", "挤压", "延迟"]:
                lines.append(
                    f"|{k}|{a['value']:.2f}|{a['value'] - price:+.2f}|{a['gap']:.2f}|{a['issue']:.3f}|{a['diluted']:.2f}|{a['tv']:.2f}|"
                )
        lines += [
            "",
            "**翻转与证伪**："
            + (
                "、".join(
                    k + "跨线"
                    for k in ["关闭", "突破", "挤压", "延迟"]
                    if (v[k] >= price) != (main >= price)
                )
                or "其余三情景和原值均与演进同侧"
            )
            + "。"
            + next_step,
            "",
            "## 演进门槛",
        ]
        for r in cases["演进"]["rows"]:
            if r["年"] in [2030, 2035]:
                lines.append(
                    f"\n{r['年']}：采用{r['采用']:.1%}，准入{r['认证']:.1%}，良率因子{r['良率']:.2%}，需投{r['量产下限']:.2f}、验收{r['量']:.2f}（SAM内{r['实际份额']:.1%}）；旧/新量{r['旧量']:.2f}/{r['替代量']:.2f}，净价{r['旧价']:.5g}/{r['新价']:.5g}。"
                    + industry(name, r)
                    + f" 追加未收{r['延收']:.2f}亿。"
                )
        for r in cases["演进"]["rows"]:
            for p in parts:
                if (
                    p["name"] == name
                    and p["case"] == "正推"
                    and int(p["year"]) == r["年"]
                    and p["unit"] == "28=1"
                ):
                    mix.append(
                        dict(公司=name, 年=r["年"], 分部=p["part"], 收入=p["sales"])
                    )
        lines += [
            "",
            "## 反解｜每条均先截顶，率差按集团收入，非事实",
            "",
            "|路径|额外经营率差|30量/价/实际份额/经营率|35同口径|峰值缺口|回代|约束|",
            "|---|---:|---|---|---:|---:|---|",
        ]
        for k, a in z["inverse"].items():
            if not a:
                lines.append(f"|{k}|±200点内无解|||||区间外未判|")
                continue

            def show(r):
                return f"{r['量']:.2f}/{r['均价']:.5g}/{r['实际份额']:.1%}/{r['利润率']:.1%}"

            cuts = [str(r["年"]) for r in a["rows"] if r["超限"] > 1e-8]
            limit = min(0.03 * (r["成本"] / r["收入"] + a["delta"]) for r in a["rows"])
            verdict = "成本3%带外无解" if abs(a["delta"]) > limit else "带内"
            if any(r["成本"] < 0 for r in a["rows"]):
                verdict += "；需负成本"
            if cuts:
                verdict += "；" + cuts[0] + "起有截单"
            lines.append(
                f"|{k}|{a['delta']:+.2%}|{show(a['rows'][1])}|{show(a['rows'][6])}|{a['gap']:.2f}|{a['value']:.4f}|{verdict}|"
            )
            inverse.append(
                dict(
                    公司=name,
                    路径=k,
                    份额倍=a["s"],
                    净价倍=a["p"],
                    率差=a["delta"],
                    限幅=limit,
                    结论=verdict,
                    截单年="/".join(cuts),
                    资金峰值=a["gap"],
                    增发=a["issue"],
                    回代=a["value"],
                    误差=a["value"] - price,
                )
            )
        lines += [
            "",
            "带内也须另证客户愿付、供应、现金与融资；带外指固定该组量价且每年成本改善或恶化不超过3%时无法闭合。",
            "",
            f"[取数与边界](证据.md) · [行业](../growth-v421/行业.md) · [公司原始桥](../growth-v420/r2/{name}.md) · [年度](年度.csv) · [余部](余部.csv)",
        ]
        (DOC / (name + ".md")).write_text("\n".join(lines) + "\n")
        for label, r in audits[c]["values"].items():
            checks.append(
                dict(
                    公司=name,
                    测试=label,
                    每股=r["B40"],
                    终值PV=r["B41"],
                    资金峰值=r["B42"],
                    增发=r["B43"],
                    募资后=r["B44"],
                    **{k: r[col + "56"] for k, col in cols.items() if col + "56" in r},
                )
            )
    for n, rows in [
        ("年度", yearly),
        ("稳态", tv),
        ("对照", summary),
        ("反解", inverse),
        ("副本求值", checks),
        ("余部", mix),
    ]:
        save(n, rows)
