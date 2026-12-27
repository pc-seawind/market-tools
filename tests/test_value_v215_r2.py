"""离线边界测试；--cut/--verify 是独立验收命令，运行入口不加载。"""

from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal as D
import json
import math
from pathlib import Path
import pytest
from mt1.research_work import read
from mt1.value_v213 import table
from mt1.value_v214_projection import archived
from mt1.value_v215_evidence import archived_actions, merge_record
from mt1.value_v215_r2_annex import replace_legs, AP, GAPS
from mt1.value_v215_r2_credit import pending_axes, VERSION
from mt1.value_v215_r2_forward import quarter_summary
from mt1.value_v215_r2_notes import locate
from test_value_v215 import verify_exit


def test_dual_seen_multi_doc(tmp_path):
    page = dict(
        secCode="300851",
        announcementId="1234",
        announcementTitle="回购",
        adjunctUrl="finalpage/2026-12-02/1234.PDF",
    )
    raw = dict(
        response=dict(announcements=[page, dict(page, secCode="000001")]),
        request=dict(received_at="2026-12-03"),
    )
    (tmp_path / "multi.json").write_text(json.dumps(raw))
    body = dict(
        doc="1234",
        code="300851.SZ",
        ann_date="20261202",
        first_seen_at="2026-12-06",
        text="a",
    )
    (tmp_path / "1234.json").write_text(json.dumps(body))
    registry = {"300851.SZ": {}}
    archived_actions(registry, [tmp_path, tmp_path])
    merge_record(
        registry,
        dict(body, index_seen="2026-12-08", first_seen_at="2026-12-09", text="b"),
    )
    merge_record(registry, dict(body, doc="1235", ann_date="20261226"))
    merge_record(registry, dict(body, doc="1236", title="更正", ann_date="20261224"))
    assert set(registry["300851.SZ"]) == {"1234", "1236"}
    v = registry["300851.SZ"]["1234"]
    assert (v["index_seen"], v["first_seen_at"], v["text"]) == (
        "2026-12-03",
        "2026-12-06",
        "a",
    )


def test_reconciliation_field_ownership():
    old = dict(cash_after_claims_open="lt_borr", nonop_open="asset", ebit="65")
    replace_legs(old, dict(cash_after_claims="0", ebit_open="cost"))
    assert old == dict(cash_after_claims="0", nonop_open="asset", ebit_open="cost")


def test_excluded_weekly():
    row = {
        "key": "c",
        "method": "周频",
        "status": "同日有缺",
        "仅AAA": "非正",
        "无盾": "",
    }
    coords = list(
        pending_axes(
            [
                row,
                dict(row, status="上市不足"),
                dict(row, key="outside"),
                dict(row, method="全窗"),
            ],
            {"c"},
        )
    )
    assert coords == [(row, "无盾")]


def test_notes_no_impute():
    lines = locate("合并\f使用权资产折旧        19,323.66\n\n其他")
    assert lines["折摊租赁"] == [[2, 1, "使用权资产折旧        19,323.66", ""]]
    assert not lines["实付"]


def test_union_dedup():
    a = dict(code="a", prior="合并表", now="沿用")
    b = dict(code="b", prior="本轮未增季报", now="扫描双列")
    v = quarter_summary({}, [a, b, b, dict(b, code="c", now="延期")], {"b"})
    assert (v["before"], v["added"], v["after"], v["distinct"], v["delayed"]) == (
        1,
        1,
        2,
        3,
        1,
    )


