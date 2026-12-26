"""仅开发核对。自动提取、核算、发布均不引用本模块或独立验收文件。"""

import argparse
from collections import Counter
from pathlib import Path

from .data import atomic_json
from .research_work import read
from .value_note_audit import table
from .value_note_calculation import GROUPS
from .value_note_cases import notes_for
from .value_note_source import now


def compare(base, isolated, dest):
    held = read(isolated)
    entries = read(base / "cohort.json")["companies"]
    codes = [r["code"] for r in entries if r["group"] in ("known", "heldout")]
    codes += read(base / "registration.json")["extra"]
    totals, results = {}, []
    for code in codes:
        paper = read(Path(read(base / "companies" / (code + ".json"))["evidence"]))
        if code == held["symbol"]:
            ref = held["case"]
            raw, h, b = ref, held["basis_cf"], held["bridge"]
        else:
            (ref,) = notes_for(code)
            raw, h, b = ref["raw"], ref["history"], ref["bridge"]
        counts = Counter()

        def add(key, standard, value, cell=None):
            delta = value - standard if value is not None and standard is not None else None
            if delta is not None:
                status = "相符" if abs(delta) < 0.005 else "异值"
            elif standard is None and value is None and cell and cell.get("excluded"):
                status = "有据排除"
            else:
                status = "未覆盖"
            counts[status] += 1
            results.append(
                [
                    code,
                    key,
                    standard,
                    value,
                    delta,
                    status,
                    (cell or {}).get("page"),
                    (cell or {}).get("evidence"),
                    paper["document"]["source"],
                ]
            )

        for group, keys in GROUPS.items():
            for key, val in zip(keys, raw[group], strict=True):
                cell = paper["cells"].get(key)
                add(group + "." + key, val, (cell or {}).get("value"), cell)
        for name, value in h.items():
            if isinstance(value, (int, float)):
                add("history." + name, value, (paper["history"] or {}).get(name))
        for name, value in b.items():
            if isinstance(value, (int, float)):
                add("bridge." + name, value, (paper["bridge"] or {}).get(name))
        for k, v in ref["rou"].items():
            key = "use_right_asset_dep" if k == "cf_supplement" else "rou_" + k
            cell = paper["cells"].get(key)
            add("rou." + k, v, (cell or {}).get("value"), cell)
        for k, v in ref["capital"].items():
            key = "opening.shares" if k == "opening_shares" else k
            cell = paper["cells"].get(key)
            add("capital." + k, v, (cell or {}).get("value"), cell)
        # 独立明细逐列比较，不能用总额吻合替代每列结果。
        parts = [c for k, c in paper["cells"].items() if k.startswith("excluded_cash.")]
        for i, (name, v) in enumerate(b["excluded_cash"].items()):
            cell = parts[i] if i < len(parts) else None
            add("excluded_cash." + name, v, (cell or {}).get("value"), cell)
        for k, v in b.get("outside_bridge", {}).items():
            cell = paper["cells"].get("oth_non_cur_fin_assets")
            add(k, v, (cell or {}).get("value"), cell)
        totals[code] = dict(counts)
    dest.mkdir(exist_ok=True, parents=True)
    table(
        dest / "comparison.csv",
        ["代码", "字段", "人工", "自动", "自动减人工", "结论", "页", "证据", "原件"],
        results,
    )
    atomic_json(dest / "comparison.json", dict(at=now(), counts=totals, rows=results))
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("base", "isolated", "dest"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    print(compare(args.base, args.isolated, args.dest))
