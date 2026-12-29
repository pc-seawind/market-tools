"""独立研究包导出。只读各环节已有产物，不派发模型、不再取数。"""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from .growth_v34 import DOC
from .growth_v48 import write48
from .research_work import read


STAGES = {
    "check": ("panel", "design.json"),
    "path": ("jobs", "plan.json"),
    "frontier": ("work", "registered.json"),
    "joint": ("paths", "design.json"),
    "duration": ("scenarios", "spec.json"),
    "rent": ("units", "spec.json"),
}
DEST = DOC / "growth-v411"


def distribute(root):
    log = read(root / "history/done.json")
    trail = []
    info = dict(
        queries=len(log["sources"]),
        requested_rows=sum(r["n"] for r in log["sources"]),
        series_completed=log["finished"],
        hk_prior=2,
        hk_new=14,
        base_dates="财报与卖方截面20261228；价格、换汇20261229；研究20261230",
        preexisting="V4.10的221份报告登记、2027经营假设与权益桥。该目录不包含原报告全文或账户资料。",
        work={},
        notes=[
            "4.12初次分片均已返回；首轮汇总访问了非存储股不适用的周期表，修正汇总后直接用原8份结果。没有重算。",
            "4.15首次5090经跳转握手超时，未开始计算；只补688195.SH的一件，保留首次错误回执。",
            "4.16首轮返回缺少分片公司代码，收割失败，无一组已接收；补返回字段和测试，只续这批未入库项。任务表只计有效交回件。",
        ],
    )
    for k in ["facts", *STAGES]:
        src = root / k
        folder = DEST / k
        folder.mkdir(exist_ok=True)
        for p in sorted(src.glob("*.csv")):
            shutil.copyfile(p, folder / p.name)
        info["work"][k] = read(src / "published.json")
        if k not in STAGES:
            continue
        hoststage, spec = STAGES[k]
        m = read(src / spec)
        if k == "path":
            m.pop("jobs")
        (folder / spec).write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n")
        for p in sorted((src / hoststage / "results").glob("*.json")):
            a = read(p)
            trail.append(
                dict(
                    stage=k,
                    ticker=a["code"],
                    host=a["host"],
                    version=a["version"],
                    calculated=a["computed_at"],
                    received=a["received_at"],
                    seconds=a["seconds"],
                )
            )
        info["work"][k]["runs"] = [
            read(f) for f in sorted((src / hoststage / "runs").glob("*.json"))
        ]
    write48(DEST / "tasks.csv", trail)
    info.update(hosts=dict(Counter(r["host"] for r in trail)), completed=len(trail))
    (DEST / "receipt.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n"
    )
    print(info["hosts"], len(trail))


if __name__ == "__main__":
    distribute(Path(sys.argv[1]))
