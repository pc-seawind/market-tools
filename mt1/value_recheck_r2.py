"""V2.9 R2：只读封版底稿，给原消费者另发按代码关联的补证层。"""

import argparse
import json
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_note_source import now
from .value_recheck import REGISTRY, VERSION as PARENT

VERSION = "mt1.v2.9.1"


def citation(doc):
    return {k: doc[k] for k in ("doc", "title", "source", "ann_date", "first_seen_at")}


def condition(proof):
    """按已保存的角点取界，不用期初、期末的净变动代替两端。"""
    cases = proof["cases"]
    values = [r["fcff"] for r in cases]
    leases = sorted({r["lease"] for r in cases})
    amounts = proof["breakdown"]
    sides = []
    for k in ("期初", "期末"):
        a = amounts[k]
        sides.append(
            f"{k}未明 {a['unknown']:,.2f}，工程设备应付区间 [{a['project_min']:,.2f}, {a['project_max']:,.2f}]"
        )
    gap = (
        "账龄不是款项性质"
        if any(r["kind"] == "账龄" for r in proof["ap_rows"])
        else "应付账款中单列其他性质未明"
    )
    if len(leases) > 1:
        gap += f"；新增租赁未拆，条件取 {leases[0]:,.2f} 或 {leases[-1]:,.2f} 元"
    bounds = dict(
        fcff_min=min(values),
        fcff_max=max(values),
        count=len(cases),
        lease_choices=leases,
    )
    text = (
        "；".join(sides)
        + f"；两端独立 {len(cases)} 组，H1 FCFF 仅条件 [{min(values):,.2f}, {max(values):,.2f}] 元，不计已核算、不入模"
    )
    return gap, bounds, text


def evidence(parent, pub, code, name, reg):
    filename = code + ".json"
    path = parent / "notes" / filename
    note = read(path)
    check = read(parent / "checks" / filename)
    proof = note["proof"]
    stage = check["stage"]
    docs = [citation(note["document"])]
    row = dict(
        code=code,
        name=name,
        version=VERSION,
        stage=stage,
        period=note["period"],
        note_at=pub["note_at"],
        reviewed_at=note["reviewed_at"],
        evidence_at=pub["evidence_at"],
        workpaper=str(path),
        prior=note["parent"],
        sources=docs,
        review=reg["review"],
        next_evidence=reg["needs"],
        h1_resolved=note["resolved"],
        breakdown=proof["breakdown"],
        ap_rows=proof["ap_rows"],
        gaps=[],
    )
    lines = [
        f"V2.9 R2补证｜{name} {code}（{stage}，旧层缺项仅指当时）",
        f"合并中报复核 {row['reviewed_at']}，补证截点 {row['evidence_at']}",
    ]
    if "lease_roll" in proof:
        row["lease_roll"] = proof["lease_roll"]
    if stage == "历史条件":
        row["solved"] = "已核两期应付合计及披露的分项，保留原6月账面桥"
        gap, row["conditional"], detail = condition(proof)
        row["gaps"].append(gap)
        lines.extend([row["solved"], row["review"], "仍缺：" + gap, detail])
    else:
        folder = parent if stage == "新增研究" else parent / "conditional/as_listed"
        inputs = read(folder / "inputs" / filename)
        docs.append(citation(inputs["q3"]["document"]))
        row["business"] = reg["profile"]["business"]
        if stage == "九月条件":
            row["bridge"] = note["bridge"]
            row["debt_lines"] = check["debt_lines"]
            row["solved"] = (
                f"已补6月账面桥，20260630 净债 {note['bridge']['net_debt']:,.2f} 元"
            )
            row["gaps"].append("9月合并表缺债务性质分拆，不能平移6月明细")
            lines.extend(
                [
                    row["solved"],
                    row["review"],
                    row["gaps"][0] + "，仅条件、不计入模和可比",
                ]
            )
        elif stage == "新增研究":
            row["history"] = note["history"]
            h = row["history"]
            row["solved"] = (
                f"已补两期工程设备应付 {h['open_project']:,.2f}→{h['end_project']:,.2f} 元，"
                f"原值滚动勾稽新增租赁 {h['lease']:,.2f} 元；20260630 H1 历史FCFF {h['fcff']:,.2f} 元"
            )
            lines.extend(
                [
                    row["solved"],
                    row["review"],
                    f"12/25 收盘 {inputs['facts']['price']:.2f} 元，9月沿用6月工程应付代理，非9月实报分拆",
                ]
            )
        else:
            raise ValueError("未知补证阶段：" + stage)
        lines.append(row["business"])
    reports = list(docs)
    if check["actions"]:
        docs.extend(map(citation, check["actions"]))
        row["actions"] = reg["action_review"]
        lines.append(row["actions"])
    lines.append("下一证据：" + row["next_evidence"])
    lines.extend(
        f"[{label}]({d['source']})（公告 {d['ann_date']}，首见 {d['first_seen_at']}）"
        for label, d in zip(("中报", "三季报"), reports)
    )
    row["text"] = "；".join(lines)
    return row


