"""R2 读本增量。样本可用性、基档与压力结果各自表达。"""

from collections import defaultdict, Counter

from .research_work import read
from .value_v213 import table
from .value_v216_r2 import VERSION, counts
from .value_v216 import VERSION as PREVIOUS


def amount(label, value, reason):
    if value is not None and value != "":
        return f"{label}{float(value):.4f}"
    return label + ("失败：" + reason if reason else "缺值")


def window_text(x):
    title = f"{x['key']} {x['slot']} 样本{x['status']}"
    if x["status"] == "上市不足":
        return title + "，" + x["reason"]
    return (
        title
        + "，"
        + amount("基档", x["value"], x["reason"])
        + "，"
        + amount(
            "联合亦" if x["reason"] and x["联合_missing"] else "联合",
            x["联合"],
            x["联合_missing"],
        )
    )


def describe(rows):
    s = counts(rows)
    states = "、".join(k + str(v) for k, v in s["status"].items())
    note = ""
    resolutions = Counter(r["resolution"] for r in rows)
    if n := resolutions["同向只计一次"]:
        note = f"，其中{n}项九月同源同向只计一次"
    if n := resolutions["反向替换"]:
        note = f"，其中{n}项末年及稳态由九月专项扣减改为相对扣前回摆（不是再叠加）"
    return f"{len(rows)}项（{states}），覆盖{s['covers']}、相对原压力翻转{s['flips']}{note}。"


def project(root, view, notes):
    folder = root / "annex"
    revision = read(folder / "revision.json")
    summary = view["summary"]
    summary.update(version=VERSION, revision=revision)
    summary["capital"].update(
        scenarios=revision["cycle"]["after"]["status"],
        low=revision["low"]["after"]["status"],
    )
    view.update(model_version=VERSION)
    msg = (
        view["text"].replace(PREVIOUS, VERSION)
        + " 资本市值用于债权重，DCF股权现值用于每股值。基档与联合分别列元/股或缺因。"
        + "末期回摆和长短期对照："
        + describe(table(folder / "cycle.csv"))
        + "低资本成本补充："
        + describe(table(folder / "low.csv"))
    )
    for section in (view, view["capital"], view["condition"], view["recheck"]):
        section.update(version=VERSION, text=msg)
        for obj in section["items"].values():
            obj["text"] = obj["text"].replace(PREVIOUS, VERSION)
    items = view["capital"]["items"]
    for label in ("windows", "cycle", "low"):
        path = folder / (label + ".csv")
        grouped = defaultdict(list)
        for i, row in enumerate(table(path), 2):
            grouped[row["code"]].append(dict(row, csv_row=i))
        for code, rows in grouped.items():
            obj = items[code]
            obj[label + "216"] = dict(source=str(path), rows=rows)
            if label == "windows":
                prefix = obj["text"].split("；资本原窗按组去重：", 1)[0]
                obj["text"] = (
                    prefix
                    + "；资本原窗按组去重："
                    + "；".join(map(window_text, rows))
                    + "。"
                )
            else:
                obj["text"] += (
                    "经营末期条件" if label == "cycle" else "低资本成本补充"
                ) + describe(rows)
    for code, obj in items.items():
        if code in notes:
            obj["text"] += notes[code] + "退出及联算见 exit.csv、joint.csv。"
        if "phase216" in obj:
            obj["text"] += "半年经营：" + obj["phase216"]["phase"] + "。"
    return view
