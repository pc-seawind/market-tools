"""V426 开发验证；不作为运行闸门。"""

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import subprocess

from mt1 import growth_v426_model as model
from mt1 import growth_v426_sources as source
from mt1.growth_v426_sources import DOC, KNOWN, table
from mt1.growth_v426_panel import flags, meta, visible
from mt1.growth_v426_report import counts, ap, gate, pin, pairing, reduce_windows
from mt1.growth_v424_worker import REQUIRED, DETAIL, snapshot24
from mt1.growth_v425_worker import EXTRA25, calculate
from mt1.growth_v424 import outcome
from mt1.growth_v423_sources import member
from mt1.growth_v425_model import inputs, Direct, eligible, enough
from mt1.growth_v426 import point
from mt1.growth_v426_shadow import thresholds
from mt1.growth_v426_audit import walk


def raw(y, amount=10):
    r = dict.fromkeys(EXTRA25, None)
    r.update(dict.fromkeys((REQUIRED | DETAIL).values(), 0))
    r.update(
        id="t" + str(y),
        year=y,
        typ="1",
        clock=f"{y + 1}0401",
        revenue=amount * 1e8,
        total_assets=10e8,
        operate_profit=-1e8,
        c_pay_acq_const_fiolta=4e8,
    )
    return r


def panel(rows, events=()):
    return calculate(
        dict(
            code="other",
            prior=None,
            events=events,
            versions=rows,
            freeze="20261229",
            roster=[
                dict(
                    year=2021,
                    code="other",
                    group="通信网络设备及器件",
                    cut="20220630",
                    layer="独立",
                )
            ],
        )
    )


