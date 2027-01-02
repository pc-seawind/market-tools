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


class Test427Batch(unittest.TestCase):
    def test_annual_and_q1_share_previous_version(self):
        from mt1.growth_v427_dynamic import advance
        import json

        t = 4 * 2021
        day = "20220430"

        def run(batch):
            state = {}
            ingest(state, [raw(t + 2, 300e8)], "20211031")
            path = [[100, -100, -100]] * 16
            book = dict(
                start="20210630",
                known=[0, 1, 2],
                季节=path,
                冻结=path,
                仅替换=path.copy(),
                动态=path.copy(),
            )
            ledger = dict(books=[book], versions=[], rolling=[], state=state)
            advance("x", ledger, day, batch, False, [], "")
            v = ledger["versions"][-1]
            return book, json.loads(v["surprise"])

        rows = [raw(t + 3, 420e8, day), raw(t + 4, 90e8, day)]
        book, news = run(rows)
        self.assertEqual((book, news), run(rows[::-1]))
        self.assertEqual([r["pred"][0] for r in news], [100, 100])
        self.assertEqual([r["innovation"][0] for r in news], [20, -10])
        self.assertEqual(
            book["动态"][3:6], [[120, -120, -120], [90, -90, -90], [105, -105, -105]]
        )
        self.assertEqual(book["动态"][8][0], 100)  # 100 + 20/4 - 10/2
        self.assertEqual(book["仅替换"][5][0], 100)
        self.assertEqual(book["冻结"][3][0], 100)

    def test_cumulative_revision_late_and_zero(self):
        t = 4 * 2021
        state = {}
        book = dict(
            start="20210630",
            known=[0],
            动态=[[100, -100, -100]] * 16,
            仅替换=[[100, -100, -100]] * 16,
        )
        ingest(state, [raw(t, 100e8), raw(t + 2, 300e8)], "20211030")
        self.assertFalse(update(book, state, [t + 2]))
        ingest(state, [raw(t + 1, 200e8)], "20211101")
        self.assertEqual(len(update(book, state, [t + 1])), 2)
        self.assertEqual(book["known"], [0, 1, 2])
        ingest(state, [raw(t, 110e8, typ="4")], "20211102")
        diff = update(book, state, [t])
        self.assertEqual([r["innovation"][0] for r in diff], [10, -10])
        self.assertTrue(all(r["revision"] for r in diff))
        self.assertEqual([v[0] for v in book["动态"][:4]], [110, 90, 100, 100])
        self.assertEqual(book["动态"][5][0], 97.5)

    @staticmethod
    def ln(j, day, **kw):
        r = dict(
            id=day + str(j),
            i=8101 + j,
            day=day,
            unit="USD",
            basis="YTD",
            s=100,
            op=10,
            cfo=10 * (j + 1),
            buy=2 * (j + 1),
        )
        return r | kw

    def ln_book(self):
        return dict(
            events=[self.ln(0, "20250801")],
            fixed={"8101": dict(base=8101, known=[0], path=[[100, 10, 8]] * 16)},
            versions=[],
            rows=[],
        )

    def test_hk_zero_is_known_and_correction_respects_it(self):
        from mt1.growth_v427_hk import advance_hk

        b = self.ln_book()
        f = b["fixed"]["8101"]
        for j, day in [(1, "20251101"), (2, "20260201")]:
            advance_hk(b, "00992.HK", self.ln(j, day))
        self.assertEqual(f["known"], [0, 1, 2])
        self.assertEqual(b["versions"][-1]["surprise"][0]["delta"], [0, 0, 0])
        advance_hk(b, "00992.HK", self.ln(0, "20260301", s=110))
        self.assertEqual(f["path"][2], [100, 10, 8])
        self.assertEqual(f["path"][3], [105, 10, 8])
        self.assertEqual(b["versions"][0]["path"][0], [100, 10, 8])
        advance_hk(b, "00992.HK", self.ln(0, "20260302", s=110, cfo=14))
        self.assertEqual([x[2] for x in f["path"][:4]], [12, 4, 8, 8])
        self.assertEqual(f["path"][5][2], 7)

    def test_hk_late_ytd_and_same_day_reentry(self):
        from mt1 import growth_v427_hk as mod
        from mt1.data import atomic_json

        c = "00992.HK"

        def run(rows):
            with tempfile.TemporaryDirectory() as d, patch.object(mod, "ROOT", Path(d)):
                atomic_json(Path(d) / "journals" / (c + ".json"), self.ln_book())
                b = mod.append_hk(c, rows)
                self.assertEqual(b, mod.append_hk(c, rows))
                return b

        # 先见累计Q3，迟到的H1使Q2和Q3同时可算；不可将Q2的意外先传给Q3。
        late = run([self.ln(2, "20260201", cfo=36), self.ln(1, "20260202", cfo=30)])
        self.assertEqual(late["rows"][0]["status"], "缺累计前序")
        self.assertEqual(
            [s["delta"][2] for s in late["versions"][-1]["surprise"]], [10, -4]
        )
        self.assertEqual(late["fixed"]["8101"]["path"][3][2], 11)
        same = [self.ln(1, "20260202", s=130), self.ln(2, "20260202", s=90)]
        b = run(same)
        self.assertEqual(b, run(same[::-1]))
        self.assertEqual(len(b["versions"]), 1)
        self.assertEqual(b["fixed"]["8101"]["path"][3][0], 110)

    def test_a_same_day_delivery_atomic(self):
        from mt1 import growth_v427_dynamic as mod
        from mt1.data import atomic_json

        c, day = "688256.SH", "20270430"
        with tempfile.TemporaryDirectory() as d, patch.object(mod, "ROOT", Path(d)):
            src = Path(d) / "journals" / (c + ".json")
            inbox = Path(d) / src.name
            live = Path(d) / "live" / src.name
            atomic_json(
                src,
                dict(cursor="20261229", state={}, books=[], versions=[], rolling=[]),
            )
            rows = [
                dict(raw(i, 1e8, day), ts_code=c, ann_date=day, f_ann_date=day)
                for i in (8108, 8107)
            ]

            def send():
                atomic_json(
                    inbox,
                    [dict(id=str(i), day=day, rows=[r]) for i, r in enumerate(rows)],
                )
                mod.resume(inbox)

            rows[1]["f_ann_date"] = "20270501"
            with self.assertRaises(ValueError):
                send()
            self.assertEqual(live.read_bytes(), src.read_bytes())
            rows[1]["f_ann_date"] = day
            send()
            self.assertEqual(set(mod.read(live)["state"]), {"8107", "8108"})
            before = live.read_bytes()
            send()
            self.assertEqual(before, live.read_bytes())

    def test_archived_prior_and_locked_actuals(self):
        """不用更新器，按上版及仅替换账重建每个未知季，含末年收入非正版本。"""
        import json
        from mt1.growth_v427_readout import get

        for name in ("动态", "六股续读"):
            rows = get(name)
            swaps = {
                (r["id"], r["day"]): json.loads(r["path"])
                for r in rows
                if r["method"] == "仅替换"
            }
            latest = {}
            known = {}
            for r in rows:
                if r["method"] != "动态":
                    continue
                k = r["id"]
                path = json.loads(r["path"])
                observed = swaps[k, r["day"]]
                if k not in latest:
                    self.assertEqual(path, observed)
                    known[k] = {0}
                else:
                    prior = latest[k]
                    ds = {}
                    for u in json.loads(r["surprise"]):
                        j = qi(u["q"]) - int(k.split(":")[1][:4]) * 4
                        self.assertEqual(u["pred"], prior[j], (k, r["day"], j))
                        self.assertEqual(u["obs"], observed[j])
                        self.assertEqual(u["revision"], j in known[k])
                        ds[j] = [a - b for a, b in zip(observed[j], prior[j])]
                        self.assertEqual(u["innovation"], ds[j])
                    known[k].update(ds)
                    for t, v in enumerate(path):
                        if t in known[k]:
                            self.assertEqual(v, observed[t])
                        else:
                            for m, x in enumerate(v):
                                change = sum(
                                    d[m] / 2 ** ((t - i + 3) // 4)
                                    for i, d in ds.items()
                                    if i < t
                                )
                                self.assertAlmostEqual(
                                    x, prior[t][m] + change, places=8
                                )
                latest[k] = path
            self.assertEqual(len(latest), 433 if name == "动态" else 6)

    def test_hk_archived_fixed_versions(self):
        from ast import literal_eval
        from mt1.growth_v427_hk import advance_hk
        from mt1.growth_v427_readout import get

        for c in ("00992.HK", "01810.HK"):
            b = dict(events=[], fixed={}, versions=[], rows=[])
            for r in get("港股原钟"):
                if r["code"] == c:
                    actual = {k: float(r[k]) for k in ("s", "op", "cfo", "buy")}
                    advance_hk(
                        b,
                        c,
                        dict(
                            id=r["id"],
                            day=r["day"],
                            unit=r["unit"],
                            basis=r["basis"],
                            i=int(r["i"]),
                            **actual,
                        ),
                    )
            archive = [v for v in get("港股路径") if v["code"] == c]
            self.assertEqual(len(archive), len(b["versions"]))
            for old, new in zip(archive, b["versions"]):
                self.assertEqual((old["day"], old["end"]), (new["day"], new["end"]))
                for k in ("path", "surprise"):
                    self.assertEqual(literal_eval(old[k]), new[k])
            for f in b["fixed"].values():
                self.assertEqual(
                    f["known"],
                    [
                        e["i"] - f["base"]
                        for e in b["events"]
                        if f["base"] <= e["i"] < f["base"] + 16
                    ],
                )
