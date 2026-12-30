"""固定底稿会计恒等式及合成时钟；不依赖在线供应商或重跑实际批次。"""

import csv
import unittest
from pathlib import Path
from statistics import mean
from openpyxl import load_workbook
from mt1 import growth_v418_r2_worker as w
from mt1.growth_v418_r2 import prepare

D = Path(__file__).resolve().parents[1] / "docs/growth-v418/r2"


def read(name):
    with (D / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def index(q):
    return int(q[:4]) * 4 + int(q[-1]) - 1


class R2(unittest.TestCase):
    def test_shift_vs_one_off_and_season(self):
        d = {i: 100 * (1 + i % 4) for i in range(8000, 8017)}
        self.assertFalse(w.stage(d)["stable"])
        d[8016] *= 2
        self.assertFalse(w.stage(d)["new_break"])
        d[8017] = 400
        self.assertTrue(w.stage(d)["new_break"])
        self.assertEqual(w.stage(d)["breaks"], [w.q(8017)])
        self.assertEqual(w.shock(w.stage(d), 2, "base"), 0)

    def test_duration(self):
        state = dict(stable=True, new_break=False, fall=2, recover=3, depth=0.3, turn=1)
        self.assertAlmostEqual(w.shock(state, 2, "base"), -0.3)
        self.assertAlmostEqual(w.shock(state, 4, "base"), -0.1)
        self.assertAlmostEqual(w.shock(state, 5, "base"), 0)
        self.assertFalse(w.stage({i: 1 for i in range(4)})["stable"])

    def test_revisions(self):
        a = dict(
            SECUCODE="demo",
            NOTICE_DATE="2025-05-01",
            UPDATE_DATE="2025-05-02",
            OPERATE_INCOME=10,
            OPERATE_COST=3,
            FINANCE_EXPENSE=1,
            TOTAL_OPERATE_COST=6,
            NETCASH_OPERATE=7,
            CONSTRUCT_LONG_ASSET=3,
            SALES_SERVICES=10,
            INVENTORY=4,
            ACCOUNTS_RECE=4,
            REPORT_DATE="2025-03-31",
        )
        b = dict(
            a,
            REPORT_DATE="2025-06-30",
            NOTICE_DATE="2025-08-10",
            UPDATE_DATE="2025-08-10",
        )
        tables = {k: [a, b] for k in ("INCOME", "BALANCE", "CASHFLOW")}
        tables["CASHFLOW"] = [dict(a, UPDATE_DATE="2026-07-01"), b]
        x = prepare(
            "demo",
            dict(hist=[dict(i=8101)], a={}, prices={}, source="memory"),
            tables,
            {},
        )
        self.assertEqual(x["hist"][0]["visible"], "2026-07-01")

    def test_future_perturbation(self):
        hist = [
            dict(
                i=i,
                sales=100 + i % 4,
                cost=80,
                op=10,
                cash=6,
                inv=90,
                cfo=7,
                capex=1,
                fee=10,
                receipts=105,
                ar=10,
                visible=w.cut(i + 1),
            )
            for i in range(8000, 8031)
        ]
        al = {i: 100 + i % 5 for i in range(8000, 8031)}
        rows, p = w.evaluate(hist, al, 8020, {})
        hist[20].update(cost=300, sales=700)
        hist[21].update(op=-1000, ar=900, inv=700)
        al[8021] = 3000
        after, s = w.evaluate(hist, al, 8020, {})
        self.assertEqual(p, s)
        self.assertEqual(len(rows), 64)
        for a, b in zip(rows, after):
            for k in ["model", "old", "season", "short", "flat", "pred_previous"]:
                self.assertEqual(a[k], b[k])
        self.assertIsNone(w.evaluate(hist[:4], al, 8020, {}))

    def test_inventory_and_no_tax_credit(self):
        self.assertEqual(w.inventory(4, 400, 1, 1, 200), (0, 0, 100, 300, 3))
        self.assertEqual(w.inventory(1, 100, 1, 1, 200), (1, 200, 150, 150, 1))
        path = [
            dict(h=i, op=-5, sales=10, cost=15, inv=1, opening=1, ar=1, ar0=1)
            for i in range(9)
        ]
        out = w.value(
            path,
            dict(
                tax=0.25,
                kf=0,
                ki=1,
                ex=0.1,
                h=0.2,
                s0=1,
                excess=1,
                debt=1,
                share=1,
                units=1,
            ),
            False,
            "hold",
        )
        self.assertIsNone(out["v"])
        self.assertEqual(out["rows"][0]["n"], -20)

    def test_r2_accounting(self):
        rows = read("路径")
        self.assertEqual(len(rows), 6 * 9 * 3)
        last = {}
        for r in rows:
            key = (r["code"], r["case"])

            def f(k):
                return float(r[k]) / 1e8

            if key in last:
                self.assertEqual(last[key], (r["opening"], r["ar0"]))
            last[key] = (r["inv"], r["ar"])
            self.assertAlmostEqual(f("opening") + f("purchase") - f("cost"), f("inv"))
            self.assertAlmostEqual(f("sales") - f("cost") - f("fee"), f("op"))
            self.assertAlmostEqual(f("cfo") - f("capex"), f("cash"))

    def test_denominator_and_timing(self):
        groups = {}
        for v in read("逐笔"):
            self.assertLessEqual(v["last_clock"], v["cut"])
            self.assertLess(v["anchor"], v["target"])
            self.assertEqual(index(v["target"]) - index(v["origin"]), int(v["h"]))
            self.assertEqual((index(v["target"]) - index(v["season_q"])) % 4, 0)
            groups.setdefault((v["code"], v["h"], v["metric"]), []).append(v)
        for row in read("期限"):
            g = groups.get((row["code"], row["h"], row["metric"]), [])
            self.assertEqual(len(g), int(row["n"]))
            for k in ["old", "model", "season", "short"]:
                if not g:
                    self.assertEqual(row[k + "_mae"], "")
                    continue
                self.assertAlmostEqual(
                    float(row[k + "_mae"]),
                    mean(abs(float(v["actual"]) - float(v[k])) for v in g) / 1e8,
                )
                self.assertEqual(
                    int(row[k + "_hit"]),
                    sum(
                        (float(v[k]) - float(v["last"]))
                        * (float(v["actual"]) - float(v["last"]))
                        > 0
                        for v in g
                    ),
                )
        self.assertNotIn(("001309.SZ", "8", "op"), groups)
        self.assertFalse(any(c == "002379.SZ" for c, _, _ in groups))

    def test_terminal(self):
        params = {r["code"]: r for r in read("../参数")}
        years = read("跨年")
        for v in read("情景"):
            a = params[v["code"]]
            rr = [
                t
                for t in years
                if all(t[k] == v[k] for k in ("case", "code", "branch"))
            ]
            self.assertEqual(len(rr), 7)
            if v["branch"] == "hold":
                self.assertEqual(rr[-1]["gm"], rr[1]["gm"])
            rate = float(v["rate"])
            pv = sum(
                float(t["n"]) / (1 + rate) ** (i + 1)
                - float(t["k"]) / (1 + rate) ** max(1, i)
                for i, t in enumerate(rr)
            )
            tv = float(rr[-1]["n"]) / (1 + rate) ** 7 / rate
            val = (
                (pv + tv + float(a["excess"]) - float(a["debt"]))
                * float(a["share"])
                / float(a["units"])
            )
            self.assertAlmostEqual(float(v["v"]), val)
        b = load_workbook(D / "forecast-r2.xlsx")
        for a in params.values():
            ws = b[a["name"]]
            self.assertEqual(len(ws._charts), 2)
            self.assertEqual(
                sum(r[0].value == "每股" and r[1].data_type == "f" for r in ws), 6
            )
