"""只取第二批未决的原值变动或续行，原空栏保留。"""

from decimal import Decimal
import re

if __package__:
    from .value_range_tables import number, record, nature, ap_split


def gross(lines):
    def last(key):
        return number(lines[key]["raw"][-1])

    add = last("add") if lines["add"]["raw"] else Decimal(0)
    removed = last("remove") if lines["remove"]["raw"] else Decimal(0)
    if min(add, removed) < 0 or last("start") + add - removed != last("end"):
        return dict(gap="原值首尾与增加、减少不平")
    return dict(
        increase=float(add),
        deduction=float(removed),
        basis="原值合计增减与两端闭合；空栏按不另列处理。增加额中新增租赁占比未知，限无抵销、无未列行条件。",
    )


def roll(pages):
    lines = {}
    title = False
    for pg, s in pages.items():
        for i, line in enumerate(s.splitlines(), 1):
            label = "".join(line.split())
            if label.endswith("使用权资产情况") or re.fullmatch(
                r"\d+、使用权资产", label
            ):
                title = True
            elif title and "一、账面原值" in label:
                lines["heading"] = record(int(pg), i, line)
            elif "heading" in lines:
                for k, name in zip(
                    ("start", "add", "remove", "end"),
                    ("期初余额", "本期增加金额", "本期减少金额", "期末余额"),
                ):
                    if name in label:
                        lines[k] = record(int(pg), i, line)
                if "end" in lines or "累计折旧" in label:
                    if (
                        set(lines) == {"heading", "start", "add", "remove", "end"}
                        and lines["start"]["raw"]
                        and lines["end"]["raw"]
                    ):
                        return dict(lines=lines, **gross(lines))
                    return dict(lines=lines, gap="使用权原值合计缺列")
    return dict(lines=lines, gap="未圈定完整原值表")


def detail(pages, locations, total):
    rows = []
    for loc in locations:
        parts = [record(p, i, pages[str(p)].splitlines()[i - 1]) for p, i in loc]
        token = "".join("".join(s["evidence"].split()) for s in parts)
        raw = [v for r in parts for v in r["raw"]]
        for v in raw:
            token = token.replace(v, "")
        rows.append(
            dict(
                parts[0],
                components=parts,
                raw=raw,
                row=token,
                kind="合计" if token == "合计" else nature(token, False),
            )
        )
    # 只处理经读页确认为首列单值或双空的五份；原始空白不改写，且每列残差必须为零。
    split = ap_split(
        [dict(r, raw=r["raw"] + ["0.00"] * (2 - len(r["raw"]))) for r in rows],
        total,
        [],
    )
    return dict(
        ap_rows=rows,
        breakdown=split,
        exclusion="应付首列期末，空栏不列，逐列明细和=附注合计=合并表",
    )


def calculate(x, flow, perpetuity):
    r = dict(code=x["code"])
    if x["lease"]:
        r["roll"] = roll(x["lease"])
    if x["locations"]:
        r.update(detail(x["pages"], x["locations"], x["total"]))
    return r
