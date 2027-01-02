"""428 R2：隔离的合成原行，不调用 register/execute，不写已开账记录。"""

import json
from copy import deepcopy
from math import inf, nextafter
from unittest import TestCase
from unittest.mock import patch

from mt1.growth_v427_clock import ingest, qend
from mt1.growth_v428_book import annual_result, append, judge, summary
from mt1.growth_v428_report import measures
from mt1.growth_v428_worker import calculate, outcome428

BASIS = {"688256.SH": "YTD", "01810.HK": "Q", "00992.HK": "Q+YTD"}
T0 = "2025-12-30T00:00:00+08:00"
CASES = (
    (608.35, 1, 1),
    (nextafter(608.35, -inf), 1, 0),
    (nextafter(608.35, inf), 1, 1),
    (608.35, 0, 0),
    (650, -1, 0),
)


def quarters(end=608.35, net=1, mid=460):
    # 桥年现金与后续三年反向，防止误加桥年。
    return [
        [s / 4, 1, net if y else (-100 if net > 0 else 100)]
        for y, s in enumerate([400, mid, 529, end])
        for _ in range(4)
    ]


def book(code, path):
    basis = BASIS[code]
    base = 2026 * 4 + int(basis == "Q+YTD")
    first = {}
    for i, (s, op, net) in enumerate(path):
        if i % 4 == 0:
            sales = profit = cfo = 0
        sales += s
        profit += op
        cfo += net + 1
        first[str(base + i)] = dict(
            id=str(i),
            basis=basis,
            s=sales if basis == "YTD" else s,
            op=profit if basis == "YTD" else op,
            cfo=net + 1 if basis == "Q" else cfo,
            buy=1 if basis == "Q" else i % 4 + 1,
        )
    return dict(
        code=code,
        base=base,
        unit="USD亿" if basis == "Q+YTD" else "CNY亿",
        first=first,
        data=deepcopy(first),
        events=[],
        fixed=[],
        rolling=[],
        known=[],
        cursor="20251230",
        path=deepcopy(path),
        observation=dict(
            generated=T0,
            next=qend(base),
            end=qend(base + 15),
            baseline=path[0],
            min_sales=100,
            min_margin=0,
            original=summary(path),
        ),
    )


def history(sales, cash):
    first = {}
    sources = {}
    for y, (s, net) in enumerate(zip(sales, cash, strict=True), 2021):
        # 亿元入模前的原单位；收入与现金分别来自两张表。
        for table, fields in (
            ("i", dict(revenue=s, operate_profit=1)),
            ("c", dict(n_cashflow_act=net, c_pay_acq_const_fiolta=0)),
        ):
            ref = table + str(y)
            sources[ref] = dict(
                ref=ref, end_date=str(y) + "1231", report_type="1", **fields
            )
        ingest(
            first,
            [sources["i" + str(y)], sources["c" + str(y)]],
            str(y + 1) + "0430",
            True,
        )
    return outcome428(first, [], dict(cut="20210630", delist=""), "20261229", sources)


