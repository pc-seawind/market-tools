import unittest

from openpyxl import load_workbook

from mt1.growth_v420 import OUT, facts, table
from mt1.growth_v420_market import event, revisions
from mt1.growth_v420_worker import invert, replay, settle


def rows(name):
    return table("growth-v420/" + name + ".csv")


class Research(unittest.TestCase):
    def test_frozen(self):
        self.assertEqual(
            {x["ticker"] for x in table("growth-v411/path/inputs.csv")}, set(facts)
        )
        self.assertEqual(len(rows("主机")), 8)
        self.assertEqual(len(rows("季度")), 8 * 9 * 10)
        for r in rows("输入"):
            self.assertEqual(
                float(r["price"]),
                float(
                    next(
                        a["price"]
                        for a in table("growth-v411/path/inputs.csv")
                        if a["ticker"] == r["code"]
                    )
                ),
            )

    def test_missing_late_restatement(self):
        a = dict(i=8099, q="2024Q4", visible="2025-03-31", inv=2, ar=1, op=-1, capex=2)
        b = dict(a, i=8098, q="2024Q3", visible="2025-06-01")
        x = dict(
            hist=[a, b], tests=[dict(anchor=a["q"], origin="2025Q1", cut="2025-03-31")]
        )
        self.assertEqual(replay(x), [])
        b["visible"] = "2025-01-01"
        self.assertEqual(replay(x)[0]["new"], -3)
        del a["op"]
        with self.assertRaises(KeyError):
            replay(x)

    def test_cash_and_reverse(self):
        for r in rows("季度"):

            def f(k):
                return float(r[k])

            self.assertAlmostEqual(
                f("receipt") - f("paid") - f("fee") - f("tax") - f("fixed"),
                f("free"),
                delta=0.001,
            )
            self.assertAlmostEqual(
                f("ending") + f("cost"), f("opening") + f("purchase"), delta=0.001
            )
        for r in rows("反解"):
            price = next(
                float(x["price"]) for x in rows("输入") if x["code"] == r["code"]
            )
            self.assertAlmostEqual(float(r["check"]), price)
        with self.assertRaises(ValueError):
            invert(1, 1, 1, 1, 1, 0, 0)
        self.assertEqual(settle(60, 2, 1, 1, 15), (25, 50, 2))

    def test_org(self):
        a = dict(
            code="x",
            org="a",
            broker="a",
            year=2027,
            id="1",
            date="20261102",
            eps=-1,
            p1=10,
        )
        b = dict(a, id="2", date="20261112", eps=2)
        self.assertEqual(
            len(list(revisions([a, a, b, b, dict(a, year=2028), dict(b, org="b")]))), 1
        )
        self.assertIsNone(event({"20260101": 1}, "20250101")["move"])

    def test_independent(self):
        # 9M - H1 自行复原当季成本，不调用生产预测
        for code, s, c in [
            (
                "001309.SZ",
                28555260110.13 - 16910558920.73,
                16756129362.04 - 8941551072.89,
            ),
            (
                "601138.SH",
                (941414498 - 557860645) * 1000,
                (874704333 - 517969798) * 1000,
            ),
        ]:
            r = next(r for r in rows("输入") if r["code"] == code)
            tax = float(r["tax"])
            quarterly = (s - c - s * float(r["expense"])) * (1 - tax)
            pv = quarterly * sum(1.1 ** (-i / 4) for i in range(1, 9))
            tv = 4 * s * float(r["normal"]) * (1 - tax) / 0.121
            target = (pv + tv + float(r["bridge"])) / float(r["shares"])
            recorded = next(
                float(a["value"])
                for a in rows("反解")
                if a["code"] == code and a["case"] == "基准"
            )
            self.assertAlmostEqual(recorded, target, places=5)

    def test_book_and_hk(self):
        wb = load_workbook(OUT / "经营桥.xlsx")
        for r in rows("输入"):
            s = wb[r["name"]]
            for i in (5, 19):
                self.assertIn("SUM", s[f"H{i}"].value)
                self.assertEqual(s[f"A{i + 2}"].value, "26Q4")
                self.assertEqual(s[f"A{i + 10}"].value, "28Q4")
                self.assertIsNone(s[f"X{i + 2}"].value)
        ln = wb["联想集团"]
        self.assertAlmostEqual(1 / ln["K2"].value, 7.8388, delta=0.001)
        self.assertAlmostEqual(
            130909 * 0.2386462170895061 + 137500 * (1 - 0.2386462170895061),
            135927.082783,
            places=5,
        )
        self.assertEqual(ln["J2"].value, 12826044682 + 1229930495 + 1667342582)
        self.assertEqual(
            sum([17365018, 11344809, 3076623, -1548893]) * 1000, ln["A2"].value
        )

    def test_reentry_and_baskets(self):
        import json

        for stage, receipt in json.loads((OUT / "运行.json").read_text()).items():
            self.assertEqual(receipt["runs"][-1]["new"], 0)
            self.assertEqual(
                sum(receipt["runs"][0]["results"].values()),
                3 if stage == "annual" else 8,
            )
        from collections import defaultdict

        totals = defaultdict(float)
        for r in rows("产品"):
            totals[r["code"], r["case"], r["q"]] += float(r["sales"])
        for r in rows("季度"):
            if r["case"] in ("基准", "压力", "增量"):
                self.assertAlmostEqual(
                    totals[r["code"], r["case"], r["q"]], float(r["sales"]), delta=0.001
                )
        self.assertFalse(
            any(
                r["code"] == "001309.SZ" and r["origin"] == "2026Q2"
                for r in rows("逐笔")
            )
        )

    def test_order_periods(self):
        for r in rows("输入"):
            sales = [
                float(a["sales"]) for a in rows("订单门槛") if a["code"] == r["code"]
            ]
            self.assertEqual(len(sales), 9)
            self.assertAlmostEqual(sum(sales[1:5]), float(r["sales"]), delta=0.01)
            self.assertAlmostEqual(sum(sales[5:]), float(r["base_s"]), delta=0.01)

    def test_annual_clock(self):
        a = rows("年末备货")
        self.assertEqual(len(a), 24)
        for r in a:
            self.assertLessEqual(r["anchor_seen"], r["cut"])
            self.assertGreater(r["target_seen"], r["cut"])
            self.assertAlmostEqual(
                float(r["stock"]) / float(r["old_stock"]),
                float(r["new"]) / float(r["season"]),
            )
