"""冻结 R2 业务分支，独立计算 2029–35。"""

import csv
import json
from pathlib import Path
from . import growth_v421_worker as worker
from .value_v216 import dispatch
from .research_work import lock

DATA = Path.home() / "work/data/market-tools/growth-v421"
DOC = Path("docs/growth-v421")
OLD = DOC.parent / "growth-v420"

# 产品、切片、基价、市场、含量、密度增速、可参与、30/35份额、两段产能爬坡、年降、费用摊薄、竞争侵蚀、终端回报、周期传导
CONFIG = {
    "寒武纪": (
        "合并篮子",
        1,
        278.28 / 50.46,
        [2025, 400, 1000, 1600],
        1,
        0,
        0.70,
        0.23,
        0.25,
        0.30,
        0.12,
        -0.04,
        0.015,
        0.06,
        0.15,
        0,
    ),
    "腾景科技": (
        "精密光学",
        0.20,
        18 * 525749156.746 / 675000000 / 26600,
        [2025, 1900, 10000, 18000],
        8,
        0,
        0.6,
        0.25,
        0.28,
        0.32,
        0.15,
        -0.03,
        0.03,
        0.02,
        0.12,
        0,
    ),
    "小米集团": (
        "汽车",
        1,
        227 / 10.0975,
        [2025, 1300, 1900, 2250],
        1,
        0,
        0.30,
        0.16,
        0.20,
        0.30,
        0.10,
        -0.02,
        0.02,
        0.01,
        0.13,
        0,
    ),
    "德明利": (
        "固态硬盘",
        0.5,
        0.06,
        [2025, 27870, 27900, 29000],
        1,
        0.12,
        0.55,
        0.135,
        0.14,
        0.16,
        0.09,
        -0.07,
        0.005,
        0.035,
        0.10,
        0.25,
    ),
    "兆易创新": (
        "存储芯片",
        0.10,
        0.004,
        [2025, 126100, 125000, 130000],
        1,
        0.10,
        0.55,
        0.11,
        0.125,
        0.15,
        0.09,
        -0.06,
        0.008,
        0.04,
        0.14,
        0.23,
    ),
    "工业富联": (
        "前五",
        0.25,
        200,
        [2026, 200, 400, 600],
        1,
        0,
        0.65,
        0.15,
        0.17,
        0.35,
        0.12,
        -0.03,
        0.004,
        0.009,
        0.11,
        0,
    ),
    "德福科技": (
        "锂电",
        1,
        215.4628656 / 18.4,
        [2025, 94, 200, 290],
        1,
        0,
        0.80,
        0.13,
        0.13,
        0.13,
        0.08,
        0,
        0.004,
        0.006,
        0.08,
        0,
    ),
    "联想集团": (
        "ISG",
        0.4,
        30,
        [2026, 200, 400, 600],
        1,
        0,
        0.55,
        0.06,
        0.07,
        0.25,
        0.10,
        -0.03,
        0.006,
        0.006,
        0.11,
        0,
    ),
}
KEYS = "part slice asp market usage density access share30 share35 ramp late erosion scale fade return35 beta".split()


def readfile(name):
    with (OLD / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def inputs():
    old = {a["name"]: a for a in readfile("输入")}
    for name, params in CONFIG.items():
        a = old[name]
        c = a["code"]

        def selected(key):
            return [
                r
                for r in readfile("r2/" + key)
                if r["code"] == c and r["case"] == "业务"
            ]

        (v,) = selected("对照")
        rows = selected("经营")
        end = rows[-1]
        x = dict(zip(KEYS, params, strict=True))
        parts = {
            r["part"]: float(r["revenue"]) * 4e-8
            for r in selected("产品")
            if r["period"] == "28Q4"
        }
        main = parts[x["part"]] * x["slice"]
        if x["slice"] == 1:
            del parts[x["part"]]
        else:
            parts[x["part"]] -= main
        base = float(end["sales"]) * 4e-8
        wc = (
            float(end["stock"])
            + float(end["ar"])
            + float(end["pre"])
            - float(end["ap"])
        ) / 1e8
        cash = gap = 0
        for row in rows:
            cash += float(row["free"]) / 1e8
            gap = max(gap, -cash)
        x.update(
            {k: float(a[k]) for k in ("kf", "tax", "expense", "normal", "fx", "price")}
        )
        x.update(
            name=name,
            code=c,
            explicit=float(v["explicit"]) / 1e8,
            bridge=float(a["bridge"]) / 1e8,
            shares=float(a["shares"]) / 1e8,
            base=base,
            q=main / x["asp"],
            rest=parts,
            wc=wc / base,
            cash28=cash,
            gap28=gap,
            r2=float(v["value"]),
            run=float(a["run"]) / 1e8,
            cycle=[0.85, 0.95, 1.12, 1, 0.87, 1.05, 1] if x["beta"] else [1] * 7,
            linked=sorted(
                set(parts).intersection(
                    {"固态硬盘", "嵌入式存储", "内存条", "移动存储", "存储芯片"}
                )
            ),
            legacy={
                "手机": 0.01,
                "互联网": 0.05,
                "IoT及生活消费": 0.04,
                "精密光学": 0.05,
                "光测试": 0.09,
                "光纤": 0.06,
            },
        )
        yield c, x


def run():
    with lock(DATA, blocking=False):
        results = dispatch(
            DATA, "terminal36", worker, inputs(), version="mt1.growth.4.21.1"
        )
        frozen = {
            c: json.loads((DATA / "terminal36/inputs" / (c + ".json")).read_text())[
                "facts"
            ]
            for c in results
        }
        from .growth_v421_report import publish

        publish(frozen, results)


if __name__ == "__main__":
    run()