def cut(root, parent):
    from mt1.action_integration import value_material
    from mt1.action_report import report_sections
    from mt1.value_daily import ROOT
    from mt1.value_financial_report import company_line
    from mt1.value_shadow import company_pack

    dest = root / "replay-cut"
    dest.mkdir(exist_ok=True)
    old = read(parent / "forward/final/published.json")
    at = old["published_at"]
    view = read(root / "published.json")
    assert at < view["published_at"]
    summary = value_material(
        dest, note_at=view["note_at"], outlook=view, research_at=at
    )
    audit = summary["financial_audit"]
    assert not ({"capital", "recheck", "condition", "observation"} & audit.keys())
    src = ROOT / "forward" / audit["scope_epoch"] / audit["note_audit"]["asof"]
    ready = read(src / "receipt.json")["registered"]
    status = read(src / "coverage.json")["status"]
    codes = "300851.SZ 300514.SZ 000419.SZ 600210.SH 000680.SZ 002415.SZ 688613.SH 000856.SZ 300832.SZ 600630.SH".split()
    lines = []
    for c in codes:
        item = dict(code=c, selection=dict(cohort=str(src), status=status[c]))
        pack = company_pack(
            ROOT, ready, item, research_at=datetime.fromisoformat(at), outlook=view
        )
        assert "financial_facts" in pack and "note_error" not in pack
        assert all(
            name + "_research" not in pack
            for name in ("capital", "recheck", "observation", "condition")
        )
        lines.append(company_line(pack))
    blank = dest / "empty.md"
    blank.write_text("")
    block = dest / "companies.md"
    block.write_text("\n".join(lines))
    report = report_sections(blank, blank, block, tracking=summary)
    assert VERSION not in report + (dest / "value-tracking.md").read_text()
    (dest / "original-report.md").write_text(report)
    (dest / "receipt.json").write_text(
        json.dumps(
            dict(
                companies=codes,
                at=at,
                projection=view["published_at"],
                visible=False,
                not_published=True,
            )
        )
    )


def manual(root, key):
    inp = read(root / f"credit/inputs/{key}.json")
    job = inp["facts"]
    source = Path(inp["risk"])
    tape = read(source.parents[1] / "inputs" / source.name)["facts"]
    market = tape["market"]
    prices = {d: t["close"] * t["factor"] for d, t in tape["tape"].items()}
    days = sorted(market)
    weeks = defaultdict(list)
    for prev, d in zip(days, days[1:]):
        if "20231224" < d <= "20261224":
            weeks[date.fromisoformat(d).isocalendar()[:2]].append(
                (market[d] * 0.01 + 1, prices[d] / prices[prev])
            )
    pairs = [
        tuple(math.prod(q) - 1 for q in zip(*w)) for w in list(weeks.values())[1:-1]
    ]
    n = len(pairs)
    sx, sy = map(sum, zip(*pairs))
    beta = (n * sum(a * b for a, b in pairs) - sx * sy) / (
        n * sum(a * a for a, b in pairs) - sx * sx
    )
    x, a = job["x"], job["a"]
    e, d = x["market_equity"], job["debt"]
    g = x["rates"]["rf"]
    ke = g + beta * x["rates"]["erp"]
    tax = a["tax"]
    old = job["old"]
    opening = old["paths"][0]
    base = (
        opening["balance"]
        - opening["reserve"]
        + opening["nonop"]
        - opening["debt"]
        - opening["nci"]
    )
    assert base == pytest.approx(opening["adjustment"])
    cases = read(root / f"credit/results/{key}.json")["windows"]["3Y"]
    result = {}
    for label, credit in [
        ("无盾", x["interest"] * 4 / 3),
        ("仅AAA", d * x["rates"]["aaa"] * (1 - tax)),
    ]:
        w = (e * ke + credit) / (e + d)
        case = cases["周频·" + label]
        assert n == case["capital"]["n"] == 153
        assert beta == pytest.approx(case["capital"]["beta"], abs=1e-10)
        assert w == pytest.approx(case["capital"]["wacc"], abs=1e-12)
        rows = case["sides"]["基"]["flows"]
        for stress, loss, day, rate in [
            ("基档", 0, 0, w),
            ("联合", 0.01, 30, w + 0.01),
        ]:
            target = case["tests"][stress]
            nop = [(r["margin"] - loss) * r["sales"] * (1 - tax) for r in rows]
            variable = [
                r["transition"]
                * g
                / (w * r["transition"] + a["roic_proxy"] * (1 - r["transition"]))
                for r in rows
            ]
            fcff = [v * (1 - b) - r["fixed"] for v, b, r in zip(nop, variable, rows)]
            bridge = (
                base
                + (fcff[0] - old["flows"]["基"][0]["fcff"]) * 86 / 92
                - x["ttm"] * day / 365
            )
            factors = [(1 + rate) ** (-r["days"] / 365) for r in rows]
            factors[0] *= 6 / 92
            term = factors[-1] * (1 + g) * (1 - g / w) / (rate - g)
            ev = sum(f * v for f, v in zip(factors, fcff)) + term * nop[-1]
            per = (ev + bridge) / opening["shares"]
            intercept = (
                bridge
                + factors[0] * fcff[0]
                - sum(f * r["fixed"] for f, r in zip(factors[1:], rows[1:]))
            )
            slope = (
                sum(
                    f * r["sales"] * (1 - b)
                    for f, r, b in zip(factors[1:], rows[1:], variable[1:])
                )
                + term * rows[-1]["sales"]
            ) * (1 - tax)
            margin = (opening["shares"] * x["price"] - intercept) / slope
            check = (intercept + margin * slope) / opening["shares"]
            for u, v in [
                (per, target["value"]),
                (bridge, target["equity"] - target["ev"]),
                (margin, target["reverse"]["margin"]),
                (check, x["price"]),
            ]:
                assert math.isclose(u, v, rel_tol=1e-10, abs_tol=1e-7), (
                    key,
                    label,
                    stress,
                    u,
                    v,
                )
            result[label + stress] = dict(
                beta=beta,
                n=n,
                wacc=rate,
                return_rate=w,
                bridge=bridge,
                fcff=fcff,
                ev=ev,
                value=per,
                margin=margin,
                check=check,
            )
    return result


