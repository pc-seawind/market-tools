import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mt1.growth_v419_worker import features, project, reverse, inventory, value
from mt1.growth_v419_book import scores
from mt1.growth_v419 import dest, dispatch, worker
from mt1.research_work import lock


def table(name):
    with (dest / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


class Tests(unittest.TestCase):
    def test_clock(self):
        h = [dict(i=i, inv=1, cost=2, visible="2025-01-01") for i in (8102, 8103)]
        m = dict(i=8103, visible="2026-01-19", phone_pct=1, pc_pct=2)
        b = dict(visible="2025-12-01", dram=15, nand=10)

        def signal():
            return features(8104, h, [m], [b], False)

        want = signal()
        self.assertEqual(want["anchor"], "2025Q4")
        h.append(dict(i=8104, visible="2026-04-05", cost=0))
        self.assertEqual(want, signal())
        self.assertEqual(
            want,
            features(
                8104,
                h,
                [m, dict(m, i=8104, phone_pct=999)],
                [b, dict(b, visible="2026-10-09", dram=500)],
                False,
            ),
        )
        h[1]["visible"] = "2026-05-01"
        self.assertIsNone(signal())
        self.assertIsNone(features(8104, h, [], [b], False))
        self.assertEqual(list(scores([]))[0], dict(h=1, metric="cash", n=0, total=0))

    def test_inventory_lag(self):
        self.assertEqual(inventory(5, 10, 1, 1, 3), (0, 0, 2, 8, 4))
        a = dict(i=8106, inv=2, ar=0, sales=3, cost=2)
        p = dict(
            annual=0,
            beta=1,
            gamma=0,
            cover=1,
            fee=0,
            ar_rate=0,
            cap=0,
            receipt=0,
            other=0,
        )
        f = dict(s=0.2, d=0.2, c=0.4, z=0)
        rows = project(a, p, {}, 8107, f)
        self.assertEqual(rows[1]["price"], 1)
        self.assertEqual(rows[1]["buy"], 1)
        self.assertGreater(rows[2]["buy"], 1)
        self.assertEqual(
            rows[2]["inv"], rows[2]["opening"] + rows[2]["purchase"] - rows[2]["cost"]
        )
        self.assertLess(rows[2]["cash"], rows[2]["op"])
        p["fee"] = 2
        rows = project(a, p, {}, 8107, f)
        v = value(
            rows,
            dict(kf=0, s0=1, tax=0.2, h=-1, ex=0.1, ki=1, excess=0, debt=0),
            False,
            "fade",
        )
        self.assertIsNone(v["v"])
        self.assertLess(v["rows"][0]["n"], 0)

    def test_reverse(self):
        a = dict(price=5, units=10, excess=0, debt=0, share=0.5)
        self.assertAlmostEqual(reverse(a, dict(rate=0.12, pv=-1))["back"], 5)
        self.assertIsNone(reverse(a, dict(rate=0.12, pv=101))["required"])

    def test_known_price_cut(self):
        a = dict(i=8103, inv=2, ar=0, sales=3, cost=2)
        p = dict(
            annual=0,
            beta=1,
            gamma=0.3,
            cover=1,
            fee=0,
            ar_rate=0,
            cap=0,
            receipt=0,
            other=0,
        )
        al = {"8103": 2, "8104": 3}
        f = dict(s=0.2, d=0.1, c=0, z=0)
        prior = project(a, p, al, 8104, f)
        al["8105"] = 999
        self.assertEqual(prior, project(a, p, al, 8104, f))
        self.assertEqual(prior[0]["price"], 1.5)
        self.assertEqual(project(a, p, al, 8104, f, "all")[1]["price"], 1.5)
        self.assertLess(prior[1]["price"], 1.5)

    def test_panel(self):
        rows = table("逐笔")
        self.assertEqual(len(rows), 2488)
        self.assertEqual(sum(bool(r["full"]) for r in rows), 888)
        for r in rows:
            if r["full"]:
                self.assertAlmostEqual(
                    float(r["flat"]), float(r["control"]), delta=0.001
                )
                self.assertLessEqual(r["last_clock"], r["cut"])

    def test_resume(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = root / "old"
            old.write_bytes(b"frozen")
            base = root / "six"
            (base / "results").mkdir(parents=True)
            (base / "results/X.json").write_text(
                '{"host":"local","received_at":"2000"}'
            )
            with patch("mt1.value_outlook.probe", side_effect=AssertionError):
                dispatch(root, "six", worker, [("X", {})])
            self.assertEqual(old.read_bytes(), b"frozen")
            with lock(base), self.assertRaises(BlockingIOError):
                dispatch(root, "six", worker, [])

    def test_independent(self):
        # 仅用导出季度、冻结资本表和原始折现定义，不调用估值函数。
        for code in ["000933.SZ", "001309.SZ"]:
            a = next(v for v in table("../growth-v418/参数") if v["code"] == code)

            def arg(k):
                return float(a[k])

            for case, rate in [("base", 0.10), ("stress", 0.12)]:
                rows = [
                    v for v in table("季度") if v["code"] == code and v["case"] == case
                ]
                n = 0
                invested = 0
                high = arg("s0")
                for yr in range(1, 8):
                    if yr <= 2:
                        block = rows[1 + (yr - 1) * 4 : 1 + yr * 4]
                        sales = sum(float(v["sales"]) for v in block)
                        gross = 0
                        for v in block:
                            used = (
                                (float(v["opening"]) + float(v["purchase"]))
                                * float(v["volume"])
                                / (float(v["open_units"]) + float(v["new_qty"]))
                            )
                            gross += float(v["sales"]) - used
                        op = gross - sum(float(v["fee"]) for v in block)
                        margin = gm = gross / sales
                        wc = (
                            float(block[-1]["inv"])
                            + float(block[-1]["ar"])
                            - float(block[0]["opening"])
                            - float(block[0]["ar0"])
                        )
                        fixed = max(0, sales - high) * arg("kf")
                        high = max(sales, high)
                    else:
                        prev = margin
                        margin = gm + (arg("h") - gm) * min(1, (yr - 2) / 3)
                        op = sales * (margin - arg("ex"))
                        wc = (prev - margin) * sales * arg("ki")
                        fixed = 0
                    net = op - arg("tax") * max(op, 0)
                    n += net / (1 + rate) ** yr
                    invested += (fixed + max(0, wc)) / (1 + rate) ** max(1, yr - 1)
                equity = (
                    n
                    - invested
                    + net / rate / (1 + rate) ** 7
                    + arg("excess")
                    - arg("debt")
                )
                actual = next(
                    v
                    for v in table("估值")
                    if v["code"] == code and v["case"] == case and v["branch"] == "fade"
                )
                self.assertAlmostEqual(
                    float(actual["v"]), equity * arg("share") / arg("units")
                )
