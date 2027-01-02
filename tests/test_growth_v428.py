import unittest
from copy import deepcopy
from collections import defaultdict
from mt1.growth_v428_sources import DOC, read, table
from mt1.growth_v428_worker import snapshot, horizons
from mt1.growth_v428_fit import enrich
from mt1.growth_v428_book import append, judge, quarter
from mt1.growth_v428_revision import revisions, revision_features
from mt1.growth_v428_report import measures
from mt1.growth_v427_clock import events27
from mt1.growth_v427_fit import threshold


class Test428(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frozen = read(DOC / "事前.json")

    def test_open(self):
        pub = self.frozen["receipt"]["published"]
        self.assertEqual(len(self.frozen["books"]), 8)
        for b in self.frozen["books"].values():
            self.assertEqual(judge(b, pub, "2026-12-29")["status"], "发布前不可见")
            self.assertEqual(judge(b, pub, pub)["status"], "未到期")
            self.assertEqual(b["observation"]["next"], "20270630")
            self.assertEqual(b["observation"]["bridge"], ["20261231", "20270331"])
            self.assertEqual(judge(b, pub, "2027-07-01")["status"], "未披露")
        self.assertEqual(
            horizons("20241231"),
            {"18月": "20230630", "365日": "20240101", "180日": "20240704"},
        )

    def event(self, end, key, s, **more):
        v = dict(
            code="688256.SH",
            unit="CNY亿",
            end=end,
            id=key,
            url="https://example.org/f",
            version=key,
            kind="首报",
            ann="20270801",
            seen="2027-08-02T10:00:00+08:00",
            basis="YTD",
            s=s,
            op=-1,
            cfo=0,
            buy=1,
        )
        v.update(more)
        return v

    def test_batch_and_late(self):
        b = deepcopy(self.frozen["books"]["688256.SH"])
        s0 = b["path"][4][0]
        events = [
            self.event("20270331", "Q1", s0),
            self.event("20270630", "H1", s0 + 10),
        ]
        t = "2027-08-03T16:30:00+08:00"
        other = deepcopy(b)
        self.assertEqual(append(b, events, t), 2)
        append(other, events[::-1], t)
        self.assertEqual(b["path"], other["path"])
        self.assertEqual(b["fixed"][0]["changes"][0][-1][0], 0)
        self.assertIn(4, b["known"])
        self.assertEqual(
            b["fixed"][0]["changes"][1][2][0], b["observation"]["baseline"][0]
        )
        self.assertEqual(append(b, events, t), 0)
        pub = self.frozen["receipt"]["published"]
        with self.assertRaises(ValueError):
            judge(b, pub, "2027-08-02T12:00:00+08:00")
        self.assertEqual(judge(b, pub, t)["actual"], [10, 0, 0])
        prior = deepcopy(b["fixed"][0])
        append(
            b,
            [self.event("20270331", "fix", s0 + 3, kind="修订")],
            "2027-08-05T19:00:00+08:00",
        )
        self.assertAlmostEqual(b["path"][5][0], 7)
        self.assertEqual(b["fixed"][0], prior)
        self.assertEqual(judge(b, pub, "2027-08-06")["actual"], [10, 0, 0])
        self.assertTrue(b["fixed"][0]["eligible365"])

    def test_no_future_and_missing(self):
        b = deepcopy(self.frozen["books"]["688256.SH"])
        with self.assertRaises(ValueError):
            append(b, [self.event("20270630", "x", 0)], "2027-08-01T12:00:00+08:00")
        pub = self.frozen["receipt"]["published"]
        append(
            b,
            [self.event("20270630", "gap", 0, kind="缺版")],
            "2027-08-04T12:00:00+08:00",
        )
        self.assertEqual(judge(b, pub, "2027-08-06")["status"], "缺版")
        append(
            b,
            [self.event("20270630", "stop", 0, kind="失效")],
            "2027-08-07T12:00:00+08:00",
        )
        self.assertEqual(judge(b, pub, "2027-08-09")["status"], "失效")

    def test_hk(self):
        b = self.frozen["books"]["00992.HK"]
        self.assertAlmostEqual(quarter(b["data"], 8106, 1)["cfo"], 16.07767)
        self.assertAlmostEqual(quarter(b["data"], 8105, 1)["cfo"], 3.82301)
        self.assertIsNone(quarter({"8106": b["data"]["8106"]}, 8106, 1))

    def test_revision(self):
        def row(d, x, org="A", fy=2024):
            return dict(
                code="x",
                id=d,
                broker=org,
                org=org,
                unit="RMB",
                metric="营业收入",
                fy=fy,
                date=d,
                seen=d,
                value=x,
                problem="",
                scope="模拟",
            )

        series = [
            row("20230101", -2),
            row("20230201", 3),
            row("20230201", 3),
            row("20230301", 4),
            row("20230401", 4),
            row("20230501", 9, "B"),
            row("20230601", 9, fy=2025),
        ]
        a = list(revisions(series, defaultdict(set)))
        self.assertEqual([x["streak"] for x in a], [1, 2, 0])
        self.assertIsNone(a[0]["speed"])
        self.assertEqual(a[0]["base"], "负转正")
        self.assertEqual(revision_features(a, "20230402", 2024)["speed"], 0)
        self.assertEqual(revision_features(a, "20230402", 2025), dict(pairs=0))

    def test_threshold(self):
        self.assertEqual(measures([], 12)["unresolved"], 12)
        self.assertNotIn("TN", measures([], 12))
        self.assertEqual(threshold([0] * 24, [0] * 24)["status"], "正负支持不足")
        self.assertEqual(
            threshold([0] * 24 + [1] * 8, [1] * 24 + [0] * 8)["status"], "非正斜率"
        )

    def test_future(self):
        raw = [x for x in table(DOC / "原行.csv") if x["ts_code"] == "000725.SZ"]

        def derive():
            return snapshot(events27(raw, "20261229"), "20230630")

        a = derive()
        for r in raw:
            if r["clock"] > "20230630":
                r["revenue"] = 1e15
        self.assertTrue(a)
        self.assertEqual(a, derive())
        z = dict(day="20230630", sector="汽车", code="A")
        enrich(z, [], [dict(series="auto", ann="20230701", pct=888)], defaultdict(list))
        self.assertNotIn("monthly", z)

    def test_mature_and_late_version(self):
        b = deepcopy(self.frozen["books"]["688256.SH"])
        pub = self.frozen["receipt"]["published"]
        for y in range(2026, 2030):
            d = f"{y + 1}-04-28T09:00:00+08:00"
            append(
                b,
                [
                    self.event(
                        str(y) + "1231",
                        str(y),
                        100 + 20 * (y - 2026),
                        cfo=3,
                        ann=str(y + 1) + "0427",
                        seen=d,
                    )
                ],
                d,
            )
        self.assertEqual(judge(b, pub, "2030-06-29")["three"], "未到期")
        result = judge(b, pub, "2030-06-30")
        self.assertEqual(result["three"]["cash3"], 6)
        self.assertEqual(result["three"]["decision"], 1)
        rows = result["fixed_scores"]
        self.assertEqual(len(rows), 4)
        self.assertFalse(rows[-1]["eligible365"])
        self.assertEqual(sum(bool(x.get("selected_eligible18")) for x in rows), 1)
        self.assertEqual(sum(bool(x.get("selected_eligible365")) for x in rows), 1)
        for i, ann in enumerate(["20300502", "20300501"]):
            append(
                b,
                [self.event("20291231", "rev" + ann, 90 + i, ann=ann, kind="修订")],
                f"2030-05-0{3 + i}T08:00:00+08:00",
            )
        self.assertEqual(b["data"][str(b["base"] + 15)]["s"], 90)
        self.assertEqual(judge(b, pub, "2030-06-30")["three"]["decision"], 1)

    def test_real_split(self):
        firms = defaultdict(set)
        for x in table(DOC / "区间.csv"):
            if not x["reason"]:
                firms[x["role"]].add(x["code"])
        for a in firms:
            for b in firms:
                if a != b:
                    self.assertFalse(firms[a] & firms[b])
        folds = {}
        for r in table(DOC / "切分.csv"):
            c = r["id"].split(":")[0]
            self.assertIn(c, firms["训练"])
            self.assertLess(r["mature"], r["day"])
            key = r["day"], r["task"], r["horizon"], c
            self.assertEqual(folds.setdefault(key, r["fold"]), r["fold"])
        for stage in ("archive", "new"):
            self.assertEqual(list(table(DOC / (stage + "runs.csv")))[-1]["new"], "0")

    def test_publication_clock(self):
        b = self.frozen["books"]["00992.HK"]
        pub = self.frozen["receipt"]["published"]
        self.assertEqual(
            judge(b, pub, "2027-01-02T08:22:54.380000Z")["status"], "发布前不可见"
        )
        self.assertEqual(judge(b, pub, "2027-01-02T08:22:55Z")["status"], "未到期")

    def test_bridges(self):
        from mt1.growth_v428_evidence import monthly, chains, flow

        x = next(r for r in monthly() if r["series"] == "ic" and r["month"] == "202405")
        self.assertEqual(
            (x["visible"], x["diff"], float(x["printed"])), ("20240617", 349, 355)
        )
        ledger = list(chains())
        for d in ("20220630", "20261229"):
            rows = [r for r in ledger if r["day"] == d]
            self.assertEqual(len(rows), len({(r["chain"], r["code"]) for r in rows}))
            self.assertEqual(sum("收现" in r for r in rows), 1)
        self.assertFalse(
            any(
                r["refs"]
                for r in ledger
                if r["day"] == "20220630" and r["chain"] == "南京二期"
            )
        )
        rows = [x for x in flow() if x["group"] == "全体" and x["role"] == "新链"]
        self.assertEqual(len(rows), 3)
        for r in rows:
            self.assertEqual(
                (r["pool"], r["unresolved"], r["pos"], r["neg"]), (108, 7, 4, 97)
            )

    def test_r2_archive(self):
        expected = {"365日": (8, 16), "180日": (10, 4)}
        for r in table(DOC / "判卷.csv"):
            if (
                r["role"] == "427留出"
                and r["mode"] == "正式"
                and r["group"] == "总体"
                and r["arm"] == "动态"
                and r["horizon"] in expected
            ):
                self.assertEqual(
                    (int(r["TP"]), int(r["FP"])), expected.pop(r["horizon"])
                )
        self.assertFalse(expected)

    def test_side_evidence_not_reinserted(self):
        from statistics import pstdev

        extra = {x["id"] for x in table(DOC / "分歧补件.csv")}
        self.assertEqual(len(extra), 8)
        self.assertFalse(extra & {x["id"] for x in table(DOC / "预测原值.csv")})
        for row in table(DOC / "时点.csv"):
            self.assertFalse(extra & set(row["pair_ids"].split(";")))
        a = {x["code"]: x for x in table(DOC / "分歧旁算.csv")}
        self.assertEqual(a["688396.SH"]["dispersion"], "")
        self.assertEqual(float(a["300666.SZ"]["dispersion"]), 0)
        self.assertAlmostEqual(
            float(a["600584.SH"]["dispersion"]),
            pstdev(
                [0, (39966 / 43799 - 1) * 30 / 18, (39954.40 / 36583.71 - 1) * 30 / 70]
            ),
        )
