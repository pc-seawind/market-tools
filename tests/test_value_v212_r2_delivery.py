"""开发阶段离线验收。只分发坐标核算，不调用估值函数。"""

from collections import Counter
from pathlib import Path
from math import isclose
import sys

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_note_source import now
from mt1.value_outlook import compute
from mt1.value_v212_samples import REVISION, VERSION
from test_value_v212_delivery import replay, rows


def calculate(job, flow, perpetuity):
    """独立从 R1 的每条资本路径展开应有坐标，核对两张表的并集及互斥。"""
    from itertools import product

    expected = set()
    not_run = set()
    for label, rate in job["rates"].items():
        wide = label.startswith("再杠杆·") or label in {
            "行业",
            "收缩",
            "全窗",
            "周频",
            "稳健",
            "同阶段",
        }
        coords = (
            set(
                product(
                    [label],
                    "熊基牛",
                    [0, 0.015497, 0.019613],
                    ["同行FY25", "联动", "存量"],
                )
            )
            if wide
            else {(label, "基", 0.015497, "联动")}
        )
        expected.update(coords)
        if rate is None:
            not_run.update(coords)
    actual = set()
    missed = set()
    valid = covers = nonpositive = 0
    for t in job["plan"]:
        key = (t["cost"], t["side"], t["g"], t["rule"])
        if key in actual or t["wacc"] != job["rates"][t["cost"]]:
            raise ValueError(f"坐标重复或折现率有变 {key}")
        actual.add(key)
        if not t["computed"]:
            missed.add(key)
            if (
                any(
                    t[f] is not None
                    for f in ("value", "covers", "safety", "upside", "wacc")
                )
                or t["reason"] != "无WACC未能计算"
            ):
                raise ValueError(f"未计算格误填 {key}")
        elif t["value"] is None:
            if t["covers"] is not None or not t["reason"]:
                raise ValueError(f"缺值误判覆盖 {key}")
        else:
            if t["covers"] != (t["value"] >= job["price"]):
                raise ValueError(f"原价覆盖 {key}")
            valid += 1
            covers += int(t["covers"])
            nonpositive += int(t["value"] <= 0)
    if actual != expected or missed != not_run:
        raise ValueError(f"坐标不齐 {expected ^ actual} 未算差 {missed ^ not_run}")
    n = len(expected)
    return dict(
        code=job["code"],
        nonpositive=nonpositive,
        counts=dict(
            planned=n,
            computed=n - len(missed),
            computed_missing=n - len(missed) - valid,
            valid=valid,
            covers=covers,
            uncomputed=len(missed),
            missing=n - valid,
        ),
    )


def dispatch(out):
    study = out / "study"
    base = out / "check"
    keys = []
    for item in rows(study / "profiles.csv"):
        key = item["key"]
        keys.append(key)
        file = base / "inputs" / (key + ".json")
        if file.exists():
            continue
        orig = read(Path(item["source"]))
        profile = read(Path(item["plan_source"]))["values"][key]
        grid = [
            dict(
                computed=True,
                **{
                    k: r[k]
                    for k in ("cost", "side", "g", "rule", "value", "wacc", "covers")
                },
                reason=r.get("reason"),
            )
            for r in orig["grid"]
        ]
        atomic_json(
            file,
            dict(
                facts=dict(
                    code=key,
                    model_version=REVISION,
                    price=orig["price"],
                    rates={k: t.get("wacc") for k, t in orig["costs"].items()},
                    plan=grid + profile["uncomputed"],
                )
            ),
        )
    compute(base, keys, extension=calculate)