def readers(root, parent):
    old = read(parent / "forward/final/published.json")
    receipt = read(root / "replay-cut/receipt.json")
    assert not receipt["visible"] and receipt["not_published"]
    clock = receipt["at"]
    assert clock == old["published_at"]

    def ev(view, c):
        return view["recheck"]["items"][c]["review"]["evidence_v215"]

    assert (
        ev(old, "300514.SZ")["cash_after_claims_open"]
        and int(ev(old, "300851.SZ")["actions"]) == 0
    )
    replay = {}
    for stage, src in [("first", root), ("next", root / "forward/reader")]:
        path = root / f"replay-{stage}"
        rec = read(path / "receipt.json")
        view = read(src / "published.json")
        assert (
            rec["not_published"] and rec["outlook_at"] == view["published_at"] > clock
        )
        clock = view["published_at"]
        assert view["observation_start"] == old["observation_start"]
        audit = read(path / "value-tracking.json")["financial_audit"]
        assert VERSION not in (path / "company-packs-frozen.json").read_text()
        texts = [
            (path / k).read_text() for k in ("original-report.md", "value-tracking.md")
        ]
        packs = read(path / "company-packs.json")
        assert set(GAPS) | set(AP) | {
            "000419.SZ",
            "600210.SH",
            "300514.SZ",
            "000680.SZ",
            "300832.SZ",
        } <= {p["code"] for p in packs}
        for p in packs:
            for section in ("capital", "condition", "recheck", "observation"):
                item = view[section]["items"].get(p["code"])
                assert (
                    p.get(section + "_research")
                    == audit[section]["items"].get(p["code"])
                    == item
                )
                if item:
                    assert item["version"] == VERSION and item["published_at"] == clock
                    assert all(item["text"] in t for t in texts), (
                        stage,
                        p["code"],
                        section,
                    )
        for token in (
            "1225117554",
            "1225737197",
            "21582105.45",
            "17710379",
            "4253679.81",
            "232498663.44",
            "周频补算",
            "非注销",
            "11.4673",
            "9.9913",
            "6.9928",
            "退出分支",
            "稳态利润非正",
            "延期/监管函",
            "固定结构",
            "51.3057",
        ):
            assert all(token in t for t in texts), token
        assert int(ev(view, "300851.SZ")["buyback_count"]) == 6
        assert not ev(view, "300514.SZ").get("cash_after_claims_open") and not ev(
            view, "300514.SZ"
        ).get("debt_with_long_open")
        assert (
            ev(view, "300514.SZ")["ebit_open"] and ev(view, "300514.SZ")["nonop_open"]
        )
        assert ev(view, "000779.SZ")["q3_n_cashflow_act"] is None
        ids = set()
        for c, o in old["observation"]["items"].items():
            current = view["observation"]["items"][c]
            assert current["source"] == o["source"]
            for a, b in zip(
                o["progress"]["targets"], current["progress"]["targets"], strict=True
            ):
                assert all(
                    a[k] == b[k]
                    for k in ("target", "registered_at", "profile", "key", "point")
                )
                ids.add(a["target"])
        assert len(ids) == 1702
        s = view["summary"]
        assert s["quarter"]["after"] == 111 and s["quarter"]["distinct"] == 112
        assert s["capital"]["slots"] == {"完整": 116, "同日有缺": 10, "上市不足": 10}
        assert (
            s["capital"]["sample_rows"] == 134
            and s["capital"]["samples"]["上市不足"] == 8
        )
        assert (
            s["observation"]["counts"]["未到期"] == 1702
            and not s["observation"]["anchors"]
        )
        replay[stage] = dict(
            codes=len(packs),
            at=clock,
            targets=len(ids),
            not_published=rec["not_published"],
        )
    return replay