class TestVerdict428(TestCase):
    def test_first_release_and_fixed_score(self):
        for code in BASIS:
            for end, net, want in CASES:
                with self.subTest(code=code, end=end, net=net):
                    path = quarters(end, net)
                    b = book(code, path)
                    actual = annual_result(b)
                    self.assertEqual(actual, summary(path))
                    self.assertEqual(actual["cash3"], 12 * net)
                    self.assertEqual(actual["decision"], want)
                    if end == 608.35:
                        self.assertEqual(actual["g3"], 0.15)
                    result = judge(b, T0, "2030-09-30")
                    (row,) = result["fixed_scores"]
                    self.assertEqual(
                        (row["forecast"], row["truth"], row["hit"]), (want, want, True)
                    )

    def test_fixed_and_rolling_update(self):
        for code in BASIS:
            for end, net, want in (*CASES, (650, 1, None)):
                with self.subTest(code=code, end=end, net=net, want=want):
                    path = quarters(end, net, mid=0 if want is None else 460)
                    b = book(code, path)
                    base = b["base"]
                    q = b["first"][str(base)]
                    b.update(first={}, data={str(base - 4): q})
                    event = dict(
                        q,
                        code=code,
                        unit=b["unit"],
                        kind="首报",
                        version="v1",
                        url="fixture:report",
                        ann="20260830",
                        end=qend(base),
                        seen="2026-08-31T08:00:00+08:00",
                    )
                    # 固定外推输入，实际执行同批差分、锁实绩与两条判定出口。
                    pred = {
                        base + i: dict(s=s, op=op, net=c)
                        for i, (s, op, c) in enumerate(path)
                    }
                    with patch("mt1.growth_v428_book.extrapolate", return_value=pred):
                        self.assertEqual(
                            append(b, [event], "2026-09-01T00:00:00+08:00"), 1
                        )
                    self.assertEqual(b["known"], [0])
                    self.assertEqual(b["rolling"][0]["end"], qend(base + 15))
                    for r in (b["fixed"][0], b["rolling"][0]):
                        self.assertEqual(r["path"], path)
                        self.assertEqual(r.get("decision"), want)
                        if want is None:
                            self.assertEqual(r["status"], "收入路径非正")

    def test_nonpositive_year_excluded_not_negative(self):
        scores = []
        for code in BASIS:
            for i in (4, 8):
                for mid in (0, -1):
                    p = quarters(650)
                    for row in p[i : i + 4]:
                        row[0] = mid
                    self.assertNotIn("decision", summary(p))
                    b = book(code, p)
                    b["observation"]["original"] = dict(decision=1)
                    result = judge(b, T0, "2030-09-30")
                    self.assertEqual(result["three"], "收入非正")
                    self.assertNotIn("fixed_scores", result)
            for end in (608.35, 600):
                b = book(code, quarters(end))
                b["observation"]["original"] = dict(decision=1)
                (row,) = judge(b, T0, "2030-09-30")["fixed_scores"]
                scores.append(
                    dict(code=code, hc=str(row["truth"]), value=row["forecast"])
                )
        stats = measures(scores, 18)
        self.assertEqual(
            [stats[k] for k in ("n", "unresolved", "TP", "FP", "FN", "TN")],
            [6, 12, 3, 3, 0, 0],
        )

    def test_zero_quarter_valid(self):
        for code in BASIS:
            p = quarters()
            p[4][0], p[5][0] = 0, 230
            self.assertEqual(annual_result(book(code, p))["decision"], 1)
            self.assertEqual(summary(p)["decision"], 1)

    def test_missing_version_and_fiscal_boundary(self):
        for code in BASIS:
            b = book(code, quarters())
            month = "09" if code == "00992.HK" else "06"
            day = "2030-" + month + "-"
            self.assertEqual(judge(b, T0, day + "29")["three"], "未到期")
            self.assertEqual(judge(b, T0, day + "30")["three"]["decision"], 1)
            key = str(b["base"] + 7)
            del b["first"][key]
            self.assertEqual(annual_result(b), "缺版")
            del b["data"][key]
            self.assertEqual(annual_result(b), "未披露")
            b["gaps"] = {key: "缺首报"}
            r = judge(b, T0, day + "30")
            self.assertEqual(r["three"], "缺版")
            self.assertNotIn("fixed_scores", r)
        p = quarters()
        p[7][0] = None
        self.assertEqual(summary(p), dict(status="缺路径"))
        self.assertEqual(summary(p[:15]), dict(status="缺路径"))

    def test_cash_exact_cancellation(self):
        p = quarters(net=0)
        for i, n in enumerate((0.1, 0.2, -0.3)):
            p[4 + 4 * i][2] = n
        self.assertEqual(summary(p)["decision"], 0)
        for code in BASIS:
            b = book(code, quarters(net=0))
            for i, cf in enumerate((0.1, 0.2, -0.3)):
                b["first"][str(b["base"] + 7 + i * 4)].update(cfo=cf, buy=0)
            self.assertEqual(annual_result(b)["decision"], 0)
            b["first"][str(b["base"] + 15)]["cfo"] = nextafter(-0.3, 0)
            self.assertEqual(annual_result(b)["decision"], 1)

    def test_history_raw_amounts_and_eligibility(self):
        for end, net, want in CASES:
            r = history([400, 460, 529, end], [-100, net, net, net])
            self.assertEqual(r["hc"], want)
        for s in (None, 0, -1):
            r = history([400, s, 529, 650], [-100, 4, 4, 4])
            self.assertEqual(r["status"], "缺版或收入非正")
            self.assertNotIn("hc", r)
        # 即使转亿元的 float 已相同，元值仍能区分。
        for end, want in (("608349999999999.99", 0), ("608350000000000.00", 1)):
            r = history(["400000000000000", 460, 529, end], [-100, 4, 4, 4])
            self.assertEqual(r["hc"], want)

    def test_worker_uses_path_not_legacy_call(self):
        # 旧机械判定为0的等值档：判定按路径更新，连续训练特征取旧版。
        key = "fixture:20210630"
        old = dict(
            id=key,
            day="20210630",
            method="动态",
            decision=0,
            g3=0.1499999999999999,
            cash3=12,
            path=json.dumps(quarters()),
        )
        rows = [
            dict(
                ref=str(y),
                clock=f"{y + 1}0430",
                end_date=f"{y}1231",
                report_type="1",
                revenue=s,
                operate_profit=1,
                n_cashflow_act=4,
                c_pay_acq_const_fiolta=0,
            )
            for y, s in enumerate([400, 460, 529, 608.35], 2021)
        ]
        item = dict(
            code="fixture",
            freeze="20261229",
            rows=rows,
            changes=[],
            intervals=[dict(role="训练")],
            versions=[old],
            starts=[dict(id=key, cut="20210630", scale=10, delist="")],
        )
        result = calculate(item)
        self.assertEqual(result["audit"][0]["hc"], 1)
        self.assertEqual(len(result["obs"]), 3)
        for row in result["obs"]:
            self.assertEqual(row["动态"], 1)
            self.assertEqual((row["dyn_g"], row["dyn_cash"]), (old["g3"], 1.2))
            self.assertEqual(
                row["动态_q_s"], 132.25 if row["horizon"] == "18月" else 152.0875
            )