def coverage(out, v, old):
    study = out / "study"
    work = out / "check"
    hosts = Counter()
    seconds = Counter()
    counts = Counter()
    nonpositive = branches = 0
    missing = Counter()
    plist = {r["key"]: r for r in rows(study / "profiles.csv")}
    clist = {r["code"]: r for r in rows(study / "companies.csv")}
    assert len(plist) == 47 and len(clist) == 36
    for c, row in clist.items():
        book = v["condition"]["items"].get(c) or v["items"][c]
        last = old["condition"]["items"].get(c) or old["items"][c]
        cap = v["capital"]["items"][c]
        m = read(Path(book["source"]))
        assert m["version"] == book["version"] == cap["version"] == REVISION
        assert book["prior_matrix"] == last["source"]
        assert m["values"] == book["profiles"]
        for k in ("cash_stress", "base"):
            assert m[k] == book[k] == last[k]
        group = Counter()
        for key, p in book["profiles"].items():
            original = last["profiles"][key]
            audit = read(work / "results" / (key + ".json"))
            hosts[audit["host"]] += 1
            seconds[audit["host"]] += audit["seconds"]
            nonpositive += audit["nonpositive"]
            group.update(audit["counts"])
            assert all(
                p["grid"][k] == a == int(plist[key][k])
                for k, a in audit["counts"].items()
            )
            assert p["computed_grid"] == original["grid"]
            assert (
                p["plan_source"] == m["source"] == book["source"] == cap["plan_source"]
            )
            assert p["version"] == REVISION and p["model_version"] == VERSION
            for k in (
                "computed_at",
                "price",
                "result",
                "source",
                "operations",
                "tests",
                "assumptions",
                "paths",
                "previous",
                "effects",
                "relative",
            ):
                assert p[k] == original[k], (key, k)
            assert p["grid"] == cap["profiles"][key]["sensitivity"]
            assert p["uncomputed"] == cap["profiles"][key]["uncomputed"]
            assert f"计划{p['grid']['planned']}格" in book["text"]
            assert (
                f"合计缺{p['grid']['missing']}，覆盖{p['grid']['covers']}"
                in book["text"]
            )
            assert sum(p["missing_reasons"].values()) == p["grid"]["missing"]
            for side, t in p["cases"].items():
                assert {k: a for k, a in t.items() if k != "uncomputed"} == original[
                    "cases"
                ][side]
                assert t["uncomputed"] == [
                    g for g in p["uncomputed"] if g["side"] == side
                ]
            for g in p["uncomputed"]:
                missing[key, g["cost"], g["sample_n"]] += 1
                assert g["detail"] in book["text"]
            for branch in book["cash_stress"].get(key, {}).values():
                branches += 1
                assert f"{branch['value']:.6f}" in book["text"]
        assert (
            dict(group) == m["sensitivity"] == book["sensitivity"] == cap["sensitivity"]
        )
        assert all(int(row[k]) == n for k, n in group.items())
        counts.update(group)
    assert missing == {
        ("300832.SZ", "再杠杆·原样", 1): 27,
        ("600210.SH", "再杠杆·近业", 1): 27,
        ("600210.SH", "再杠杆·原样", 2): 27,
        ("600210.SH", "再杠杆·扩样", 2): 27,
        ("601579.SH", "再杠杆·新报·黄酒", 1): 27,
        ("000677.SZ-0-0", "行业", 2): 27,
        ("000677.SZ-0-0", "收缩", 2): 27,
    }
    assert (
        counts
        == v["summary"]["sensitivity"]
        == dict(
            planned=7415,
            computed=7226,
            valid=5283,
            computed_missing=1943,
            uncomputed=189,
            missing=2132,
            covers=2500,
        )
    )
    assert branches == 8 and nonpositive == 475
    plan = rows(study / "sensitivity.csv")
    computed = rows(Path(v["summary"]["computed_source"]))
    extra = rows(study / "uncomputed.csv")
    assert len(plan) == 7415 and len(extra) == 189
    for data, records, label in [
        (plan[:7226], computed, "True"),
        (plan[7226:], extra, "False"),
    ]:
        for new, prior in zip(data, records, strict=True):
            assert new["computed"] == label and all(
                new[k] == a for k, a in prior.items()
            )
    return dict(
        counts=dict(counts),
        hosts=dict(hosts),
        seconds=dict(seconds),
        nonpositive=nonpositive,
        payment_branches=branches,
    )


