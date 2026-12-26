"""V2.9 只读联合视图。底稿、条件切片、可比结果分开投影，不登记新观察。"""

from pathlib import Path

from .data import atomic_json
from .research_work import read
from .value_joint import counts
from .value_joint_rank import compare, key
from .value_joint_report import describe, placement, split_uncovered
from .value_note_source import now
from .value_outlook_report import fmt, mm, pct, write_csv
from .value_recheck import REGISTRY


def compare_sets(pop, old, formal, queue, results):
    new = {r["code"] for r in pop if r["rankable"] and not old[r["code"]]["rankable"]}
    if not new:
        return {}
    sets = {
        "450": pop,
        "扩展研究": [r for r in pop if r["included"]],
        "扩展基档": [r for r in pop if "tests" in results.get(r["code"], {})],
        "可比": [r for r in pop if r["rankable"]],
    }
    previous = [
        v["code"] for v in sorted(old.values(), key=lambda r: r["queue_position"])
    ]
    comparisons = {}
    for label, rows in sets.items():
        # compare 的 rank 输入是原轮转；绝不能用 R2 的量值名次破同分。
        entries = [dict(r, rank=r["rotation_position"]) for r in rows]
        args = (entries, formal["order"])
        result = compare(*args, queue, formal["budget"])
        prior = compare(*args, previous, formal["budget"])["control"]["r2"]
        # V2.8 的无量值公司没有前名次；仅在两版均可比的代码上比较量值名次。
        common = [r for r in entries if r["rankable"] and old[r["code"]]["rankable"]]
        common_ranks = {}
        for which in (old, {r["code"]: r for r in common}):
            scores = sorted((which[r["code"]]["score"] for r in common), reverse=True)
            for r in common:
                c = r["code"]
                common_ranks.setdefault(c, []).append(
                    scores.index(which[c]["score"]) + 1
                )
        for v in prior["rows"]:
            before, after = common_ranks.get(v["code"], (None, None))
            v.update(
                prior_rank=before,
                common_rank=after,
                delta=None if before is None else before - after,
            )
        prior["distinct_pairs"] = sum(
            1
            for i, x in enumerate(common)
            for y in common[:i]
            if x["score"] != y["score"]
            and old[x["code"]]["score"] != old[y["code"]]["score"]
        )
        prior["inversions"] = sum(
            1
            for i, x in enumerate(common)
            for y in common[:i]
            if (
                x["score"] > y["score"]
                and old[x["code"]]["score"] < old[y["code"]]["score"]
            )
            or (
                x["score"] < y["score"]
                and old[x["code"]]["score"] > old[y["code"]]["score"]
            )
        )
        result["control"]["v28r2"] = prior
        comparisons[label] = result
    positions = {r["code"]: r for r in comparisons["450"]["control"]["formal"]["rows"]}
    for r in pop:
        pos = positions[r["code"]]
        r.update(rank=pos["tied"], queue_position=pos["position"])
    return comparisons


def groups(pop, results):
    def summary(rows):
        selected = [results[r["code"]] for r in rows if r["included"]]
        tests = [a["tests"] for a in selected if "tests" in a]
        pressure = {}
        for label in ("基档", "原经营", "单压", "联合", "专项", "专项联合", "全压下沿"):
            pressure[label] = dict(
                valid=sum(t[label]["value"] is not None for t in tests),
                covered=sum(t[label]["covers"] is True for t in tests),
            )
        return dict(
            counts(rows),
            study=len(selected),
            base=len(tests),
            rankable=sum(r["rankable"] for r in rows),
            pressure=pressure,
        )

    return {
        "450": summary(pop),
        "431": summary([r for r in pop if r["group"] == "new"]),
    }


def cite(doc):
    return f"[{doc['title']}]({doc['source']})｜公告 {doc['ann_date']}，本地首见 {doc['first_seen_at']}"


