"""只汇总分片结果与既有 R1 快照。"""

from .growth_v420 import table
from .growth_v420_r2 import OUT

notes = {
    "603986.SH": "只将集团Q3/Q2收入倍数一次放在存储芯片，MCU等不变。不是存储销量观测；若上涨都来自报价，应回看平量而非沿用该倍数。[12/30方案](https://pdf.dfcfw.com/pdf/H2_AN202612291833313517_1.pdf)列26年36个新研发流片、27年力争至少40个；流片不是交货。年报查产品收入、采购价差及关联采购实际额。",
    "001309.SZ": "仅SSD承接集团Q3/Q2收入倍数一次；固定售价因此是等效量，不把涨价当实物销量。[12/29调研](https://data.eastmoney.com/notices/detail/001309/AN202612281833231654.html)中的合作还需验证导入，未另加订单。26Q3采购错向见原稿；本式默认应付随采购增长，若供应商收紧账期或备货继续超出销售，正差不能成立。年报先核采购付现、SSD成本及转销。",
    "688195.SH": "按27/28考核18/27亿恰好达成，H1结构不变；12/14调研支持仪器订单充足，不能证明整个产品组合。27按25价格约需3226台仪器并同时交付约2.66亿件精密元件。年报核验转固、实际产量和发出转销，若只有仪器增长则整组倍数不成立。",
    "301511.SZ": "仅电子、锂电箔按19.5万吨已建产能÷(研报4.6万吨×4)；假设满产满销，不提前加新项目。[11/10预计](https://pdf.dfcfw.com/pdf/H2_AN202611091831557965_1.pdf)中富奕通27年60亿铜采购及计息等关联额度不是确认订单。年报核吨加工费、HVLP良率和实际采购。权益桥后负值是融资缺口，不是负股价。",
    "601138.SH": "前五客户按25年占比62.01%拆出，假设这一组完全跟随[AI服务器行业28%–29%中点](https://www.trendforce.com/presscenter/news/20261223-13370.html)，其他不动；公司只增17.67%，并非认定前五全是AI客户。ASIC、GPU及交换机口径交叉不相加。[11/23交流、11/25披露的转述](https://finance.sina.com.cn/money/smjj/2026-11-27/doc-inkaefwi3182623.shtml)涉及采购备货、收付匹配，不提供可加合同。年报核验前五占比与收现；持续延收另见总表，不能混入本路径。",
    "688256.SH": "11–12月增量目录返回零条，不等于没有业务变化。12/16互动不能证明合同。累计考核135/405/1000亿逐年踩线才对应27/28单年270/595亿。若26偏离，需重算差额。年报核验前五集中、委外和发出转验收；没有绝对良率与封装配额。",
    "01810.HK": "Q3汽车227亿÷100975辆，11月超过5万辆按5万/月持续；仅汽车改量，AI及其余创新保留，成本按创新分部比例分摊。11/24业绩与11/25奖励不叠加股数。月交付不等于收现，年报核汽车毛利、折扣、手机应付和集团现金流。",
    "00992.HK": "FY26/27第二季ISG收入11344809千美元，半年19854887；仅ISG延续一次季环比，机会池不另加。以10.9102亿美元经营贡献反推等效成本，不当作披露毛利；其余含总部和抵销按净额留存。半年报CFO 19.90068亿减购建7.83511亿＝12.06557亿美元。下一份财年Q3核验ISG贡献、存货和回款。",
}