def verify(root, parent, prior):
    from mt1.value_outlook import pending

    cohort = table(prior / "annex/cohort.csv")
    assert Counter(v["old"] for v in cohort) == {
        "完整基档": 23,
        "仅财务": 112,
        "不可估": 302,
        "每股条件": 13,
    }
    for sample, n, both in [
        (cohort, 450, 43),
        ([v for v in cohort if v["group"] == "new"], 431, 39),
    ]:
        assert len({v["code"] for v in sample}) == n
        assert sum(v["both"] == "True" for v in sample) == both
        assert sum(v["protected"] == "True" for v in sample) == 16
        assert sum(bool(v["rank_old"]) for v in sample) == 22
        assert all(
            v["old"] == v["after"]
            and v["rank_change"] == ("0" if v["rank_old"] else "")
            for v in sample
        )
    folder = root / "annex"
    issuers = table(folder / "issuers.csv")
    assert len({r["code"] for r in issuers}) == len(issuers) == 97
    assert all(
        r["remaining"] and r["h1_url"] and r["h1_seen"] and r["received_at"]
        for r in issuers
    )
    caps = table(folder / "capital-22.csv")
    assert len(caps) == 22 and sum(len(r["keys"].split(";")) for r in caps) == 34
    q = table(folder / "quarter-final.csv")
    assert len(q) == 75 and sum(bool(r["doc"]) for r in q) == 74
    assert sum(bool(r["conflict"]) for r in q) == 5
    assert {r["code"] for r in q if float(r["share_face_diff"] or 0)} == set(GAPS)
    assert {r["code"] for r in q if r["AP_closed"] == "True"} == set(AP)
    union = table(parent / "annex/union.csv")
    existing = {r["code"] for r in union if r["now"] == "沿用"}
    assert len(existing) == 37 and not existing.intersection(r["code"] for r in q)
    assert len(existing | {r["code"] for r in q if r["doc"]}) == 111
    a = archived(folder, "statements")
    assert (
        len(a["registry"]) == 75
        and len(a["docs"]) == 74
        and "688613.SH" not in a["docs"]
    )
    bill = a["registry"]["300851.SZ"]
    rep = {r["doc"]: r for r in bill["actions"] if r.get("topic") == "回购注销"}
    assert len(rep) == 6 and bill["index_count"] == 98
    assert rep["1225703232"]["superseded_by"] == "1225737197"
    assert sum(r["paid"] for r in rep.values() if r.get("recognized")) == 17710379
    assert rep["1225737197"]["inventory"] == 869600
    assert rep["1225737197"]["first_seen_at"] < rep["1225703232"]["first_seen_at"]
    assert rep["1225737197"]["asof"] == "20261218"
    assert rep["1225737197"]["index_seen"] < rep["1225737197"]["first_seen_at"]
    actions = table(folder / "actions.csv")
    assert len(actions) == len({(r["code"], r["doc"]) for r in actions})
    for row in q:
        if row["code"] in ("300851.SZ", "002981.SZ"):
            assert D(row["after_paid_only"]) == D(row["cash_after_claims"]) + D(
                row["cash_leg"]
            )
    v = a["docs"]["300514.SZ"]
    assert a["correction"]["previous"]["debt_with_long_open"]
    for k in ("lt_borr", "bond_payable"):
        assert v["cells"][k]["value"] is None and v["cells"][k]["excluded"]
    for k, amt in [
        ("debt_with_long", "4253679.81"),
        ("cash_after_claims", "232498663.44"),
    ]:
        assert v["bridge_legs"][k] == amt and k + "_open" not in v["bridge_legs"]
        row = next(r for r in q if r["code"] == "300514.SZ")
        assert row[k] == amt and not row[k + "_open"]
    originals = {
        r["key"]
        for r in table(parent / "annex/capital.csv")
        if r["layer"] == "原每股条件"
    }
    old = table(parent / "supplement/axes.csv")
    new = table(folder / "axes.csv")
    assert len(new) == len(old) == 136 and len(originals) == 24
    filled = set()
    for r, t in zip(old, new, strict=True):
        for k, v in r.items():
            if v or not k.startswith(("无盾", "仅AAA")):
                assert t[k] == v
        for k in ("无盾", "仅AAA"):
            if (
                r["key"] in originals
                and r["method"] == "周频"
                and r["status"] != "上市不足"
            ):
                assert not r[k] and t[k]
                filled.add((r["key"], r["period"], "周频·" + k))
            elif r["key"] in originals and r["method"] == "周频":
                assert not t[k]
    weekly = table(folder / "weekly.csv")
    base = [r for r in weekly if r["stress"] == "基档"]
    assert len(weekly) == 1272 and len(filled) == len(base) == 90
    assert filled == {(r["key"], r["period"], r["scenario"]) for r in base}
    assert Counter(r["sample"] for r in base) == {"完整": 80, "同日有缺": 10}
    assert Counter(r["result"] for r in base) == {"正值": 76, "非正": 14}
    for r in weekly:
        if not r["value"] or float(r["value"]) <= 0:
            assert not r["safety"]
        else:
            assert float(r["safety"]) == pytest.approx(
                1 - float(r["price"]) / float(r["value"])
            )
        if r["check"]:
            assert float(r["check"]) == pytest.approx(float(r["price"]))
    for stage, codes in [
        ("credit", originals),
        ("notes", [r["code"] for r in issuers]),
    ]:
        assert not pending(root / stage, codes)
    assert len(table(parent / "annex/exit.csv")) == 2368
    audit = read(folder / "audit.json")
    assert audit["failure"]["error"] == "67174400" and audit["status"] == "扫描原件"
    logs = list(
        map(json.loads, (root / "audit/requests.jsonl").read_text().splitlines())
    )
    assert [r["http"] for r in logs] == [206, 206]
    assert (
        sum(r["size"] for r in logs) == 67252913
        and max(r["size"] for r in logs) < 64 * 1024**2
    )
    return dict(
        version=VERSION,
        readers=readers(root, parent),
        hand={k: manual(root, k) for k in ["000680.SZ-0-0", "002415.SZ-mix-0"]},
        exits=verify_exit(parent, prior),
        credit_points=len(filled),
        weekly_rows=len(weekly),
        actions=len(actions),
    )


