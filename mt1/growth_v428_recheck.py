"""仅供研发复核：从已交付表分发原值比较，不调行情、拟合、开账或旧批。"""

from collections import defaultdict
from . import growth_v428_verdict as verdict
from .growth_v428_verdict import path_result, reported_result
from .growth_v425_dispatch import dispatch
from .growth_v428_sources import DOC, R2, ROOT, table, read, save


def jobs():
    labels = [x for x in table(DOC / "分母.csv") if x["hc"]]
    refs = {
        k
        for x in labels
        for group in x["actual_refs"].split(";")
        for k in group.split(",")
    }
    fields = dict(
        s="revenue",
        op="operate_profit",
        cfo="n_cashflow_act",
        buy="c_pay_acq_const_fiolta",
    )
    records = {
        r["ref"]: r
        for root in (DOC, R2)
        for r in table(root / "原行.csv")
        if r["ref"] in refs
    }
    items = defaultdict(lambda: dict(labels=[], paths=[], openings=[]))
    for x in labels:
        years = []
        for group in x["actual_refs"].split(";"):
            row = {}
            for k, field in fields.items():
                # 复核引用的同版同值多行只取一次，不按引用数加总。
                (row[k],) = {
                    records[i][field] for i in group.split(",") if records[i][field]
                }
            years.append(row)
        items[x["code"]]["labels"].append((x["id"], years, x["hc"], x["status"]))
    for x in table(DOC / "时点.csv"):
        if x["path"]:
            items[x["code"]]["paths"].append(
                (x["id"] + ":" + x["horizon"], x["path"], x["动态"])
            )
    for c, b in read(DOC / "事前.json")["books"].items():
        o = b["observation"]
        items[c]["openings"].append(
            (o["id"], o["fixed_path"], str(o["original"]["decision"]))
        )
    yield from sorted(items.items())


def calculate(item):
    import json
    from decimal import Decimal

    out = dict(
        code=item["code"],
        labels=0,
        mature=0,
        paths=0,
        unscored=0,
        openings=0,
        flips=0,
        eligibility_changes=0,
        changes=[],
    )

    def compare(key, old, actual, sales, cash):
        # 独立用小数乘法校对，不复用生产分数或浮点开根结果。
        expected = (
            None
            if min(sales) <= 0
            else int(sales[-1] >= sales[0] * Decimal("1.15") ** 3 and cash > 0)
        )
        v = actual.get("decision")
        if v != expected:
            raise ValueError((key, v, expected))
        prev = int(old) if old else None
        if v != prev:
            out["changes"].append([key, prev, v])
            out["eligibility_changes" if prev is None or v is None else "flips"] += 1

    for key, years, old, status in item["labels"]:
        out["labels"] += 1
        out["mature"] += status == "成熟"
        sales = [Decimal(x["s"]) for x in years]
        cash = sum(Decimal(x["cfo"]) - Decimal(x["buy"]) for x in years[1:])
        compare(key, old, reported_result(years, "YTD"), sales, cash)
    for tag in ("paths", "openings"):
        for key, raw, old in item[tag]:
            out[tag if old else "unscored"] += 1
            path = json.loads(raw) if tag == "paths" else raw
            sales = [
                sum(Decimal(str(x[0])) for x in path[i : i + 4])
                for i in range(0, 16, 4)
            ]
            cash = sum(Decimal(str(x[2])) for x in path[4:])
            compare(key, old, path_result(path), sales, cash)
    return out


def admissions(folder):
    # 原准入记录保留在本机，只发布锁数及本任务的 CPU 占用。
    for p in sorted((folder / "hosts").glob("*.json")):
        for device, info in read(p).items():
            locks = info.pop("leases").splitlines()
            yield dict(
                at=p.stem,
                device=device,
                **info,
                visible_locks=len(locks),
                mt1_cpu_busy=any(x.endswith("/.mt1-v25-cpu.lock") for x in locks),
            )


def main():
    stage = "r2-impact"
    rows = dispatch(ROOT, stage, verdict, jobs(), layers=(calculate,), version="428.R2")
    save("R2影响", rows.values())
    save("R2准入", admissions(ROOT / stage))
    save("R2批次", (read(p) for p in sorted((ROOT / stage / "runs").glob("*.json"))))
    print(
        {
            k: sum(r[k] for r in rows.values())
            for k in (
                "labels",
                "mature",
                "paths",
                "unscored",
                "openings",
                "flips",
                "eligibility_changes",
            )
        }
    )


if __name__ == "__main__":
    main()
