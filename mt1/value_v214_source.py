"""研究取证：沿用巨潮共享写锁、停机和日计数，索引与正文只写独立目录。"""

import re
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .value_note_source import (
    QUERY,
    STATIC,
    Issue,
    Pause,
    Source,
    convert,
    index_page,
    now,
)


def collect(gate, dest, plan):
    with lock(gate / "writer", blocking=False):
        dest.mkdir(parents=True, exist_ok=True)
        src = Source(gate, 480, 60)
        src.base = dest
        src.log = dest / "requests.jsonl"
        orgs = read(gate / "orgs.json")
        start = now()
        before = src.state.copy()
        status = "完成"
        try:
            for job in plan["jobs"]:
                code = job["code"]
                key = code + "-" + job["range"]
                index = (
                    Path(job["archive"]) if "archive" in job else dest / (key + ".json")
                )
                if "archive" not in job and not index.exists():
                    rows = {}
                    for page in range(1, 7):
                        path = dest / "index" / f"{key}-{page}.json"
                        if not path.exists():
                            if (
                                src.state.get("day") == now()[:10]
                                and src.state["count"] >= 450
                            ):
                                raise Pause
                            src.request(
                                QUERY,
                                path,
                                dict(
                                    pageNum=page,
                                    pageSize=30,
                                    column="szse",
                                    tabName="fulltext",
                                    stock=code[:6] + "," + orgs[code[:6]],
                                    searchkey="",
                                    seDate=job["range"],
                                    isHLtitle="false",
                                ),
                            )
                        data = read(path)
                        items, more = index_page(data["response"], page)
                        for r in items:
                            u = r["adjunctUrl"]
                            if r["secCode"] != code[:6] or not re.fullmatch(
                                r"finalpage/2026-\d\d-\d\d/\d+\.pdf", u, re.I
                            ):
                                continue
                            rows[r["announcementId"]] = dict(
                                code=code,
                                doc=r["announcementId"],
                                title=r["announcementTitle"],
                                source=STATIC + u,
                                ann_date=u.split("/")[1].replace("-", ""),
                                index=str(path),
                                index_seen=data["request"]["received_at"],
                            )
                        if not more:
                            break
                    if more:
                        raise Issue("分页", key)
                    atomic_json(index, rows)
                for doc, row in read(index).items():
                    if "documents" in job and doc not in job["documents"]:
                        continue
                    if not re.search(job["select"], row["title"]):
                        continue
                    path = dest / "documents" / (doc + ".json")
                    if path.exists():
                        continue
                    cached = next(
                        (
                            Path(p) / (doc + ".pdf")
                            for p in plan["archives"]
                            if (Path(p) / (doc + ".pdf")).exists()
                        ),
                        None,
                    )
                    if cached:
                        item = dict(
                            row,
                            pdf=str(cached),
                            text=str(cached.with_suffix(".txt")),
                            first_seen_at=read(cached.with_suffix(".seen"))[
                                "first_seen_at"
                            ],
                        )
                    else:
                        if (
                            src.state.get("day") == now()[:10]
                            and src.state["count"] >= 450
                        ):
                            raise Pause
                        item = convert(src.materialize(row))
                    atomic_json(path, item)
        except Pause:
            status = "本片暂停"
        except Issue as e:
            status = f"{key} {e.kind}: {e}"
            raise
        finally:
            atomic_json(
                dest / "runs" / (start + ".json"),
                dict(
                    start=start,
                    end=now(),
                    before=before,
                    after=src.state,
                    status=status,
                    requests=src.requests,
                ),
            )
        return status


if __name__ == "__main__":
    import sys

    gate, dest, plan = map(Path, sys.argv[1:])
    print(collect(gate, dest, read(plan)))
