import csv
import json
from .growth_v421_book import book

UNITS = [
    "万张等效卡",
    "万件",
    "万辆",
    "万块基准容量SSD",
    "万套手机存储当量",
    "万台代工当量",
    "万吨",
    "万台系统当量",
]


def publish(xs, results):
    from pathlib import Path

    root = Path("docs/growth-v421")
    area = Path.home() / "work/data/market-tools/growth-v421/terminal36"

    def save(name, rows):
        with (root / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    def dump(file, obj):
        (root / file).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")

    def receipts(k):
        return [json.loads(p.read_text()) for p in sorted((area / k).glob("*.json"))]

    dump(
        "运行.json",
        dict(
            hosts=receipts("hosts"),
            runs=receipts("runs"),
            items={
                c: {
                    k: v[k]
                    for k in (
                        "computed_at",
                        "received_at",
                        "version",
                        "host",
                        "seconds",
                    )
                }
                for c, v in results.items()
            },
        ),
    )
    dump("输入.json", xs)
    yearly = []
    parts = []
    summary = []
    market = []
    answers = []
    for (c, x), unit in zip(xs.items(), UNITS, strict=True):
        name = x["name"]
        z = results[c]
        paths = z["cases"]

        def detail(label, v):
            for r in v["rows"]:
                yearly.append(
                    dict(
                        name=name,
                        case=label,
                        **{k: a for k, a in r.items() if k != "parts"},
                    )
                )
                parts.append(
                    dict(
                        name=name,
                        case=label,
                        year=r["year"],
                        unit=unit,
                        part=x["part"] + "核心",
                        qty=r["qty"],
                        price=r["price"],
                        sales=r["main"],
                    )
                )
                for a in r["parts"]:
                    parts.append(
                        dict(name=name, case=label, year=r["year"], unit="28=1", **a)
                    )

        for label in ("正推", "突破", "竞争", "成本", "延收"):
            detail(label, paths[label])
        v = paths["正推"]
        p = {k: w["value"] for k, w in paths.items()}
        summary.append(
            dict(
                name=name,
                price=x["price"],
                **p,
                tv=v["tv"],
                tvEV=v["tvEV"],
                gap=v["gap"],
                build=v["build"],
            )
        )
        start, d, *_ = x["market"]
        total = d * x["usage"]
        sam = total * x["access"]
        m = [
            dict(
                name=name,
                year=start,
                unit=unit,
                demand=d,
                content=x["usage"],
                total=total,
                sam=sam,
                tamMoney=total * x["asp"],
                samMoney=sam * x["asp"],
                qty=None,
                share=None,
            )
        ]
        for a in (v["rows"][1], v["rows"][-1]):
            m.append({k: a[k] if k in a else b for k, b in m[0].items()})
        market += m
        text = [
            f"# {name}｜{x['part']} · {unit}",
            f"[公司原始约束](../growth-v420/证据.md#{c[:5]}) · [八季与证伪](../growth-v420/r2/{name}.md) · [行业口径与竞争](行业.md#{c[:5]})",
            f"28年化 {x['base']:.2f}，抽取该部 {x['slice']:.0%} 即 {x['q']:.3f} × {x['asp']:.7f}，余额另列。每股 {p['正推']:.2f} 对 12/29 {x['price']:.2f}。前八季PV {x['explicit']:.3f}，权益桥 {x['bridge']:.3f}，亿股 {x['shares']:.8f}，FX {x['fx']:.10f}。",
            "|年|下游×含量|总量/可参与|总额/可参与|交付/可参与份额|",
            "|---|---|---|---|---|",
        ]
        for r in m:
            item = "—" if r["qty"] is None else f"{r['qty']:.3f}/{r['share']:.2%}"
            text.append(
                f"|{r['year']}|{r['demand']:.0f}×{r['content']:.3f}|{r['total']:.1f}/{r['sam']:.1f}|{r['tamMoney']:.2f}/{r['samMoney']:.2f}|{item}|"
            )
        text += [
            "",
            "|年|订单门槛/交付上限|交付×单价|集团收入|经营率|NOPAT|净投入|FCFF|",
            "|---|---|---|---|---|---|---|---|",
        ]
        for a in v["rows"]:
            text.append(
                f"|{a['year']}|{a['orders']:.2f}/{a['cap']:.2f}|{a['qty']:.3f}×{a['price']:.7f}|{a['sales']:.2f}|{a['margin']:.2%}|{a['nopat']:.2f}|{a['net']:.2f}|{a['free']:.2f}|"
            )
        text += [
            "",
            f"每股顺序归因：R2 {p['平']:.3f} → 量价 {p['量'] - p['平']:+.3f} → 率 {p['率'] - p['量']:+.3f} → 再投资 {p['投入'] - p['率']:+.3f} → 终值 {p['正推'] - p['投入']:+.3f}。TV现值 {v['tv']:.2f}，占EV {v['tvEV']:.1%}，终端增量回报 {v['r']:.1%}。扩张 {v['build']:.2f}，累计峰缺 {v['gap']:.2f}，若全补需增发 {a['issue']:.3f} 亿股。",
            f"竞争 {p['竞争']:.2f}，突破 {p['突破']:.2f}，成本+3% {p['成本']:.2f}，延收15日 {p['延收']:.2f}。",
            "",
        ]
        if not z["inverse"]:
            text.append("非负量无解：逐段峰值切换点及末段均无法达到冻结价。")
            answers.append([name, "无解"] + [""] * 10)
        for i, w in enumerate(z["inverse"], 1):
            detail("反解" + str(i), w)
            a = w["rows"][1]
            bad = (
                "；".join(
                    f"{r['year']}超{key}{r['qty'] - r[col]:.2f}"
                    for r in w["rows"]
                    for key, col in (("市场", "sam"), ("交付", "cap"))
                    if r["qty"] - r[col] > 1e-7
                )
                or "未越量界，仍需客户与资金"
            )
            text.append(
                f"反解{i}：2030 交付 {a['qty']:.4f}，SAM份额 {a['share']:.2%}，集团收入 {a['sales']:.2f}，EBIT {a['op']:.2f}，NOPAT {a['nopat']:.2f}。到35扩张 {w['build']:.2f}，峰缺 {w['gap']:.2f}，回代 {w['value']:.6f}。{bad}。"
            )
            answers.append(
                [
                    name,
                    w["kind"],
                    a["qty"],
                    a["share"],
                    a["sales"],
                    a["op"],
                    a["nopat"],
                    w["build"],
                    w["gap"],
                    w["value"],
                    bad,
                    w["upper"],
                ]
            )
        (root / (name + ".md")).write_text("\n".join(text) + "\n")
    save(
        "反解",
        [
            dict(
                zip(
                    "公司 解 量 份额 收入 EBIT NOPAT 扩张 峰缺 回代 限制 区间上界".split(),
                    a,
                    strict=True,
                )
            )
            for a in answers
        ],
    )
    for k, r in [
        ("年度", yearly),
        ("分部", parts),
        ("对照", summary),
        ("市场", market),
    ]:
        save(k, r)
    if not (root / "长期421.xlsx").exists():
        book(root / "长期421.xlsx", xs)
