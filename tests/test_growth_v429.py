"""429 开发回归：合成反例和只读锁档。"""

from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from mt1 import growth_v429_collect as collect
from mt1.growth_v427_clock import ingest, events27, outcome27, visible
from mt1.growth_v428_worker import snapshot, horizons
from mt1.growth_v428_verdict import reported_result
from mt1.growth_v429_budget import (
    classify,
    metrics,
    join,
    decisions,
    contrast,
    freeze,
    pairs,
    neutral,
)
from mt1.growth_v429_stats import cost, summary, cluster, stress
from mt1.growth_v429_market import security, INDEX
from mt1.growth_v429_results import business
from mt1.growth_v429_signal import (
    components,
    call,
    attach,
    predict,
    ARMS,
    owners,
    related,
)
from mt1.growth_v429_sources import DOC, PRE, PRIOR, table, read


def sample(n=21):
    return [
        dict(
            code=f"{i:06}.SZ",
            id=str(i),
            sector="甲" if i < 12 else "乙",
            common=1,
            day="20240101",
            q="20230930",
            horizon="365日",
            g=0.1 + i * 0.01,
            dm=0.01,
            dc=0.02,
            problem="",
            short=0,
            hc=int(i == 0),
            kind="超级" if i == 0 else "普通",
            super25=int(i == 0),
            super30=int(i == 0),
            super35=0,
            ret=i / 100,
            op_value=0.5,
            profit_delta=0.1,
            cash_scale=0,
            excess=i / 100 - 0.1,
            **{k: -i for k in ARMS},
            **{"call_" + k: None for k in ARMS},
        )
        for i in range(n)
    ]


def controls(rows):
    return {r["code"]: set() for r in rows}


