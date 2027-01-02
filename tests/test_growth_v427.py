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

    def test_resume_once(self):
        from mt1 import growth_v427_dynamic as mod
        from mt1.data import atomic_json

        c = "688256.SH"
        with tempfile.TemporaryDirectory() as d, patch.object(mod, "ROOT", Path(d)):
            src = Path(d) / "journals" / (c + ".json")
            target = Path(d) / "live" / src.name
            inbox = Path(d) / src.name
            atomic_json(
                src,
                dict(cursor="20261229", state={}, books=[], versions=[], rolling=[]),
            )
            old = src.read_bytes()
            r = dict(
                raw(8107, 1e8, "20270325"),
                ts_code=c,
                ann_date="20270324",
                f_ann_date="20270326",
            )
            batch = [dict(id="late", day="20270325", rows=[r])]
            atomic_json(inbox, batch)
            with self.assertRaises(ValueError):
                mod.resume(inbox)
            batch[0]["day"] = r["clock"] = "20270327"
            atomic_json(inbox, batch)
            mod.resume(inbox)
            once = target.read_bytes()
            mod.resume(inbox)
            self.assertEqual(once, target.read_bytes())
            self.assertEqual(old, src.read_bytes())
            self.assertEqual(mod.read(target)["cursor"], "20270327")

    def test_live_hk(self):
        from mt1 import growth_v427_hk as mod
        from mt1.data import atomic_json

        c = "00992.HK"
        with tempfile.TemporaryDirectory() as d, patch.object(mod, "ROOT", Path(d)):
            src = Path(d) / "journals" / (c + ".json")
            atomic_json(src, dict(events=[], fixed={}, versions=[], rows=[]))
            old = src.read_bytes()
            r = dict(
                id="ln",
                day="20260801",
                unit="USD",
                i=8105,
                s=10,
                op=-1,
                basis="YTD",
                cfo=3,
                buy=1,
            )
            mod.append_hk(c, [r])
            result = mod.append_hk(c, [r])
            self.assertEqual(len(result["events"]), 1)
            self.assertEqual(result["rows"][0]["fy_end"], "20270331")
            with self.assertRaises(ValueError):
                mod.append_hk(c, [dict(r, id="rn", unit="CNY")])
            self.assertEqual(src.read_bytes(), old)

    def test_frozen_split_and_timing(self):
        from mt1.growth_v427_readout import get
        from mt1.growth_v427_sources import OLD, table, exclude

        seen = exclude() | {
            r["code"] for f in ("名单", "原始版本") for r in table(OLD / (f + ".csv"))
        }
        roles = {}
        for r in get("区间"):
            if not r["reason"]:
                self.assertEqual(roles.setdefault(r["code"], r["role"]), r["role"])
        self.assertEqual(len(roles), 244)
        self.assertFalse(seen & {c for c, label in roles.items() if label == "独立"})
        self.assertFalse(set(roles) & {r["code"] for r in table(OLD / "八股.csv")})
        y = {r["id"]: r["maturity"] for r in get("实绩年") if r["status"] == "成熟"}
        q = {
            (r["id"], r["h"]): r["maturity"]
            for r in get("实绩季")
            if r["status"] == "成熟"
        }
        restored = {}
        for r in get("训练撤回"):
            if r["status"] == "成熟":
                pair = r["id"], r["h"]
                self.assertLess(r["day"], r["withdraw"])
                q[pair] = r["maturity"]
                restored[pair] = r["day"]
        self.assertEqual(len(restored), 10)
        folds = {}
        for row in get("折外"):
            k = row["key"], row["id"].split(":")[0]
            self.assertEqual(folds.setdefault(k, row["fold"]), row["fold"])
        for name in ("切分", "季切分", "行业切分", "消费补切分"):
            for r in get(name):
                day = r["key"][:8] if "key" in r else r["day"]
                for key in filter(None, r["ids"].split(";")):
                    self.assertEqual(roles[key.split(":")[0]], "训练")
                    if name != "切分":
                        pair = key, r.get("h") or r["key"][-1]
                        if pair in restored:
                            self.assertEqual(day, restored[pair])
                    self.assertLess(
                        y[key]
                        if name == "切分"
                        else q[key, r.get("h") or r["key"][-1]],
                        day,
                    )
        for name in ("邻居", "补证邻居"):
            used = set()
            for r in get(name):
                target, day = r["id"].split(":")
                source = r["neighbor"].split(":")[0]
                self.assertNotEqual(target, source)
                self.assertEqual(roles[source], "训练")
                self.assertLess(y[r["neighbor"]], day)
                k = r["id"], r.get("old"), source
                self.assertNotIn(k, used)
                used.add(k)

    def test_hk_archive_cash(self):
        from mt1.growth_v427_readout import get
        from mt1.growth_v427_sources import OLD, table

        old = {
            (r["code"], r["i"]): r
            for r in table(OLD.parent / "growth-v420/r2/港股季度.csv")
        }
        for r in get("港股原钟"):
            src = old.pop((r["code"], r["i"]))
            self.assertAlmostEqual(float(src["cfo"]) / 1e8, float(r["q_cfo"]))
            self.assertAlmostEqual(float(src["cash"]) / 1e8, float(r["q_net"]))
            self.assertEqual(r["day"], src["ann"])
        self.assertFalse(old)
