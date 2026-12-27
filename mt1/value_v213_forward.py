"""原登记的独立续读。披露按 --append 明示送入，不重新冻结目标或历史交易日。"""

from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .review_time import instant, CN
from .value_daily import ROOT
from .value_forward import observe, CONTRACT
from .value_note_source import now
from .value_v211_forward import record, score, identity
from .value_v213_market import VERSION


def measure(frozen, source, events, start, cut):
    r = score(frozen, events, start, cut)
    # 失效也只接受起点后才发生且可见的事实，不用旧公告撤销新登记。
    valid = []
    for v in r["invalid"]:
        if instant(v["announced_at"], date_bound="start") <= instant(start) or instant(
            v["first_seen_at"]
        ) <= instant(start):
            r["excluded"].append(dict(id=v["id"], reason="失效依据早于原观察"))
        else:
            valid.append(v)
    r["invalid"] = valid
    current = instant(cut).astimezone(CN).date()
    matched = defaultdict(list)
    for error in r["errors"]:
        matched[
            (error["profile"], error["end_date"], error["basis"], error["metric"])
        ].append(error)
    indexed = []
    for i, p in enumerate(frozen["targets"]):
        errors = matched[(p["profile"], p["end_date"], p["basis"], p["metric"])]
        invalid = [
            v["id"]
            for v in r["invalid"]
            if all(
                k not in v or p[k] == v[k]
                for k in ("profile", "end_date", "scope", "basis", "metric", "unit")
            )
        ]
        if invalid:
            state = "失效"
        elif errors:
            state = "已兑现"
        elif current <= date.fromisoformat(p["end_date"]):
            state = "未到期"
        else:
            state = "期末已过缺披露"
        target = f"{source}#/targets/{i}"
        for e in errors:
            e.update(target=target, state=state)
        indexed.append(
            dict(
                target=target,
                registered_at=frozen["registered_at"],
                profile=p["profile"],
                key=identity(p),
                point=p["point"],
                state=state,
                invalid=invalid,
                events=[e["id"] for e in errors],
            )
        )
    return dict(
        targets=indexed,
        errors=r["errors"],
        excluded=r["excluded"],
        invalid=r["invalid"],
    )


def denominators(items):
    states = Counter()
    groups = defaultdict(list)
    for r in items.values():
        states.update(t["state"] for t in r["targets"])
        for e in r["errors"]:
            if e["latest"] and e["state"] == "已兑现":
                groups[
                    e["end_date"], e["basis"], e["metric"], e["unit"], e["vintage"]
                ].append(e)
    errors = []
    for k, g in sorted(groups.items()):
        apes = [z["ape"] for z in g if z["ape"] is not None]
        errors.append(
            dict(
                key=k,
                n=len(g),
                mae=sum(z["absolute"] for z in g) / len(g),
                mape_n=len(apes),
                mape=sum(apes) / len(apes) if apes else None,
                hit=sum(z["hit"] for z in g) / len(g),
            )
        )
    return {
        k: states[k] for k in ("未到期", "期末已过缺披露", "失效", "已兑现")
    }, errors


def visible_reviews(actions, cutoff):
    """按核查时刻倒序供 interval 逐窗选首条重叠记录；入账时刻只管可见性。"""
    groups = defaultdict(list)
    for entry in actions.values():
        row = entry["row"]
        checked = instant(row["checked_at"])
        if checked > cutoff or instant(entry["seen"]) > cutoff:
            continue
        # 同刻冲突时，未决或证据不全优先于无行动证明；同类以 ID 稳定选件。
        blocked = (
            row["actions_status"] != "none_verified"
            or row.get("listing_status") != "listed"
            or row.get("suspension_status") != "none_verified"
            or not row["sources"]
        )
        groups[row["code"]].append((checked, blocked, row["id"], row))
    return {
        code: [row for _, _, _, row in sorted(items, reverse=True)]
        for code, items in groups.items()
    }


