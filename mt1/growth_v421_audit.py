"""在工作簿副本生成新求值任务；对照使用冻结分片，不运行经营模型。"""

import csv
import json
from shutil import copyfile
from openpyxl import load_workbook
from .growth_v421 import DOC, DATA
from . import growth_v421_sheet as sheet
from .research_work import lock
from .value_v216 import dispatch

STAGE = "sheet-r2"
COPY = DATA / STAGE / "副本.xlsx"


def jobs(xs, old):
    wb = load_workbook(COPY)
    for code, x in xs.items():
        s = wb[x["name"]]
        cells = {a.coordinate: a.value for row in s for a in row if a.value is not None}
        cells["B26"] = s["B26"].value
        z = old[code]
        scenario = {
            "默认": {},
            "回代" if z["inverse"] else "无根正推量": {
                "B26": (z["inverse"] or [z["cases"]["正推"]])[0]["rows"][1]["qty"]
            },
            "延收": {"B33": 15},
            "费用+1pp": {"B34": cells["B34"] + 0.01},
            "费用-1pp": {"B34": cells["B34"] - 0.01},
            "费用+50pp": {"B34": cells["B34"] + 0.5},
            "零增长": {"B28": 0},
            "回报等于折现": {"B24": 0.1},
            "g等于折现": {"B28": 0.1},
            "g超过折现": {"B28": 0.11},
            "回报为零": {"B24": 0},
            "回报低于g": {"B24": 0.01},
        }
        yield code, dict(cells=cells, scenarios=scenario)
    wb.close()


def run():
    xs = json.loads((DOC / "输入.json").read_text())
    old = {
        c: json.loads((DATA / "terminal36/results" / (c + ".json")).read_text())
        for c in xs
    }
    with lock(DATA, blocking=False):
        COPY.parent.mkdir(exist_ok=True)
        if not COPY.exists():
            copyfile(DOC / "长期421.xlsx", COPY)
        result = dispatch(
            DATA, STAGE, sheet, jobs(xs, old), version="mt1.growth.4.21.sheet2"
        )
        report(xs, old, result)


def reference(x, base, label):
    """用原年度台账做独立差额桥；不引用工作簿公式或估值函数。"""
    delta = {"费用+1pp": 0.01, "费用-1pp": -0.01, "费用+50pp": 0.50}.get(label, 0)
    days = 15 if label == "延收" else 0
    previous_wc = x["base"] * x["wc"]
    peak = x["base"]
    pv = x["explicit"] + x["bridge"]
    expected = {}
    for i, a in enumerate(base["rows"], 40):
        # 无根时也测试B26，反解29年取中点，不再按产能截断
        qty = a["qty"]
        if i == 40 and label == "无根正推量":
            qty = (x["q"] + base["rows"][1]["qty"]) / 2
        sales = a["sales"] + (qty - a["qty"]) * a["price"]
        physical = a["physical"] + (qty - a["qty"]) * x["asp"]
        build = max(0, physical - peak) * x["kf"]
        peak = max(peak, physical)
        op = sales * (a["margin"] - delta)
        tax = x["tax"] * max(0, op)
        profit = op - tax
        wc = sales * (x["wc"] + days / 365)
        fcf = profit - build - wc + previous_wc
        previous_wc = wc
        pv += fcf / 1.1 ** (i - 37)
        for key, val in {
            "N": a["margin"] - delta,
            "O": op,
            "AA": tax,
            "P": profit,
            "U": fcf,
            "W": sales * (a["expense"] / a["sales"] + delta),
            "Q": wc,
            "H": qty,
            "L": sales,
            "R": build,
        }.items():
            expected[key + str(i)] = val
    # 无增长或新增回报等于资本成本时，终值应恰为末期利润的十倍
    factor = (
        10 if label in ("零增长", "回报等于折现") else (1 - 0.02 / x["return35"]) / 0.08
    )
    expected["B37"] = profit * factor / 1.1**9
    expected["B38"] = (pv + expected["B37"]) / (x["shares"] * x["fx"])
    return expected


def report(xs, old, result):
    receipts = []
    for c, x in xs.items():
        z = old[c]
        res = result[c]
        for label, values in res["values"].items():
            valid = label not in ("g等于折现", "g超过折现", "回报为零", "回报低于g")
            if valid:
                path = z["inverse"][0] if label == "回代" else z["cases"]["正推"]
                ref = reference(x, path, label)
                err = max(abs(values[k] - val) for k, val in ref.items())
                quote = {
                    "默认": path["value"],
                    "回代": x["price"],
                    "延收": z["cases"]["延收"]["value"],
                }.get(label, ref["B38"])
                diff = abs(values["B38"] - quote)
                if err > 1e-7 or diff > 1e-9:
                    raise ArithmeticError((c, label, err, diff))
            else:
                if not all(values[k] == "#N/A" for k in ("B37", "B38", "D38")):
                    raise ValueError((c, label))
                quote = "#N/A"
                diff = err = None
            receipts.append(
                [
                    x["name"],
                    label,
                    res["host"],
                    res["computed_at"],
                    len(values),
                    values["B38"],
                    quote,
                    diff,
                    err,
                    values["B37"],
                    *[values[k + "41"] for k in ("W", "O", "AA", "P", "U")],
                ]
            )
    with (DOC / "副本求值.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            "公司 情景 主机 计算UTC 公式数 B38 对照 每股绝对差 台账最大绝对差 B37 30费用 30EBIT 30税 30NOPAT 30FCFF".split()
        )
        w.writerows(receipts)
    data = {
        k: [
            json.loads(p.read_text()) for p in sorted((DATA / STAGE / k).glob("*.json"))
        ]
        for k in ("hosts", "runs")
    }
    data["overrides"] = {
        c: json.loads((DATA / STAGE / "inputs" / (c + ".json")).read_text())["facts"][
            "scenarios"
        ]
        for c in xs
    }
    (DOC / "复核运行.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    run()
