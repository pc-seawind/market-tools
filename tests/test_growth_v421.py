import csv
import json
import unittest

from openpyxl import load_workbook
from mt1.growth_v421 import DOC, inputs
from mt1.growth_v421_worker import terminal, roots, evaluate, plan
from mt1.value_outlook import pending


def rows(name):
    with (DOC / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def independent(car, target=None):
    # 不读模型配置、输出或求值器；从原始量价复建两个行业
    if car:
        q = 60
        price = 227 / 10.0975
        past = 4730.429724931914
        wc, k = 0.14112495079404075, 0.06874798261182152
        pv = 40.79919208713844 + 1129.388559746496
        denom = 257.418657 * 0.85475
        r = 0.13
        need = 1300 * (1900 / 1300) * 0.3 * 0.16
    else:
        q = 595 * 50.46 / 278.28
        price = 278.28 / 50.46
        past = 595
        wc, k = 0.9785706468352308, 0.05934324424330681
        pv = -185.11012975156484 - 1.2964444874058574
        denom = 6.28854008
        r = 0.15
        need = 400 * 2.5 * 0.7 * 0.23
    peak = past
    for t in range(1, 8):
        f = max(0, t - 2) / 5
        if car:
            units = (1900 + 350 * f) * 0.30 * (0.16 + 0.04 * f)
            extra = (
                1823.14528 * 1.01**t
                + 1086.13096 * 1.04**t
                + 378.0094 * 1.05**t
                + (46.95276 + 47.3426) * 1.02**t
            )
            rate = 0.058809676301053534 + 0.01 * min(2, t) - 0.01 * f
            factor = 0.98
        else:
            units = (1000 + 600 * f) * 0.7 * (0.23 + 0.02 * f)
            extra = 0
            rate = 0.39158971911041707 + 0.0075 * min(2, t) - 0.06 * f
            factor = 0.96
        units *= target / need if target is not None else 1
        if t == 1:
            units = (units + q) / 2
        revenue = units * price * factor**t + extra
        real = units * price + extra
        profit = revenue * rate * 0.8
        pv += (profit - (revenue - past) * wc - k * max(0, real - peak)) / 1.1 ** (
            t + 2
        )
        peak = max(real, peak)
        past = revenue
    pv += profit * (1 - 0.02 / r) / 0.08 / 1.1**9
    return pv / denom


class Long(unittest.TestCase):
    def test_independent(self):
        for car, expected, z, quote in [
            (False, 328.10538887038, 460.13881890552, 841.47),
            (True, 17.89555247826, 254.67106611612, 23.98),
        ]:
            self.assertAlmostEqual(independent(car), expected)
            self.assertAlmostEqual(independent(car, z), quote)

    def test_contract(self):
        frozen = json.loads((DOC / "输入.json").read_text())
        self.assertEqual(len(frozen), 8)
        for c, x in inputs():
            self.assertEqual(
                x, {k: v for k, v in frozen[c].items() if k != "model_version"}
            )
            self.assertAlmostEqual(
                x["base"], sum(x["rest"].values()) + x["asp"] * x["q"]
            )
            self.assertAlmostEqual(evaluate(x, "平")["value"], x["r2"])
            for a in plan(x, "正推"):
                self.assertLessEqual(a["qty"], min(a["cap"], a["sam"]))
        self.assertEqual(set(frozen["00992.HK"]["rest"]), {"ISG", "其余净额含抵销"})
        self.assertAlmostEqual(frozen["00992.HK"]["shares"], 157.23317759)
        self.assertAlmostEqual(frozen["00992.HK"]["fx"], 0.12757081878152893)

    def test_invest(self):
        self.assertAlmostEqual(terminal(20, 0.03, 0.1), 200)
        self.assertLess(terminal(20, 0.03, 0.08), 200)
        self.assertEqual(terminal(-1, 0, 0.1), -10)
        with self.assertRaises(ValueError):
            terminal(2, 0.1, 0.2)
        for c, x in inputs():
            base = evaluate(x)
            self.assertLess(evaluate(x, "成本")["value"], base["value"])
            delay = evaluate(x, "延收")
            self.assertAlmostEqual(
                sum(a["dwc"] - b["dwc"] for a, b in zip(delay["rows"], base["rows"])),
                base["rows"][-1]["sales"] * 15 / 365,
            )
            self.assertAlmostEqual(
                base["tv"],
                terminal(base["rows"][-1]["nopat"], 0.02, x["return35"]) / 1.1**9,
            )
            for a in base["rows"]:
                self.assertAlmostEqual(
                    a["free"], a["nopat"] + a["da"] - a["capex"] - a["dwc"]
                )

    def test_reverse(self):
        self.assertEqual(roots([], lambda z: z + 1), [])
        self.assertEqual(len(roots([(1, 0), (0, 1)], lambda z: abs(z - 1) - 0.5)), 2)
        self.assertEqual(roots([], lambda z: 0), [(0, None, "区间")])
        quotes = {r["name"]: float(r["price"]) for r in rows("对照")}
        for r in rows("反解"):
            if r["公司"] == "德福科技":
                self.assertEqual(r["解"], "无解")
            else:
                self.assertAlmostEqual(float(r["回代"]), quotes[r["公司"]])

    def test_reuse(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as t:
            area = Path(t)
            (area / "results").mkdir()
            (area / "results/A.json").write_text("{}")
            self.assertEqual(pending(area, ["A", "B"]), ["B"])
        self.assertEqual(len(rows("年度")), 47 * 7)
        wb = load_workbook(DOC / "长期421.xlsx", read_only=True)
        self.assertEqual(len(wb.sheetnames), 8)
        for s in wb:
            self.assertEqual(s["B38"].value, "=(B20+SUM(V40:V46)+B37+B21)/B22/B23")
            self.assertEqual(
                s["B25"].value,
                next(x["price"] for c, x in inputs() if x["name"] == s.title),
            )
            self.assertEqual(s["A46"].value, 2035)
        wb.close()