def admissions(v):
    decisions = {}
    seller = Counter()
    for c, path in v["summary"]["admissions"].items():
        a = decisions[c] = read(Path(path))
        check = v["recheck"]["items"][c]
        ref = check["admission"]
        work = read(Path(check["workpaper"]))
        assert a["version"] == check["version"] == REVISION
        assert a["code"] == c and a["layer"] == check["layer"]
        assert a["support"] and a["falsifier"]
        assert (
            a["workpaper"] == check["source"]
            and a["bridge"] == check["bridge"] == work["bridge"]
        )
        assert a["cash_reviewed_at"] <= a["registered_at"] <= v["published_at"]
        assert (
            a["text"] in check["text"] and ref == v["capital"]["items"][c]["admission"]
        )
        assert all(ref[k] == a[k] for k in ref)
        for k, t in a["filings"].items():
            assert (
                t["url"] == work["sources"][k]["url"]
                and t["saved_at"]
                == work["sources"][k]["saved_at"]
                <= a["registered_at"]
            )
        for t in a["seller_counts"].values():
            seller.update(raw=t["raw"], distinct=t["orgs"], complete=len(t["full"]))
        b = a["bridge"]
        assert (
            b["capital_h1"] + b["delta"]
            == b["capital_9m"]
            == a["cells"]["capital"]["value"]
        )
        assert b["capital_9m"] + b["after"] == b["market"]["shares"]
        assert (
            a["cells"]["c_cash_equ_end_period"]["value"] - b["post_9m_paid"]
            == b["cash_before_operations"]
        )
        assert sum(b["debt_items"].values()) + b["extra_long"] == b["debt"]
        if a["layer"] == "仅财务":
            assert b["restated_9m25"] != b["old_9m25"] and "q4_25" not in b
            assert (
                c not in v["items"]
                and c not in v["condition"]["items"]
                and "result" not in a
            )
            continue
        item = (v if a["layer"] == "完整基档" else v["condition"])["items"][c]
        assert item["admission"] == ref and a["text"] in item["text"]
        assert read(Path(item["source"]))["admission"] == ref
        assert a["base"] == item["profiles"][c]["tests"]["基档"]["value"]
        if a["blocker"]:
            assert c not in v["recheck"]["rankable_codes"]
    assert seller == dict(raw=9, distinct=9, complete=6)
    assert decisions["001339.SZ"]["action"]["in9"] == -7643124
    assert decisions["000810.SZ"]["bridge"]["post_9m_paid"] == 622800
    assert decisions["002531.SZ"]["seller_counts"]["2026"]["orgs"] == 2
    assert decisions["002531.SZ"]["blocker"]
    issue = decisions["688183.SH"]["action"]
    assert isclose(issue["gross"] - issue["fee"], issue["in9"], abs_tol=0.001)
    assert issue["paid"] == 129999518.49
    new = decisions["688580.SH"]
    assert new["anchor"]["versions"][0]["raw"]["report_type"] == "非个股"
    assert (
        new["anchor"]["eps"] is None
        and new["blocker"] is None
        and not new["anchor_flips"]
    )
    assert (
        new["bridge"]["market"]["shares"] == 95771288
        and new["bridge"]["post_9m_paid"] == 0
    )
    assert new["bridge"]["cash"] == 872550869.81 and new["bridge"]["debt"] == 271320.63
    assert new["implied_q4"] == 165067861.12 and len(new["controls"]) == 2
    for test in new["controls"].values():
        assert (
            isclose(test["value"] - new["base"], test["delta"])
            and test["value"] < new["price"]
        )
    layers = Counter(a["layer"] for a in decisions.values())
    assert layers == {"完整基档": 1, "每股条件": 5, "仅财务": 1}
    return dict(layers=dict(layers), sellers=dict(seller))


