"""合成口径与断点；真实档案另见 test_value_v212_delivery.py。"""

import pytest
from mt1.data import atomic_json
from mt1.research_work import read
from mt1.value_v212 import batch
from mt1.value_v212_beta import fit, sen, returns
from mt1.value_v212_evidence import cash_lines
from mt1.value_v212_model import terminal_parts, delayed, costs, roll, cell
from mt1 import value_v212_forward as fw
from mt1.value_outlook_report import visible_layers


def test_adj_actions_and_gaps():
    tape = {
        k: dict(vol=100, close=close, pre=pre, factor=f, pct=0)
        for k, close, pre, f in [
            ("a", 100, 100, 1),
            ("b", 50, 50, 2),
            ("d", 150, 100, 2),
            ("e", 150, 150, None),
            ("f", 151, 150, 2),
        ]
    }
    series, actions, gaps = returns(list("abcdef"), tape, dict(b=1))
    assert series == {"b": (1, 0, -50, 0)}
    assert [t["day"] for t in actions] == ["b"]
    assert [g[0] for g in gaps] == list("cdef")


def test_beta_and_heteroscedasticity():
    clean = [(x, 1 - 2 * x) for x in range(10)]
    assert fit(clean)["beta"] == sen(clean) == -2
    sample = clean + [(10, 99)]
    assert fit(sample)["hc1"] > 0 and sen(sample) == -2
    assert "reason" in fit([(2, 3)] * 4)
    assert "reason" in fit(clean[:2])


def test_financing_without_floor_or_double_relever():
    x = dict(market_equity=80, interest=0.15, rates=dict(rf=0.015, erp=0.05, aaa=0.02))
    risk = dict(
        full=dict(beta=0.2, interval=[-0.3, 0.7], n=180),
        sen=0.2,
        weekly={},
        event_free={},
        industry=dict(median=0.3),
        stage={},
        assets={"组": [dict(asset=0.4, de=0.5)] * 3},
        windows={},
    )
    result = costs(x, 20, dict(tax=0.25), risk)
    assert result["全窗"]["kd"] == pytest.approx(0.01)
    assert result["全窗"]["wacc"] == pytest.approx(0.8 * 0.025 + 0.2 * 0.01 * 0.75)
    assert result["无盾"]["debt_leg"] == pytest.approx(0.002)
    assert result["再杠杆·组"]["beta"] == pytest.approx(0.4 * (1 + 0.25 * 0.75))
    assert result["行业"]["beta"] == 0.3 and result["HC下"]["beta"] < 0
    assert "wacc" not in result["周频"]


@pytest.mark.parametrize(
    "w,g,r",
    [(0.02, 0.02, 0.09), (0.01, 0.02, 0.03), (0.04, 0.02, 0.02), (0.04, 0.02, None)],
)
def test_unsustainable(w, g, r):
    assert "reason" in terminal_parts(10, w, g, r)
    bad = cell(dict(x=dict(price=2), a={}), w, g, r)
    assert bad["value"] is bad["safety"] is bad["covers"] is None


def test_near_singular_and_fade():
    w, g = 0.0155000001, 0.0155
    linked = terminal_parts(1, w, g, w)
    assert linked["sum"] == pytest.approx((1 + g) / w)
    assert linked["spread"] > 1e9 and linked["excess"] == 0
    fixed = terminal_parts(1, w, g, 0.12)["sum"]
    assert linked["sum"] < delayed(1, w, g, 0.12, 5)["terminal"] < fixed
    assert delayed(1, w, g, w, 5)["terminal"] == pytest.approx(linked["sum"])


def test_payment_and_net_debt():
    a = dict(balance=120, debt=90, nonop=8, nci=3, reserve=40, elapsed=0)
    b = dict(a, balance=90, debt=60)
    x, y = [roll(t, 5, 35, 2, 0) for t in [a, b]]
    assert x["adjustment"] == y["adjustment"] == -37
    assert x["surplus"] - y["surplus"] == 30


def test_two_period_cash_and_negative(tmp_path):
    p = tmp_path / "q3.txt"
    p.write_text(
        "现金及现金等价物净增加额 -20.50 2.50\n期初现金及现金等价物余额 40.50 20.00\f期末现金及现金等价物余额 20.00 22.50\n期末现金及现金等价物余额 42.00 3.00"
    )
    a = cash_lines(p)
    assert a["change"]["value"] == -20.5
    assert a["closing"]["page"] == 2 and a["closing"]["prior"] == 22.5
    p.write_text("母公司")
    with pytest.raises(ValueError, match="缺合并"):
        cash_lines(p)


def test_reentry_does_not_read_raw(tmp_path):
    atomic_json(tmp_path / "published.json", dict(version=fw.VERSION))
    atomic_json(tmp_path / "receipt.json", dict(done=True))
    assert batch(tmp_path, tmp_path / "absent") == dict(done=True)


def test_independent_freeze_append_and_late_reader(tmp_path, monkeypatch):
    c = "a"
    t0 = "2026-12-27T17:00:00+08:00"
    t1 = "2026-12-27T17:00:01+08:00"
    t2 = "2026-12-27T17:00:02+08:00"
    frozen = [dict(code=c, current="仅财务", profiles=[])]
    obs = fw.freeze(
        tmp_path, frozen, {}, {c: dict(sw="sw", peers=[], source="earlier")}
    )
    assert fw.freeze(tmp_path, frozen, {}, {}) == obs
    event = dict(
        id="c1",
        code=c,
        kind="invalid",
        reason="更正",
        announced_at=t1,
        first_seen_at=t2,
        source="test",
    )
    pub = dict(
        version=fw.VERSION,
        epoch="demo",
        day="2026-12-25",
        published_at=t0,
        observation_start=t0,
        observation=obs,
        codes=[],
    )
    atomic_json(tmp_path / "published.json", pub)
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    clock = iter([t1, t2])
    monkeypatch.setattr(fw, "now", lambda: next(clock))
    assert fw.progress(tmp_path, [event], sessions)["invalid"] == 0
    assert fw.progress(tmp_path, [event], sessions)["invalid"] == 1
    assert read(tmp_path / "published.json") == pub
    reader = read(tmp_path / "forward/reader/published.json")
    assert not visible_layers(reader, "demo", pub["day"], c, t1)
    assert visible_layers(reader, "demo", pub["day"], c, t2)["observation_research"][
        "progress"
    ]["invalid"] == [event]
    with pytest.raises(ValueError, match="首发目录"):
        fw.progress(tmp_path / "forward/reader")