def report():
    def get(file):
        return table("growth-v420/r2/" + file + ".csv")

    data = get("对照")
    all_scores = get("期限") + get("港股期限")
    flat = table("growth-v420/季度.csv")
    summary = [
        "|公司|收盘|条件每股|比收盘|比平量|比旧线|27现金|28现金|",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for a in table("growth-v420/输入.csv"):
        c, name = a["code"], a["name"]
        b, o, s = [
            {k: float(v) for k, v in r.items() if v and k not in ("code", "case")}
            for r in data
            if r["code"] == c
        ]
        summary.append(
            f"|[{name}]({name}.md)|{b['price']:.2f}|{b['value']:.2f}|{b['value'] - b['price']:+.2f}|{b['vs_flat']:+.2f}|{b['vs_old']:+.2f}|{b['27现金'] / 1e8:.2f}|{b['28现金'] / 1e8:.2f}|"
        )
        z = [
            f"# {name}｜经营条件差额",
            notes[c],
            f"[原始产品与资金底稿](../{name}.md) · [驱动来源](../证据.md) · [公告和首见](目录.csv) · [可调页 {c} R2](经营桥R2.xlsx)",
            "金额为亿报表币，联想用美元；每股按上市币。条件不是订单预测。",
            "|自然年|平量现金|旧线收入/现金|条件收入/现金|现金比平量/旧线|重点采购贵3%后现金|",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for y in ["27", "28"]:
            f = sum(
                float(r["free"])
                for r in flat
                if r["code"] == c and r["case"] == "基准" and r["q"].startswith(y)
            )
            k = y + "现金"
            z.append(
                f"|{y}|{f / 1e8:.2f}|{o[y + '收入'] / 1e8:.2f}/{o[k] / 1e8:.2f}|{b[y + '收入'] / 1e8:.2f}/{b[k] / 1e8:.2f}|{(b[k] - f) / 1e8:+.2f}/{(b[k] - o[k]) / 1e8:+.2f}|{s[k] / 1e8:.2f}|"
            )
        den = float(a["shares"]) * float(a["fx"])
        z += [
            "",
            f"条件每股 {b['value']:.2f} 对收盘 {b['price']:.2f}，差 {b['value'] - b['price']:+.2f}。平量 {b['value'] - b['vs_flat']:.2f}，旧线 {o['value']:.2f}；比旧线显性现金折现贡献 {(b['explicit'] - o['explicit']) / den:+.2f}，终值贡献 {(b['tv'] - o['tv']) / den:+.2f}，汇率、股数和权益桥不变。重点采购涨3%后 {s['value']:.2f}。",
        ]
        group = [r for r in get("驱动") if r["code"] == c and r["exposed"] == "True"]
        scale = 1 + (b["need_sales"] - float(a["run"])) / (
            4 * sum(float(v["sales"]) for v in group)
        )
        z += [
            "",
            f"固定前八季，正常经营率 {float(a['normal']):.2%}，不追加资本的稳态年收入门槛 {b['need_sales'] / 1e8:.2f}，季均验收 {b['need_sales'] / 4e8:.2f}。其余不变，{'、'.join(v['part'] for v in group)}需达到26Q3的 {scale:.2f} 倍，对照条件27/28为 {float(group[0]['27']):.3f}/{float(group[0]['28']):.3f} 倍。固定28规模则需经营率 {b['need_margin']:.2%}。",
        ]
        if c == "01810.HK":
            z.append(f"折合汽车每季 {scale * 100975:,.0f} 辆。")
        if c == "301511.SZ":
            z.append(f"折合每年 {scale * 18.4:.2f} 万吨。")
        if c == "688256.SH":
            z.append(
                f"以25年收入/销量折算每年 {b['need_sales'] * 117436 / 6476855244.59 / 1e4:.2f} 万等效片，非芯片单价。"
            )
        if c == "688195.SH":
            z.append(
                f"按18亿对应仪器3226台等比例，需每年约 {3226 * b['need_sales'] / 18e8:.0f} 台并同步扩大其他品类。"
            )
        z.append(
            f"补足新增资本后年收入门槛 {b['funded'] / 1e8:.2f} 亿。"
            if "funded" in b
            else (
                "条件已覆盖报价，无须额外扩量。"
                if b["value"] >= b["price"]
                else "当前资本强度下每扩一年销售的净价值增量非正，单靠放量无正解。"
            )
        )
        g = [r for r in all_scores if r["code"] == c]
        if g:
            z += [
                "",
                "各期限共同样本：格内为 MAE（亿）/现金符号命中数/相对锚季变化方向命中数。",
                "|季|分母|新增|旧基准|季节|",
                "|---|---:|---:|---:|---:|",
            ]
            for h in range(1, 9):
                sub = [r for r in g if int(r["h"]) == h]
                z.append(
                    f"|{h}|{sub[0]['n']}|"
                    + "|".join(
                        f"{float(r['mae']) / 1e8:.2f}/{r['sign']}/{r['direction']}"
                        if r["mae"]
                        else "—"
                        for r in sub
                    )
                    + "|"
                )
        else:
            z += ["", "[存储季度同样本原表](../期限.csv)，不重复计算。"]
        (OUT / (name + ".md")).write_text("\n".join(z) + "\n")
    return "\n".join(summary)


if __name__ == "__main__":
    print(report())
