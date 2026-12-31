import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import subprocess
from collections import defaultdict

from mt1 import growth_v424 as run
from mt1.growth_v424_sources import OLD, DOC, table, roster, member
from mt1.growth_v424_report import binary
from mt1.growth_v424_worker import enrich, stage24, snapshot24, net24, calculate
from mt1.growth_v424_model import (
    Fit,
    features,
    target,
    predict,
    advance,
    legacy,
    summary,
    bridge,
    MODELS,
)


def company(s):
    return enrich(
        dict(
            s=s,
            assets=s,
            bank=0.1 * s,
            ap=0.1 * s,
            cap=0.8 * s,
            equity=0.5 * s,
            cost=0.6 * s,
            sell=0.05 * s,
            admin=0.07 * s,
            op=0.2 * s,
            fin=0.01 * s,
            cfo=0.24 * s,
            buy=0.05 * s,
            inv=0.08 * s,
            ar=0.04 * s,
            pre=0.03 * s,
            receipt=s,
            rd=0.05 * s,
            dep=0.04 * s,
            amort=0.03 * s,
            deferred=0,
            missing="",
        )
    )


def record():
    return dict(
        typ="1",
        clock="20190412",
        id="a",
        year="2018",
        total_hldr_eqy_inc_min_int=60e8,
        revenue=100e8,
        operate_profit=-1e8,
        oper_cost=80e8,
        total_assets=120e8,
        money_cap=30e8,
        acct_payable=10e8,
        n_cashflow_act=0,
        c_pay_acq_const_fiolta=4e8,
        prepayment=0,
        accounts_receiv=1e8,
        inventories="",
        fin_exp=-1e8,
        sell_exp=1e8,
        admin_exp=1e8,
    )


