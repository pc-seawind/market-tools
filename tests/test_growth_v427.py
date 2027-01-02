from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from mt1.growth_v427_clock import (
    qi,
    qend,
    calculate,
    period,
    ingest,
    events27,
    visible,
    outcome27,
)
from mt1.growth_v427_dynamic import process, update, evaluate
from mt1.growth_v427_hk import hk_quarter
from mt1.growth_v427_fit import neighbors, threshold, scale, annual
from mt1.growth_v427_report import confusion, ci


def raw(i, s, day=None, typ="1"):
    return dict(
        ref=i,
        end_date=qend(i),
        clock=day or qend(i),
        report_type=typ,
        revenue=s,
        operate_profit=-s,
        n_cashflow_act=0,
        c_pay_acq_const_fiolta=s,
    )


def mock():
    return dict(
        code="x",
        freeze="20261229",
        changes=[],
        intervals=[
            dict(
                list_date="20110101",
                role="独立",
                in_date="20110101",
                out_date="",
                delist_date="",
                sector="光通信",
                group="光纤",
                industry="1",
                name="a",
            )
        ],
        rows=[raw(i, (i % 4 + 1) * 1e8) for i in range(2018 * 4, 2026 * 4)],
    )


class Test427(unittest.TestCase):
    def test_future(self):
        x = mock()
        first = calculate(x)
        for row in x["rows"]:
            if row["clock"] > "20210630":
                row["revenue"] *= 10
        other = calculate(x)
        self.assertNotEqual(first["annual"], other["annual"])
        for k in ("panel", "near"):

            def before(res):
                return [
                    {
                        a: v
                        for a, v in r.items()
                        if k == "panel" or a.startswith("pred_")
                    }
                    for r in res[k]
                    if r["id"][2:] <= "20210630"
                ]

            self.assertTrue(before(first))
            self.assertEqual(before(first), before(other))

    def test_quarters(self):
        y = 2020 * 4
        s = {}
        for i in range(4):
            ingest(s, [raw(y + i, 1e8 * (i + 1))], qend(y + i))
            self.assertEqual(period(s, y + i)["s"], 1)
        self.assertEqual(period(s, y + 3, True)["s"], 4)
        self.assertIsNone(period(s, y + 4))
        self.assertEqual(period(s, y)["op"], -1)
        self.assertEqual(period(s, y)["cfo"], 0)
        self.assertIsNone(period(s, y)["rd"])
        ingest(s, [raw(y + 2, 2e8, typ="4")], "20210501")
        self.assertEqual(period(s, y + 3)["s"], 2)
        ingest(s, [raw(y + 2, 2e8), raw(y + 2, 9e8)], "20210502")
        self.assertIsNone(period(s, y + 3))

    def test_late(self):
        x = mock()
        q = 2021 * 4
        r = next(a for a in x["rows"] if a["end_date"] == qend(q))
        r["clock"] = "20210701"
        v = calculate(x)
        at = next(r for r in v["panel"] if r["cut"] == "20210630")
        self.assertEqual(at["origin"], "20201231")
        self.assertFalse(
            visible(dict(x["intervals"][0], out_date="20210630"), "20210630")
        )
        self.assertEqual(qi("20211231") + 1, qi("20220101"))

    def test_exit(self):
        m = dict(cut="20210630", delist="20220401")
        self.assertEqual(outcome27({}, [], m, "20261229")["status"], "退市删失")
        m["delist"] = ""
        self.assertEqual(
            outcome27({}, [dict(year=2023, public_by="20240101")], m, "20261229")[
                "status"
            ],
            "重组删失",
        )
        self.assertEqual(outcome27({}, [], m, "20241231")["status"], "未成熟")

    def test_training_time(self):
        rows = [
            dict(role="训练", status="成熟", maturity="20210630"),
            dict(role="训练", status="成熟", maturity="20210629"),
            dict(role="独立", cut="20210630", sector="汽车", proof="产品"),
        ]
        with patch("mt1.growth_v427_fit.partition") as fit:
            rows[1]["sector"] = "光通信"
            annual(rows, "20210630", {})
            self.assertEqual(fit.call_args_list[0].args[0], [rows[1]])

    def test_neighbor(self):
        def case(i):
            return dict(
                code=str(i),
                id=str(i),
                stage="扩张",
                g=i,
                op=i,
                net=i,
                buy=i,
                rd=i,
                maturity="20190630",
                hc="1",
                g3=0.1,
                trail="0;1;2",
                sector="汽车",
                proof="产品",
            )

        train = [case(i) for i in range(5)] * 2
        score, links = next(neighbors(train, [case(0)]))
        self.assertIsNone(score)
        self.assertEqual(len(links), 4)
        self.assertNotIn("0", {r["neighbor"] for r in links})
        a, b, _ = scale([case(0), case(0), case(9)], [{}], ["g"])
        self.assertEqual(a[0, 0], b[0, 0])

    def test_abstain(self):
        self.assertNotIn("limit", threshold([1], [0.9]))
        self.assertEqual(
            threshold([1] * 8 + [0] * 16, [0] * 8 + [1] * 16)["status"], "非正斜率"
        )
        m = confusion([dict(hc=1, call=None), dict(hc=0, call="")])
        self.assertEqual((m["total"], m["n"], m["fn"], m["tn"]), (2, 0, 0, 0))
        self.assertIsNone(m["recall"])
        self.assertNotIn("lo", ci([("a", 1), ("a", 0)]))

    def test_mechanical(self):
        x = mock()
        batches = events27(x["rows"], x["freeze"])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            logs, n = process(p, "x", batches, ["20210630"], [], "")
            self.assertGreater(n, 0)
            before = p.read_bytes()
            self.assertEqual(process(p, "x", batches, ["20210630"], [], "")[1], 0)
            self.assertEqual(before, p.read_bytes())
            state = {}
            for day, batch in sorted(batches.items()):
                ingest(state, batch, day, True)
            rows = list(evaluate(logs, state))
            self.assertTrue(rows)
            remain = {
                (r["day"], r["method"]): r["remain_s"] for r in rows if r["remain"]
            }
            for (day, k), v in remain.items():
                if k == "冻结":
                    self.assertEqual(v, remain[day, "仅替换"])

    def test_revise(self):
        book = dict(
            start="20210630", 动态=[[1, 0, 0]] * 16, 仅替换=[[1, 0, 0]] * 16, known=[0]
        )
        q = 2021 * 4
        state = {}
        ingest(state, [raw(q, 2e8, "20210801", "4")], "20210801")
        self.assertTrue(update(book, state, [q])[0]["revision"])
        self.assertEqual(book["仅替换"][1][0], 1)
        self.assertEqual(book["动态"][1][0], 1.5)

    def test_hk(self):
        r = dict(basis="YTD", s=10, op=-1, cfo=5, buy=2, id="b")
        self.assertIsNone(hk_quarter({2: r}, "00992.HK", 2))
        self.assertEqual(hk_quarter({1: dict(r, cfo=2), 2: r}, "00992.HK", 2)["cfo"], 3)
        self.assertEqual(hk_quarter({2: dict(r, basis="Q")}, "01810.HK", 2)["cfo"], 5)
