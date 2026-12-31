"""V4.23 单独入口：历史批先完成；以登记结果发布，不触发旧模型。"""

from itertools import product
from shutil import copyfile
from . import growth_v421_sheet as sheet, growth_v423_paths as paths
from .growth_v423_book import build
from .growth_v423_history import history
from .growth_v423_sources import DOC, DATA, lock, read, save
from .value_v216 import dispatch
from .data import atomic_json


def publish(xs, results):
    bridge, terms, annual, inverse, grid = [], [], [], [], []
    for code, v in results.items():
        name = xs[code]["name"]
        price = xs[code]["price"]
        states = v["states"]

        def value(title, key="原股本每股"):
            return states[title]["terminal"][key]

        base = value("422")
        adv = value("优势") - base
        second = value("项目") - base
        synergy = value("按期") - base - adv - second
        for title, data in states.items():
            terms.append(
                dict(
                    公司=name,
                    情景=title,
                    年=2036,
                    **data["terminal"],
                    相对422=value(title) - base,
                )
            )
            for r in data["years"]:
                annual.append(dict(公司=name, 情景=title, **r))
        for label, sol in v["inverse"].items():
            net = value("按期", "35外收")
            inverse.append(
                dict(
                    公司=name,
                    门槛=label,
                    目标=price if label == "覆盖" else base + adv,
                    净外收=net,
                    额外所需毛利=net * sol["m"] - (net * v["gm"])
                    if sol["m"] is not None
                    else None,
                    **sol,
                )
            )

        def vals(key):
            return [value(k, key) for k in ("按期", "延期", "退出")]

        raw = vals("原股本每股")
        issued = vals("新增融资后每股")
        bridge.append(
            dict(
                公司=name,
                冻结价=price,
                原422=base,
                优势=adv,
                项目独立=second,
                交互=synergy,
                按期=raw[0],
                延期=raw[1],
                退出=raw[2],
                融资影响=issued[0] - raw[0],
                按期融资后=issued[0],
                延期融资后=issued[1],
                退出融资后=issued[2],
                未赋权上界=max(raw),
                覆盖="无解" if max(raw) < price else "见条件",
                相对原判断="同侧"
                if all((k >= price) == (base >= price) for k in raw)
                else "有跨线",
            )
        )
        for p, d in product((0, 0.25, 0.5, 0.75, 1), (0, 0.5, 1)):
            w = paths.weights(p, d)

            def mix(v):
                return sum(a * b for a, b in zip(v, w, strict=True))

            grid.append(
                dict(
                    公司=name,
                    按期=p,
                    非按期中延期=d,
                    延期=w[1],
                    退出=w[2],
                    原股本=mix(raw),
                    融资后=mix(issued),
                    原股本门槛=paths.threshold(raw, price, d),
                    融资后门槛=paths.threshold(issued, price, d),
                )
            )
    for key, rows in [
        ("瀑布", bridge),
        ("路径", annual),
        ("稳态", terms),
        ("毛利反求", inverse),
        ("条件网格", grid),
    ]:
        save(key, rows)
    copyfile(DATA / "可调423.xlsx", DOC / "可调423.xlsx")


def receipts():
    report = {}
    for stage in ("history", "paths"):
        base = DATA / stage
        report[stage] = {
            k: [read(p) for p in sorted((base / k).glob("*.json"))]
            for k in ("hosts", "runs", "errors")
        }
        report[stage]["records"] = [
            {
                k: readout[k]
                for k in (
                    "code",
                    "host",
                    "seconds",
                    "computed_at",
                    "received_at",
                    "version",
                )
            }
            for p in sorted((base / "results").glob("*.json"))
            for readout in [read(p)]
        ]
    atomic_json(DOC / "设备.json", report)


def run():
    with lock(DATA, blocking=False):
        history()
        xs = read(DOC.parent / "growth-v421/输入.json")
        results = dispatch(
            DATA,
            "paths",
            sheet,
            build(xs),
            layers=(paths,),
            version="mt1.growth.4.23.paths",
        )
        publish(xs, results)
        receipts()


if __name__ == "__main__":
    run()
