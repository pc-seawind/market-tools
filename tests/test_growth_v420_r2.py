import json
import unittest

from openpyxl import load_workbook

from mt1.growth_v420 import facts, table
from mt1.growth_v420_orders import delay_path
from mt1.growth_v420_r2 import OUT


def rows(n):
    return table("growth-v420/r2/" + n + ".csv")


class R2(unittest.TestCase):
    def test_rolling(self):
        r = [a for a in rows("持续延收") if a["code"] == "601138.SH"]
        v = [
            dict(period=a["period"], sales=float(a["sales"]), net=float(a["net"]))
            for a in r
        ]
        path = list(delay_path(v, [0] + [15] * 8))
        for j, target in [(1, -496.4190597452092), (5, 382.61252728753555)]:
            self.assertAlmostEqual(
                sum(a["sustained"] for a in path[j : j + 4]) / 1e8, target
            )
        self.assertNotAlmostEqual(
            sum(a["isolated15_nonadditive"] for a in path[1:5]) / 1e8, -496.419
        )
        reset = list(delay_path(v, [0] + [15] * 4 + [0] * 4))
        self.assertAlmostEqual(reset[5]["delta_ar"], -reset[4]["extra_ar"])
        self.assertAlmostEqual(
            sum(a["sustained"] - a["net"] for a in reset), 0, delta=0.001
        )
        with self.assertRaises(ValueError):
            list(delay_path(v, [15]))
        for a in rows("跨年"):
            self.assertAlmostEqual(
                float(a["base"]) + float(a["opening"]) - float(a["closing"]),
                float(a["sustained"]),
                delta=0.001,
            )

    def test_independent(self):
        # 以两期资金跳变的封闭式重算，不读取产品、季度计算结果
        for c, s, b, u, w, g in [
            ("601138.SH", 383553853000, 356734535000, 0.6201, 0.6201, 0.285),
            (
                "603986.SH",
                8731610944.35,
                2591249730.66,
                9827480589.64 / 11565760432.15,
                3186960655.16 / 4264243719.27,
                8731610944.35 / 7377684858.11 - 1,
            ),
        ]:
            a = next(r for r in table("growth-v420/输入.csv") if r["code"] == c)

            def f(k):
                return float(a[k])

            sales = s * (1 + u * g)
            op = sales * (1 - f("expense")) - b * (1 + w * g)
            net = op * (1 - f("tax"))
            dwc = f("inv") * w * g + f("ar") * u * g + (f("pre") - f("ap")) * w * g
            preload = (f("pre") - f("ap")) * f("inv") / b * w * g
            d = 1.1 ** (-0.25)
            pv = (
                net * sum(d**j for j in range(1, 9))
                - (dwc + preload + 4 * s * u * g * f("kf")) * d
                + preload * d * d
            )
            value = (
                pv + 4 * sales * f("normal") * (1 - f("tax")) / 0.121 + f("bridge")
            ) / f("shares")
            expected = next(
                r for r in rows("对照") if r["case"] == "业务" and r["code"] == c
            )
            self.assertAlmostEqual(value, float(expected["value"]), places=7)

    def test_parts(self):
        from collections import defaultdict

        grouped = defaultdict(list)
        for a in rows("产品"):
            self.assertAlmostEqual(
                float(a["opening"]) + float(a["purchase"]) - float(a["cost"]),
                float(a["ending"]),
                delta=0.001,
            )
            grouped[a["code"], a["case"], a["period"]].append(a)
        self.assertEqual(len(grouped), 192)
        for a in rows("经营"):
            parts = grouped[a["code"], a["case"], a["period"]]
            for k, l in zip(
                "stock cost sales purchase ap ar pre".split(),
                "ending cost revenue purchase ap ar pre".split(),
            ):
                self.assertAlmostEqual(
                    float(a[k]), sum(float(p[l]) for p in parts), delta=0.001
                )
            self.assertAlmostEqual(
                float(a["receipts"])
                - sum(float(a[k]) for k in ["paid", "fee", "tax", "fixed"]),
                float(a["free"]),
                delta=0.001,
            )
        for a in rows("对照"):
            self.assertAlmostEqual(float(a["price"]), float(a["check"]))
            if float(a["slope"]) <= 0:
                self.assertFalse(a["funded"])
            if a["funded"]:
                x = next(
                    r for r in table("growth-v420/输入.csv") if r["code"] == a["code"]
                )
                self.assertAlmostEqual(
                    float(a["value"])
                    + (float(a["funded"]) - float(a["28收入"]))
                    * float(a["slope"])
                    / 1.21
                    / float(x["shares"])
                    / float(x["fx"]),
                    float(a["price"]),
                )

    def test_clocks(self):
        for file, stats, n in [("季度回放", "期限", 303), ("港股回放", "港股期限", 76)]:
            data = rows(file)
            self.assertEqual(len(data), n)
            self.assertEqual(len({(a["code"], a["cut"], a["h"]) for a in data}), n)
            for a in data:
                self.assertLessEqual(a["last_clock"], a["cut"])
                if "prev_at" in a:
                    self.assertLessEqual(a["prev_at"], a["cut"])
            for a in rows(stats):
                g = [b for b in data if b["code"] == a["code"] and b["h"] == a["h"]]
                self.assertEqual(len(g), int(a["n"]))
                if g:
                    self.assertAlmostEqual(
                        sum(abs(float(b["actual"]) - float(b[a["method"]])) for b in g)
                        / len(g),
                        float(a["mae"]),
                        delta=0.001,
                    )

    def test_hk(self):
        ln = [r for r in rows("港股季度") if r["code"] == "00992.HK"]
        self.assertEqual(sum(float(a["cash"]) for a in ln[-2:]), 1206557000)
        shares = 12826044682 + 1229930495 + 1667342582
        a = next(
            r for r in rows("对照") if r["case"] == "业务" and r["code"] == "00992.HK"
        )
        self.assertAlmostEqual(
            (float(a["explicit"]) + float(a["tv"]) - 7263698097.58)
            / shares
            / 0.12757081878152893,
            float(a["value"]),
        )
        y = next(
            r for r in rows("对照") if r["case"] == "旧线" and r["code"] == "00992.HK"
        )
        self.assertAlmostEqual(
            float(y["28收入"]) / 1e6, 137500 - (137500 - 130909) * 0.2386462170895061
        )
        self.assertEqual(
            len({(r["code"], r["org"], r["year"]) for r in rows("港股修订")}), 6
        )

    def test_book_and_resume(self):
        wb = load_workbook(OUT / "经营桥R2.xlsx")
        for c in facts:
            w = wb[c + " R2"]
            self.assertEqual(w["G10"].value, "=F10-F9")
            self.assertEqual(w["H14"].value, "=SUM(H6:H9)")
            self.assertTrue(w[f"C{w.max_row}"].value.startswith("=("))
        for stage in json.loads((OUT / "运行.json").read_text()).values():
            self.assertEqual(stage["runs"][-1]["new"], 0)
