"""不用经营模型或公式生成器，直接以卡/车原始假设推导。"""

import csv
import json
import unittest
from pathlib import Path
from openpyxl import load_workbook
from mt1.growth_v421_sheet import evaluator

D = Path("docs/growth-v422")
OLD = D.parent / "growth-v421"


def read(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def independent(x, delta, share, price):
    car = x["name"] == "小米集团"
    if car:
        asp = 227 / 10.0975
        q0 = 60
        cost = 18342161218.39432 / 22700000000
        start, end, access = 1900, 2250, 0.3
        loss, markup, add, fee = 0.03, 0.13, 0.10, 0.01
    else:
        asp = 278.28 / 50.46
        q0 = 595 / asp
        cost = 1458428612.81 / 3530828294.64
        start, end, access = 1000, 1600, 0.7
        loss, markup, add, fee = 0.08, 0.20, 0.14, 0.015
    wc = x["base"] * x["wc"]
    cap = x["base"]
    pv = x["explicit"] + x["bridge"]
    for t in range(1, 8):
        f = t / 7
        late = max(0, t - 2) / 5
        total = start + (end - start) * late - 120 * (t == 1)
        target = 0.16 + 0.04 * late if car else 0.23 + 0.02 * late
        if t == 1:
            target = (q0 + start * access * target) / (2 * total * access)
        opened = 1 - (1 - 0.15 * f) * (1 - 0.10 * f)
        pool = total * (
            (access + (1 - access) * opened) * (1 - loss * f) + access * 0.09 * f
        )
        y = 1 - 0.06 * f * (1 - f)
        capacity = q0 * 1.30 ** min(2, t) * (1.10 if car else 1.12) ** max(0, t - 2)
        qty = min(pool * min(1, target * share), capacity * y * (0.95 + 0.05 * f))
        line = asp * (0.98 if car else 0.96) ** t * qty
        others = (
            1823.14528 * 1.01**t
            + 1086.13096 * 1.04**t
            + 378.0094 * 1.05**t
            + 94.29536 * 1.02**t
            if car
            else 0
        )
        sales = others + line * price * (1 + markup * f) * (
            1 - f * min(0.05, (1 - cost) * 0.25)
        )
        burden = x["expense"] - x["scale"] * min(1, t / 2)
        raw = (line + others) * (1 - x["normal"] - x["expense"] + x["fade"] * late)
        op = (
            sales * (1 - burden - fee * f + delta)
            - raw
            - line * (add * f + cost * (1 / y - 1 - 0.015 * f))
        )
        after = op - 0.2 * max(op, 0)
        plant = max(cap, qty * asp + others)
        nw = sales * (x["wc"] + 15 / 365)
        pv += (after - (plant - cap) * x["kf"] * 1.1 - nw + wc) / 1.1 ** (2 + t)
        wc, cap = nw, plant
    pv += after * (1 - 0.02 / (x["return35"] - 0.01)) / 0.08 / 1.1**9
    return pv / x["shares"] / x["fx"]


class Test422(unittest.TestCase):
    def test_independent(self):
        xs = json.loads((OLD / "输入.json").read_text())
        for c in ["01810.HK", "688256.SH"]:
            x = xs[c]
            v = next(r for r in read(D / "对照.csv") if r["公司"] == x["name"])
            self.assertAlmostEqual(independent(x, 0, 1, 1), float(v["演进"]))
            for p in read(D / "反解.csv"):
                if p["公司"] != x["name"]:
                    continue

                def fn(m):
                    return independent(x, m, float(p["份额倍"]), float(p["净价倍"]))

                self.assertAlmostEqual(fn(float(p["率差"])), x["price"])
                # 独立割线，区间跨税点时继续迭代
                a, b = 0, 0.01
                for _ in range(8):
                    if abs(fn(b) - x["price"]) < 1e-9:
                        break
                    a, b = b, b + (x["price"] - fn(b)) * (b - a) / (fn(b) - fn(a))
                self.assertAlmostEqual(b, float(p["率差"]))

    def test_book(self):
        wb = load_workbook(D / "代际422.xlsx")
        old = {r["name"]: float(r["正推"]) for r in read(OLD / "对照.csv")}
        rows = read(D / "副本求值.csv")
        self.assertEqual(len(rows), 192)
        for s in wb:
            q = {r["测试"]: r for r in rows if r["公司"] == s.title}
            b = q["默认"]
            get = evaluator(
                {
                    cell.coordinate: cell.value
                    for row in s
                    for cell in row
                    if cell.value is not None
                }
            )
            self.assertAlmostEqual(get("B40"), float(b["每股"]))
            self.assertAlmostEqual(float(q["关闭"]["每股"]), old[s.title])
            for label in ["非法g", "非法回报"]:
                self.assertEqual(q[label]["每股"], "#N/A")
            for label in ["重合", "内部全抵", "零新客市场"]:
                self.assertLess(float(q[label]["SAM"]), float(b["SAM"]))
            self.assertEqual(float(q["重合"]["区域净"]), 0)
            self.assertEqual(float(q["负经营"]["税"]), 0)
            self.assertLess(float(q["负经营"]["每股"]), 0)
            self.assertEqual(float(q["零税"]["税"]), 0)
            self.assertAlmostEqual(
                float(q["研发加点"]["经营"]), float(b["经营"]) - 0.01 * float(b["收入"])
            )
            self.assertAlmostEqual(
                float(q["延收60"]["营运"]) - float(b["营运"]),
                45 * float(b["收入"]) / 365,
            )
            self.assertLess(float(q["延收60"]["每股"]), float(b["每股"]))
            self.assertAlmostEqual(
                float(b["募资后"]),
                (get("B19") * get("B40") + get("B42") / get("B18"))
                / (get("B19") + get("B43")),
            )
            self.assertAlmostEqual(float(q["加股"]["每股"]) * 1.1, float(b["每股"]))
            self.assertAlmostEqual(float(q["性能翻倍"]["每股"]), float(b["每股"]))
            self.assertAlmostEqual(
                float(q["零增长"]["终值PV"]), get("B46") / 0.1 / 1.1**9
            )
            self.assertAlmostEqual(
                float(q["平价回报"]["终值PV"]), get("B46") / 0.1 / 1.1**9
            )
            self.assertAlmostEqual(
                float(q["折现升"]["终值PV"]),
                get("B46") * (1 - 0.02 / get("B45")) / 0.10 / 1.12**9,
            )
            self.assertAlmostEqual(float(q["容量减半"]["可交"]), float(b["可交"]) / 2)

    def test_all(self):
        inv = read(D / "反解.csv")
        self.assertEqual(len(inv), 40)
        self.assertTrue(any("无解" in r["结论"] for r in inv))
        self.assertTrue(any("带内" in r["结论"] for r in inv))
        for r in inv:
            self.assertLess(abs(float(r["误差"])), 1e-6)
        tax = {
            x["name"]: x["tax"]
            for x in json.loads((OLD / "输入.json").read_text()).values()
        }
        for r in read(D / "年度.csv"):
            self.assertAlmostEqual(
                float(r["量"]), min(float(r[k]) for k in ["可交", "意向", "SAM"])
            )
            self.assertAlmostEqual(
                float(r["旧收入"]) + float(r["新收入"]), float(r["核心"])
            )
            self.assertAlmostEqual(
                float(r["税"]), tax[r["公司"]] * max(0, float(r["经营"]))
            )
        for stage in json.loads((D / "运行.json").read_text()).values():
            self.assertEqual(stage["runs"][-1]["new"], 0)
            self.assertEqual(len(stage["items"]), 8)

    def test_replay_and_bridges(self):
        history = read(D / "同样本现金MAE.csv")
        self.assertEqual(sum(int(a["样本"]) for a in history), 497)
        baseline = {
            (r["name"], r["year"]): r
            for r in read(OLD / "年度.csv")
            if r["case"] == "正推"
        }
        for r in read(D / "年度.csv"):
            if r["路径"] == "关闭":
                for k, v in [
                    ("收入", "sales"),
                    ("现金", "free"),
                    ("利润率", "margin"),
                    ("现金余额", "balance"),
                    ("营运", "wc"),
                    ("量", "qty"),
                ]:
                    self.assertAlmostEqual(
                        float(r[k]), float(baseline[r["公司"], r["年"]][v])
                    )
            self.assertAlmostEqual(
                float(r["核心毛利"])
                + float(r["集团锚差（含余部）"])
                + float(r["反解降本额"])
                - float(r["费用"]),
                float(r["经营"]),
            )
            self.assertLessEqual(float(r["SAM"]), float(r["TAM"]))
        for r in read(D / "对照.csv"):
            self.assertAlmostEqual(
                float(r["演进"]),
                sum(
                    float(r[k])
                    for k in ["原值", "代际", "市场", "竞争", "投入", "终值", "交互"]
                ),
            )

    def test_original_receipts(self):
        from collections import Counter

        xs = json.loads((OLD / "输入.json").read_text())
        stages = json.loads((D / "运行.json").read_text())
        self.assertEqual(set(stages), {"r1", "audit", "mix"})
        for stage in stages.values():
            self.assertEqual(stage["errors"], [])
            self.assertEqual(set(stage["items"]), set(xs))
            self.assertEqual(sum(r["new"] for r in stage["runs"]), 8)
            probes = stage["hosts"][0]
            self.assertFalse(probes["wsl"]["eligible"])
            hosts = Counter(a["host"] for a in stage["items"].values())
            self.assertEqual(hosts, stage["runs"][0]["results"])
            self.assertEqual(sorted(hosts.values()), [2, 3, 3])
            self.assertEqual(
                set(hosts), {r["host"] for r in probes.values() if r["eligible"]}
            )

    def test_revised_copy(self):
        from shutil import copyfile
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "副本.xlsx"
            copyfile(D / "代际422.xlsx", p)
            wb = load_workbook(p)
        refs = {(r["公司"], r["路径"]): float(r["每股"]) for r in read(D / "稳态.csv")}
        years = {(r["公司"], r["路径"], int(r["年"])): r for r in read(D / "年度.csv")}
        paths = read(D / "反解.csv")
        seen = set()
        for s in wb:
            cols = {a.value: a.column_letter for a in s[49]}
            cells = {
                a.coordinate: a.value for row in s for a in row if a.value is not None
            }
            options = {"演进": {}}
            for r in paths:
                if r["公司"] == s.title:
                    options[r["路径"]] = {
                        "B14": float(r["份额倍"]),
                        "B15": float(r["净价倍"]),
                        "B16": float(r["率差"]),
                    }
            self.assertEqual(len(options), 6)
            for path, patch in options.items():
                get = evaluator({**cells, **patch})
                self.assertAlmostEqual(get("B40"), refs[s.title, path], places=9)
                for i in range(50, 57):
                    key = (s.title, path, get("A" + str(i)))
                    seen.add(key)

                    def value(k):
                        return get(cols[k] + str(i))

                    self.assertAlmostEqual(value("毛利勾稽差"), 0, places=9)
                    self.assertAlmostEqual(
                        value("反解降本额"), get("B16") * value("收入"), places=9
                    )
                    self.assertAlmostEqual(
                        value("核心毛利")
                        + value("集团锚差（含余部）")
                        + value("反解降本额"),
                        value("收入") - value("成本"),
                        places=9,
                    )
                    for k in ["反解降本额", "集团锚差（含余部）", "成本", "经营"]:
                        self.assertAlmostEqual(value(k), float(years[key][k]), places=9)
        self.assertEqual(len(seen), 336)