class Research(TestCase):
    def test_identity_and_maturity(self):
        new = set(collect.codes())
        self.assertEqual(len(new), 170)
        self.assertFalse(new & {r["code"] for r in table(DOC / "历版排除.csv")})
        for r in table(DOC / "校准样本.csv"):
            self.assertLess(r["maturity"], r["calibration"])
            self.assertLess(r["day"], r["calibration"])
            self.assertFalse(
                new & ({r["id"].split(":")[0]} | set(r["peers"].split(";")))
            )
        a = dict(cut="20220630", delist="20251201")
        self.assertEqual(outcome27({}, [], a, "20260629")["status"], "未成熟")
        self.assertEqual(outcome27({}, [], a, "20260630")["status"], "退市删失")
        a["delist"] = None
        ch = [dict(year=2021, public_by="20230930")]
        self.assertEqual(outcome27({}, ch, a, "20260630")["status"], "重组删失")
        self.assertNotIn("hc", outcome27({}, [], a, "20260630"))
        self.assertFalse(
            visible(
                dict(
                    list_date="20100101",
                    in_date="20190101",
                    out_date="20240101",
                    delist_date="",
                ),
                "20240101",
            )
        )

    def test_bridge_and_upper_equality(self):
        rows = [
            dict(s=s, op=0, cfo=c, buy=0)
            for s, c in [(8000, -90), (1, 1), (2, -1), (12167, "0.0000000001")]
        ]
        self.assertEqual(reported_result(rows, "YTD")["decision"], 1)
        rows[-1]["cfo"] = 0
        self.assertEqual(reported_result(rows, "YTD")["decision"], 0)
        for s in [0, -1]:
            rows[1]["s"] = s
            self.assertNotIn("decision", reported_result(rows, "YTD"))
        path = [(Fraction(s), 0, 1) for s in (1000, 1300, 1690, 2197)]
        self.assertEqual(business(path, 1)["super30"], 1)
        self.assertEqual(business(path, 1)["super35"], 0)
        self.assertEqual(business(path, 0)["super30"], 0)
        self.assertEqual(
            horizons("20241231"),
            {"18月": "20230630", "365日": "20240101", "180日": "20240704"},
        )

    def test_announcement_and_future(self):
        rows = [
            dict(
                end_date=f"{year}0331",
                clock=f"{year}0420",
                ref=f"s{year}",
                report_type="1",
                revenue=100,
                operate_profit=8,
                n_cashflow_act=20,
                c_pay_acq_const_fiolta=10,
            )
            for year in (2022, 2023)
        ]
        late = dict(rows[-1], revenue=300, report_type="4", clock="20230701")

        def f(extras, d):
            return snapshot(events27(rows + extras, "20261229"), d)

        self.assertEqual(f([], "20230630"), f([late], "20230630"))
        self.assertEqual(f([late], "20230701")["g"], 2)
        state = {}
        ingest(state, [rows[1], dict(rows[1], revenue=200)], "20230420")
        self.assertIsNone(state[2023 * 4]["s"][0])
        a = dict(day="20230630", sector="安防设备")
        months = [
            dict(series="phone", month="202305", ann="20230616", pct=5, version="a")
        ]
        attach(
            a, months + [dict(months[0], month="202306", ann="20230701", pct=-90)], []
        )
        self.assertEqual(a["monthly"], 0.05)
        model = ({"X": (2, 1, 1)}, [0.2], 0.4)
        self.assertAlmostEqual(predict({"X": None}, model), 0.6)
        self.assertAlmostEqual(predict({"X": 0, "hc": 1, "ret": 9}, model), 0.2)

    def test_group_and_sparse(self):
        data = sample(6)
        g = controls(data)
        g[data[0]["code"]] = g[data[1]["code"]] = {"甲"}
        data[1]["g"] = 42
        data[-1]["q"] = "20230630"
        for r in data:
            del r["D"]
        components(data, g)
        self.assertEqual(data[0]["n_peer"], 3)
        self.assertAlmostEqual(data[0]["i_g"], 0.13)
        self.assertNotIn("D", data[-1])
        self.assertAlmostEqual(data[0]["D"], -0.01)
        self.assertTrue(related("000009.SZ", "920185.BJ", owners()))
        data[4]["sector"] = "其他"
        for r in data:
            r.pop("D", None)
        components(data, g)
        self.assertNotIn("D", data[0])

    def test_fixed_budget_not_conditioned_on_grades(self):
        data = sample()
        data[1]["D"] = 0
        data[0]["hc"] = None
        data[0]["ret"] = None
        data[2]["common"] = 0
        out = list(decisions(data, "D", "K"))
        self.assertEqual([x["id"] for x in out if x["pick"]], ["0", "1"])
        self.assertIsNone(out[2]["pick"])
        self.assertEqual(len(neutral(data, 2)), 2)
        a, _ = freeze(data, controls(data))
        for r in data:
            r.update(hc=1, super30=1, ret=-1)
        self.assertEqual(a, freeze(data, controls(data))[0])
        self.assertEqual(classify(1, None), None)

    def test_no_threshold_not_negative(self):
        data = sample()
        self.assertIsNone(call(99, dict(status="非正斜率", limit=1)))
        self.assertEqual(call(1, dict(status="正式", limit=1)), 0)
        d = list(decisions(data, "D", "阈值"))
        join(d, data)
        stat = metrics(d)
        self.assertEqual((stat["n"], stat["unavailable"], stat["TN"]), (0, len(d), 0))
        self.assertIsNone(stat["fpr"])
        self.assertIsNone(stat["recall"])
        self.assertIsNone(stat["within"])

    def test_ex_and_suspension(self):
        w = dict(begin="20240102", finish="20241231")
        x = defaultdict(dict)
        for d in w.values():
            x[INDEX, d] = dict(close=100)
        x["a", w["begin"]] = dict(close=10, adj_factor=2, vol=5, ps_ttm=2)
        x["a", w["finish"]] = dict(close=6, adj_factor=4, vol=5, ps_ttm=1)
        e = {
            "a": [
                dict(ex_date="20240102", cash_div_tax=4),
                dict(ex_date="20240202", cash_div_tax=1),
            ]
        }
        result = security("a", w, x, e, None, None)
        self.assertAlmostEqual(result["ret"], 0.2)
        self.assertEqual(result["ex"], "20240202")
        self.assertAlmostEqual(result["sales_per_share_change"], 0.2)
        self.assertNotIn("ret", security("a", w, x, e, None, "20240606"))
        self.assertNotIn("ret", security("a", w, x, e, "20240910", None))
        x["a", w["finish"]]["suspend"] = "S"
        self.assertEqual(security("a", w, x, e, None, None)["hi"], "+∞")
        self.assertNotIn(
            "ret",
            security(
                "a",
                w,
                defaultdict(dict, {k: v for k, v in x.items() if k[0] == INDEX}),
                e,
                None,
                None,
            ),
        )

    def test_single_swap_and_signed_cost(self):
        data = sample(20)
        data[0]["D"] = -2.5
        data[0]["ret"] = -0.1
        data[3]["ret"] = None
        a = list(decisions(data, "D", "K"))
        p = list(pairs(a, controls(data)))
        join(a, data)
        out = [contrast(x, y) for x, y in p]
        self.assertEqual(len({x["code"] for pair in p for x in pair}), 4)
        self.assertEqual([v["type"] for v in out], ["漏超级", "误普通"])
        self.assertEqual(out[0]["sel_cell"], "FP")
        self.assertAlmostEqual(out[0]["ret"], -0.12)
        self.assertEqual(out[1]["ret_high"], "+∞")
        self.assertEqual(cost(out, "ret")["solution"], "缺配对")
        out[1]["ret"] = 0.06
        self.assertEqual(cost(out, "ret")["solution"], "非两正")
        out[0]["ret"] = 0.18
        self.assertAlmostEqual(cost(out, "ret")["ratio"], 3)
        self.assertEqual(cost(out, "ret")["errors"], 1)
        self.assertIsNone(cost(out, "ret")["ratio_lo"])

    def test_extreme_and_pressure(self):
        self.assertEqual(summary([-1, 0, 1, 400])["without_max"], 0)
        self.assertEqual(cluster([("a", 1), ("a", 1), ("b", 0)])["firms"], 2)
        data = sample()
        data[0]["g"] = 1
        components(data, controls(data))
        data[0]["excess"] = 100
        before = deepcopy(data)
        cases = list(stress(data, controls(data)))
        self.assertEqual(sum(x["case"].startswith("剔股:") for x in cases), len(data))
        self.assertTrue(any(x["case"] == "剔最大:excess:000000.SZ" for x in cases))
        self.assertEqual(data, before)

    def test_reentry_without_download(self):
        with (
            TemporaryDirectory() as d,
            patch.object(collect, "ROOT", Path(d)),
            patch.object(collect, "fetch", side_effect=AssertionError),
        ):
            p = Path(d) / "source" / "case-0.json"
            collect.atomic_json(p, dict(has_more=False, rows=[]))
            a = list(collect.pages([("case", "income", {})], True))
            self.assertEqual(a[0][0], p)

    def test_prior_untouched(self):
        book = read(PRE / "事前.json")
        self.assertEqual(
            book["receipt"]["published"], "2027-01-02T16:22:54.385322+08:00"
        )
        self.assertEqual(len(book["books"]), 8)
        if (PRIOR / "prospective").is_dir():
            self.assertEqual(read(PRIOR / "prospective/opening.json"), book["books"])
            self.assertEqual(
                read(PRIOR / "prospective/published.json"), book["receipt"]
            )

    def test_published_endpoints_and_vintage(self):
        obs = table(DOC / "时点归因.csv")
        self.assertEqual(len(obs), 170 * 2 * 3)
        for r in obs:
            if r["common"] == "1":
                self.assertLessEqual(max(r["at"], r["release"], r["version"]), r["day"])
                self.assertGreaterEqual(int(r["n_peer"]), 3)
                self.assertNotIn(r["code"], r["peers"].split(";"))
        # 英飞特2023Q3同为类型1的迟到更正，2024元旦不能使用。
        r = next(x for x in obs if x["code"] == "300582.SZ" and x["day"] == "20240101")
        self.assertIn("W32113", r["refs"])
        self.assertNotIn("W32112", r["refs"])
        self.assertNotIn("W32257", r["refs"])
        self.assertIn("W32258", r["refs"])
        for r in table(DOC / "端点.csv"):
            self.assertLess(r["day"], r["begin"])
            self.assertLessEqual(r["finish"], r["end"])
        for r in table(DOC / "证券.csv"):
            if r["gap"]:
                self.assertEqual(r["ret"], "")
            else:
                self.assertAlmostEqual(
                    float(r["ret"]),
                    float(r["b_close"])
                    * float(r["b_adj_factor"])
                    / float(r["a_close"])
                    / float(r["a_adj_factor"])
                    - 1,
                )

    def test_every_slot_accounted_once(self):
        a = table(DOC / "逐笔.csv")

        def edge(r):
            return r["day"], r["arm"], r["mode"], r["selected"], r["alternative"]

        paired = table(DOC / "换位.csv")
        self.assertEqual(len(paired), len(set(map(edge, paired))))
        self.assertEqual(
            set(map(edge, paired)),
            {edge(r) for r in table(DOC / "备选边.csv") if r["primary"] == "1"},
        )
        for day in {r["day"] for r in a}:
            block = [r for r in a if r["day"] == day]
            for arm in {r["arm"] for r in block}:
                k = [x for x in block if x["mode"] == "K" and x["arm"] == arm]
                self.assertEqual(
                    sum(x["pick"] == "1" for x in k),
                    sum(int(x["common"]) for x in k) // 10,
                )
                swaps = [
                    e
                    for e in paired
                    if e["day"] == day and e["mode"] == "K" and e["arm"] == arm
                ]
                self.assertEqual(
                    len({c for x in swaps for c in (x["selected"], x["alternative"])}),
                    2 * len(swaps),
                )
        self.assertTrue(
            all(
                not x["cell"] and not x["pick"]
                for x in a
                if x["arm"] == "D" and x["mode"] == "阈值" and x["horizon"] == "18月"
            )
        )

    def test_reentry_and_independent_pairs(self):
        first, last = table(DOC / "批次.csv")[:2]
        self.assertEqual((first["new"], last["new"], last["left"]), ("170", "0", "[]"))
        self.assertEqual(len(table(DOC / "分片.csv")), 170)
        audit = table(DOC / "独算换位.csv")
        self.assertEqual(len({x["sector"] for x in audit}), 8)
        self.assertEqual(
            len(audit),
            sum(
                x["mode"] == "K" and x["arm"] == "D" and x["horizon"] == "365日"
                for x in table(DOC / "换位.csv")
            ),
        )
