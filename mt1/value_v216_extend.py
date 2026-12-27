"""独立追加低资本成本组；旧分部修正和旧路径不重演。"""

from pathlib import Path
import sys
from . import value_v216_cycle, value_v216_low
from .value_v216 import dispatch
from .value_v216_capital import FOCUS
from .value_v214_annex import excerpts
from .value_v214_projection import archived
from .value_range_report import csv_rows
from .value_v213 import table
from .research_work import lock, read
from .value_daily import ROOT
from .data import atomic_json

LOW = {
    "000715.SZ": ("零售收缩，收入降6.65%、成本降6.33%", "9:39-42 13:33-42"),
    "002999.SZ": ("农资流通增收、批零毛利率降0.42个百分点", "10:42-47 14:43-54"),
    "000852.SZ": ("上游开支回落、回款和汇兑承压；合同口径仍为条件", "13:13-29 14:5-14"),
    "000529.SZ": ("生猪与冻品分化、稳态非正，留失败", "9:15-36 13:1-30"),
}


def run(root):
    if root.resolve().is_relative_to(ROOT):
        raise ValueError("仅独立目录")
    dest = root / "annex"
    if (dest / "phase-links.json").exists():
        return
    context = archived(dest, "context")
    keys = {r["code"]: r for r in table(dest / "windows.csv") if r["slot"] == "3Y全窗"}
    notes = {}

    def jobs():
        for c, (phase, ranges) in (FOCUS | LOW).items():
            key = keys[c]["key"]
            saved = read(root / f"cycle/inputs/{key}.json")["facts"]
            x = read(
                root.parent
                / f"value-v2/financial/user-reset-20260911T120928Z/v25/workpapers/{c}.json"
            )
            cells = {
                k: v
                for k, v in x["cells"].items()
                if k
                in (
                    "operate_profit",
                    "n_income",
                    "revenue",
                    "n_cashflow_act",
                    "c_pay_acq_const_fiolta",
                )
            }
            doc = x["document"]
            notes[c] = dict(
                phase=phase,
                doc=doc,
                cells=cells,
                details=excerpts({"H": doc}, ["H:" + z for z in ranges.split()]),
                history=context[key]["hist"],
                key=key,
                low=c in LOW,
            )
            yield (
                c,
                dict(
                    cells=cells,
                    low=c in LOW,
                    periods=saved["periods"],
                    cases=saved["cases"] if c in LOW else [],
                    shares=saved["shares"],
                    price=saved["price"],
                    pool3=float(keys[c]["pool3"]) if keys[c]["pool3"] else None,
                    pool5=float(keys[c]["pool5"]) if keys[c]["pool5"] else None,
                ),
            )

    out = dispatch(
        root, "supplement", value_v216_cycle, jobs(), layers=(value_v216_low,)
    )
    for c, v in out.items():
        notes[c].update(pairs=v["pairs"], host=v["host"], received_at=v["received_at"])
    csv_rows(dest / "low.csv", [x for v in out.values() for x in v["paths"]])
    atomic_json(dest / "phase-links.json", notes)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    with lock(root, blocking=False):
        run(root)
