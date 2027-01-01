import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from mt1 import growth_v425 as run
from mt1.growth_v424 import outcome
from mt1.growth_v424_report import binary
from mt1.growth_v424_worker import enrich, snapshot24, REQUIRED
from mt1.growth_v425_worker import extras25, EXTRA25
from mt1.growth_v425_model import (
    Direct,
    inputs,
    estimate,
    labels,
    eligible,
    infer,
    scale_fit,
    hinge,
)
from mt1.growth_v425_cases import volume, timeline
from mt1.growth_v425_sources import DOC, PREV, OLD, table
from mt1.growth_v425_report import reduce_windows, paired


def point(s):
    r = dict(
        s=s,
        cost=0.65 * s,
        op=s * 0.2,
        sell=s * 0.03,
        admin=0.04 * s,
        fin=0.01 * s,
        rd=0.04 * s,
        dep=0,
        receipt=s * 0.7,
        ar=s * 0.15,
        inv=0.07 * s,
        pre=0,
        assets=s,
        ap=s * 0.2,
        bank=s * 0.1,
        cap=s * 0.7,
        buy=s * 0.2,
        cfo=0.22 * s,
        equity=s * 0.5,
        missing="",
    )
    return enrich(dict(r, **extras25([], "20200630", 2019)))


def case(i):
    return dict(
        meta=dict(
            problem="", group="光学元件", cut="20220630", code="blind", year=2021
        ),
        id="blind:2021",
        z=None,
        a=point(10),
        b=point(i),
    )


def train(i):
    return dict(
        x=inputs(case(i)),
        y=point(i * 1.2),
        s0=i,
        label="20200630",
        id=str(i),
        code=str(i),
    )