def snapshot(parent, folder, append=(), sessions_dir=None, clearances=()):
    start = parent["observation_start"]
    cut = now()
    cutoff = instant(cut)
    obs = parent["observation"]
    journal = folder / "events.json"
    events = read(journal) if journal.exists() else {}
    if append:
        record(events, append, obs["items"], cut)
        atomic_json(journal, events)
    action_file = folder / "actions.json"
    actions = read(action_file) if action_file.exists() else {}
    for r in clearances:
        if instant(r["checked_at"]) > cutoff or r["code"] not in obs["items"]:
            raise ValueError("行动核对需本批且已可见")
        if r["id"] in actions and r != actions[r["id"]]["row"]:
            raise ValueError("行动更正需新ID")
        actions.setdefault(r["id"], dict(row=r, seen=cut))
    if clearances:
        atomic_json(action_file, actions)
    reviews = visible_reviews(actions, cutoff)
    by = defaultdict(list)
    for e in events.values():
        by[e["row"]["code"]].append(e)
    folder_in = sessions_dir or ROOT / "sessions"
    if not folder_in.is_dir():
        raise FileNotFoundError(folder_in)
    paths = sorted(
        p
        for p in folder_in.glob("????-??-??.json")
        if instant(p.stem + "T15:00:00+08:00") <= cutoff
    )
    since = instant(start).astimezone(CN).date().isoformat()
    for path in paths:
        if path.stem <= since:
            continue
        stored = folder / "sessions" / path.name
        if not stored.exists():
            atomic_json(stored, dict(source=str(path), seen=cut, session=read(path)))
    # 上游滚动移走早期切片，首见锚仍属于独立观察册。
    sessions = [
        entry["session"]
        for entry in map(read, sorted((folder / "sessions").glob("????-??-??.json")))
        if instant(entry["seen"]) <= cutoff
    ]
    rows = {}
    for c, ref in obs["items"].items():
        f = read(Path(ref["source"]))
        market = observe(
            c,
            start,
            sessions[-1]["date"] if sessions else since,
            sessions,
            peers=f["peers"],
            peer_since=start,
            sw=f["sw"],
            clearance=reviews.get(c),
        )
        rows[c] = dict(market=market, **measure(f, ref["source"], by[c], start, cut))
    counts, metrics = denominators(rows)
    summary = dict(
        version=VERSION,
        asof=cut,
        visible_at=start,
        targets=sum(counts.values()),
        counts=counts,
        basis=Counter(t["key"][2] for r in rows.values() for t in r["targets"]),
        companies=len(rows),
        issuers=sum(bool(r["targets"]) for r in rows.values()),
        metrics=metrics,
        events=len(events),
        anchors=sum(bool(r["market"]["anchor_date"]) for r in rows.values()),
        latest_session=sessions[-1]["date"] if sessions else None,
        cache_tail=paths[-1].stem if paths else None,
        horizons={
            h: Counter(r["market"]["horizons"][h]["status"] for r in rows.values())
            for h in CONTRACT["horizons"]
        },
    )
    return dict(summary=summary, items=rows)


def attach(view, progress):
    s = progress["summary"]
    obs = view["observation"]
    obs.update(summary=s, version=VERSION)
    for c, item in obs["items"].items():
        r = progress["items"][c]
        counts = Counter(t["state"] for t in r["targets"])
        item.update(
            version=VERSION,
            asof=s["asof"],
            progress=r,
            text=f"{VERSION} 续读原观察 {s['visible_at']}｜{c} 原登记{item['targets']}项，兑现{counts['已兑现']}，失效{counts['失效']}，行情锚{r['market']['anchor_date'] or '—'}。",
        )
    text = f"{VERSION} 截至{s['asof']}｜沿用{s['visible_at']}模型登记{s['targets']}项：{s['counts']}；行情锚{s['anchors']}/{s['companies']}。"
    view["recheck"]["text"] = view["text"] + " " + text
    stamp = now()
    view["published_at"] = stamp
    for k in ("observation", "capital", "condition", "recheck"):
        view[k]["published_at"] = stamp
        for item in view[k]["items"].values():
            item["published_at"] = stamp
    for item in view["items"].values():
        item["published_at"] = stamp
    return view


def resume(root, append=(), clearances=()):
    dest = root / "forward"
    with lock(dest, blocking=False):
        view = read(root / "published.json")
        if view["version"] != VERSION:
            raise ValueError("需V2.13独立目录")
        progress = snapshot(view, dest, append, clearances=clearances)
        view.update(
            reader=True,
            parent=str(root / "published.json"),
            parent_at=view["published_at"],
        )
        attach(view, progress)
        atomic_json(dest / "history" / (view["published_at"] + ".json"), progress)
        atomic_json(dest / "progress.json", progress)
        atomic_json(dest / "reader/published.json", view)
        return progress["summary"]


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--append", type=Path)
    cli.add_argument("--clearances", type=Path)
    a = cli.parse_args()
    print(
        resume(
            a.root,
            read(a.append) if a.append else (),
            read(a.clearances) if a.clearances else (),
        )
    )
