"""V4.30 开发验算。只读旧档；合成测试不用网络或交易接口。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from mt1 import growth_v430_collect as collect
from mt1.growth_v430_sources import DOC, ROOT, codes, read, table
from mt1.growth_v430_worker import (
    versions,
    span,
    qi,
    qend,
    quality,
    FLOWS,
    STOCKS,
    DEBT,
    predict30,
    actual30,
    calculate,
)
from mt1.growth_v430_price import solve, linear, grade, enterprise
from mt1.growth_v430_returns import events, attribution, security
from mt1.growth_v430_report import reconcile
from mt1.growth_v430_stats import threshold, training, matched, summary, picks, interval
from mt1.growth_v428_verdict import reported_result


def fixture():
    rows = []
    for i in range(2013 * 4, 2026 * 4):
        e = qend(i)
        a = (
            str(i // 4 + 1) + "0430"
            if i % 4 == 3
            else str(i // 4) + ("0430", "0831", "1031")[i % 4]
        )
        s = (i % 4 + 1) * 1e8 * 1.2 ** (i // 4 - 2013)
        rows.append(
            dict(
                clock=a,
                report_type="1",
                ref=str(i),
                end_date=e,
                revenue=s,
                operate_profit=s * 0.15,
                n_income_attr_p=s * 0.11,
                n_cashflow_act=s * 0.16,
                c_pay_acq_const_fiolta=s * 0.10,
                money_cap=1e8,
                minority_int=0,
            )
        )
    return rows


def point():
    day = "20240101"
    rows = fixture()
    est, path = predict30(versions(rows, day), day, "20241231")
    return est, path, dict(close=10, vol=1, total_share=10000)


class Test430(TestCase):
    def test_frozen_and_old(self):
        bl = {r["code"] for r in table(DOC / "排除.csv")}
        self.assertEqual(len(bl), 975)
        self.assertFalse(bl.intersection(codes()))
        self.assertEqual(len(codes()), 141)
        p = ROOT.parent / "growth-v428/prospective"
        old = read(DOC.parent / "growth-v428/事前.json")
        self.assertEqual(read(p / "opening.json"), old["books"])
        self.assertEqual(read(p / "published.json"), old["receipt"])

    def test_clock_conflict_and_revision(self):
        q = qi("20230331")
        r = fixture()
        t = next(x for x in r if x["end_date"] == "20230331")
        rev = dict(t, clock="20240201", report_type="4", revenue=0)
        first = versions([rev, *r], "20240430", True)
        self.assertGreater(first[q]["s"][0], 0)
        self.assertEqual(versions([rev, *r], "20240430")[q]["s"][0], 0)
        self.assertEqual(versions([rev, *r], "20240101")[q]["s"], first[q]["s"])
        self.assertIsNone(
            versions([rev, *r, dict(rev, revenue=1)], "20240430")[q]["s"][0]
        )
        self.assertGreater(
            span(first, q, "ttm")["s"], span(first, q, "quarter")["s"] * 3
        )
        self.assertAlmostEqual(span(first, q + 3, "ttm")["s"], 4 * first[q]["s"][0])

    def test_future_is_not_a_predictor(self):
        a, path, p = point()
        rows = fixture()
        for r in rows:
            if r["clock"] > "20240101":
                r["revenue"] = 1
        b, other = predict30(versions(rows, "20240101"), "20240101", "20241231")
        self.assertEqual((a, path), (b, other))
        self.assertAlmostEqual(a["G"], 0.20)
        actual = actual30(versions(rows, "20261229", True), path)
        t = grade(a, path, actual, solve(a, path, p))
        self.assertEqual([t["quarters"], t["start_q"]], [3, "20240630"])
        self.assertGreater(t["at_s"], "20241231")
        self.assertAlmostEqual(t["surprise_op"], t["error_op"] + t["exante_op"])
        self.assertAlmostEqual(t["surprise_net"], t["error_net"] + t["exante_net"])
        self.assertNotEqual(t["error_s"], 0)

    def test_reorganization_clock(self):
        i = dict(
            code="item",
            rows=fixture(),
            freeze="20261229",
            changes=[dict(year=2024, public_by="20240201")],
            years=[2021, 2022, 2023],
            windows={
                d: dict(begin=d, finish=str(y) + "1231")
                for d, y in (
                    ("20230630", 2024),
                    ("20240101", 2024),
                    ("20240630", 2025),
                    ("20241231", 2025),
                )
            },
            intervals=[
                dict(
                    name="item",
                    list_date="20160101",
                    in_date="20160101",
                    out_date="",
                    delist_date="",
                    sector="x",
                    industry="x",
                    group="x",
                    role="训练",
                )
            ],
        )
        x = calculate(i)
        self.assertEqual(x["ledger"][0]["status"], "重组删失")
        self.assertNotIn("hc", x["ledger"][0])
        self.assertEqual(x["results"][0]["base"]["problem"], "")
        self.assertEqual(x["results"][-1]["base"]["problem"], "已公开交割")
        self.assertEqual(x["ledger"][-1]["status"], "未成熟")

    def test_finance_and_ap(self):
        old = dict.fromkeys([*FLOWS, *STOCKS], 0)
        x = dict(
            old,
            s=10,
            cfo=2,
            cap=3,
            net=-1,
            receipts=1,
            ap=2,
            ar=4,
            inv=1,
            pre=1,
            finance=1,
            cash_change=-0.5,
            dep=1,
            ebit30=2,
            borrow=5,
            repay=3,
            raise_eq=4,
            sub_eq=1,
        )
        r = quality(x, old)
        self.assertEqual(
            [
                r[k]
                for k in (
                    "wc",
                    "net_investment",
                    "fcff_proxy",
                    "external_support",
                    "ex_sub_raise",
                    "loan_net",
                )
            ],
            [4, 6, -4.5, 1, 3, 2],
        )
        self.assertEqual(r["without_financing"], -1.5)
        self.assertIsNone(r.get("growth_op"))
        cash = quality(dict(x, net=1, cfo=4, amort=None), old)
        self.assertEqual(cash["net_ex_ap_increase"], -1)
        self.assertEqual(cash["financing"], "净流入")
        self.assertNotIn("net_investment", cash)

    def test_wacc_tax_and_no_solution(self):
        a, path, p = point()
        x = solve(a, path, p)
        self.assertAlmostEqual(x["pv"], x["ev"])
        self.assertGreater(solve(a, path, p, w=0.12)["required"], x["required"])
        self.assertLess(solve(a, path, p, tax=0.15)["required"], x["required"])
        self.assertEqual(solve(a, path, p, w=0.02)["issue"], "稳态不可识别")
        self.assertEqual(linear(1, 0, 0), (None, "无解"))
        self.assertEqual(linear(0, 0, 0), (None, "多解"))
        self.assertGreater(
            solve(a, path, p, dilute=0.1)["ev"],
            solve(a, path, p, dilute=0.1, paid=0.8)["ev"],
        )
        self.assertEqual(enterprise(a, dict(p, total_share=0))["issue"], "缺股数")
        self.assertEqual(len(x["debt_missing"].split(";")), len(DEBT))
        self.assertEqual(solve(dict(a, cash=1000), path, p)["issue"], "EV非正")

    def test_split_buyback_loss_and_cash(self):
        a = dict(close=10, adj_factor=1, total_share=10000)
        b = dict(close=5, adj_factor=2.25, total_share=20000)
        d = dict(ex_date="20240602", div_proc="实施", stk_div=1, cash_div_tax=1)
        actions = events([d, d], "20240102", "20241231")
        x = dict(op=-1, s=10, parent=-1)
        y = dict(op=1, s=10, parent=0)
        r = attribution(a, b, x, y, actions)
        self.assertEqual(r["basis"], "PS")
        self.assertEqual(r["share_effect"], 0)
        self.assertAlmostEqual(r["cash_return"], 0.1)
        self.assertAlmostEqual(r["other"], 0.025)
        self.assertEqual(r["ret"], 0.125)
        self.assertAlmostEqual(r["residual"], 0)
        self.assertLess(
            attribution(a, dict(b, total_share=22000), x, y, actions)["share_effect"], 0
        )
        reconcile(
            r,
            dict(begin="20240101", finish="20241231"),
            [],
            [dict(source="r", row="1", FINISHDATE="2024-05-05", REPURNUM="1")],
            [d],
        )
        self.assertEqual(r["other_share_effect"], 0)
        self.assertTrue(
            events([d, dict(d, stk_div=0)], "20240102", "20241231")["event_gap"]
        )

    def test_censor_and_halt(self):
        w = dict(begin="1", finish="2")
        obs = {("000300.SH", s): dict(close=1) for s in "12"}
        for s in "12":
            obs["x", s] = dict(halt=True, close=1, vol=1, adj_factor=1)
        r = security(w, obs, "x", [], {}, {}, "2", False)
        self.assertEqual([r["lo"], r["hi"]], [-1, "+∞"])
        self.assertNotIn("ret", r)

    def test_budget_and_isolation(self):
        rows = [
            dict(
                code=str(i),
                hc=0 if i < 16 else 1,
                G=i,
                year="2017",
                label_at="20210630",
            )
            for i in range(24)
        ]
        self.assertEqual(threshold(rows, "G")["limit"], 14)
        self.assertNotIn("limit", threshold(rows[:-1], "G"))
        self.assertFalse(training(rows, "G", "20210630", {"0"}))
        self.assertEqual(training(rows, "G", "20210701", {"0"}), rows[:1])
        chosen = picks(rows, "G")
        self.assertEqual(chosen, {"22", "23"})
        tests = [dict(r, call=int(r["code"] in chosen)) for r in rows]
        tests[-1].update(hc=None)
        tests[0].update(call=1)
        t = summary(tests)
        self.assertEqual((t["calls"], t["judged"], t["fpr"]), (3, 2, 1 / 16))
        self.assertIsNone(summary([dict(tests[0], call=None)])["TN"])
        self.assertEqual(interval(1, [1, None]), (None, None))

    def test_related_and_zero_cash(self):
        a = dict(id="a", day="1", sector="j", band=0, cell="11", code="a")
        b = dict(a, code="b", cell="01")
        self.assertEqual(matched([a, b], {"a": {"z"}, "b": {"z"}})[0]["n"], 0)
        series = [dict(s=s, op=0, cfo=1, buy=1) for s in (8000, 9000, 11000, 12167)]
        self.assertEqual(reported_result(series, "YTD")["decision"], 0)

    def test_resume(self):
        with (
            TemporaryDirectory() as d,
            patch.object(collect, "ROOT", Path(d)),
            patch.object(collect, "fetch") as f,
        ):
            p = Path(d) / "source/page-0.json"
            p.parent.mkdir()
            p.write_text(json.dumps(dict(has_more=False, rows=[])))
            self.assertEqual(
                len(list(collect.pages([("page", "income", {})], True))), 1
            )
            f.assert_not_called()


class Delivered430(TestCase):
    def test_real_membership_and_reentry(self):
        n = len(codes())
        ledger = table(DOC / "分母.csv")
        self.assertEqual(len({r["id"] for r in ledger}), 5 * n)
        self.assertTrue(all(not r["hc"] for r in ledger if r["status"] != "成熟"))
        self.assertEqual({r["code"] for r in table(DOC / "分片.csv")}, set(codes()))
        receipt = table(DOC / "批次.csv")[-1]
        self.assertEqual((receipt["new"], receipt["left"]), ("0", "[]"))
        self.assertEqual(len(table(DOC / "逐笔.csv")), 8 * n)
        self.assertEqual(len(table(DOC / "归因.csv")), 8 * n)

    def test_every_price_grade_and_event(self):
        for r in table(DOC / "情景.csv"):
            if not r["issue"]:
                self.assertAlmostEqual(float(r["ev"]), float(r["pv"]), places=6)
                if r["scale"]:
                    self.assertAlmostEqual(
                        float(r["scale_back"]), float(r["ev"]), places=6
                    )
        for r in table(DOC / "判卷.csv"):
            for k in ("s", "op", "net", "growth"):
                if r["surprise_" + k]:
                    self.assertAlmostEqual(
                        float(r["error_" + k]) + float(r["exante_" + k]),
                        float(r["surprise_" + k]),
                        places=6,
                    )
        for r in table(DOC / "归因.csv"):
            self.assertLess(r["day"], r["begin"])
            if r["residual"]:
                self.assertAlmostEqual(float(r["residual"]), 0)
                self.assertAlmostEqual(
                    float(r["share_effect"]),
                    float(r["seo_effect"]) + float(r["other_share_effect"]),
                )
            if r["op_effect"]:
                self.assertAlmostEqual(
                    float(r["fundamental"]),
                    float(r["op_effect"]) + float(r["conversion_effect"]),
                )
        for r in table(DOC / "时点质量.csv"):
            self.assertLessEqual(r["at"], r["cutoff"])
        for r in table(DOC / "首见实绩.csv"):
            self.assertGreater(qi(r["period"]), qi(r["day"]))

    def test_rolling_training_is_disjoint(self):
        trained = set()
        for r in table(DOC / "训练.csv"):
            self.assertLess(r["at"], r["day"])
            trained.add(r["id"].split(":")[0])
        for r in table(DOC / "判定.csv"):
            if r["formal"]:
                self.assertNotIn(r["id"].split(":")[0], trained)
        for r in table(DOC / "集合.csv"):
            if r["mode"] == "K" and r["day"] != "合并":
                self.assertEqual(int(r["calls"] or 0), int(r["eligible"]) // 10)
                if r["fpr"]:
                    self.assertAlmostEqual(
                        float(r["fpr"]), int(r["FP"]) / (int(r["TN"]) + int(r["FP"]))
                    )

    def test_revealed_events_and_component_means(self):
        original = {(r["id"], r["day"]): r for r in table(DOC / "归因.csv")}
        supplement = table(DOC / "集智补证.csv")
        self.assertEqual(len(supplement), 2)
        for r in supplement:
            old = original[r["id"], r["day"]]
            self.assertEqual(old["basis"], "权益待拆")
            self.assertEqual(float(r["ret"]), float(old["ret"]))
            self.assertAlmostEqual(float(r["split"]), 1.3)
            self.assertAlmostEqual(float(r["cash_return"]), 0)
            self.assertGreater(float(r["economic_change"]), 0)
        for r in table(DOC / "回报拆项.csv"):
            if r["basis"] in ("PE", "PS"):
                self.assertAlmostEqual(
                    float(r["ret"]),
                    sum(
                        float(r[k])
                        for k in (
                            "fundamental",
                            "multiple_effect",
                            "share_effect",
                            "cash_return",
                            "other",
                        )
                    ),
                )