if __name__ == "__main__":
    import sys

    args = list(map(Path, sys.argv[2:]))
    if sys.argv[1] == "--cut":
        cut(*args)
    elif sys.argv[1] == "--verify":
        print(json.dumps(verify(*args), ensure_ascii=False, indent=2))


def test_limited_range_and_no_full_reply(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from mt1 import value_v215_r2_audit as audit
    import time
    import io

    source = SimpleNamespace(
        state=dict(day=audit.now()[:10], count=448, next=0),
        requests=0,
        limit=2,
        deadline=time.monotonic() + 80,
        rate=tmp_path / "rate",
        log=tmp_path / "requests",
    )
    out = tmp_path / "part"
    entry = dict(source="https://static.cninfo.com.cn/test.pdf")

    def respond(req, timeout):
        assert req.get_header("Range") == "bytes=0-7"
        response = io.BytesIO(b"%PDF-abc")
        response.code = 200 if source.state["count"] == 449 else 206
        response.headers = {"Content-Range": "bytes 0-7/16"}
        return response

    monkeypatch.setattr(audit, "PART", 8)
    monkeypatch.setattr(audit, "urlopen", respond)
    monkeypatch.setattr(audit.time, "sleep", lambda t: None)
    with pytest.raises(audit.Issue, match="200"):
        audit.chunk(source, entry, out, 0)
    assert not out.exists()
    audit.chunk(source, entry, out, 0)
    assert out.read_bytes() == b"%PDF-abc" and source.state["count"] == 450
    source.requests = 0
    with pytest.raises(audit.Pause):
        audit.chunk(source, entry, out, 0)
    assert len(source.log.read_text().splitlines()) == 2
