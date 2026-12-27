"""只投影已登记的组合结果。正文、结构化条件及补证支付分支同源。"""

from collections import Counter
from pathlib import Path

from .data import atomic_json
from .research_work import read
from .value_range_matrix import envelope, matrix_summary
from .value_v211_coverage import FOCUS, VERSION

REVISION = "mt1.v2.11.1"


def corrected(study):
    return study.parent / "v211-r2" / study.name


def reasons(grid):
    return dict(Counter(r["reason"] for r in grid if r["value"] is None))


def profile(study, key, source, price, classification):
    result = read(Path(source))
    grid = result["grid"]
    base = result["tests"]["基档"]
    cases = {}
    for side, label in enumerate(("熊", "基", "牛"), -1):
        row = result["sides"][label]
        cases[label] = dict(
            row,
            terminal_weight=row["weight"],
            grid=[cell for cell in grid if cell["side"] == side],
        )
    return dict(
        issuer=result["issuer"],
        scenario=classification["scenario"],
        ap9=classification["ap9"],
        project9=classification["project9"],
        **{
            k: classification[k]
            for k in ("source_indices", "ap6", "extra_debt")
            if k in classification
        },
        price=price,
        inputs=str(study / "cost/inputs" / (key + ".json")),
        result=source,
        model_version=result["version"],
        host=result["host"],
        received_at=result["received_at"],
        assumptions={
            k: v
            for k, v in result["costs"]["个股三窗"].items()
            if k not in ("pure", "linked")
        },
        shift=result["shift"],
        specific=result["specific"],
        effects=result["effects"],
        relative=result["relative"],
        tests=result["tests"],
        paths=base["paths"],
        cases=cases,
        grid=envelope(grid),
        missing_reasons=reasons(grid),
    )


def payments(row):
    branches = {}
    for path in row["paths"]:
        status = "已付" if path["assumed_paid"] else "未付"
        test = row["tests"]["余现不认" + status]
        branches["不认剩余现等·假设" + status] = {
            **{k: test[k] for k in ("value", "safety", "upside", "covers")},
            **{k: path[k] for k in ("assumed_paid", "surplus", "shares")},
        }
    return branches


def condition_text(matrix):
    nums = matrix["sensitivity"]
    lines = []
    for key, row in matrix["values"].items():
        t = row["tests"]
        b = t["基档"]
        line = (
            f"{key} 基档前版→本版 {b['previous']:.4f}→{b['value']:.4f}，安全边际{b['safety']:.2%}，"
            f"联合{t['联合']['value']:.4f}，专项联合{t['专项联合']['value']:.4f}"
        )
        if "cash_stress" in matrix:
            for label, branch in matrix["cash_stress"][key].items():
                line += f"，{label} {branch['value']:.6f}"
        lines.append(line)
    gaps = "、".join(f"{k} {n}" for k, n in matrix["missing_reasons"].items())
    return (
        f"{matrix['version']} 每股条件｜"
        + "；".join(lines)
        + f"。敏感性有效{nums['valid']}、缺{nums['missing']}、覆盖{nums['covers']}。"
        + (gaps + "。" if gaps else "")
        + "条件组合，非目标价或估值上下限。"
    )


def project_conditions(dest, study, view, previous, version, stamp):
    """previous 是原分类矩阵，不使用换过版本标签的 R1 正文作为数值来源。"""
    section = view["condition"]
    all_values = {}
    missing = Counter()
    for code in FOCUS:
        name = code + ".json"
        prior = previous[code]
        classes = read(Path(prior["source"]))["values"]
        frozen = study / "forward/frozen" / name
        registration = read(frozen)
        price = registration["retrospective"]["close"]
        values = {
            key: profile(study, key, entry["source"], price, classes[key])
            for key, entry in registration["valuations"].items()
        }
        all_values.update(values)
        counts = Counter()
        for row in values.values():
            counts.update(row["missing_reasons"])
        missing.update(counts)
        source = dest / "matrix" / name
        current = dict(
            code=code,
            version=version,
            published_at=stamp,
            model_version=VERSION,
            registration=str(frozen),
            contrast=str(study / "papers" / name),
            missing_reasons=dict(counts),
            **matrix_summary(values),
        )
        if "segment_update" in prior:
            current["segment_update"] = prior["segment_update"]
        if code == "600309.SH":
            cash = {key: payments(row) for key, row in values.items()}
            current["cash_stress"] = cash
            checks = view["recheck"]["items"]
            check = checks[code]
            checks[code] = dict(
                check,
                version=version,
                published_at=stamp,
                evidence_version=check["version"],
                cash_stress=cash,
                cash_source=str(source),
                previous=check,
            )
        matrix = dict(current, values=values, previous=prior["source"])
        atomic_json(source, matrix)
        section["items"][code] = dict(
            current,
            source=str(source),
            previous=prior,
            profiles=values,
            text=condition_text(matrix),
        )
    summary = matrix_summary(all_values)
    nums = summary["sensitivity"]
    section["focus"] = dict(
        codes=list(FOCUS),
        combinations=len(all_values),
        cells=nums["valid"] + nums["missing"],
        missing_reasons=dict(missing),
        **summary,
    )


def add_capital(study, section, stamp):
    folder = study / "added-cost"
    receipt = folder / "receipt.json"
    added = read(receipt)
    section.update(
        diagnostic_codes=section["codes"],
        added_codes=added["codes"],
        added_at=added["published_at"],
        receipt=str(receipt),
    )
    for code in added["codes"]:
        file = folder / "results" / (code + ".json")
        result = read(file)
        tests = result["tests"]
        text = (
            f"V2.11 仅H1合并账面桥资本条件｜{code}，"
            f"个股三窗WACC {tests['issuer']['wacc']:.4%}，行业三窗 {tests['industry']['wacc']:.4%}；"
            "非完整每股，不新增预测。"
        )
        section["items"][code] = dict(
            result,
            version=REVISION,
            model_version=result["version"],
            period="20260630",
            scope="合并",
            basis=added["basis"],
            source=str(file),
            inputs=str(folder / "inputs" / file.name),
            receipt=str(receipt),
            source_at=added["published_at"],
            published_at=stamp,
            text=text,
        )
    section["codes"] = list(section["items"])
