"""独立登记与续读。仅观察新情景，原版预测、事件及收益起点不继承。"""

from collections import Counter, defaultdict
from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .review_time import CN, instant
from .value_daily import ROOT
from .value_forward import CONTRACT, observe
from .value_note_source import now
from .value_v211_forward import forecasts, record, score, statistics
from .value_v212_samples import REVISION, VERSION


def freeze(dest, rows, results, old):
    registry = dest / "forward"
    items = {}
    counts = Counter()
    for row in rows:
        c = row["code"]
        path = registry / "frozen" / (c + ".json")
        if not path.exists():
            previous = old[c]
            values = {}
            targets = []
            for k in row["profiles"]:
                r = results[k]
                values[k] = dict(
                    base=r["tests"]["基档"]["value"],
                    source=str(dest / "results" / (k + ".json")),
                    tests={label: p["value"] for label, p in r["tests"].items()},
                )
                targets.extend(forecasts(k, r["sides"]))
            status = {"完整基档": "有估值", "每股条件": "条件"}.get(
                row["current"], "缺估值"
            )
            atomic_json(
                path,
                dict(
                    code=c,
                    version=VERSION,
                    registered_at=now(),
                    layer=row["current"],
                    status=status,
                    targets=targets,
                    sw=previous["sw"],
                    peers=previous["peers"],
                    valuations=values,
                    prior_registry=previous["source"],
                    basis="仅V2.12模型，Q4不混FY；不重登卖方或上版模型。融资、重述及经营变化另记失效。",
                ),
            )
        entry = read(path)
        counts[entry["status"]] += 1
        items[c] = dict(
            code=c,
            version=VERSION,
            source=str(path),
            layer=entry["layer"],
            status=entry["status"],
            targets=len(entry["targets"]),
            text=f"{VERSION}独立观察｜{c} {entry['status']}，{len(entry['targets'])}项；旧价不计收益。",
        )
    return dict(
        version=VERSION,
        counts=dict(counts),
        contract=CONTRACT,
        registry=str(registry),
        codes=list(items),
        items=items,
    )


def progress(dest, append=(), session_dir=None):
    v = read(dest / "published.json")
    if v["version"] not in (VERSION, REVISION) or v.get("reader"):
        raise ValueError("从V2.12首发目录续读")
    registry = dest / "forward"
    with lock(registry):
        stamp = now()
        obs = v["observation"]
        published = v["observation_start"]
        events_file = registry / "events.json"
        events = read(events_file) if events_file.exists() else {}
        if append:
            record(events, append, obs["items"], stamp)
            atomic_json(events_file, events)
        by = defaultdict(list)
        for r in events.values():
            by[r["row"]["code"]].append(r)
        start = instant(published).astimezone(CN).date().isoformat()
        clock = instant(stamp).astimezone(CN)
        today = clock.date().isoformat()
        folder = session_dir or ROOT / "sessions"
        if not folder.is_dir():
            raise FileNotFoundError(folder)
        sessions = [
            read(p)
            for p in sorted(folder.glob("????-??-??.json"))
            if start < p.stem <= today and (p.stem != today or clock.hour >= 15)
        ]
        asof = sessions[-1]["date"] if sessions else start
        # 勘误未新增交易日、未录新事件时，直接延用已发布观察，不重新打分。
        inherited = v["version"] == REVISION and not sessions and not events
        rows = read(Path(obs["inherited_progress"]))["items"] if inherited else {}
        for c, item in obs["items"].items():
            if inherited:
                r = rows[c]
                market = r["market"]
            else:
                frozen = read(Path(item["source"]))
                market = observe(
                    c,
                    published,
                    asof,
                    sessions,
                    sw=frozen["sw"],
                    peers=frozen["peers"],
                    peer_since=published,
                )
                r = rows[c] = dict(
                    status=item["status"],
                    market=market,
                    **score(frozen, by[c], published, stamp),
                )
            item.update(asof=stamp, progress=r)
            item["text"] += (
                f"截至{stamp}，起点{market['anchor_date'] or '—'}，误差{len(r['errors'])}条，失效{len(r['invalid'])}条。"
            )
        summary = dict(
            version=v["version"],
            visible_at=published,
            asof=stamp,
            latest_session=sessions[-1]["date"] if sessions else None,
            anchors=sum(bool(r["market"]["anchor_date"]) for r in rows.values()),
            targets=sum(i["targets"] for i in obs["items"].values()),
            counts=obs["counts"],
            errors=sum(len(r["errors"]) for r in rows.values()),
            invalid=sum(len(r["invalid"]) for r in rows.values()),
            observations=list(statistics(rows)),
            horizons={
                h: dict(
                    Counter(r["market"]["horizons"][h]["status"] for r in rows.values())
                )
                for h in CONTRACT["horizons"]
            },
        )
        atomic_json(registry / "progress.json", dict(summary=summary, items=rows))
        obs.update(summary=summary, published_at=stamp)
        v.update(
            published_at=stamp,
            parent_at=v["published_at"],
            parent=str(dest / "published.json"),
            reader=True,
        )
        atomic_json(registry / "reader/published.json", v)
        return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--append", type=Path)
    args = parser.parse_args()
    summary = progress(args.dest, read(args.append) if args.append else ())
    print(summary["asof"], summary["counts"], summary["targets"])