class Test426(unittest.TestCase):
    def test_future_and_late(self):
        base = [raw(2019), raw(2020), raw(2021, 13)]
        late = dict(raw(2021, 80), typ="4", clock="20220701", contract_liab=4e8)
        new = base + [late, raw(2022, 1e6)]
        self.assertEqual(panel(base)["origins"], panel(new)["origins"])
        self.assertEqual(snapshot24(new[2:4], "20230630")[0]["s"], 80)
        self.assertEqual(snapshot24(new[2:4], "20230630", True)[0]["s"], 13)
        with patch("mt1.growth_v426_panel.hist", return_value={}):
            item = next(visible({"other": panel(new)}))
        self.assertFalse({"first", "obs", "events", "actual"} & item.keys())
        self.assertEqual(set(item["meta"]), {"cut", "code", "year", "group"})

    def test_exits_reorg_and_maturity(self):
        r = dict(
            code="test",
            name="na",
            list_date="20191231",
            cut="20220630",
            year="2021",
            delist_date="",
            group="g",
            in_date="20220502",
            out_date="20220630",
        )
        self.assertFalse(member(r, "20220630"))
        self.assertTrue(member(r, "20220629"))
        self.assertEqual(meta(r, "x")["age"], 2)
        m = dict(meta(r, "x"), problem="")
        rows = [raw(t) for t in range(2020, 2026)]
        rows[-1]["clock"] = "20260831"
        first = panel(rows)["first"]
        self.assertEqual(outcome(m, first, [], 4)[0]["label"], "20260831")
        self.assertEqual(outcome(m, first, [], 6)[0]["status"], "未成熟")
        self.assertEqual(
            outcome(dict(m, delist="20250101"), first, [], 4)[0]["status"], "退市删失"
        )
        e = dict(year=2021, public_by="20220627")
        self.assertEqual(panel(rows, [e])["origins"][0]["meta"]["problem"], "已知重组")
        self.assertEqual(
            outcome(m, first, [dict(e, year=2022)], 4)[0]["status"], "跨重组"
        )
        del first["2023"]
        self.assertTrue(outcome(m, first, [], 4)[0]["status"].startswith("删失"))

    def test_targets_and_bridge(self):
        a = dict(s=5, cap=2, op=-1, cash=0)
        p = [
            dict(a, s=s, cash=c, op=op)
            for s, c, op in [(10, 100, -2), (19, -2, 1), (18, 1, 1), (20, 2, 1)]
        ]
        f = flags(a, a, p)
        self.assertEqual(
            [
                f[k]
                for k in (
                    "high",
                    "sustain",
                    "leap",
                    "joint",
                    "funded",
                    "positive",
                    "hc",
                )
            ],
            [1, 0, 1, 1, 0, 1, 1],
        )
        self.assertEqual(point(p)["cum"], 1)
        p[-1]["cash"] = 1
        p[-1]["op"] = -2
        self.assertEqual(flags(a, a, p)["hc"], 0)
        self.assertEqual(flags(a, a, p)["stall"], 1)
        self.assertEqual(flags(a, a, p)["leap"], 0)

    def test_missing_and_training_only(self):
        records = []
        for i in range(12):
            o = panel([raw(2020, 2), raw(2021, i + 1)])["origins"][0]
            self.assertEqual(
                (o["b"]["pre"], o["b"]["op"], o["b"]["cash"], o["meta"]["low"]),
                (0, -1, -4, 1),
            )
            records.append(dict(code=str(i // 2), x=inputs(o), label="20180630"))
        self.assertTrue(enough(records))
        self.assertFalse(enough(records[:-1]))
        pre = Direct(records)
        self.assertNotIn("Tdr", pre.params)
        self.assertNotIn("Tdev", pre.params)
        future = dict(
            records[-1], x=dict(records[-1]["x"], Tdev=1e10, B0=1e8), label="20200630"
        )
        other = Direct(eligible(records + [future], "20200630"))
        self.assertEqual(pre.params, other.params)
        self.assertEqual(pre.scale, other.scale)
        self.assertEqual(model.matrix(pre, [future]).shape, (1, len(pre.params)))
        self.assertTrue(model.matrix(pre, [future]).max() < 30)
        self.assertTrue(snapshot24([raw(2021, 0)], "20220630")[1])
        self.assertIsNone(
            snapshot24([dict(raw(2021), operate_profit=None)], "20220630")[0]
        )
        folds = model.fold_ids(records)
        self.assertTrue(all(folds[i] == folds[i + 1] for i in range(0, len(folds), 2)))

    def test_cutoff_zero_rare_negative_slope(self):
        for n in (0, 1, 2):
            self.assertFalse(
                model.class_ok(dict(pos=n, pos_firms=n, neg=10, neg_firms=4))
            )
        self.assertNotIn("raw_cut", model.calibrate([0.2] * 10, [0] * 10))
        self.assertNotIn(
            "raw_cut", model.calibrate([0.9] * 20 + [0.1] * 10, [0] * 20 + [1] * 10)
        )
        out = model.calibrate([0.1] * 17 + [0.4] * 3 + [0.9] * 10, [0] * 20 + [1] * 10)
        self.assertEqual(out["raw_cut"], 0.4)
        self.assertEqual(model.score(out, 0.4)["decision"], 0)
        self.assertEqual(model.score(out, 0.5)["decision"], 1)
        self.assertIsNone(model.score({"status": "折内不足"}, 0.4)["decision"])
        self.assertEqual(
            model.threshold([0.9, 0.8, 0.7] + [0] * 7 + [1] * 40, [0] * 10 + [1] * 40),
            0.8,
        )
        self.assertEqual(gate([])["n"], 0)

    def test_calibration_counts_and_intersection(self):
        rows = [
            dict(
                code="A",
                id="A:" + str(i),
                year=i,
                actual=int(i == 0),
                decision=int(i <= 1),
                model="a",
                p=0.3,
            )
            for i in range(4)
        ]
        stat = counts(rows)
        self.assertEqual((stat["tp"], stat["fp"], stat["tn"], stat["fn"]), (1, 1, 2, 0))
        self.assertAlmostEqual(stat["fpr"], 1 / 3)
        self.assertIsNone(counts(rows[:1])["fpr"])
        self.assertAlmostEqual(ap(rows, "p"), 0.25)
        self.assertIsNone(ap(rows[1:], "p"))
        self.assertEqual(len(reduce_windows(rows, 3)), 2)
        self.assertEqual(
            len(
                pairing(
                    rows
                    + [
                        dict(rows[1], model="b"),
                        dict(rows[0], model="b", decision=None),
                    ],
                    "a",
                    "b",
                )
            ),
            1,
        )
        self.assertAlmostEqual(pin(1, 0, 0.1), 0.1)
        self.assertAlmostEqual(pin(0, 1, 0.1), 0.9)
        self.assertEqual(
            walk(
                [[(1, 2, 0, 0.5, 0), (-1, -1, -2, -2, 1), (-1, -1, -2, -2, 0)]], [0.5]
            ),
            1,
        )

    def test_original_and_company_isolation(self):
        codes = {r["code"] for r in table(DOC / "名单.csv") if not r["reason"]}
        self.assertEqual(len(codes), 141)
        self.assertFalse(codes & source.exclude())
        old = {(r["cut"], r["t"]): r["ids"] for r in table(KNOWN / "训练切分.csv")}
        labels = {
            (r["pool"], r["id"], r["t"]): r["label"]
            for r in table(DOC / "训练标签.csv")
        }
        for r in table(DOC / "训练切分.csv"):
            if r["pool"] == "A":
                self.assertEqual(old[r["cut"], r["t"]], r["ids"])
            ids = r["ids"].split(";") if r["ids"] else []
            self.assertEqual(len(ids), int(r["n"]))
            for key in ids:
                self.assertNotIn(key.split(":")[0], codes)
                self.assertLess(labels[r["pool"], key, r["t"]], r["cut"])
        assigned = defaultdict(set)
        for r in table(DOC / "折外.csv"):
            assigned[r["pool"], r["cut"], r["t"], r["id"].split(":")[0]].add(r["fold"])
        self.assertTrue(all(len(s) == 1 for s in assigned.values()))
        for q in thresholds():
            self.assertLessEqual(q["fp"] * 10, q["neg"])

    def test_reentry_without_request_or_refit(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            with (
                patch.object(source, "ROOT", p),
                patch.object(source, "table", return_value=[dict(code="C", reason="")]),
                patch("mt1.growth_v425_sources.fetch") as fetch,
            ):

                def received(path, api, **params):
                    data = dict(
                        request_id="r",
                        fetched_at="t",
                        fields=[],
                        rows=[],
                        has_more=False,
                    )
                    model.atomic_json(path, data)
                    return data

                fetch.side_effect = received
                self.assertEqual(len(list(source.pages(True))), 6)
                self.assertEqual(len(list(source.pages(True))), 6)
                self.assertEqual(fetch.call_count, 6)
            model.atomic_json(
                p / "visible.json", [dict(id="C:2021", meta=dict(cut="20220630"))]
            )
            model.atomic_json(
                p / "predictions/C:2021.json",
                dict(kind="x", at="t", classes=[], dist=[], paths={}),
            )
            with (
                patch.object(model, "ROOT", p),
                patch.object(model, "save"),
                patch.object(model, "apply_fit") as fit,
            ):
                model.predict()
                fit.assert_not_called()
        cmd = [
            "git",
            "diff",
            "--quiet",
            "d67f4b39",
            "--",
            "docs/growth-v425",
            "docs/growth-v424",
            "docs/growth-v423",
            "mt1/growth_v425*.py",
            "mt1/growth_v424*.py",
            "mt1/growth_v423*.py",
        ]
        subprocess.run(cmd, check=True, timeout=20)

    def test_quantiles_reordered_not_clipped(self):
        import numpy as np
        from unittest.mock import Mock

        def constant(x):
            return Mock(predict=Mock(return_value=np.array([x])))

        reg = dict(
            avg=0,
            RF=constant(1.5),
            GB=constant(-2),
            qr=[constant(1.3), constant(-3), constant(0)],
            emp=[-3, 0, 1.3],
        )
        row = next(model.distribution("op", reg, np.ones((1, 3))))
        self.assertEqual(
            [row[k] for k in ("q10", "q50", "q90", "crossed")], [-3, 0, 1.3, 1]
        )
        self.assertLess(model.undo("g", -3), -0.9)
        self.assertGreater(model.undo("yoy", 1.5), 3)

    def test_pin_and_time_path(self):
        first = panel([raw(2021), raw(2022), raw(2023), raw(2024), raw(2025)])["first"]
        meta0 = dict(year=2021, problem="", delist="")
        first["2023"]["value"]["at"] = "20261201"
        status, p = outcome(meta0, first, [], 4)
        self.assertEqual(status["label"], "20261201")
        self.assertEqual(len(p), 4)
        self.assertEqual(eligible([status], "20261201"), [])
        self.assertEqual(eligible([status], "20261202"), [status])
        p[0]["s"] = 2
        self.assertAlmostEqual(point(p)["implied"], 5 ** (1 / 3) - 1)
