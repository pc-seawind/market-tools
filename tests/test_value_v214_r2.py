"""R2 定向防回归。使用项目内存档或微型输入，不发请求、不运行模型。"""

from pathlib import Path

import pytest

from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_v214_projection import archived, asset_panel, asset_text, trial_text
from mt1.value_v214_r2 import CONFIG, reprice, yoy


@pytest.mark.parametrize(
    ("row", "out"),
    [
        ({"raw": "0%"}, 0),
        ({"raw": "-6.48"}, -6.48),
        ({"raw": "58.80%"}, 58.8),
        ({"current": "1,200", "prior": "1,000"}, 20),
        ({"fixed": "仅母公司披露"}, None),
    ],
)
def test_rates(row, out):
    assert yoy(row) == pytest.approx(out) if out is not None else yoy(row) is None


def test_resume_only_changed(tmp_path, monkeypatch):
    from mt1 import value_v214_r2 as r

    prior = tmp_path / "r1"
    root = tmp_path / "r2"
    # 换代码测试按公告与分部登记，零同比≠未披露。
    registry = {}
    for i, rate in enumerate(({"raw": "0%"}, {"raw": "-5%"}, {"fixed": "无可比"})):
        key = f"sample{i}"
        path = Path(key + ".json")
        registry[key] = dict(segment="商品", lines=["1:1-1"], **rate)
        (tmp_path / key).write_text("单元格")
        h = tmp_path / path
        atomic_json(h, dict(document=dict(doc=key, text=str(tmp_path / key))))
        p = prior / "papers" / path
        atomic_json(p, dict(driver=dict(segment="商品"), source=str(h)))
        profile = dict(segment="商品")
        if i == 1:
            profile["yoy_pct"] = -5
        atomic_json(
            prior / "model/inputs" / path,
            dict(source=str(p), facts=dict(x=dict(profile=profile))),
        )
        atomic_json(prior / "model/results" / path, dict(relative=dict(profit=33)))
    atomic_json(tmp_path / "segments.json", registry)
    monkeypatch.setattr(r, "CONFIG", tmp_path)
    jobs = []
    monkeypatch.setattr(r, "run_models", lambda d, keys: jobs.append(keys))
    reprice(root, prior)
    first = read(root / "model/inputs/sample0.json")
    reprice(root, prior)
    assert jobs == [["sample0"], ["sample0"]]
    assert first == read(root / "model/inputs/sample0.json")
    assert first["facts"]["x"]["profile"]["yoy_pct"] == 0
    assert first["facts"]["relative"]["profit"] == 33
    assert (
        "yoy_pct"
        not in read(prior / "model/inputs/sample0.json")["facts"]["x"]["profile"]
    )
    assert read(root / "papers/sample2.json")["segment_review"]["fixed"] == "无可比"


def test_four_windows_not_votes():
    panels = asset_panel(CONFIG)
    t = panels["000419.SZ"]
    z = panels["600210.SH"]
    assert [len(t["asset"]), len(z["asset"])] == [232, 800]
    text = asset_text(t)
    for part in (
        "九月账面 1111",
        "九月税后 0011",
        "4.4421<4.49",
        "4.5323>4.49",
        "只认银行税后 0001",
        "11.4673",
        "9.9913",
        "7600万股",
        "非到账",
    ):
        assert part in text
    text = asset_text(z)
    for part in (
        "九月账面 1100",
        "仅三笔权益工具税后 1000",
        "另付资助950万元",
        "6.9928",
        "非已付",
    ):
        assert part in text
    assert not any(
        r["stress"] == "专项联合" and r["origin"] == "新条件" for r in t["asset"]
    )
    for panel in panels.values():
        assert all(len(s["lines"]) == 4 for s in panel["asset_summary"])
        assert panel["asset_evidence"]["calculations"]["executable_net"] is None
        assert all(
            r["source"] and r["required_net"] and r["headroom"] for r in panel["asset"]
        )


def test_scanned_tables():
    q = archived(CONFIG, "audit")["000856.SZ"]["q3"]
    a, b = q["cells"], q["prior"]
    assert q["source"]["first_seen_at"] < q["observed_at"]
    assert a["long_payable"]["value"] is None
    assert a["c_cash_equ_end_period"]["raw"] == "132,286,390.61"
    assert a["c_pay_acq_const_fiolta"]["raw"] == "3,167,203.53"
    assert b["c_pay_acq_const_fiolta"]["value"] == 1589840.76
    assert (
        b["capital"]["column"] == "20251231"
        and b["revenue"]["column"] == "20250101-20250930"
    )
    assert a["diluted_eps"]["unit"] == "元/股"
    assert a["应付股利"]["value"] == 1696584.65 and b["应付股利"]["value"] is None


def test_same_scope_and_terminal_invalid():
    models = archived(CONFIG, "models")
    papers = archived(CONFIG, "papers")
    changed = 0
    for k, m in models.items():
        s = papers[k]["segment_review"]
        assert s["segment"] == papers[k]["driver"]["segment"]
        if "fixed" in s:
            assert "yoy_pct" not in papers[k]["driver"]
            assert m["driver"]["tilt"] == 1
            assert m["version"] == "mt1.v2.14.0"
        else:
            changed += 1
            assert papers[k]["driver"]["yoy_pct"] == yoy(s)
            assert m["driver"]["rows"][0]["mix_effect"] != pytest.approx(0)
    assert changed == 8
    k = "600630.SH"
    m = models[k]
    assert m["driver"]["tilt"] == pytest.approx(0.85354532)
    text = trial_text(k, m, papers[k]["segment_review"])
    assert (
        "-1.1001个百分点" in text
        and "基档稳态利润非正" in text
        and "0.9661" not in text
    )
