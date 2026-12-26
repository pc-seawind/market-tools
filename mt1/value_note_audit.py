"""中文双截点审计。汇总只消费逐原件底稿，不调用解析器、模型或供应商。"""

from collections import Counter
import csv
from io import StringIO
import json

from .data import atomic_json
from .research_work import read
from .review_time import instant
from .value_note_source import now, save_bytes, DAY
from .value_note_versions import store

GROUPS = {"new": "新增候选", "financial": "金融", "known": "原三家", "heldout": "独立样本", "outside": "池外"}
LABELS = {
    "total": "去重数",
    "original": "原件",
    "parsed": "合并表及附注",
    "complete": "关键数齐",
    "history": "核算历史",
    "bridge": "账面桥",
    "forward": "原前瞻条件",
    "proxy": "有代理无历史（含待核）",
    "conflict": "口径待核",
    "failed": "失败",
    "pending": "自动续接",
}
GROUP_LABELS = {**LABELS, "history_and_bridge": "历史及账面桥兼具", "conditional_history": "原历史转条件"}


def brief(base, code, info, output=None):
    file = code + ".json"
    first = base / "workpapers" / file
    ready = base / "ready" / file
    selected = base / "selected" / file
    blocked = base / "blocked" / file
    row = dict(
        code=code,
        period="20260630",
        ann_date=None,
        source=None,
        first_seen_at=None,
        at=now(),
        original=False,
        parsed=False,
        complete=False,
        failed=False,
        pending=False,
        conflict=False,
        host=None,
        history=None,
        bridge=None,
        proxy=None,
        gaps=[],
        differences=[],
    )
    if info["group"] == "financial":
        return dict(row, status="金融不适用")
    if output is None and not first.exists():
        doc = read(ready) if ready.exists() else (read(selected) if selected.exists() else {})
        row.update(
            source=doc.get("source"),
            ann_date=doc.get("ann_date"),
            original="pdf" in doc,
            first_seen_at=doc.get("first_seen_at"),
        )
        if blocked.exists() and not ready.exists():
            error = read(blocked)
            if not doc or error["stage"] not in ("版本", "检索"):
                return dict(
                    row,
                    status=error["kind"],
                    failed=True,
                    gaps=[error["reason"]],
                    pending=error["kind"] not in ("无文本层", "解码失败"),
                    failure=error,
                )
        return dict(row, status="待解析" if ready.exists() else ("待下载" if doc else "待检索"), pending=True)
    output = output or first
    paper = read(output)
    doc = paper["document"]
    if "replaces" in doc:
        row["replaces"] = doc["replaces"]
    row.update(
        verified_at=paper["verified_at"],
        extracted_at=paper["extracted_at"],
        host=paper["host"],
        evidence=str(output),
        original=True,
        source=doc["source"],
        ann_date=doc["ann_date"],
        first_seen_at=doc["first_seen_at"],
    )
    if "error" in paper:
        return dict(row, status="原件待核", failed=True, gaps=[paper["error"]])
    h, b = paper["history"], paper["bridge"]
    if "conditional_history" in paper:
        row["conditional_history"] = paper["conditional_history"]
        row["classification"] = paper["classification"]
    if "supplements" in paper:
        row["supplements"] = paper["supplements"]
    if "noncash_debt_purchase" in paper["cells"]:
        row["noncash_debt_purchase"] = paper["cells"]["noncash_debt_purchase"]
    parsed = bool(paper["main_count"] and paper["note_count"])
    conflict = bool(paper["conflicts"] or paper["bridge_issues"])
    gaps = [*paper["conflicts"], *paper["bridge_issues"]]
    if paper["missing"]:
        gaps.append("历史缺 " + ",".join(paper["missing"]))
    if paper["missing_bridge"]:
        gaps.append("桥缺 " + ",".join(paper["missing_bridge"]))
    if not b or b["shares"] is None:
        gaps.append("每股条件不齐")
    status = (
        "已核算"
        if h
        else "冲突待核"
        if paper["conflicts"]
        else "仅代理"
        if paper["proxy"] is not None
        else "缺项"
    )
    return dict(
        row,
        status=status,
        parsed=parsed,
        complete=not paper["missing"],
        conflict=conflict,
        history=h,
        bridge=b,
        proxy=paper["proxy"] if not h else None,
        gaps=gaps,
        differences=paper["differences"],
    )


def flags(row):
    return {
        k: int(row[k] is not None if k == "proxy" else bool(row[k]))
        for k in LABELS if k != "total"
    }


def counts(rows):
    out = Counter(dict.fromkeys(GROUP_LABELS, 0))
    for r in rows:
        out["total"] += 1
        out["history_and_bridge"] += int(bool(r["history"] and r["bridge"]))
        out["conditional_history"] += int(bool(r.get("conditional_history")))
        out.update(flags(r))
    return dict(out)


def table(path, headings, rows):
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(headings)
    writer.writerows(rows)
    save_bytes(path, buf.getvalue().encode("utf-8-sig"))


