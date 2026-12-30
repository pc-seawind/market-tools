"""协调端只读收割。"""

import csv
import json
from statistics import mean, correlation
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from .growth_v418_r2_book import sheet
from .growth_v419 import CODES, root, dest, read
from .research_work import lock


def scores(tests):
    for h in range(1, 9):
        for metric in ["cash", "op"]:
            rows = [r for r in tests if r["metric"] == metric and r["h"] == h]
            covered = [v for v in rows if "full" in v]
            rec = dict(h=h, metric=metric, total=len(rows), n=len(covered))
            for k in ["flat", "season", "full", "noD", "noS", "noZ", "noC"]:
                if covered:
                    rec[k] = mean(abs(v[k] - v["actual"]) for v in covered) / 1e8
                    rec[k + "_hits"] = sum(
                        (v[k] - v["last"]) * (v["actual"] - v["last"]) > 0
                        for v in covered
                    )
            yield rec


def leads(signals, x):
    hist = {v["i"]: v for v in x["hist"]}
    for h in range(1, 9):
        for y in ["AL0", "gm"]:
            for name in ["gap", "z", "c"]:
                pairs = []
                for f in signals:
                    t = int(f["origin"][:4]) * 4 + int(f["origin"][-1]) - 1
                    if t + h not in hist:
                        continue
                    if y == "AL0":
                        if not x["al"]:
                            continue
                        change = x["al"][str(t + h)] / x["al"][str(t)] - 1
                    else:
                        a, b = hist[t], hist[t + h]
                        change = a["cost"] / a["sales"] - b["cost"] / b["sales"]
                    pairs.append(
                        (f["d"] - f["s"] if name == "gap" else f[name], change)
                    )
                if len(pairs) >= 3:
                    yield dict(
                        h=h, y=y, x=name, n=len(pairs), corr=correlation(*zip(*pairs))
                    )


def formulas(ws, x, r):
    sheet(ws, x, r)
    f = r["signals"][-1]
    for col, k in zip("UVWX", "dszc"):
        ws[col + "1"] = k
        ws[col + "2"] = f[k]
    for n in range(5, ws.max_row + 1):
        if ws[f"A{n}"].value not in ("base", "stress"):
            continue
        for col, k in zip("UVWXY", ["衰减", "采购滞后", "售指", "购指", "库存覆盖"]):
            ws[col + str(n)] = k
        for i in range(9):
            j = n + i + 1
            ws[f"U{j}"] = 2 ** (-max(0, i - 1) / 2) if i else 0
            ws[f"V{j}"] = 2 ** (-(i - 2) / 2) if i >= 2 else 0
            ws[f"W{j}"] = f"=EXP($F$2*B{j}+0.25*($U$2-$V$2)*U{j})"
            ws[f"X{j}"] = f"=EXP($G$2*B{j}+0.1*$X$2*V{j})*(1+C{j})"
            ws[f"Y{j}"] = f"=$H$2*(1+0.25*$W$2*U{j})"
            ws[f"E{j}"] = f"=EXP($E$2*{i + 1}/4+0.2*$U$2*U{j})"
            ws[f"F{j}"] = f"=$A$2*W{j}*E{j}"
            ws[f"H{j}"] = f"=MAX(0,E{j}*(1+Y{j})-G{j})"
            ws[f"I{j}"] = f"=H{j}*$B$2*X{j}"


