"""开发检查；不引入运行流水线，不联网、不启动旧模型。"""

import tempfile
import unittest
from shutil import copyfile
from pathlib import Path
from collections import Counter
from openpyxl import load_workbook
from mt1.growth_v421_sheet import evaluator, NotAvailable
from mt1.growth_v423_sources import DOC, table, read, select
from mt1.growth_v423_panel import snapshot, prepare
from mt1.growth_v423_worker import metrics, tax23
from mt1.growth_v423_history import predict
from mt1.growth_v423_paths import threshold, weights
from mt1.value_outlook import pending


def independent(name, gm, delay=0, fail=False):
    # 两种业务按422已交付的物量、折扣和合并成本重搭；不读423公式、路径或每股。
    car = name == "小米集团"
    x = read(DOC.parent / "growth-v421/输入.json")["01810.HK" if car else "688256.SH"]
    base = [
        r
        for r in table(DOC.parent / "growth-v422/年度.csv")
        if r["公司"] == name and r["路径"] == "演进"
    ]
    gross = 500 * 0.05 if car else 100 * 0.2
    cost = 25 * 0.1 if car else 20 * 0.12
    pv = x["explicit"] + x["bridge"]
    wc0 = x["base"] * x["wc"]
    peak = x["base"]
    for t, row in enumerate(base, 1):
        r = {
            k: float(v)
            for k, v in row.items()
            if k not in ("公司", "路径", "单位", "增量回报")
        }
        strength = 0.5 * (7 - t) / 6 * (0 if fail else 1 - delay / 4)
        q = r["量"]
        if car:
            q += max(
                0,
                min(
                    strength * r["流失"] * r["单耗因子"] * r["目标份额"], r["可交"] - q
                ),
            )
        unit = r["基价"] * (1 + r["采用"] * (0.13 if car else 0.20))
        delta = q * unit * (1 - r["折扣"] * (1 - strength * car)) - r["核心"]
        op = r["收入"] - r["成本"] - r["费用"] + delta * (1 - r["费用率"])
        if not car:
            op += strength * (r["销售"] + r["良损"])
        paid = 0 if fail else gross * 0.9 * 0.8 * min(1, max(0, (t - 1 - delay) / 4))
        op += paid * (gm - 0.06 - (0.15 * (1 - 3554.8084 / 4572.86687) if car else 0))
        op -= cost * (not fail or t <= 2) + gross * 0.05 * (fail and t == 3)
        post = op - 0.2 * max(op, 0)
        wc = (r["收入"] + delta) * (x["wc"] + 15 / 365) + paid * (0.1 if car else 0.12)
        nxt = max(peak, r["实物"])
        investment = wc - wc0 + x["kf"] * 1.1 * (nxt - peak) + cost * (t == 1)
        pv += (post - investment) / 1.1 ** (t + 2)
        peak, wc0 = nxt, wc
    core = r["NOPAT"] * (1 - 0.02 / (x["return35"] - 0.01)) / 0.08
    pv += (core + (post - r["NOPAT"]) / 0.10) / 1.1**9
    return pv / x["shares"] / x["fx"]