def ledger(base):
    path = base / "requests.jsonl"
    entries = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    return dict(
        total=len(entries),
        pdf=sum(not e["params"] for e in entries),
        failed=sum("error" in e for e in entries),
        seconds=round(sum(e["elapsed"] for e in entries), 3),
        first=entries[0]["at"] if entries else None,
        last=entries[-1]["at"] if entries else None,
    )


def write_lists(base, rows):
    table(
        base / "companies.csv",
        [
            "代码",
            "名称",
            "行业",
            "分组",
            "命中路线",
            "后续报表期",
            "原三表全列",
            "有预测",
            "冻结已有历史",
            "原补证已有历史",
            "处理状态",
            *list(LABELS.values())[1:],
            "历史FCFF元",
            "仅代理元",
            "净债元",
            "公告日",
            "首见",
            "登记",
            "解析主机",
            "URL",
            "底稿",
            "缺口或错误",
            "折旧口径差异",
            "历史及账面桥兼具",
            "条件FCFF元（不计核算历史）",
            "条件假设",
        ],
        (
            [
                r["code"],
                r["name"],
                r["industry"],
                GROUPS[r["group"]],
                "/".join(r["routes"]),
                r.get("latest_statement_period"),
                r.get("full"),
                r.get("has_forecast"),
                r["frozen_history"],
                r["prior_history"],
                r["status"],
                *flags(r).values(),
                (r["history"] or {}).get("fcff"),
                r["proxy"],
                (r["bridge"] or {}).get("net_debt"),
                r["ann_date"],
                r["first_seen_at"],
                r["at"],
                r["host"],
                r["source"],
                r.get("evidence"),
                "；".join(r["gaps"]),
                "；".join(r["differences"]),
                int(bool(r["history"] and r["bridge"])),
                r.get("conditional_history", {}).get("fcff"),
                r.get("classification", {}).get("assumption"),
            ]
            for r in rows
        ),
    )
    table(
        base / "resume.csv",
        ["代码", "状态", "自动续接", "待核明细"],
        (
            [r["code"], r["status"], r["pending"], "；".join(r["gaps"])]
            for r in rows
            if r["gaps"] or r["pending"]
        ),
    )
    table(
        base / "history.csv",
        [
            "代码",
            "行业",
            "分组",
            "EBIT",
            "有效税率",
            "NOPAT",
            "四项折摊",
            "现金购建",
            "租赁新增",
            "期初经营营运资本",
            "期末经营营运资本",
            "营运资本变动",
            "半年FCFF",
            "非现金背书购建",
            "另扣后",
            "非现金债务购建（不另扣）",
            "债务购建口径",
            "证据",
        ],
        (
            [
                r["code"],
                r["industry"],
                GROUPS[r["group"]],
                *(
                    r["history"].get(k)
                    for k in (
                        "ebit",
                        "tax",
                        "nopat",
                        "da",
                        "capex",
                        "lease",
                        "start_wc",
                        "end_wc",
                        "delta_wc",
                        "fcff",
                        "noncash_purchase",
                        "fcff_after_bills",
                    )
                ),
                r.get("noncash_debt_purchase", {}).get("value"),
                r.get("noncash_debt_purchase", {}).get("note"),
                r["evidence"],
            ]
            for r in rows
            if r["history"]
        ),
    )


