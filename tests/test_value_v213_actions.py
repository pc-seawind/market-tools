"""V2.13 独立续读回归：临时合成行情、核查时钟和冻结册，不触碰真实观察。"""

from datetime import date, timedelta
from math import isclose
from unittest.mock import patch

from mt1 import value_v213_forward as fw
from mt1.data import atomic_json
from mt1.research_work import read

START = "2026-12-27T16:30:56.983010+08:00"
CUT = "2027-04-01T16:00:00+08:00"
DAYS = [
    (date(2026, 12, 28) + timedelta(days=i)).isoformat() for i in range(60) if i % 7 < 5
]
OLD = dict(
    id="old",
    code="A",
    start_date=DAYS[0],
    end_date=DAYS[20],
    checked_at="2027-02-01T16:00:00+08:00",
    actions_status="none_verified",
    suspension_status="none_verified",
    listing_status="listed",
    sources=["合成核查"],
)
NEW = dict(
    OLD, id="new", checked_at="2027-02-03T16:00:00+08:00", actions_status="unresolved"
)
CLEAR = dict(OLD, id="clear", checked_at="2027-03-02T16:00:00+08:00")
NET = 120 * (1 - 10 / 10000) / (100 * (1 + 10 / 10000)) - 1


def sample(root):
    frozen = root / "frozen.json"
    atomic_json(
        frozen, dict(registered_at=START, targets=[], peers=["P"], sw="industry")
    )
    for i, d in enumerate(DAYS):
        atomic_json(
            root / "sessions" / (d + ".json"),
            dict(
                date=d,
                previous=DAYS[i - 1] if i else "2026-12-25",
                closes={"A": 100 + i, "P": 100},
                factors={"A": 1},
                indices={"000300.SH": 100 + i / 2, "industry": 100},
            ),
        )
    return dict(
        observation_start=START,
        observation=dict(items=dict(A=dict(source=str(frozen), targets=0))),
    )


def snapshot(root, view, *actions, cut=CUT):
    with patch.object(fw, "now", return_value=cut):
        progress = fw.snapshot(
            view, root / "forward", sessions_dir=root / "sessions", clearances=actions
        )
    return progress["items"]["A"]["market"]["horizons"]


def check(r, proof, net=None):
    assert r["action_review"] == proof, (r["action_review"]["id"], r["net_return"])
    assert r["net_return"] == r["price_return_after_fees"] == net
    assert r["corporate_actions"] == (
        "none_verified" if net is not None else "not_verified"
    )
    assert r["status"] == "observed_raw" and r["end_close"] == 120
    assert isclose(r["price_return"], 0.2) and isclose(r["index_return"]["csi300"], 0.1)
    assert isclose(r["price_excess"]["csi300"], 0.1) and isclose(
        r["peer_group"]["excess"], 0.2
    )
    assert r["max_drawdown"] == 0


def test_cross_batch_late_and_reentry(tmp_path):
    view = sample(tmp_path)

    def step(*rows, cut=CUT):
        return snapshot(tmp_path, view, *rows, cut=cut)["20d"]

    check(step(NEW, cut="2027-03-10T10:00:00+08:00"), NEW)
    check(step(OLD), NEW)
    check(step(NEW), NEW)
    check(step(), NEW)
    journal = read(tmp_path / "forward/actions.json")
    assert len(journal) == 2 and journal["new"]["seen"] == "2027-03-10T10:00:00+08:00"
    try:
        step(dict(NEW, actions_status="none_verified"))
    except ValueError as error:
        assert "新ID" in str(error)
    else:
        raise AssertionError("同 ID 覆盖了旧证明")
    check(step(CLEAR), CLEAR, NET)
    check(step(OLD, NEW), CLEAR, NET)


def test_batch_order_and_timezone(tmp_path):
    # UTC 08:00 晚于北京时间 15:59，不能比较时间字符串。
    old = dict(OLD, checked_at="2027-02-03T15:59:00+08:00")
    new = dict(NEW, checked_at="2027-02-03T08:00:00Z")
    for i, batch in enumerate(((new, old), (old, new))):
        folder = tmp_path / str(i)
        check(snapshot(folder, sample(folder), *batch)["20d"], new)


def test_equal_instant_conflict(tmp_path):
    # 核查时刻完全相同：既测试行动未决，也测试其他不能解除的核查。
    same = dict(OLD, id="z", checked_at="2027-02-03T08:00:00Z")
    for i, reason in enumerate(
        [
            dict(actions_status="unresolved"),
            dict(suspension_status="unresolved"),
            dict(listing_status="delisted"),
            dict(sources=[]),
        ]
    ):
        block = dict(same, id="a", checked_at=NEW["checked_at"], **reason)
        for j, batch in enumerate(((same, block), (block, same))):
            folder = tmp_path / f"{i}-{j}"
            view = sample(folder)
            check(snapshot(folder, view, *batch)["20d"], block)
            check(snapshot(folder, view, CLEAR)["20d"], CLEAR, NET)


def test_per_window_overlap_and_release(tmp_path):
    view = sample(tmp_path)
    # 第二个证明只在 40d 窗内。20d 仍可算，40d 不能用旧的全窗证明。
    both = dict(OLD, end_date=DAYS[40], checked_at="2027-02-26T16:00:00+08:00")
    pending = dict(
        NEW,
        start_date=DAYS[21],
        end_date=DAYS[21],
        checked_at="2027-03-01T16:00:00+08:00",
    )
    horizons = snapshot(tmp_path, view, pending, both)
    check(horizons["20d"], both, NET)
    assert (
        horizons["40d"]["action_review"] == pending
        and horizons["40d"]["net_return"] is None
    )
    # 闭区间：只覆盖末日也阻断；较新的局部解除仍不够，不能拼接两份核查。
    edge = dict(
        pending,
        id="edge",
        start_date=DAYS[20],
        end_date=DAYS[20],
        checked_at="2027-03-01T17:00:00+08:00",
    )
    check(snapshot(tmp_path, view, edge)["20d"], edge)
    partial = dict(CLEAR, id="partial", start_date=DAYS[1])
    check(snapshot(tmp_path, view, partial)["20d"], partial)
    clear = dict(CLEAR, checked_at="2027-03-03T16:00:00+08:00")
    horizons = snapshot(tmp_path, view, clear)
    check(horizons["20d"], clear, NET)
    assert horizons["40d"]["net_return"] is None


def test_visible_at_cut_and_input_boundary(tmp_path):
    view = sample(tmp_path)
    first = "2027-03-01T16:00:00+08:00"
    check(snapshot(tmp_path, view, OLD, cut=first)["20d"], OLD, NET)
    check(snapshot(tmp_path, view, NEW)["20d"], NEW)
    # 新核查虽在二月，四月才入账，三月回看不可见；同样不能泄漏四月新切片。
    check(snapshot(tmp_path, view, cut=first)["20d"], OLD, NET)
    check(snapshot(tmp_path, view, cut=CUT)["20d"], NEW)
    assert (
        snapshot(tmp_path, view, cut="2027-02-28T16:00:00+08:00")["20d"]["status"]
        == "not_matured"
    )
    future = dict(CLEAR, checked_at="2027-04-01T16:00:01+08:00")
    try:
        snapshot(tmp_path, view, future)
    except ValueError as error:
        assert "已可见" in str(error)
    else:
        raise AssertionError("写入了核查时刻晚于截点的证明")
    check(snapshot(tmp_path, view)["20d"], NEW)