class Mechanics(unittest.TestCase):
    def test_clock_duplicate_and_null(self):
        first = record()
        adj = dict(first, typ="4", clock="20200411", revenue=200e8)
        v, e = snapshot24([first, first, adj], "20190630")
        self.assertFalse(e)
        self.assertEqual(
            (v["s"], v["cfo"], v["pre"], v["inv"], v["cash"], v["ebit"]),
            (100, 0, 0, None, -4, -2),
        )
        self.assertNotIn("wc", v)
        self.assertEqual(snapshot24([first, adj], "20200630")[0]["s"], 200)
        self.assertEqual(snapshot24([first, adj], "20200630", True)[0]["s"], 100)
        self.assertIn("缺版", snapshot24([dict(first, clock="")], "20200630")[1])
        self.assertIn(
            "冲突", snapshot24([first, dict(first, revenue=101e8)], "20190630")[1]
        )

    def test_future_disturbance_and_isolation(self):
        raw = record()
        x = dict(
            versions=[raw, dict(raw, year="2017")],
            code="A",
            freeze="20261229",
            events=[],
            roster=[dict(year=2018, cut="20190630")],
        )
        base = calculate(x)["origins"]
        x["versions"].extend(
            [
                dict(raw, year="2019", clock="20200202", revenue=1),
                dict(raw, typ="4", clock="20211010", revenue=1),
            ]
        )
        self.assertEqual(base, calculate(x)["origins"])
        m = dict(code="A", year=2019, cut="20200630", missing="")
        o = dict(meta=m, a=company(50), b=company(60), z=None)
        train = [
            dict(
                id=str(i),
                code=str(i),
                label="20200629",
                features=features(o["a"], o["b"], None),
                target=target(o["b"], company(72)),
            )
            for i in range(12)
        ]
        before = run.simulate(o, train)
        self.assertEqual(
            before,
            run.simulate(
                o,
                train
                + [dict(code="A", label="20190501"), dict(code="B", label=m["cut"])],
            ),
        )
        self.assertEqual(run.simulate(o, train[:11])["split"]["limit"], "训练不足")
        self.assertEqual(
            run.simulate(o, [dict(t, code="B") for t in train])["split"]["limit"],
            "训练不足",
        )

    def test_maturity_missing_delist_and_event(self):
        m = dict(year=2022, problem="", delist="")
        first = {str(y): dict(value=dict(at="20260801")) for y in range(2023, 2026)}
        self.assertEqual(run.outcome(m, first, [], 3)[0]["label"], "20260801")
        self.assertEqual(run.outcome(m, first, [], 4)[0]["status"], "未成熟")
        self.assertEqual(
            run.outcome(dict(m, delist="20240403"), first, [], 3)[0]["status"],
            "退市删失",
        )
        self.assertEqual(
            run.outcome(m, first, [dict(public_by="20240506", year=2024)], 3)[0][
                "status"
            ],
            "跨重组",
        )
        del first["2024"]
        self.assertIn("删失2024", run.outcome(m, first, [], 3)[0]["status"])

    def test_after_cut_bridge_and_duration(self):
        a, b, c, d = [company(s) for s in [90, 100, 200, 230]]
        c["cash"] = -80
        d["cash"] = 10
        one = summary(a, b, [c, d], 1)
        self.assertEqual(
            (one["high"], one["funded"], one["cum"], one["duration"], one["s_base"]),
            (1, 1, 10, 1, 200),
        )
        self.assertEqual(summary(a, b, [c, d], 0)["gap"], 80)
        self.assertEqual(one["brake_at"], 1)
        self.assertEqual(summary(a, b, [dict(c, cash=0)], 0)["joint"], 0)
        self.assertEqual(summary(a, b, [dict(c, op=10, cash=1)], 0)["persist"], 0)

    def test_path_not_capped(self):
        a, b = company(100), company(260)
        for step in (1.65, 0.65):
            train = [
                dict(
                    id=str(i),
                    features=features(a, b, None),
                    target=target(b, company(b["s"] * step)),
                )
                for i in range(12)
            ]
            path = predict(Fit(train, "近邻"), None, a, b)
            self.assertAlmostEqual(path[-1]["s"], 260 * step**6)
            self.assertEqual(summary(a, b, path[:3], 0)["high"], int(step > 1))
        for model in ("421P", "422P"):
            self.assertLess(summary(a, b, legacy(a, b, model)[:3], 0)["g"], 0.115)
        self.assertEqual(stage24(company(3), company(6), company(9))["bounce"], 1)
        self.assertEqual(stage24(company(3), company(6))["low"], 1)
        self.assertEqual(stage24(a, b)["jump"], 1)
        self.assertEqual(stage24(a, dict(b, s=5, rd=3, op=-3))["stage"], "技术验证")

    def test_tax_and_reinvestment(self):
        a, b = company(90), company(100)
        c = advance(a, target(a, b))
        for k in ("s", "op", "cfo", "cash", "cap", "wc", "nopat", "da"):
            self.assertAlmostEqual(c[k], b[k])
        self.assertEqual(net24(-12), -12)
        self.assertAlmostEqual(c["nopat"], 16.8)
        br = bridge(a, c)
        self.assertAlmostEqual(br["economic"], 8.8)
        self.assertAlmostEqual(
            c["cash"], br["economic"] + br["non_da"] + br["asset_resid"]
        )
        self.assertAlmostEqual(c["cash"], 19)
        self.assertIsNone(bridge(b, a)["iroic"])
        self.assertIsNone(bridge(b, b)["iroic"])
        self.assertEqual(
            bridge(a, dict(b, dep=None, da=None))["economic"], br["economic"]
        )

    def test_denominator(self):
        r = [
            dict(a_high=1, p_high=0),
            dict(a_high=0, p_high=1),
            dict(a_high=0, p_high=0),
        ]
        self.assertEqual(binary(r, "high")["fpr"], 0.5)
        self.assertIsNone(binary(r[:1], "high")["precision"])
        self.assertIsNone(binary(r[1:], "high")["recall"])

    def test_fit_reentry(self):
        case = dict(
            meta=dict(code="A", year=2020, cut="20210630", problem="", missing=""),
            id="A:2020",
            z=None,
            a=company(1),
            b=company(2),
        )
        with TemporaryDirectory() as td, patch.object(run, "ROOT", Path(td)):
            self.assertEqual(run.project([case], []), 1)
            with patch.object(run, "simulate", side_effect=AssertionError()):
                self.assertEqual(run.project([case], []), 0)

    def test_frame(self):
        selected = [r for r in roster() if not r["reason"] and r["layer"] == "新增"]
        self.assertFalse(
            {r["code"] for r in selected} & {r["code"] for r in table(OLD / "候选.csv")}
        )
        self.assertTrue(all(member(r, r["cut"]) for r in selected))


