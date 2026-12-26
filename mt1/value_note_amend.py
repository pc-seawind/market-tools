"""按登记的变更单离线补证；不检索、不触发主批，不覆盖旧原件、提取或底稿。"""

import argparse
import json
from pathlib import Path
import re
from time import monotonic

from .data import atomic_json
from .research_work import lock, read
from .value_note_audit import publish
from .value_note_calculation import calculate, payable_conflicts
from .value_note_compute import compute
from .value_note_source import now
from .value_note_tables import AP_OTHER, payable_detail
from .value_notes import account

GAPS = {
    "payables": ("acct_payable", "opening.acct_payable"),
    "debt_purchase": ("ap_project",),
}


def fill(old, kind, delta):
    """定向增补同一原件。保留已有单元格、原提取时间及已成功的计算。"""
    cells = old["cells"].copy()
    added = []
    for k, v in delta["cells"].items():
        before = cells.get(k)
        if before is not None and (before["value"] is not None or before.get("excluded")):
            continue
        if before is None or v["value"] is not None or v.get("excluded"):
            cells[k] = v
            added.append(k)
    if not added and not delta["conflicts"]:
        raise ValueError(f"{old['code']} 未提取到新增字段")
    paper = dict(old, cells=cells, note_count=old["note_count"] + len(cells) - len(old["cells"]))
    if kind == "payables":
        # 只补原本缺项的历史公式。债务购建始终单列，不调用历史核算。
        data = dict(cells=cells, conflicts=old["conflicts"] + delta["conflicts"])
        paper.update(calculate(data, history_only=True))
    paper["supplements"] = [
        *old.get("supplements", []),
        dict(
            kind=kind,
            fields=added,
            host=delta["host"],
            extracted_at=delta["extracted_at"],
            previous_verified_at=old["verified_at"],
        ),
    ]
    return dict(paper, verified_at=now())


def classify_payables(old, evidence):
    """只从原应付余款明细派生分类；历史试算原样留存，不重算历史或桥。"""
    cells = old["cells"]
    detail = {}
    for prefix in ("", "opening."):
        remainder = cells[prefix + "ap_operating"]
        parts = remainder.get("components", [remainder])
        operating = [p for p in parts if p["row"] not in AP_OTHER]
        other = [p for p in parts if p["row"] in AP_OTHER]
        detail.update(payable_detail(prefix, operating, other))
    issues = payable_conflicts(detail)
    if not old["history"] or not issues or cells.keys() & detail.keys():
        raise ValueError(f"{old['code']} 非含未拆分单列其他款的已核算底稿")
    return dict(
        old,
        cells={**cells, **detail},
        conditional_history=old["history"],
        history=None,
        conflicts=[*old["conflicts"], *issues],
        classification=dict(
            kind="classify_payables", fields=list(detail), previous_evidence=evidence,
            previous_verified_at=old["verified_at"], assumption="应付账款中单列的「其他」全部按经营性处理",
        ),
        verified_at=now(),
    )


def amend(base, change, peers, seconds=120):
    start = monotonic()
    key = change["id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
        raise ValueError("无效变更单号")
    dest = base / "amendments" / key
    with lock(base / "publisher", blocking=False):
        completed = dest / "receipt.json"
        if completed.exists():
            return dict(read(completed), at=now(), elapsed=monotonic() - start, changed=[], reused=True)
        plan = dest / "change.json"
        if plan.exists():
            change = read(plan)
        else:
            atomic_json(plan, change)
        cfg, prior = read(base / "cohort.json"), read(base / "prior.json")
        extra = read(base / "registration.json")["extra"]
        eligible = {r["code"] for r in cfg["companies"] if r["group"] != "financial"} | set(extra)
        todo, gaps, papers, updates = [], {}, {}, {}
        for code, entry in change["items"].items():
            if code not in eligible:
                raise ValueError(f"{code} 不在本批可补证范围")
            name = code + ".json"
            row = read(base / "companies" / name)
            updates[code] = dest / "workpapers" / name
            if row.get("evidence") == str(updates[code]):
                continue  # 逐股已发，汇总前中断
            if row["at"] != entry["base_at"]:
                raise ValueError(f"{code} 变更目标已被其他版本替代")
            if updates[code].exists():
                continue
            old = read(Path(row["evidence"]))
            kind, doc = entry["kind"], old["document"]
            if kind == "classify_payables":
                atomic_json(updates[code], classify_payables(old, row["evidence"]))
                continue
            if kind in GAPS:
                if kind == "payables" and old["history"]:
                    raise ValueError(f"{code} 已核算，不重复补应付")
                gaps[code] = dict(
                    kind=kind,
                    main={k: old["cells"][k] for k in GAPS[kind] if k in old["cells"]},
                )
            elif kind == "replacement":
                # 仅接受显式交付的新原件登记。新全文走完整身份识别、全新核算，不拼接旧列。
                new = entry["document"]
                if new["doc"] == doc["doc"] or new["ann_date"] < doc["ann_date"]:
                    raise ValueError(f"{code} 不是新披露版本")
                doc = dict(new, replaces=doc["doc"])
            elif kind != "identity" or "error" not in old:
                raise ValueError(f"{code} 无此补证任务：{kind}")
            papers[code] = old, doc
            if not (dest / "extracted" / name).exists():
                todo.append((code, doc))
        if todo:
            compute(dest, todo, start + seconds, peers, gaps=gaps)
        for code, (old, doc) in papers.items():
            entry = change["items"][code]
            data = read(dest / "extracted" / (code + ".json"))
            if code in gaps:
                paper = fill(old, entry["kind"], data)
            else:
                paper = account(code, doc, data, prior.get(code))
            atomic_json(updates[code], paper)
        changed = []
        summary = publish(base, cfg, extra, prior, updates=updates, changed=changed)
        result = dict(
            id=key,
            at=now(),
            published_at=summary["at"],
            changed=changed,
            requests=0,
            elapsed=monotonic() - start,
            pending=summary["pending"],
            text=summary["text"],
        )
        atomic_json(completed, result)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("change", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            amend(args.base, read(args.change), ["wsl", "5090", "Dual5090"]),
            ensure_ascii=False,
        )
    )
