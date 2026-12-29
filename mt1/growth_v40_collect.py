"""只取历史回款、现金转化、截点股数；复用原台账。"""

import sys
from pathlib import Path
from .value_evidence import fetch
from .research_work import read, lock


def collect(root):
    sample = {
        p["ticker"]: p["held"]
        for p in read(root.parent / "growth-v37/run/states.json")
        if p["group"] in ("memory", "optics", "server", "board")
    }
    with lock(root / "cash", blocking=False):
        for c, h in sample.items():
            src = root / "cash" / (c + ".json")
            fields = "ts_code,end_date,report_type,ann_date,f_ann_date,c_fr_sale_sg"
            if not h:
                fields += ",n_cashflow_act,c_pay_acq_const_fiolta"
            data = fetch(
                src,
                "cashflow",
                ts_code=c,
                start_date="20140101",
                end_date="20261228",
                report_type="1",
                fields=fields,
            )
            print(c, len(data["rows"]), flush=True)
            if h:
                snap = fetch(
                    root / "cash" / (c + "-snapshot.json"),
                    "daily_basic",
                    ts_code=c,
                    trade_date="20261229",
                    fields="ts_code,trade_date,close,total_share,total_mv",
                )
                print(snap["rows"], flush=True)


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