class Test425(unittest.TestCase):
    def test_roster_exclusion(self):
        old = {
            r["code"]
            for p in (OLD / "候选.csv", PREV / "原始版本.csv")
            for r in table(p)
        }
        rows = [r for r in table(DOC / "名单.csv") if not r["reason"]]
        codes = {r["code"] for r in rows}
        self.assertFalse(codes & old)
        self.assertEqual(len(codes), 89)
        self.assertEqual(
            [sum(r["year"] == y for r in rows) for y in ("2020", "2021")], [43, 57]
        )
        self.assertEqual(len(rows), len({(r["code"], r["cut"]) for r in rows}))

    def test_future_perturbation(self):
        rows = [train(i) for i in range(1, 16)]
        o = case(7)
        model = Direct(rows)
        p = infer(o, None, [model])
        with_future = rows + [
            dict(train(99), label="20220630"),
            dict(train(999), label="20230630"),
        ]
        o["obs"] = {"actual": point(1e8)}
        other = Direct(eligible(with_future, "20220630"))
        self.assertEqual(p, infer(o, None, [other]))
        self.assertEqual(other.params, model.params)
        self.assertNotIn("blind", {r["code"] for r in other.rows})

    def test_late_revisions(self):
        a = dict.fromkeys(REQUIRED.values(), 1e8)
        a.update(total_assets=8e8, typ="1", clock="20220430", id="a")
        b = dict(a, typ="4", clock="20230430", revenue=8e8, id="b")
        self.assertIsNone(snapshot24([a, b], "20220429")[0])
        self.assertEqual(snapshot24([a, b], "20220630")[0]["s"], 1)
        self.assertEqual(snapshot24([a, b], "20230630")[0]["s"], 8)
        self.assertEqual(snapshot24([a, b], "20230630", True)[0]["s"], 1)

    def test_stock_basis_and_zero(self):
        y = dict.fromkeys(EXTRA25, None)
        y.update(
            typ="1",
            clock="20210415",
            id="a",
            adv_receipts=5e8,
            contract_liab=0,
            cip=3e8,
            cip_total=4e8,
            fix_assets=1e8,
            fix_assets_total=3e8,
        )
        f = extras25(
            [y, dict(y, clock="20230101", contract_liab=1e9)], "20210630", 2020
        )
        self.assertEqual((f["advance"], f["cip_one"], f["fix_assets_one"]), (0, 4, 3))
        self.assertIsNone(f["r_and_d"])
        self.assertIsNone(
            extras25([dict(y, contract_liab=None)], "20210630", 2020)["advance"]
        )
        self.assertIsNone(
            extras25([y, dict(y, contract_liab=1)], "20210630", 2020)["advance"]
        )
        o = case(11)
        o["a"].update(extras25([dict(y, contract_liab=None)], "20210630", 2019))
        o["b"].update(f)
        self.assertIsNone(inputs(o)["Od_advance"])
        r = estimate(o["b"], [train(10)])
        self.assertAlmostEqual(r["cash"], r["s"] * 0.02)
        self.assertAlmostEqual(r["cap"], r["s"] * 0.7)
        self.assertAlmostEqual(r["op"], r["s"] * 0.2)

    def test_no_bridge_cash_and_turn(self):
        path = [
            dict(point(s), op=y, cash=z)
            for s, y, z in [(5, -1, 99), (6, 1, -2), (7, 2, 2), (8, -2, 1)]
        ]
        d = labels(point(15), point(10), path)
        self.assertEqual((d["high"], d["hc"], d["joint"], d["stall"]), (1, 1, 0, 1))
        self.assertEqual((d["gap"], d["cum"], d["funded"]), (2, 1, 0))
        self.assertEqual(
            (d["op_first"], d["op_run"], d["cash_first"], d["s_turn"]), (1, 2, 2, 1)
        )
        path[-1]["cash"] = 0
        self.assertEqual(labels(point(10), point(10), path)["positive"], 0)

    def test_negative_scale(self):
        rows = [train(i) for i in range(1, 16)]
        for r in rows:
            r["x"]["B5"] = 1 - r["x"]["B0"]
        scale = scale_fit(rows)
        self.assertLess(scale[1][0][1], 0)
        self.assertAlmostEqual(scale[1][0][2] + scale[0], 1)
        self.assertIsNotNone(hinge(rows[2]["x"], scale)["Ldist"])

    def test_exit_reorg_and_pending(self):
        m = dict(year=2020, delist="", problem="")
        e = dict(year=2023, public_by="20230401")
        self.assertEqual(outcome(m, {}, [e], 4)[0]["status"], "跨重组")
        self.assertTrue(outcome(m, {}, [], 4)[0]["status"].startswith("删失"))
        m["delist"] = "20231231"
        self.assertEqual(outcome(m, {}, [], 4)[0]["status"], "退市删失")
        self.assertEqual(outcome(m, {}, [], 6)[0]["status"], "未成熟")

    def test_counts_and_matching(self):
        rows = [
            dict(code="A", year=i, h=3, a_high=int(i == 0), p_high=int(i == 1))
            for i in range(5)
        ]
        z = binary(rows, "high")
        self.assertEqual((z["recall"], z["fpr"], z["fp"]), (0, 0.25, 1))
        self.assertIsNone(binary(rows[:1], "high")["precision"])
        self.assertEqual([r["year"] for r in reduce_windows(rows, 3)], [0, 3])
        self.assertTrue(all(a == b for a, b in paired(rows, rows[::-1])))

    def test_papers_and_cost(self):
        for r in volume():
            self.assertAlmostEqual(
                r["gross_delta"],
                r["vol"]
                + r["price_mix"]
                - r["mat_vol"]
                - r["mat_price_mix"]
                - r["rest_cost"],
                places=6,
            )
        rows = list(timeline(table(DOC / "事件底稿.csv")))
        self.assertTrue(
            all(r["at_220630"] == "后验" for r in rows if r["chain"] == "南京二期")
        )
        self.assertEqual(
            next(r for r in rows if r["stage"] == "失败")["value"], "33347"
        )

    def test_resume(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(run, "ROOT", Path(tmp)),
            patch.object(run, "save"),
        ):
            item = case(20)
            self.assertEqual(run.project([], [item]), 1)
            with patch.object(run, "infer", side_effect=AssertionError):
                self.assertEqual(run.project([], [item]), 0)

    def test_partial_transport_and_reentry(self):
        import base64
        import json
        import subprocess
        import zlib
        from mt1 import growth_v425_dispatch as dispatch

        row = base64.b64encode(
            zlib.compress(json.dumps({"code": "a", "host": "device"}).encode())
        )
        failure = subprocess.CalledProcessError(
            124, "timeout", output=row + b"\n" + row[:5]
        )
        with (
            TemporaryDirectory() as tmp,
            patch.object(dispatch, "run", side_effect=failure),
        ):
            folder = Path(tmp) / "pit"
            for c in ("a", "b"):
                dispatch.atomic_json(folder / "inputs" / (c + ".json"), {"facts": {}})
            dispatch.send(folder, "local", ["a", "b"], "", "fixture")
            self.assertEqual(dispatch.pending(folder, ["a", "b"]), ["b"])
            self.assertEqual(len(list((folder / "errors").glob("*.json"))), 1)
            with patch.object(dispatch, "probe", side_effect=AssertionError):
                done = dispatch.dispatch(
                    Path(tmp), "pit", None, [("a", {})], version="fixture"
                )
            self.assertEqual(done["a"]["host"], "device")

    def test_growth_to_turn_and_right_censoring(self):
        from mt1.growth_v425_diagnostics import conversion

        path = [
            dict(s=s, op=v, cash=1)
            for s, v in ((100, -2), (120, 0), (128, 2), (125, 1))
        ]
        d = conversion(path, "op")
        self.assertEqual((d["first"], d["lag"], d["run"], d["censored"]), (2, 1, 2, 1))
        self.assertEqual(conversion(path, "cash")["due"], 0)
        path[-1]["op"] = 0
        self.assertEqual(conversion(path, "op")["run"], 1)
        self.assertEqual(conversion(path, "op")["censored"], 0)

    def test_exported_splits_isolated(self):
        held = {r["code"] for r in table(DOC / "名单.csv")}
        train = table(DOC / "训练转移.csv")
        for r in train:
            self.assertNotIn(r["id"].split(":")[0], held)
        for r in table(DOC / "训练切分.csv"):
            wanted = [
                x["id"] for x in train if x["t"] == r["t"] and x["label"] < r["cut"]
            ]
            self.assertEqual(";".join(wanted), r["ids"])
            self.assertEqual(int(r["n"]), len(wanted))

    def test_exported_keyed_loss_and_cluster(self):
        # 独立于 report 的顺序：从逐笔原量重取交集、计算聚类和逐股影响。
        from math import sqrt
        from statistics import mean
        from collections import defaultdict

        results = defaultdict(dict)
        for r in table(DOC / "逐笔.csv"):
            if (r["split"], r["h"], r["common"]) != ("晚", "3", "1"):
                continue
            errors = [
                abs(float(r["p_" + k]) - float(r["a_" + k]))
                for k in ("s", "op", "cash")
            ]
            results[r["model"]][r["code"], r["year"]] = mean(errors) / float(r["s0"])
        self.assertEqual(len(results), 11)
        for r in table(DOC / "配对.csv"):
            if (r["split"], r["h"], r["band"]) != ("晚", "3", "交集"):
                continue
            a, b = results[r["model"]], results[r["ref"]]
            self.assertEqual(a.keys(), b.keys())
            self.assertEqual(len(a), int(r["n"]))
            diff = {i: a[i] - b[i] for i in a}
            n = len(diff)
            mu = mean(diff.values())
            totals = defaultdict(list)
            for (c, _), d in diff.items():
                totals[c].append(d)
            g = len(totals)
            self.assertEqual(g, int(r["firms"]))
            half = (
                1.96
                * sqrt(
                    sum((sum(x) - mu * len(x)) ** 2 for x in totals.values())
                    * g
                    / (g - 1)
                )
                / n
            )
            loo = max(
                mean(d for (code, _), d in diff.items() if code != c) for c in totals
            )
            for k, v in dict(
                delta=mu, low=mu - half, high=mu + half, loo_max=loo
            ).items():
                self.assertAlmostEqual(float(r[k]), v)

    def test_capitalized_rollforward_not_sales(self):
        from decimal import Decimal

        total, *parts = [
            r for r in table(DOC / "资本化.csv") if r["code"] == "603986.SH"
        ]
        for k in ("opening", "capitalized", "to_intangible", "closing"):
            self.assertEqual(Decimal(total[k]), sum(Decimal(p[k]) for p in parts))
        for p in parts:
            self.assertEqual(
                Decimal(p["opening"])
                + Decimal(p["capitalized"])
                - Decimal(p["to_intangible"]),
                Decimal(p["closing"]),
            )
            self.assertAlmostEqual(
                float(p["asp_yoy"]),
                (100 + float(p["s_yoy_pct"])) / (100 + float(p["q_yoy_pct"])) - 1,
            )