def physical(ws):
    ws.append("中国11月万吨 产量 进口 出口 可用量 独立消费假设 库存变化要求".split())
    for j, d in enumerate([380, 395, 410], 2):
        ws.append(["S1/S2", 379, 19, 3.2, f"=B{j}+C{j}-D{j}", d, f"=E{j}-F{j}"])
    ws.append(["社会样本S3", "前月附近", "12月3", "样本变化"])
    ws.append(["万吨", 46.3, 35.4, "=C6-B6"])
    ws.append(
        "全球26Q3 百万台 同比 DRAM假设GB NAND假设GB DRAM_EB NAND_EB 持平所需含量增幅".split()
    )
    for j, row in enumerate(
        [
            ["手机", 254.7, -0.2, 12, 344],
            ["PC", 62.7, -0.201, 33, 792],
            ["服务器", 5.52, 0.307, 1774, 24193],
        ],
        8,
    ):
        ws.append(row + [f"=B{j}*D{j}/1000", f"=B{j}*E{j}/1000", f"=1/(1+C{j})-1"])
    ws.append("S14千片/年 类型 GB/片 模拟供给EB 原表需求EB 潜在余缺EB".split())
    for j, row in enumerate(
        [
            [24387, "26E_DRAM", 2000, 54],
            [24660, "27E_DRAM", 2500, 68],
            [16571, "26E_NAND", 70000, 1352],
            [17682, "27E_NAND", 90000, 1856],
        ],
        12,
    ):
        ws.append(row[:3] + [f"=A{j}*C{j}/1000000", row[3], f"=D{j}-E{j}"])


def export():
    base = root / "six"
    book = Workbook()
    book.remove(book.active)
    physical(book.create_sheet("实物边界"))
    tables = {}

    def add(k, rows):
        tables.setdefault(k, []).extend(dict(code=c, **v) for v in rows)

    for c in CODES:
        x = read(base / "inputs" / f"{c}.json")["facts"]
        r = read(base / "results" / f"{c}.json")
        sub = read(root / "cases/results" / f"{c}.json")
        add("情景边界", sub["rows"])
        add("失误回看", [v for v in sub["review"] if v["h"] <= 1])
        add(
            "回执",
            [
                {
                    k: sub[k]
                    for k in (
                        "version",
                        "computed_at",
                        "seconds",
                        "host",
                        "received_at",
                    )
                }
            ],
        )
        formulas(book.create_sheet(x["a"]["name"]), x, r)
        for k, key in [("逐笔", "tests"), ("驱动", "signals"), ("反解消融", "effects")]:
            add(k, r[key])
        add("期限", scores(r["tests"]))
        add("领先", leads(r["signals"], x))
        add(
            "回执",
            [
                {
                    k: r[k]
                    for k in (
                        "version",
                        "computed_at",
                        "seconds",
                        "host",
                        "received_at",
                    )
                }
            ],
        )
        for case, scenario in r["paths"].items():
            add("季度", [dict(case=case, **v) for v in scenario["path"]])
            price = x["a"]["price"]
            for v in scenario["values"]:
                add(
                    "估值",
                    [
                        dict(
                            case=case,
                            branch=v["branch"],
                            price=price,
                            v=v["v"],
                            coverage=v["v"] / price,
                            margin=1 - price / v["v"],
                            pv=v["pv"],
                            tv=v["tv"],
                            terminal=v["rows"][-1]["n"],
                        )
                    ],
                )
                add(
                    "年度",
                    [
                        dict(case=case, branch=v["branch"], year=2027 + i, **row)
                        for i, row in enumerate(v["rows"])
                    ],
                )
    for key in ["months", "bits"]:
        tables[key] = read(dest / (key + ".json"))
    for k, rows in tables.items():
        keys = list(dict.fromkeys(k for v in rows for k in v))
        with (dest / (k + ".csv")).open("w", encoding="utf-8-sig") as out:
            w = csv.DictWriter(out, keys, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        ws = book.create_sheet(k)
        ws.append(keys)
        for v in rows:
            ws.append([v.get(k) for k in keys])
        ws.auto_filter.ref = ws.dimensions
    for ws in book:
        ws.freeze_panes = "B2"
        for cell in ws[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="115E59")
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 19
    book.save(dest / "周期.xlsx")
    (dest / "运行.json").write_text(
        json.dumps(
            {
                stage + "-" + k: [
                    read(p) for p in sorted((root / stage / k).glob("*.json"))
                ]
                for stage in ["six", "cases"]
                for k in ["hosts", "runs"]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    with lock(root / "six", blocking=False):
        export()