def compare(study, view, old):
    before = read(Path(old["summary"]["comparison"]))
    after = read(study / "comparison.json")
    assert all(
        after[k] == before[k] for k in ("score_inputs", "actual", "added", "budget")
    )
    assert after["added"] == ["688580.SH"] and after["budget"] == 10
    checks = {}
    for scope, n, inv in [("全可比", 21, (117, 17)), ("交集", 20, (106, 7))]:
        current, prior = after[scope], before[scope]
        assert (
            current["size"] == n
            and current["budget"] == 10
            and current["order"] == prior["order"]
        )
        assert current["top"] == prior["top"] and not set(
            current["order"]
        ).intersection(view["condition"]["codes"])
        checks[scope] = {}
        for label, count in zip(("formal", "r2"), inv):
            t = current["control"][label]
            assert t["top"] == prior["control"][label]["top"]
            for a, b in zip(t["rows"], prior["control"][label]["rows"], strict=True):
                assert (
                    a["code"] == b["code"] and a["prior_queue_position"] == b["prior"]
                )
                assert (
                    a["queue_position"] == b["position"]
                    and a["queue_delta"] == b["delta"]
                )
                if a["code"] == "688580.SH":
                    assert a["prior_valuation_rank"] is a["valuation_delta"] is None
                    assert a["valuation_rank"] == 11
                    if label == "r2":
                        assert a == view["items"][a["code"]]["comparison"]
                        assert (
                            a["original_queue_position"] == 438
                            and a["queue_delta"] == 10
                        )
            col = (
                "prior_queue_position"
                if scope == "全可比" or label == "formal"
                else "prior_valuation_rank"
            )
            ranks = [row[col] for row in t["rows"]]
            assert sorted(ranks) == list(range(1, n + 1))
            assert (
                sum(a > b for i, a in enumerate(ranks) for b in ranks[i + 1 :])
                == count
                == t["inversions"]
            )
            assert t["distinct_pairs"] == n * (n - 1) // 2
            checks[scope][label] = [count, t["distinct_pairs"]]
    return checks


def verify(out):
    study = out / "study"
    v = read(study / "published.json")
    first = read(out / "first/published.json")
    last = read(study / "forward/reader/published.json")
    original = Path(v["parent"])
    old = read(original)
    base = original.parent.parent
    prev = read(original.parent / "forward/reader/published.json")
    assert (
        old["published_at"]
        < prev["published_at"]
        < v["published_at"]
        < first["published_at"]
        < last["published_at"]
    )
    assert (
        v["observation_start"] == old["observation_start"] == last["observation_start"]
    )
    for field in ("recheck", "capital", "items", "condition", "summary"):
        assert first[field] == last[field] == v[field]
    for scope in ("before", "after"):
        assert v["summary"][scope] == old["summary"][scope]
    assert v["observation"]["registry"] != old["observation"]["registry"]
    for c, item in last["observation"]["items"].items():
        previous = prev["observation"]["items"][c]
        assert (
            item["source"] == previous["source"]
            and item["progress"] == previous["progress"]
        )
    obs = last["observation"]["summary"]
    assert obs["targets"] == 1702 and obs["anchors"] == 0
    assert all(a == {"not_matured": 450} for a in obs["horizons"].values())
    independent = {}
    for name in ("600309.SH-mix-0", "000729.SZ-0-0", "688580.SH"):
        c = name[:9]
        p = (v["condition"]["items"].get(c) or v["items"][c])["profiles"][name]
        check = read(base / "check/results" / (name + ".json"))
        b = p["tests"]["基档"]
        for field in ("wacc", "explicit", "terminal", "terminal_pv", "value"):
            assert isclose(check[field], b[field], rel_tol=1e-10, abs_tol=1e-10)
        independent[name] = dict(
            value=b["value"], reference=check["value"], at=check["computed_at"]
        )
    receipt = dict(
        at=now(),
        coordinates=coverage(out, v, old),
        admissions=admissions(v),
        inversions=compare(study, v, old),
        archived_independent=independent,
        readers={
            folder.name + "@" + view["version"]: dict(
                n=replay(folder, view), at=view["published_at"], not_published=True
            )
            for folder, view in [
                (base / "replay", old),
                (base / "replay-latest", prev),
                (out / "replay", v),
                (out / "replay-latest", last),
            ]
        },
        first=first["published_at"],
        targets=obs["targets"],
        anchors=obs["anchors"],
        horizons=obs["horizons"],
    )
    atomic_json(out / "verification.json", receipt)
    return receipt


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve()
    dispatch(out)
    print(verify(out))