def publish(base, cfg, extra, prior, *, updates=None, changed=None):
    """已完成项只接受显式定向更新；无变化不产生公司版本或新的报告截点。"""
    previous = read(base / "summary.json") if (base / "summary.json").exists() else None
    rows = []
    for info in cfg["companies"] + [
        dict(code=k, group="outside", routes=[], industry="池外", name="") for k in extra
    ]:
        code = info["code"]
        name = "companies/" + code + ".json"
        target = base / name
        existing = read(target) if target.exists() else None
        output = updates.get(code) if updates else None
        if existing and (updates is not None or not existing["pending"]) and (
            output is None or existing.get("evidence") == str(output)
        ):
            rows.append(existing)
            continue
        row = brief(base, code, info, output)
        ref = prior.get(code)
        frozen = ref["before"]["fcff_inputs"] if ref else None
        prior_history = ref["after"]["fcff_inputs"] if ref else None
        item = {**info, **row}
        item.update(
            frozen_history=frozen, prior_history=prior_history, forward=ref["after"]["forward"] if ref else False
        )
        if existing:
            comparable = dict(item, at=existing["at"])
            if "failure" in existing and "failure" in item:
                comparable["failure"] = dict(item["failure"], at=existing["failure"]["at"])
            if comparable == existing:
                rows.append(existing)
                continue
        store(base, name, existing, item)
        rows.append(item)
        if changed is not None:
            changed.append(code)
    requests = ledger(base)
    if previous and requests == previous["requests"] and all(
        instant(r["at"]) <= instant(previous["at"]) for r in rows
    ):
        return previous
    main = [r for r in rows if r["group"] != "outside"]
    groups = {g: counts(r for r in rows if r["group"] == g) for g in GROUPS}
    routes = {
        route: counts(r for r in main if route in r["routes"])
        for route in sorted({k for r in main for k in r["routes"]})
    }
    industries = {
        industry: counts(r for r in main if r["industry"] == industry)
        for industry in sorted({r["industry"] for r in main})
    }
    all_counts = counts(main)
    table(
        base / "groups.csv",
        ["分层", "名称", *GROUP_LABELS.values()],
        (
            [category, key, *data.values()]
            for category, groupset in [
                ("全体", {"去重": all_counts}),
                ("对照分层", groups),
                ("路线", routes),
                ("行业", industries),
            ]
            for key, data in groupset.items()
        ),
    )
    write_lists(base, main)
    table(
        base / "outside.csv",
        ["代码", "状态", "底稿"],
        ([r["code"], r["status"], r.get("evidence")] for r in rows if r["group"] == "outside"),
    )
    at = now()
    new = groups["new"]
    both = new["history_and_bridge"]
    text = (
        f"V2.5｜{DAY} 冻结 {len(main)} 家，补证截至 {at}。2026H1 合并累计，仅研究。"
        f"新公司 {new['total']} 家：原件 {new['original']}，合并表及附注均有字段 {new['parsed']}，"
        f"关键数齐 {new['complete']}，可核算历史FCFF {new['history']}，账面桥 {new['bridge']}，"
        f"两者兼具 {both}，有代理但未核算历史 {new['proxy']}（含待核）。另列原三家、独立样本及 {groups['financial']['total']} 家金融；"
        f"池外不计。尚待自动续接 {all_counts['pending']} 家，不新增前瞻DCF。"
    )
    if all_counts["conditional_history"]:
        text += f" 应付账款中单列「其他」性质未明，{all_counts['conditional_history']} 家原历史仅作条件试算。"
    hosts = Counter(r["host"] for r in rows if r["host"])
    summary = dict(
        text=text,
        at=at,
        asof=DAY,
        frozen_at=cfg["frozen_at"],
        baseline=cfg["audit_path"],
        pending=all_counts["pending"],
        new_history_and_bridge=both,
        total=all_counts,
        groups=groups,
        routes=routes,
        hosts=hosts,
        requests=requests,
        status=Counter(r["status"] for r in main),
        new_industries={
            k: len({r["industry"] for r in main if r["group"] == "new" and r[k]})
            for k in ("original", "parsed", "history", "bridge")
        },
    )
    lines = [
        text,
        "",
        f"原冻结 {cfg['frozen_at']}；原 V2.4 审计 {cfg['audit_at']}。"
        "期初 2025-12-31；三季报另列，不与半年值串期。",
        "",
        "|范围|" + "|".join(GROUP_LABELS.values()) + "|",
        "|---|" + "---:|" * len(GROUP_LABELS),
    ]
    for name, group in [
        ("全体去重", all_counts),
        *((GROUPS[k], v) for k, v in groups.items()),
        *routes.items(),
    ]:
        lines.append("|" + name + "|" + "|".join(map(str, group.values())) + "|")
    lines += [
        "",
        "各路内部去重，跨路重叠不相加。关键数齐为历史公式所需，含有据排除；口径待核含桥冲突，"
        "不必然阻断独立历史。账面桥为债、现等、非经营三项及少数权益边界；留存未定，不出每股估值。"
        "前瞻仅统计原审计已具备条件者。冻结及原补证逐股已有历史见 companies.csv。",
        "",
        "请求：" + json.dumps(requests, ensure_ascii=False) + "；解析主机（含池外）：" + str(dict(hosts)),
        "失败原文：errors/、compute-errors/、requests.jsonl。自动续接仅处理未完成采集和计算，"
        "无文本层和已提取缺列见 resume.csv，等待原件或定向补证。",
        "",
        "## 可核算的历史（元）",
    ]
    for r in rows:
        if r["history"]:
            h = r["history"]
            lines.append(
                f"- {r['code']} {r['name']}（{GROUPS[r['group']]}）："
                f"{h['nopat']:,.2f} + {h['da']:,.2f} − {h['capex']:,.2f} − {h['lease']:,.2f} "
                f"− ({h['delta_wc']:,.2f}) = {h['fcff']:,.2f}。" + "；".join(r["differences"])
            )
            if "fcff_after_bills" in h:
                lines.append(
                    f"  另扣非现金背书购建 {h['noncash_purchase']:,.2f} 后 {h['fcff_after_bills']:,.2f}。"
                )
        if d := r.get("noncash_debt_purchase"):
            lines.append(f"  {r['code']} p{d['page']} {d['row']} {d['value']:,.2f} 元；{d['note']}。")
    if all_counts["conditional_history"]:
        lines += ["", "## 原历史转条件试算（元，不计核算历史或兼具数）",
                  "假设应付账款中单列的「其他」全部按经营性处理；混合行不推算其中的其他款。"]
        for r in main:
            if h := r.get("conditional_history"):
                lines.append(f"- {r['code']} {r['name']}：{h['fcff']:,.2f}。")
    save_bytes(base / "audit.md", ("\n".join(lines) + "\n").encode())
    atomic_json(base / "active.json", {k: summary[k] for k in ("pending", "asof", "frozen_at")})
    store(base, "summary.json", previous, summary)
    return summary