class History(unittest.TestCase):
    def test_pit(self):
        versions = table(DOC / "版本原值.csv")
        rows = [r for r in versions if r["code"] == "600198.SH" and r["year"] == "2020"]
        self.assertAlmostEqual(snapshot(rows, "20210630", True)[0]["s"], 12.0721148529)
        self.assertAlmostEqual(snapshot(rows, "20220630", True)[0]["s"], 16.2630869867)
        original = snapshot(rows, "20210630", True)
        for r in rows:
            if r["clock"] > "20210630":
                r["revenue"] = "999"
        self.assertEqual(original, snapshot(rows, "20210630", True))
        rows.append(
            dict(next(r for r in rows if r["revenue"] and r["typ"] == "1"), revenue="7")
        )
        self.assertIn("冲突", snapshot(rows, "20210630", True)[1])

    def test_selection(self):
        rows = table(DOC / "行业区间.csv")
        selected = list(select(rows))
        self.assertTrue(any(r["layer"] == "主" and r["delist"] for r in selected))
        removed = [
            dict(r, delist_date="")
            for r in rows
            if not r["delist_date"] or r["delist_date"] > "20180630"
        ]
        self.assertEqual(
            [r["code"] for r in selected if r["layer"] == "主" and r["year"] == 2017],
            [
                r["code"]
                for r in select(removed)
                if r["year"] == 2017 and r["layer"] == "主"
            ],
        )
        observed = list(prepare())
        statuses = Counter(r["meta"]["status"] for r in observed)
        for k in ("退市删失", "跨重组", "未成熟", "上市短", "起点重组"):
            self.assertGreater(statuses[k], 0)
        for r in observed:
            self.assertEqual(bool(r["path"]), r["meta"]["status"] == "可比")
            if r["path"]:
                self.assertLessEqual(
                    max(r["prev"]["at"], r["anchor"]["at"]), r["meta"]["cut"]
                )
                self.assertLessEqual(r["meta"]["label"], "20261229")

    def test_calibration(self):
        base = dict(
            code="A",
            cut="20210630",
            h=1,
            stage="快",
            layer="主",
            label="20200630",
            a_state="成长",
        )
        obs = dict(base, code="B")
        future = dict(obs, label=base["cut"], a_state="失速")
        a = list(predict(base, [obs]))
        self.assertEqual(
            a,
            list(
                predict(
                    base,
                    [
                        dict(base, a_state="失速"),
                        obs,
                        future,
                        dict(future, label="20290601"),
                    ],
                )
            ),
        )
        self.assertEqual(a[0]["成长"], 1)
        for r in table(DOC / "留出逐笔.csv"):
            self.assertLess(r["last"], r["cut"])
            self.assertAlmostEqual(
                sum(float(r[k]) for k in ("普通", "失速", "成长")), 1
            )

    def test_paired(self):
        rows = table(DOC / "历史逐笔.csv")
        counts = Counter((r["code"], r["year"], r["h"]) for r in rows)
        self.assertEqual(set(counts.values()), {8})
        self.assertEqual({r["a_state"] for r in rows}, {"失速", "普通", "成长"})
        for r in rows:
            self.assertAlmostEqual(
                float(r["pv"]),
                sum(float(r[k]) for k in ("volume", "margin", "capital", "conversion")),
            )
            pv = sum(
                (float(a) - float(b)) / 1.1**i
                for i, (a, b) in enumerate(
                    zip(
                        r["actual_flow"].split(";"),
                        r["pred_flow"].split(";"),
                        strict=True,
                    ),
                    1,
                )
            )
            self.assertAlmostEqual(pv / float(r["s0"]), float(r["pv"]))
        self.assertEqual(tax23(-1), -1)
        anchor = dict(s=5, op=2, cap=3, cash=2)
        self.assertEqual(metrics(anchor, [dict(anchor, s=3, op=-4)])["state"], "失速")
        self.assertIsNone(metrics(anchor, [anchor])["iroic"])

    def test_denominators_and_duration(self):
        observations = table(DOC / "实际超额.csv")
        cohort = table(DOC / "历史逐笔.csv")
        for bound in table(DOC / "删失界.csv"):
            h = bound["h"]
            sub = [
                r
                for r in cohort
                if r["h"] == h and r["layer"] == "主" and r["model"] == "422P"
            ]
            self.assertEqual(len(sub), int(bound["n"]))
            self.assertEqual(len(sub) + int(bound["censored"]), int(bound["at_risk"]))
            self.assertEqual(
                sum(x["a_state"] == "成长" for x in sub), int(bound["成长"])
            )
            paths = [r for r in observations if r["h"] == h]
            self.assertEqual(len(paths), len(sub) * int(h))
            for row in paths:
                if float(row["investment"]) <= 0:
                    self.assertFalse(row["spread"])
                    self.assertFalse(row["run"])
        held = table(DOC / "留出逐笔.csv")
        self.assertFalse(any(r["h"] == "5" for r in held))
        for r in held:
            correct = sum(
                (float(r[k]) - (r["actual"] == k)) ** 2
                for k in ["成长", "普通", "失速"]
            )
            self.assertAlmostEqual(correct, float(r["brier"]))

    def test_reentry(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "results").mkdir()
            (root / "results/a.json").write_text("untouched")
            self.assertEqual(pending(root, ["a", "b"]), ["b"])
            self.assertEqual((root / "results/a.json").read_text(), "untouched")
        receipts = read(DOC / "设备.json")
        for key, n in [("paths", 8), ("history", 75)]:
            r = receipts[key]
            self.assertEqual(len({z["code"] for z in r["records"]}), n)
            self.assertEqual(r["runs"][-1]["new"], 0)
            self.assertEqual(r["errors"], [])
            self.assertEqual(sum(t["new"] for t in r["runs"]), n)


class Workbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            wb = load_workbook(copyfile(DOC / "可调423.xlsx", Path(d) / "copy.xlsx"))
        cls.cells = {
            s.title: {
                a.coordinate: a.value for row in s for a in row if a.value is not None
            }
            for s in wb
        }
        cls.terms = {(r["公司"], r["情景"]): r for r in table(DOC / "稳态.csv")}

    def test_restore_and_paths(self):
        self.assertEqual(len(self.cells), 8)
        for r in table(DOC.parent / "growth-v422/稳态.csv"):
            if r["路径"] != "演进":
                continue
            name = r["公司"]
            cells = self.cells[name]
            off = evaluator(dict(cells, B2=0, B3=0))
            for addr, key in [
                ("E11", "每股"),
                ("E5", "终值PV"),
                ("E8", "缺口"),
                ("E12", "募资后"),
            ]:
                self.assertAlmostEqual(off(addr), float(r[key]), places=7)
            g = evaluator(dict(cells, B45=None, B46=None))
            for col, state in [("G", "按期"), ("I", "延期"), ("K", "退出")]:
                t = self.terms[name, state]
                for j in range(2, 19):
                    self.assertAlmostEqual(
                        g(col + str(j)), float(t[cells["D" + str(j)]]), places=6
                    )
            with self.assertRaises(NotAvailable):
                g("E21")
            for addr in cells:
                if addr not in ("E20", "E21", "E22"):
                    g(addr)

    def test_independent(self):
        for name, gm in [("寒武纪", 0.70), ("小米集团", 0.65)]:
            for delay, fail in [(0, False), (2, False), (0, True)]:
                cells = dict(self.cells[name], B4=delay, B5=int(fail))
                for rate in [gm, 0.1]:
                    self.assertAlmostEqual(
                        independent(name, rate, delay, fail),
                        evaluator(dict(cells, B30=rate))("E7"),
                        places=7,
                    )
            for r in table(DOC / "毛利反求.csv"):
                if r["公司"] != name:
                    continue
                # 反向用割线，两个经营样本均在正税段。
                p1, p2 = independent(name, 0.5), independent(name, 1)
                need = 0.5 + 0.5 * (float(r["目标"]) - p1) / (p2 - p1)
                self.assertAlmostEqual(need, float(r["m"]), places=7)
                self.assertAlmostEqual(
                    independent(name, need), float(r["目标"]), places=7
                )

    def test_finance_is_not_operating_value(self):
        for name, cells in self.cells.items():
            g = evaluator(cells)
            alt = evaluator(dict(cells, B22=cells["B22"] * 1.2))
            self.assertAlmostEqual(g("E7"), alt("E7"))
            self.assertAlmostEqual(g("E8"), alt("E8"))
            if g("E9") > 0:
                self.assertLess(alt("E10"), g("E10"))
            col = {v: k[:-2] for k, v in cells.items() if k.endswith("49")}
            for j in range(50, 57):

                def at(key):
                    return g(col[key] + str(j))

                self.assertAlmostEqual(
                    at("合并现金"), at("税后") - at("合并净投"), places=6
                )
                self.assertAlmostEqual(
                    at("项目毛利"),
                    at("外收") * cells["B30"] - at("替代额") * cells["B42"],
                )
                self.assertLessEqual(at("量") + at("挽回量"), at("可交") + 1e-8)
                self.assertAlmostEqual(at("原线增收"), at("保价回收") + at("挽回收入"))
                self.assertAlmostEqual(
                    at("合并收入"),
                    at("收入") + at("原线增收") + at("外收") - at("替代额"),
                    places=6,
                )
            self.assertAlmostEqual(g("E17") + g("E13"), at("税后"))

    def test_prob(self):
        self.assertIsNone(weights(None, 0.5))
        with self.assertRaises(ValueError):
            weights(-0.1, 0)
        self.assertEqual(threshold([2, 4, 3], 5, 0.1), "无解")
        self.assertEqual(threshold([2, 4, 3], 3, 1), "≤50.000000%")
        self.assertEqual(threshold([2, 2, 2], 2, 1), "全部覆盖")
        for cells in self.cells.values():
            for p, d in [(0, 0), (1, 1), (0.31, 0.6)]:
                w = weights(p, d)
                self.assertAlmostEqual(sum(w), 1)
                g = evaluator(dict(cells, B45=p, B46=d))
                self.assertAlmostEqual(
                    g("E21"), sum(i * g(c + "11") for c, i in zip("GIK", w))
                )
                with self.assertRaises(NotAvailable):
                    g("E22")

    def test_inputs(self):
        cells = self.cells["寒武纪"]
        g = evaluator(cells)
        for patch in [dict(B12=0.02), dict(B14=0), dict(B41=0.01), dict(B10=1)]:
            with self.assertRaises(NotAvailable):
                evaluator(dict(cells, **patch))("E7")
        col = {v: k[:-2] for k, v in cells.items() if k.endswith("49")}
        for addr in ("B35", "B36"):
            altered = evaluator(dict(cells, **{addr: 1}))
            self.assertEqual(altered("E15"), 0)
            self.assertLess(altered("E7"), g("E7"))
        self.assertLess(evaluator(dict(cells, B34=0.5))("E7"), g("E7"))
        self.assertGreater(evaluator(dict(cells, B32=0))("E7"), g("E7"))
        self.assertLess(evaluator(dict(cells, B31=0.25))("E7"), g("E7"))
        self.assertGreater(evaluator(dict(cells, B33=0))("E7"), g("E7"))
        self.assertEqual(evaluator(dict(cells, B5=1))("E15"), 0)
        self.assertAlmostEqual(
            evaluator(dict(cells, B14=0.1, B13=0.03))("E5"),
            evaluator(dict(cells, B14=0.1, B13=0.01))("E5"),
        )
        self.assertAlmostEqual(
            g(col["外收"] + "56"),
            g(col["名义额"] + "56") - g(col["内部"] + "56") - g(col["存量"] + "56"),
        )
        self.assertAlmostEqual(g(col["净价"] + "56"), g("E56"))
        self.assertEqual(evaluator(dict(cells, Q50=-1000))(col["合并税"] + "50"), 0)
        d = evaluator(self.cells["德福科技"])
        self.assertGreater(d("E10"), 0)
        self.assertLess(d("E7"), 0)
        self.assertAlmostEqual(
            d("E11"), (d("E6") + d("E9")) / (d("B17") + d("E10")) / d("B16")
        )
        for r in table(DOC / "毛利反求.csv"):
            self.assertAlmostEqual(
                evaluator(dict(self.cells[r["公司"]], B30=float(r["m"])))("E7"),
                float(r["目标"]),
                places=6,
            )
