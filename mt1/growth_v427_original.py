"""开发期从PDF文本读取合并表本期列，独立重建动量判定和H1创新。"""

import json
import re
import csv
from collections import defaultdict
from .growth_v427_papers import PAPER, CASES
from .growth_v427_sources import DOC, table, save
from .growth_v427_verify import check, winner


def extract(row, comparable=False):
    blob = (PAPER / "pdf" / (row["doc"] + ".txt")).read_text()
    lines = blob.split("\n")

    def cell(name, start):
        for n in range(start, len(lines)):
            if not re.search(name, re.sub(r"\s+", "", lines[n])):
                continue
            for j in range(n, n + 4):
                tokens = re.findall(r"\(?-?\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?", lines[j])
                if tokens:
                    col = (
                        2
                        if row["code"] == "600066"
                        and row["q"] == "3"
                        and label == "利润表"
                        else 0
                    ) + int(comparable)
                    s = tokens[col]
                    value = float(s.strip("()").replace(",", "")) * (
                        -1 if s.startswith("(") else 1
                    )
                    return (
                        value,
                        1 + sum(line.count("\f") for line in lines[: j + 1]),
                        j + 1,
                    )
            raise ValueError((name, row["doc"], lines[n]))
        raise ValueError((name, row["doc"]))

    out = dict(row, column="上年比较列" if comparable else "本期列")
    mult = 1000 if row["code"] == "002594" and int(row["year"]) >= 2022 else 1
    out["unit"] = "CNY千元" if mult == 1000 else "CNY元"
    for label, pairs in [
        ("利润表", [("s", r"^(其中：|一、)营业收入"), ("op", r"^[二三]、营业利润")]),
        (
            "现金流量表",
            [("cfo", "经营活动产生的现金流量净额"), ("buy", "购建固定资产、无形资产")],
        ),
    ]:
        heading = (
            "合并"
            + ("年初到报告期末" if row["q"] == "3" and row["code"] != "600066" else "")
            + label
        )
        pos = next(
            i
            for i, line in enumerate(lines)
            if re.fullmatch(
                r"[0-9、.（）一二三四五六七八九]*[、.]?" + heading,
                re.sub(r"\s+", "", line),
            )
        )
        for key, pattern in pairs:
            val, p, n = cell(pattern, pos)
            out.update(
                {
                    key: val * mult / 1e8,
                    key + "_raw": val,
                    key + "_page": p,
                    key + "_line": n,
                }
            )
    return out


def reconstruct(c, rows, books):
    def v(y, q):
        x = rows[y, q]
        return [x["s"], x["op"], x["cfo"] - x["buy"]]

    def single(y, q):
        return [a - b for a, b in zip(v(y, q), v(y, q - 1))] if q > 1 else v(y, q)

    path = [single(2021, 1)]
    a = path[0]
    b = single(2020, 1)
    g = a[0] / b[0] - 1
    acc = g - (single(2020, 4)[0] / single(2019, 4)[0] - 1)
    for i in range(1, 16):
        prev = single(2020, i + 1) if i < 4 else path[i - 4]
        decay = 0.5 ** ((i - 1) // 4)
        sales = prev[0] * (1 + decay * max(-0.5, min(0.5, g + 0.5 * acc)))
        path.append(
            [sales]
            + [
                sales * (prev[j] / prev[0] + 0.5 * decay * (a[j] / a[0] - b[j] / b[0]))
                for j in (1, 2)
            ]
        )
    obs = single(2021, 2)
    diff = [u - p for u, p in zip(obs, path[1])]
    updated = [a, obs] + [
        [z + e * 0.5 ** (1 + (j - 2) // 4) for z, e in zip(path[j], diff)]
        for j in range(2, 16)
    ]
    assert len(books) == 2
    for values, bk in zip((path, updated), books):
        for a1, a2 in zip(values, json.loads(bk["path"])):
            for j, k in zip(a1, a2):
                check(j, k, c)
    growth = (v(2024, 4)[0] / v(2021, 4)[0]) ** (1 / 3) - 1
    net = sum(v(y, 4)[2] for y in range(2022, 2025))
    return dict(
        code=c,
        yoy=g,
        acc=acc,
        first=winner(path),
        expected=path[1],
        q2=obs,
        diff=diff,
        updated=winner(updated),
        g3=growth,
        cash3=net,
        hc=int(growth >= 0.15 and net > 0),
    )


def main():
    records = []
    cases = []
    books = defaultdict(list)
    with (DOC / "动态.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if (
                r["method"] == "动态"
                and r["id"].endswith(":20210630")
                and r["reason"] in ("初始", "新报")
            ):
                books[r["id"][:6]].append(r)
    for c in CASES:
        data = {}
        for row in table(DOC / "索引.csv"):
            if row["code"] == c:
                rec = extract(row)
                data[int(row["year"]), int(row["q"])] = rec
                records.append(rec)
        if c == "600066":
            for y, q in [(2020, 3), (2020, 4), (2021, 1)]:
                r = next(
                    r
                    for r in table(DOC / "索引.csv")
                    if r["code"] == c and int(r["year"]) == y and int(r["q"]) == q
                )
                rec = extract(r, True)
                records.append(rec)
                data[y - 1, q] = rec
        result = reconstruct(c, data, books[c][:2])
        print(result, flush=True)
        cases.append(result)
    save("原件页码", records)
    save("原件穿透", cases)


if __name__ == "__main__":
    main()
