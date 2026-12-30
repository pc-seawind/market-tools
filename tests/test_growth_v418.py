"""仅固定研究底稿和合成样本，不重放成功分片。"""

import unittest
import csv
import math
import tempfile
from pathlib import Path
from unittest.mock import patch
from mt1.growth_v418_worker import wave, oos, annual, quarter
from mt1.growth_v418 import history
from mt1.value_outlook import compute
from openpyxl import load_workbook

D = Path(__file__).resolve().parents[1] / "docs/growth-v418"


def rows(n):
    with (D / (n + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


class Cycle(unittest.TestCase):
    def test_season_only(self):
        self.assertFalse(
            wave(
                [
                    math.exp(0.01 * i + 0.2 * math.cos(i * math.pi / 6))
                    for i in range(120)
                ]
            )[1]
        )
        self.assertFalse(wave([1] * 25)[1])
        self.assertEqual(
            wave([math.exp(0.2 * math.cos(i * math.pi / 12)) for i in range(120)])[1][
                "period"
            ],
            24,
        )

    def test_visibility(self):
        ts = range(8000, 8040)
        h = [
            dict(i=t, profit=t % 7, sales=10, visible=quarter(t + 2)[:4] + "-12-31")
            for t in ts
        ]
        d = {t: 1 + t % 9 for t in ts}
        first = oos(h, d, {}, {})[0]
        self.assertTrue(first)
        h[-1]["profit"] = 9999
        d[8039] = 100
        second = oos(h, d, {}, {})[0]
        self.assertEqual(first[-1]["cycle"], second[-1]["cycle"])
        self.assertEqual(first[:-1], second[:-1])
        self.assertEqual(len(oos(h, d, {}, {8038: "2100-01-01"})[0]), len(first) - 1)

    def test_missing(self):
        r = dict(
            SECUCODE="x",
            REPORT_DATE="2022-06-30",
            NOTICE_DATE="2022-08-01",
            UPDATE_DATE="2022-08-01",
            OPERATE_INCOME=10,
            OPERATE_COST=3,
            PARENT_NETPROFIT=5,
        )
        self.assertIsNone(
            history("x", dict(INCOME=[r], CASHFLOW=[], BALANCE=[]))[0]["sales"]
        )

    def test_short_and_break(self):
        self.assertEqual(len([r for r in rows("报表") if r["code"] == "002379.SZ"]), 3)
        self.assertFalse(
            any(r["code"] in ("002379.SZ", "001309.SZ") for r in rows("逐期"))
        )
        for r in rows("逐期"):
            self.assertLess(r["known"], r["q"])
            self.assertGreaterEqual(int(r["n"]), 8)

    def test_loss(self):
        a = dict(
            s0=10,
            gm=0.2,
            n0=1,
            kf=0,
            kd=0.1,
            ki=0.1,
            ex=0.1,
            variable=0,
            tax=0.25,
            share=1,
            excess=0,
            debt=0,
            price=1,
            units=1,
        )
        rr, v = annual(a, [(10, 0)] * 7, 0.1, 0)
        self.assertEqual(rr[-1]["n"], -1)
        self.assertIsNone(v["v"])

    def test_double_count(self):
        for a in rows("参数"):
            if a["external"]:
                self.assertFalse(float(a["external"]) * float(a["buy"]))
        for code in ("001309.SZ", "603986.SH"):
            r = [v for v in rows("准备") if v["code"] == code]
            self.assertEqual(len(r), 3)
            self.assertAlmostEqual(sum(float(v["expense"]) for v in r), 0, places=5)
            for v in r:
                self.assertEqual(v["expense"], v["addback"])
            q = [v for v in rows("季度") if v["code"] == code and v["case"] == "base"]
            for a, b in zip(q, q[1:]):
                self.assertEqual(a["buy"], b["lag"])

    def test_resume(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("mt1.value_outlook.probe", side_effect=AssertionError),
        ):
            base = Path(tmp)
            (base / "results").mkdir()
            (base / "results/x.json").write_text("{}")
            compute(base, ["x"])

    def test_book_and_cash(self):
        b = load_workbook(D / "forecast.xlsx")
        self.assertEqual(len(b["周期"]._charts), 4)
        for a in rows("参数"):
            c = a["code"]
            for case, w in [("base", 0.10), ("stress", 0.12)]:
                y = [r for r in rows("年度") if r["code"] == c and r["case"] == case]
                q = [r for r in rows("季度") if r["code"] == c and r["case"] == case]
                self.assertEqual(len(q), 9)
                for i in range(2):
                    for k in ["n", "cash", "s", "cost"]:
                        self.assertAlmostEqual(
                            sum(float(r[k]) for r in q[1 + 4 * i : 5 + 4 * i]) / 1e8,
                            float(y[i][k]) / 1e8,
                        )
                pv = sum(
                    float(r["n"]) / (1 + w) ** (i + 1)
                    - float(r["k"]) / (1 + w) ** max(1, i)
                    for i, r in enumerate(y)
                )
                tv = float(y[-1]["n"]) / w / (1 + w) ** 7
                val = (
                    (pv + tv + float(a["excess"]) - float(a["debt"]))
                    * float(a["share"])
                    / float(a["units"])
                )
                v = next(
                    r for r in rows("估值") if r["code"] == c and r["case"] == case
                )
                self.assertAlmostEqual(float(v["v"]), val)
                if c == "002379.SZ" and case == "base":
                    self.assertAlmostEqual(float(v["old"]), 20.896433340162428)