def correct(dest, parent):
    dest, parent = dest.resolve(), parent.resolve()
    if (
        dest.is_relative_to(ROOT)
        or dest.is_relative_to(parent)
        or parent.is_relative_to(dest)
    ):
        raise ValueError("补证视图须与原版和正式目录隔离")
    with lock(dest, blocking=False):
        output = dest / "published.json"
        if output.exists():
            view = read(output)
            if view["version"] != VERSION or view["parent"] != str(parent):
                raise ValueError("跨版须另用目录")
            return dict(reused=True, published_at=view["published_at"])
        pub = read(parent / "published.json")
        if pub["version"] != PARENT:
            raise ValueError("只读 V2.9 R1 封版")
        ledger = read(parent.parent / "ledger/receipt.json")
        registered = now()
        if instant(registered) <= max(
            instant(pub["published_at"]), instant(ledger["created_at"])
        ):
            raise ValueError("读端时钟须晚于原版与勘误")
        registry = read(REGISTRY)
        names = {r["code"]: r["name"] for r in read(parent / "ranked.json")}
        codes = pub["selection"]["focus"]
        rows = {c: evidence(parent, pub, c, names[c], registry[c]) for c in codes}
        # 只读原结果的有效性，不用补证条数、双齐或非空排名代替基档。
        base = [
            c for c in pub["codes"] if "tests" in read(Path(pub["items"][c]["result"]))
        ]
        rankable = [c for c in pub["codes"] if pub["items"][c]["rank"] is not None]
        stamp = now()
        summary = (
            f"V2.9 R2｜{stamp} 隔离发布，逐股补证 {len(rows)} 家，与入研 {len(pub['codes'])} 家按代码关联，"
            f"交集 {len(rows.keys() & pub['items'].keys())} 家；基档 {len(base)} 家，联合可比 {len(rankable)} 家。"
            "未回填旧层，条件不晋级。"
        )
        recheck = dict(
            version=VERSION,
            codes=codes,
            items=rows,
            outlook_codes=pub["codes"],
            base_codes=base,
            rankable_codes=rankable,
            published_at=stamp,
            ledger_at=ledger["created_at"],
            text=summary,
        )
        # 原 26 份模型项目与各自的证据时间、版本、结果路径逐项沿用。
        view = dict(
            pub,
            version=VERSION,
            parent=str(parent),
            parent_at=pub["published_at"],
            parent_registered_at=pub["registered_at"],
            registered_at=registered,
            published_at=stamp,
            recheck=recheck,
        )
        atomic_json(output, view)
        return dict(published_at=stamp, text=summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--parent", type=Path, required=True)
    print(json.dumps(correct(**vars(p.parse_args())), ensure_ascii=False))
