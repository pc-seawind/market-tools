"""以中文逐股展示主表，季度原始结果不改写。"""

from .growth_v420 import OUT, ROOT, facts, read, table, write


def build():
    inputs = []
    summary = []
    ids = table("growth-v420/公告.csv")
    rev = table("growth-v420/修订.csv")
    for c, (inv, ar, ap, pre, *rest) in facts.items():
        x = read(ROOT / f"growth-v420/eight/inputs/{c}.json")["facts"]
        results = read(ROOT / f"growth-v420/eight/results/{c}.json")["paths"]
        req = read(ROOT / f"growth-v420/orders/results/{c}.json")["rows"]
        name = x["name"]
        s = x["run"] / 4
        cost = s * x["cost_rate"]
        inputs.append(
            dict(
                code=c,
                **{
                    k: v
                    for k, v in x.items()
                    if k not in ("products", "hist", "tests", "balance", "code")
                },
                inv=inv,
                ar=ar,
                ap=ap,
                pre=pre,
            )
        )
        v = results["基准"]
        lines = [
            f"# {name} · {c}｜V4.20",
            f"[逐股证据、约束和下次核对](证据.md#{c[:5]}) · [全部输入](输入.csv) · [反解](反解.csv) · [来源](公告.csv)",
            "金额为亿"
            + ("美元" if c == "00992.HK" else "人民币元")
            + "，股价为上市地货币。模型为条件试验，非订单点估。",
            f"12/29 收盘 {x['price']:.2f}；平量每股 {v['value']:.2f}，压力 {results['压力']['value']:.2f}。若只靠稳态，经营率要从 {v['normal']:.2%} 到 {v['need']:.2%}，差 {(v['need'] - v['normal']) * 100:.2f} 个百分点。正算 {v['check']:.2f}。",
            f"9月底存货 {inv / 1e8:.2f}，应收 {ar / 1e8:.2f}，应付 {ap / 1e8:.2f}，预付 {pre / 1e8:.2f}。按第三季流量折天，库存 {inv / cost * 91.25:.1f}，应收 {ar / s * 91.25:.1f}，应付 {ap / cost * 91.25:.1f}；非平均余额。小米预付含其他应收，联想为贸易应收，小米含票据。",
        ]
        if rest:
            _, cf, cap = rest
            lines.append(
                f"前三季报表 CFO {cf / 1e8:.2f} 减购建 {cap / 1e8:.2f} = {(cf - cap) / 1e8:.2f}。"
            )
        lines.append(
            f"若要回到旧27年收入，售价不变，每季需确认 {x['sales'] / 4e8:.2f}，相当于26Q3的 {x['sales'] / x['run']:.3f} 倍；若只有90%能按期验收，订单面值至少 {x['sales'] / 3.6e8:.2f}。渠道库存、客户采购份额、认证或良率变化都会改变此门槛。"
        )
        lines.append(
            "## 经营到现金\n\n旧线按相同价格成本、另补库存。延收15天列只冲击该季一次。\n\n|期|基准收入|基准经营|基准现金|压力现金|旧线收入|旧线补货成本|旧线现金|旧线延收|\n|---|---:|---:|---:|---:|---:|---:|---:|---:|"
        )
        for a, b, r in zip(v["rows"], results["压力"]["rows"], req):
            lines[-1] += (
                "\n|"
                + a["q"]
                + "|"
                + "|".join(
                    f"{z / 1e8:.2f}"
                    for z in [
                        a["sales"],
                        a["op"],
                        a["free"],
                        b["free"],
                        r["sales"],
                        r["purchase"],
                        r["net"],
                        r["delay15"],
                    ]
                )
                + "|"
            )
        lines.append(
            "## 正算拆分\n\n|条件|显性现值|永续现值|每股|\n|---|---:|---:|---:|"
        )
        for k, r in results.items():
            lines[-1] += (
                f"\n|{k}|{r['explicit'] / 1e8:.2f}|{r['tv'] / 1e8:.2f}|{r['value']:.2f}|"
            )
        lines.append(
            f"权益净调整 {x['bridge'] / 1e8:.3f}，除 {x['shares'] / 1e8:.6f} 亿股，再除 {x['fx']:.9f}。"
        )
        lines.append("## 时点与修订")
        for a in ids:
            if a["code"] == c:
                lines.append(
                    f"- [{a['title']}]({a['url']}) 公告 {a['date']}，首见 {a['seen'] or '正文缺时钟'}；"
                    + (
                        f"{a['pre']}→{a['post']} 收盘变化 {float(a['move']):.2%}"
                        if a["move"]
                        else "窗口缺行情"
                    )
                )
        paired = [a for a in rev if a["code"] == c]
        if not paired:
            lines.append("无配对卖方修订；不是零修订。")
        for a in paired:
            lines.append(
                f"- {a['broker']} {a['year']} EPS：{a['first']}→{a['last']}，{a['eps0']}→{a['eps1']}；期间股价 {float(a['ret']):.2%}。"
            )
        (OUT / (name + ".md")).write_text("\n\n".join(lines) + "\n")
        for y in [27, 28]:
            for k, rows in [
                ("基准", v["rows"]),
                ("压力", results["压力"]["rows"]),
                ("旧线", req),
            ]:
                items = rows[1:5] if y == 27 else rows[5:]
                summary.append(
                    dict(
                        code=c,
                        year=y,
                        case=k,
                        sales=sum(r["sales"] for r in items),
                        op=sum(r["core" if k == "旧线" else "op"] for r in items),
                        net=sum(r["net" if k == "旧线" else "free"] for r in items),
                    )
                )
    write("输入", inputs)
    write("年度", summary)


if __name__ == "__main__":
    build()