class Published(unittest.TestCase):
    def test_old_files(self):
        subprocess.run(
            [
                "git",
                "diff",
                "--exit-code",
                "098e654",
                "--",
                "docs/growth-v42[0123]/*",
                "mt1/growth_v42[0123]*",
                "tests/test_growth_v42[0123]*",
            ],
            check=True,
        )

    def test_join_and_split(self):
        held = {r["code"] for r in table(DOC / "名单.csv") if r["layer"] == "新增"}
        known = {r["id"]: r["label"] for r in table(DOC / "训练转移.csv")}
        for r in table(DOC / "训练切分.csv"):
            for ident in r["ids"].split(";") if r["ids"] else []:
                self.assertLess(known[ident], r["cut"])
                self.assertNotIn(ident.split(":")[0], held | {r["code"]})
        cells = defaultdict(list)
        for r in table(DOC / "逐笔.csv"):
            if r["paired"] == "1":
                cells[r["code"], r["year"], r["window"], r["h"]].append(r["model"])
        self.assertTrue(cells)
        self.assertTrue(all(sorted(v) == sorted(MODELS) for v in cells.values()))
        for r in table(DOC / "归因.csv"):
            if r["largest"]:
                self.assertAlmostEqual(
                    float(r["error"]),
                    sum(
                        float(r[k])
                        for k in (
                            "税后",
                            "转换",
                            "库存",
                            "应收",
                            "预付",
                            "应付",
                            "购建",
                        )
                    ),
                    places=7,
                )
        self.assertEqual(len(table(DOC / "八股.csv")), 8)

    def test_replay_and_independent_cash(self):
        replay = table(DOC / "旧主复核.csv")
        for r in replay:
            if r["state"]:
                self.assertEqual(r["state"], r["old_state"])
                for k, v in r.items():
                    if k.endswith("_diff"):
                        self.assertAlmostEqual(float(v), 0)
        groups = table(DOC / "独算汇总.csv")
        self.assertGreaterEqual(len(groups), 2)
        audit = table(DOC / "独算逐年.csv")
        self.assertEqual(len(audit), 4 * sum(int(i["n"]) for i in groups))
        self.assertLess(max(abs(float(r["delta"])) for r in audit), 1e-7)
        rows = [
            r
            for r in table(DOC / "逐笔.csv")
            if r["paired"] == "1"
            and r["split"] == "新增晚"
            and r["window"] == "完整"
            and r["model"] == "近邻"
            and r["h"] == "3"
        ]
        self.assertTrue(rows)
        for g in groups:
            sub = [r for r in rows if r["group"] == g["group"]]
            self.assertEqual(len(sub), int(g["n"]))
            for label in ("high", "positive", "joint", "funded", "persist"):
                for k in ("tp", "fp", "tn", "fn"):
                    cnt = sum(
                        r["p_" + label] == str(int(k[1] == "p"))
                        and ((r["a_" + label] == r["p_" + label]) == (k[0] == "t"))
                        for r in sub
                    )
                    self.assertEqual(int(g[label + "_" + k]), cnt)

    def test_revision_and_delayed_raw(self):
        raw = table(DOC / "原始版本.csv")
        self.assertTrue(any(r["actual"] > r["ann"] and r["ann"] for r in raw))
        for r in raw:
            self.assertEqual(r["clock"], max(r["actual"], r["ann"]) if r["ann"] else "")
        anchors = table(DOC / "可见截面.csv")
        self.assertTrue(all(i["at"] <= i["cut"] for i in anchors))
        self.assertTrue(
            all(i["latest"] < i["cut"] for i in table(DOC / "经验频率.csv"))
        )
        old = [
            i
            for i in table(DOC / "覆盖敏感性.csv")
            if i["band"] == "423严格交集" and i["h"] == "3"
        ]
        self.assertEqual({i["model"] for i in old}, set(MODELS))
        self.assertEqual(len({i["n"] for i in old}), 1)
