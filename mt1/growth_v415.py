"""两年联动、扩产持续期与周期高毛利半衰期的独立对照。"""

import sys
from pathlib import Path
from collections import Counter
from .data import atomic_json
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .growth_v48 import write48
from .research_work import read, lock
from .value_note_source import now
from .value_v216 import dispatch
from . import (
    growth_v411_fit as ols,
    growth_v412_worker as inv,
    growth_v415_worker as stress,
)

V = "mt1.growth.4.15"


def cases415(root):
    targets = read(DOC / "growth-v411/triggers.json")
    first = table(DOC / "growth-v43/rebase/paths.csv")
    plans = read(root / "path/plan.json")["jobs"]
    for c, z in plans.items():
        if z["kind"] != "gross":
            continue
        prior = read(root / "check/panel/inputs" / (c + ".json"))["facts"]
        second = next(
            v
            for v in read(root / "path/jobs/results" / (c + ".json"))["annual"]
            if v["year"] == 2028 and v["case"] == "link"
        )
        old = []
        for r in first:
            if r["method"] == "replay" and r["ticker"] == c and r["cash"]:
                old.append(
                    dict(
                        peer=r["peer"],
                        vintage=r["vintage"],
                        gm_date=r["gm_date"],
                        last=r["last"],
                        **{
                            k: float(r[k])
                            for k in (
                                "s0",
                                "sales",
                                "margin",
                                "net",
                                "cash",
                                "core",
                                "g",
                            )
                        },
                    )
                )
        yield (
            c,
            dict(
                plan=z,
                training=prior["training"],
                first=old,
                second=second,
                target=targets.get(c),
            ),
        )


def run(root):
    out = root / "duration"
    with lock(out, blocking=False):
        done = out / "published.json"
        if done.exists():
            print(read(done))
            return
        if not (out / "spec.json").exists():
            atomic_json(
                out / "spec.json",
                dict(
                    version=V,
                    registered=now(),
                    joint="同公司同年交集，复用已算的27年各样本收入利润和资金，过到28年时保留各自费率，叠加相邻年度的同比和毛利变化差。无报告走年度关系；不是重启旧观察。",
                    growth="2028年后5/10/20年，利润率与资本强度保持28年水平，增长对数每年剩固定比例，窗口后无增长。求刚好覆盖原价所需的最低留存比例。",
                    high="独立的毛利回落，27后固定收入或固定销售成本，超出历史中位的毛利指数消退，按10%及两档对照反求留存斜率。非连续年数折算。",
                    goals="固定26/27，单独替换最后一期目标，假设此后不增长。激励考核不当订单。",
                    interpretation="已阅历史结果，不是事前独立样本。港股无匹配，保留自身渠道。",
                ),
            )
        jobs = dispatch(
            out, "scenarios", ols, list(cases415(root)), layers=(inv, stress), version=V
        )
        pieces = {
            k: [r for v in jobs.values() for r in v[k]]
            for k in ("linked", "means", "fade", "memory", "omit", "goals")
        }
        for k, rows in pieces.items():
            write48(out / (k + ".csv"), rows)
        result = dict(
            version=V,
            closed=now(),
            hosts=Counter(v["host"] for v in jobs.values()),
            counts={k: len(v) for k, v in pieces.items()},
        )
        atomic_json(done, result)
        print(result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