def report_one(dest, r, note, ck, reg, history):
    code = r["code"]
    name = code + ".json"
    fp = note["proof"]
    cap = ck["shares"]
    lines = [
        f"## {r['name']} {code}｜{ck['stage']}｜{r['industry']}",
        placement(r),
        cite(note["document"]),
        f"合并 2025-12-31 → 2026-06-30，半年流量不年化。补证 {note['reviewed_at']}。原底稿 {note['parent']}。",
        reg["review"],
        "**还需**：" + reg["needs"],
        "合并应付账款，元（PDF 页序:文本行，表列原序期末、期初）",
        "|页:行|行名|期末|期初|分类|",
        "|---|---|---:|---:|---|",
    ]
    for row in fp["ap_rows"]:
        end, start = row["raw"]
        lines.append(
            f"|{row['page']}:{row['line']}|{row['row']}|{end}|{start}|{row['kind']}|"
        )
    for end in ("期初", "期末"):
        a = fp["breakdown"][end]
        lines.append(
            f"{end}已识别经营 {a['operating']:,.2f}；未明 {a['unknown']:,.2f}；长期资产应付界 [{a['project_min']:,.2f}, {a['project_max']:,.2f}]。"
        )
    if "lease_roll" in fp:
        s = fp["lease_roll"]
        lines.append(
            f"使用权原值增加 {s['gross_increase']:,.2f}、减少 {s['deduction']:,.2f}；折旧 {s['depreciation']:,.2f} 与补充表同。累计折旧减少不再进现金流。"
        )
        if "difference" in s:
            lines.append(
                f"关联租赁增加 {s['related_increase']:,.2f}，差 {s['difference']:,.2f}；租赁利息与关联列差 {s['interest_gap']:,.2f}。未拆变更、终止、汇兑，增加并非已证新增。"
            )
    if note["history"]:
        h = note["history"]
        lines.append(
            f"H1 {'复用' if 'bridges' in fp else '新增'}：EBIT {h['ebit']:,.2f}，NOPAT {h['nopat']:,.2f}＋折摊 {h['da']:,.2f}−现金购建 {h['capex']:,.2f}−新增租赁 {h['lease']:,.2f}−Δ营运资本 {h['delta_wc']:,.2f}＝FCFF {h['fcff']:,.2f} 元。"
        )
    else:
        lines += [
            "**仅条件**：两端独立，不将未明直接归类；假定其在经营与长期资产间分配。元。",
            "|期初长期|期末长期|新增租赁|Δ营运资本|H1 FCFF|",
            "|---:|---:|---:|---:|---:|",
        ]
        for z in fp["cases"]:
            lines.append(
                "|"
                + "|".join(
                    f"{z[k]:,.2f}"
                    for k in (
                        "open_project",
                        "end_project",
                        "lease",
                        "delta_wc",
                        "fcff",
                    )
                )
                + "|"
            )
    if note["differences"]:
        lines.append(
            "口径差异（使用现金流补充列，非整表计提）："
            + "；".join(note["differences"])
        )
    for b in fp.get("bridges", [note["bridge"]]):
        lines.append(
            f"{b['period']} 账面桥（元）：债务 {b['debt']:,.2f}（含到期租赁 {b['current_lease_included']:,.2f}）−现等 {b['cash']:,.2f}＝净债 {b['net_debt']:,.2f}。货币与现等差 {b['money'] - b['cash']:,.2f}；非经营 {b['nonop']:,.2f}，少数 {b['nci']:,.2f}。"
        )
        if "outside_claim" in b:
            lines.append(
                f"全额现等账面调整 {b['book_adjustment']:,.2f}；另扣桥外应付款 {b['outside_claim']:,.2f} 的条件值 {b['if_outside_claim']:,.2f}，不等于可分配现金。"
            )
    lines += [
        "**增量证据**（原行，元；股份为股，万股及利率另见行文）",
        "|表|页:行|原始列|",
        "|---|---|---|",
    ]
    for z in fp["lines"].values():
        lines.append(
            f"|{z['table']}|{z['page']}:{z['line']}|{' '.join(z['evidence'].split())}|"
        )
    lines += [
        "",
        f"12/25 直接股本 {cap['raw']['total_share']} 万股＝{cap['shares']:,}股，首见 {cap['first_seen_at']}。",
    ]
    if ck["actions"]:
        lines += [reg["action_review"], *(cite(a) for a in ck["actions"])]
    lines += [
        "",
        "**分财年预测**（非实绩；亿/亿/元每股，括号为极差÷绝对中位数；机构明细、首见及原值见 seller.csv 和 checks）",
    ]
    for year, orgs in ck["full"].items():
        z = ck["reports"][year]
        vals = [
            f"{fmt(z[k]['median'], scale)}（{pct(z[k]['spread'])}）"
            for k, scale in (("op_rt", 1e8), ("np", 1e8), ("eps", 1))
        ]
        lines.append(
            f"- {year} 三项齐 {len(orgs)}：{'、'.join(orgs)}。各字段有效中位：{' / '.join(vals)}。"
        )
    stage = ck["stage"]
    if stage == "历史条件":
        return lines
    path = dest if stage == "新增研究" else dest / "conditional/as_listed"
    inp = read(path / "inputs" / name)
    x = inp["facts"]
    lines += [
        cite(inp["q3"]["document"]),
        f"9M 累计收入 {x['sales']:,.2f}，基本/稀释 EPS {x['basic']}/{x['diluted']}；季末股本 {inp['q3']['cells']['capital']['value']:,.0f}，现等 {x['cash']:,.2f}，货币差 {x['money'] - x['cash']:,.2f}，非经营 {x['nonop']:,.2f}，少数权益 {x['nci']:,.2f}。",
    ]
    if stage == "九月条件":
        lines += [
            "**只作债务分类条件，以下全部不入可比集**。窄界扣出整项一年内到期，原列按原合并表五行，宽界再计其他流动负债及长期应付款全额。是分类极端，不是对实际债务的判断或估值区间。"
        ]
        for k, v in ck["debt_lines"].items():
            lines.append(
                f"- 9月合并表 p{v['page']} {k} {v['raw']} 元，独立全额分歧相当于 {v['value'] / x['shares']:.4f} 元/股（只动桥）。"
            )
        lines += [
            "|条件|债务百万元|WACC|基档|联合|专项联合|",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for k, label in (("narrow", "窄界"), ("as_listed", "原列"), ("wide", "宽界")):
            result = read(dest / "conditional" / k / "results" / name)
            a = result["extension"]["assumptions"]
            lines.append(
                f"|{label}|{mm(a['interest_base'])}|{pct(a['wacc'])}|"
                + "|".join(
                    fmt(result["tests"][t]["value"])
                    for t in ("基档", "联合", "专项联合")
                )
                + "|"
            )
    result = read(path / "results" / name)
    main = result["extension"]["cases"]["基"]
    rev = main["reverse"]
    lines += [
        "",
        *describe(
            r["name"],
            inp,
            result,
            result["extension"],
            history,
            "原列条件（非新增）" if stage != "新增研究" else placement(r),
        ),
        f"反向正算 {fmt(rev.get('check'))}，残差 {rev.get('residual', '—')}。",
        "|基档 百万元|收入|EBIT|折摊|购建|租赁|ΔWC|FCFF|计价现值|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f, pv in zip(main["flows"], main["dcf"]["pv"], strict=True):
        lines.append(
            f"|{f['year']}|"
            + "|".join(
                mm(f[k])
                for k in ("sales", "ebit", "da", "capex", "lease", "delta_wc", "fcff")
            )
            + f"|{mm(pv)}|"
        )
    lines.append("2026 行只列 Q4，6/92 进显性折现，86/92 按税后利息调整入桥。")
    return lines


def publish(dest, m):
    parent = Path(m["parent"])
    pub = read(parent / "published.json")
    v28 = Path(pub["parent"])
    hist = read(v28 / "history.json")
    formal = read(parent / "formal.json")
    queue = read(Path(read(v28 / "manifest.json")["parent"]) / "r1-queue.json")["order"]
    old = {r["code"]: r for r in read(parent / "ranked.json")}
    pop = [dict(v) for v in old.values()]
    results = {c: read(Path(v["result"])) for c, v in pub["items"].items()}
    coverage = dict(before=groups(pop, results))
    reg = read(REGISTRY)
    checks = {}
    notes = {}
    for r in pop:
        c = r["code"]
        if c not in m["stages"]:
            continue
        name = c + ".json"
        p = notes[c] = read(dest / "notes" / name)
        ck = checks[c] = read(dest / "checks" / name)
        r.update(
            evidence=str(dest / "notes" / name),
            basis="V2.9独立",
            status=ck["stage"],
            reason=ck["stage"],
            gaps=[] if ck["stage"] == "新增研究" else [reg[c]["needs"]],
        )
        if p["resolved"]:
            r.update(complete=True, historical=True, bridge=True, eligible=True)
        if ck["stage"] == "新增研究":
            result = results[c] = read(dest / "results" / name)
            score = key(hist[c], result)
            r.update(
                included=True,
                score=list(score) if score else None,
                rankable=score is not None,
                bucket="可比较" if score else "证据不足",
            )
    comparison = compare_sets(pop, old, formal, queue, results)
    marked = [r["code"] for r in pop if r["marked"] and not r["included"]]
    for r in pop:
        r["marked"] = r["code"] in marked
    coverage.update(
        after=groups(pop, results),
        prior_groups=pub["uncovered_groups"],
        current_groups=split_uncovered(pop, marked),
        increment={
            k: [r["code"] for r in pop if r[k] and not old[r["code"]][k]]
            for k in ("historical", "bridge", "complete", "included", "rankable")
        },
    )
    coverage["increment"]["both"] = [c for c, p in notes.items() if p["resolved"]]
    coverage["increment"]["base"] = [
        c for c in coverage["increment"]["included"] if "tests" in results[c]
    ]
    for k, v in (
        ("ranked", pop),
        ("formal", formal),
        ("coverage", coverage),
        ("comparison", comparison),
    ):
        atomic_json(dest / (k + ".json"), v)
    write_csv(
        dest / "changes.csv",
        [
            [
                "集合",
                "对照",
                "代码",
                "对照位置",
                "本版位置",
                "原可比名次",
                "同集本版名次",
                "名次变动",
            ],
            *(
                [
                    group,
                    side,
                    r["code"],
                    r["prior"],
                    r["position"],
                    r["prior_rank"],
                    r.get("common_rank", r["tied"]),
                    r["delta"],
                ]
                for group, g in comparison.items()
                for side, v in g["control"].items()
                for r in v["rows"]
            ),
        ],
    )
    write_csv(
        dest / "seller.csv",
        [
            [
                "代码",
                "财年",
                "机构",
                "报告日",
                "本地首见",
                "营收元",
                "归母元",
                "EPS元/股",
                "冲突",
                "原页",
            ],
            *(
                [
                    c,
                    y,
                    r["org"],
                    r["versions"][0]["raw"]["report_date"],
                    r["versions"][0]["first_seen_at"],
                    r["op_rt"],
                    r["np"],
                    r["eps"],
                    r["conflict"],
                    r["versions"][0]["source"],
                ]
                for c, d in checks.items()
                for y, z in d["reports"].items()
                for r in z["records"]
            ),
        ],
    )
    write_csv(
        dest / "population.csv",
        [
            [
                "代码",
                "公司",
                "登记",
                "轮转",
                "原位置",
                "位置",
                "原名次",
                "名次",
                "阶段",
                "缺因",
            ],
            *(
                [
                    r["code"],
                    r["name"],
                    r["registered_position"],
                    r["rotation_position"],
                    old[r["code"]]["queue_position"],
                    r["queue_position"],
                    old[r["code"]]["rank"],
                    r["rank"],
                    r["status"],
                    "；".join(r["gaps"]),
                ]
                for r in pop
            ),
        ],
    )
    parts = []
    assets = dest / "papers"
    assets.mkdir(exist_ok=True)
    items = {}
    summary = ["V2.9｜12/25收盘＋后见证据。未投递、无新指派；条件不计入量值。"]
    for label, collection in [
        ("V2.8 R2", coverage["before"]),
        ("V2.9", coverage["after"]),
    ]:
        a = collection["450"]
        summary.append(
            f"{label}：历史 {a['historical']}、桥 {a['bridge']}、双齐 {a['both']}、基档 {a['base']}、可比 {a['rankable']}。"
        )
    top = "".join(summary)
    for r in pop:
        c = r["code"]
        if c in notes:
            body = "\n".join(report_one(dest, r, notes[c], checks[c], reg[c], hist[c]))
            (assets / (c + ".md")).write_text(body + "\n")
            parts.append(body)
        if not r["included"]:
            continue
        result = results[c]
        prior = pub["items"].get(c)
        folder = v28 if prior else dest
        text = f"V2.9研究｜{r['name']}：" + placement(r)
        if "tests" in result:
            text += "；".join(
                k + " " + fmt(result["tests"][k]["value"])
                for k in ("基档", "联合", "专项联合", "全压下沿")
            )
        items[c] = dict(
            code=c,
            version=m["version"],
            model_version=result["version"],
            text=text,
            note_at=m["note_at"],
            evidence_at=pub["evidence_at"] if prior else m["evidence_at"],
            inputs=str(folder / "inputs" / (c + ".json")),
            result=str(folder / "results" / (c + ".json")),
            **{
                k: r[k]
                for k in (
                    "queue_position",
                    "rotation_position",
                    "rank",
                    "bucket",
                    "reason",
                    "gaps",
                )
            },
        )
    report = [
        top,
        "证据截点 "
        + m["evidence_at"]
        + "；卖方截点 "
        + m["seller_cut"]
        + "。450家含新公司431；原未入模406中103/390与8/16互斥。103中单缺34，三年预测齐27，交集10。",
        "条件历史16家不晋级。预测按机构财年最新整条去重，极值和中位数沿原模型按字段取有效值。首见不是公告日；逐股原表和条件角点分别见 notes 与 conditional。",
        "",
    ]
    for label, g in comparison.items():
        report.append(
            f"{label}：{g['valid']}/{g['size']}，预算{g['budget']}；与正式、V2.7 R2、V2.8 R2 交集 "
            + " / ".join(str(len(k["overlap"])) for k in g["control"].values())
            + "。"
        )
    (dest / "report.md").write_text("\n\n".join([*report, *parts]) + "\n")
    stamp = now()
    atomic_json(
        dest / "published.json",
        dict(m, items=items, codes=list(items), published_at=stamp, text=top),
    )
    return dict(published_at=stamp, text=top)
