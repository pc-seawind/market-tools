"""R2 开发复核：直接读两版逐日路径，不调用续读、传递、汇总及分类函数。"""

from collections import defaultdict
from datetime import date, timedelta
import json

from .growth_v427_repair import original
from .growth_v427_readout import get
from .growth_v427_sources import save


def verdict(row):
    path = json.loads(row["path"])
    bridge = sum(q[0] for q in path[:4])
    sales = sum(q[0] for q in path[12:])
    cash = sum(q[2] for q in path[4:])
    call = (
        ""
        if min(bridge, sales) <= 0
        else str(int(sales >= bridge * 1.15**3 and cash > 0))
    )
    assert row["decision"] == call
    return dict(bridge=bridge, sales=sales, cash=cash, call=call)


def audit():
    roles = {r["id"]: r["role"] for r in get("可见")}
    annual = {r["id"]: r for r in get("实绩年") if roles[r["id"]] != "训练"}
    rem = {(r["id"], r["day"]): r for r in get("剩余逐版")}
    snapshots = {(r["id"], int(r["lead"])): r for r in get("定距逐笔")}
    errors = defaultdict(list)
    for r in get("R2原错位"):
        errors[r["id"]].append(r["day"])
    histories = defaultdict(dict)
    for old, new in zip(original("动态"), get("动态"), strict=True):
        k, d = old["id"], old["day"]
        if old["method"] != "动态" or not errors[k] or d < min(errors[k]):
            assert old == new
        if old["method"] != "动态":
            continue
        for key in (
            "id",
            "day",
            "end",
            "method",
            "reason",
            "source",
            "remain",
            "outcome",
            "actual_s",
            "actual_op",
            "actual_net",
        ):
            assert old[key] == new[key]
        assert [(x["q"], x["obs"], x["refs"]) for x in json.loads(old["surprise"])] == [
            (x["q"], x["obs"], x["refs"]) for x in json.loads(new["surprise"])
        ]
        assert d not in histories[k]
        histories[k][d] = (old, new, verdict(old), verdict(new))
    impact = []
    cross = []
    for k, y in annual.items():
        days = histories[k]
        first = min(errors[k], default="")
        totals = dict(
            suffix=0,
            changed=0,
            path=0,
            decision=0,
            invalid=0,
            paired=0,
            paired_paths=0,
            paired_calls=0,
            old_nonpositive=0,
            new_nonpositive=0,
        )
        for d, (a, b, va, vb) in days.items():
            totals["suffix"] += bool(first and d >= first)
            totals["changed"] += a != b
            totals["path"] += a["path"] != b["path"]
            totals["decision"] += va["call"] != vb["call"]
            totals["invalid"] += not vb["call"]
            if (k, d) not in rem:
                continue
            paired = rem[k, d]
            n = int(paired["nq"])
            assert n > 0
            totals["paired"] += 1
            totals["paired_paths"] += a["path"] != b["path"]
            totals["paired_calls"] += va["call"] != vb["call"]
            for version, row in (("old", a), ("new", b)):
                tail = json.loads(row["path"])[-n:]
                totals[version + "_nonpositive"] += any(q[0] <= 0 for q in tail)
                if version == "new":
                    for j, m in enumerate(("s", "op", "net")):
                        assert sum(q[j] for q in tail) == float(paired["动态_" + m])
                        assert paired["冻结_" + m] == paired["仅替换_" + m]
        impact.append(
            dict(
                id=k,
                role=roles[k],
                status=y["status"],
                hc=y["hc"],
                versions=len(days),
                first=first,
                quarters=len(errors[k]),
                batches=len(set(errors[k])),
                **totals,
            )
        )
        if roles[k] != "独立" or y["status"] != "成熟":
            continue
        for lead in (1095, 730, 365, 180):
            limit = (date.fromisoformat(y["end"]) - timedelta(days=lead)).strftime(
                "%Y%m%d"
            )
            at = max((d for d in days if d <= limit), default="")
            rec = dict(id=k, hc=y["hc"], lead=lead, limit=limit, at=at)
            if at:
                a, b, va, vb = days[at]
                s = snapshots.pop((k, lead))
                assert (at, vb["call"], y["hc"]) == (s["at"], s["动态"], s["hc"])
                rec.update(
                    path_change=int(a["path"] != b["path"]),
                    **{"old_" + key: v for key, v in va.items()},
                    **{"new_" + key: v for key, v in vb.items()},
                    status=b["status"],
                )
            else:
                rec.update(status="缺初始四季")
            cross.append(rec)
    assert not snapshots
    save("R2逐点", impact)
    save("R2定距复核", cross)


if __name__ == "__main__":
    audit()
