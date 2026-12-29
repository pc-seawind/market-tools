"""增长和经营超额能否同时保留：收入、回报与再投资联合求解。"""

import sys
from statistics import mean
from pathlib import Path
from collections import Counter, defaultdict
from .growth_v411_panel import annual411, clean411
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .growth_v48 import write48
from .research_work import read, lock
from .data import atomic_json
from .value_note_source import now
from .value_v216 import dispatch
from . import growth_v416_worker as rent

V = "mt1.growth.4.16"


def prepare416(root):
    panel, _ = annual411(root)
    cuts = defaultdict(list)
    for row in table(DOC / "growth-v40/scope.csv"):
        cuts[row["ticker"]].append(int(row["year"]))

    def margin(r):
        return (r["operating"] - max(r["operating"], 0) * 0.2) / r["s"]

    def intensity(r):
        return (r["pfa"] + r["wc"]) / r["s"]

    rows = []
    for code, series in panel.items():
        for y, r in series.items():
            cutoff = str(y + 1) + "0630"
            if "operating" not in r or "pfa" not in r or r["at"] > cutoff:
                continue
            for j in range(1, 4):
                nxt = series.get(y + j, {})
                if (
                    "operating" not in nxt
                    or "pfa" not in nxt
                    or not clean411(cuts, code, y, y + j)
                ):
                    break
                if nxt["at"] <= cutoff or nxt["at"] > "20261228":
                    continue
                rows.append(
                    dict(
                        company=code,
                        group=r["group"],
                        held=r["held"],
                        year=y,
                        opened=r["at"],
                        cut=cutoff,
                        length=j,
                        closed=nxt["at"],
                        p=margin(r),
                        k=intensity(r),
                        p1=margin(nxt),
                        k1=intensity(nxt),
                        s=r["s"],
                        end_s=nxt["s"],
                        skipped=r["skipped"],
                        last_skip=nxt["skipped"],
                    )
                )
    plans = read(root / "path/plan.json")["jobs"]
    holds = table(root / "path/duration.csv")
    for code, series in panel.items():
        own = [r for r in rows if r["company"] == code]
        group = series[2025]["group"]
        history = [
            r
            for r in rows
            if r["company"] != code
            and not r["held"]
            and r["group"] == group
            and r["length"] == 1
        ]
        job = dict(test=own, history=history)
        if code in plans:
            p = plans[code]
            b = next(
                r
                for r in read(root / f"path/jobs/results/{code}.json")["annual"]
                if r["case"] == "link" and r["year"] == 2028
            )
            job.update(
                plan=dict(
                    **b,
                    price=p["price"],
                    units=p["units"],
                    bridge=p["bridge"],
                    c27=p["cash"],
                    rho=p["rho"],
                ),
                minimum={
                    r["w"]: int(r["hold"])
                    for r in holds
                    if r["ticker"] == code
                    and r["capital"] == "sep26"
                    and r["hold"]
                    and int(r["hold"]) > 0
                },
            )
        if own or "plan" in job:
            yield code, job


def summary416(records):
    for held in (True, False):
        for group in ("all", "memory", "server", "board", "optics"):
            for years in range(1, 4):
                cells = [
                    r
                    for r in records
                    if r["length"] == years
                    and r["held"] == held
                    and (r["group"] == group or group == "all")
                    and "err" in r
                ]
                if not cells:
                    continue
                by = defaultdict(list)
                for r in cells:
                    by[r["company"]].append(r)
                record = dict(
                    held=held, group=group, years=years, n=len(cells), issuers=len(by)
                )
                for key in ("err", "flat", "zero"):
                    record[key] = mean(abs(r[key]) for r in cells)
                    record["equal_" + key] = mean(
                        mean(abs(r[key]) for r in q) for q in by.values()
                    )
                yield record


def run(root):
    dest = root / "rent"
    with lock(dest, blocking=False):
        done = dest / "published.json"
        if done.exists():
            print(read(done))
            return
        spec = dest / "spec.json"
        if not spec.exists():
            atomic_json(
                spec,
                dict(
                    at=now(),
                    version=V,
                    interpretation="4.11–15后做的交叉检验，无新数据。只计A股。企业单位收入超额 e=N/S−w×k，N为扣正利润20%税的核心经营代理，k是期末近似经营资本/收入。公司整体并非项目级回报。",
                    sample="持股不训练，异公司同组年度 e 过原点递推；2018年起，首次公开日不晚于次年6月末，历史目标前1/2/3年与当时持平及超额清零比。缺列、已知合并断点不拼接。负 e 保留，估计系数不在[0,1]不作衰退定价。",
                    new="以原28年假设为起点，收入按28增速或同行对数增速留存延续5、10或原价格临界年数，再持平。先投入资本。2029年起全部单位收入的超额按比例缩减至零，反求覆盖原价的最低留存；另设存量不变而新增每笔超额仅保留L年，求L。不向已算模型回写。",
                ),
            )
        res = dispatch(dest, "units", rent, list(prepare416(root)), version=V)
        lengths = {}
        for key in ("tests", "stress", "paths"):
            items = [dict(ticker=t, **r) for t, v in res.items() for r in v[key]]
            lengths[key] = len(items)
            write48(dest / (key + ".csv"), items)
            if key == "tests":
                write48(dest / "scores.csv", list(summary416(items)))
        receipt = dict(
            closed=now(),
            version=V,
            n=len(res),
            hosts=Counter(x["host"] for x in res.values()),
            rows=lengths,
        )
        atomic_json(done, receipt)
        print(receipt)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
