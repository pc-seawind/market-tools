"""独立的交付读表；保留封版数据和旧缺因，逐字段标注本次结论。"""

import argparse
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_outlook_report import write_csv
from .value_recheck import REGISTRY, VERSION


def status(key, cell, split):
    end = "期初" if key.startswith("opening.") else "期末"
    name = key.removeprefix("opening.")
    if name.startswith("ap_") and split[end]["unknown"]:
        if name == "ap_operating":
            return "仅原稿：含未明款，不用于本次分类"
        if name == "ap_project":
            return "已列长期下限，非全额"
        if name == "ap_other":
            return "金额已列，性质缺失"
    if cell.get("excluded"):
        return "勾稽排除，未报零"
    if cell["value"] is None:
        return "原栏空，未赋值"
    if cell.get("derived"):
        return "勾稽解出"
    return "原件取数"


def field(code, period, doc, stamp, key, cell, state, detail=""):
    return [
        code,
        period,
        key,
        state,
        cell.get("table"),
        cell.get("page"),
        cell.get("line"),
        cell.get("row"),
        cell.get("column"),
        cell["unit"],
        cell.get("raw"),
        cell.get("value"),
        cell.get("evidence"),
        detail,
        doc["source"],
        doc["ann_date"],
        doc["first_seen_at"],
        stamp,
    ]


def rows(study, info, registry):
    for code, stage in info["stages"].items():
        reg = registry[code]
        f = code + ".json"
        note = read(study / "notes" / f)
        proof = note["proof"]
        split = proof["breakdown"]
        ck = read(study / "checks" / f)
        base = (code, "合并中报", note["document"], note["reviewed_at"])
        for k, cell in note["cells"].items():
            yield field(
                *base,
                k,
                cell,
                status(k, cell, split),
                cell.get("excluded") or cell.get("basis"),
            )
        for a in proof["ap_rows"]:
            for col, raw in zip(proof["ap_columns"], a["raw"], strict=True):
                cell = dict(a, table="应付账款列示", column=col, raw=raw, unit="元")
                state = a["kind"]
                if state in ("未明", "账龄"):
                    state += "：未拆性质"
                yield field(
                    *base,
                    "proof.ap_rows",
                    cell,
                    state,
                    reg["needs"] if split[col]["unknown"] else "",
                )
        for k, row in proof["lines"].items():
            unit = "元"
            if row["table"] == "股本":
                unit = "万股" if "万股" in row["evidence"] else "股"
            if row["table"] in ("合并收入分解", "短期融资", "关联租赁"):
                unit = "元及原列"
            cell = dict(row, raw=None, unit=unit, column="原列见整行")
            state = "附注勾稽"
            if k in ("add", "rent") and not row["raw"]:
                state = "原栏空，按原值滚动勾稽"
            if k in ("related", "add") and "difference" in proof.get("lease_roll", {}):
                state = "金额有差异，新增仅条件"
            yield field(*base, "proof.lines." + k, cell, state, reg["review"])
        at = info["evidence_at"]
        share = ck["shares"]
        cap = dict(
            table="daily_basic",
            column=share["raw"]["trade_date"],
            unit="万股→股",
            raw=share["raw"]["total_share"],
            value=share["shares"],
        )
        yield field(
            code, "直接股本", dict(share, ann_date=None), at, "shares", cap, "原件取数"
        )
        for doc in ck["actions"]:
            pages = Path(doc["text"]).read_text().split("\f")
            for p, lo, hi, unit in reg["action_rows"][doc["doc"]]:
                lines = pages[p - 1].splitlines()
                cell = dict(
                    table=doc["title"],
                    page=p,
                    line=f"{lo}–{hi}",
                    unit=unit,
                    column="原列见整行",
                    evidence="\n".join(lines[lo - 1 : hi]),
                )
                yield field(
                    code,
                    "经营及行动",
                    doc,
                    at,
                    doc["doc"],
                    cell,
                    "原文",
                    reg["action_review"],
                )
        if stage == "历史条件":
            continue
        folder = study if stage == "新增研究" else study / "conditional/as_listed"
        q = read(folder / "inputs" / f)["q3"]
        for k, cell in q["cells"].items():
            yield field(
                code,
                "合并三季报",
                q["document"],
                at,
                k,
                cell,
                status(k, cell, split),
                cell.get("excluded"),
            )
        for k, cell in ck.get("debt_lines", {}).items():
            yield field(
                code,
                "合并三季报",
                q["document"],
                at,
                k,
                cell,
                "金额已列，债务占比仅条件",
                reg["needs"],
            )


def export(study):
    info = read(study / "published.json")
    if info["version"] != VERSION:
        raise ValueError("只读 V2.9 隔离视图")
    output = study.parent / "ledger"
    with lock(output, blocking=False):
        receipt = output / "receipt.json"
        if receipt.exists():
            return read(receipt)
        registry = read(REGISTRY)
        data = [
            [
                "代码",
                "范围",
                "字段",
                "本轮口径",
                "表",
                "PDF页",
                "文本行",
                "行名",
                "列",
                "单位",
                "原值",
                "底稿值",
                "原文",
                "依据或缺因",
                "URL或本地来源",
                "公告日",
                "首见",
                "复核或截点",
            ]
        ]
        report = (study / "report.md").read_text()
        data.extend(rows(study, info, registry))
        write_csv(output / "fields.csv", data)
        # 已发布的输入、报告不回写。两处文字勘正不参与计算。
        report = report.replace(
            "H1和9M分档销量结构分化", "H1和9M分档销售收入分化"
        ).replace(
            "1225722926分拆决议非已结算转让",
            "1225722926董事会通过终止分拆海康机器人上市议案，尚待股东会，非已结算转让",
        )
        (output / "report.md").write_text(report)
        result = dict(
            version=VERSION,
            source=str(study),
            source_at=info["published_at"],
            created_at=now(),
            fields=len(data) - 1,
            external_delivery=False,
        )
        atomic_json(receipt, result)
        return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("study", type=Path)
    print(export(p.parse_args().study.resolve()))
