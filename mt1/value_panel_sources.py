"""V2.7 证据旁路：不写原研报库；巨潮共用原协调端的锁、日账和停机时钟。"""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import time

from .data import atomic_json
from .research_work import lock, read
from .value_evidence import DEFAULT_ROOT, _lock, fetch
from .value_forecasts import FIELDS
from .value_note_source import Source, QUERY, STATIC, Issue, index_page, convert, now


def history_cursor(dest, start, end):
    """读取指定窗口的独立分页进度。只读，不打开供应商连接或占用名额。"""
    offset = 0
    pages = []
    while (page := dest / f"{start}-{end}-{offset}.json").exists():
        data = read(page)
        n = len(data["rows"])
        pages.append(
            dict(source=str(page), rows=n, offset=offset, has_more=data["has_more"])
        )
        if not data["has_more"] and n < 3000:
            return dict(
                start=start, end=end, pages=pages, complete=True, next_offset=None
            )
        if not n:
            raise ValueError("空未完分页")
        offset += n
    return dict(start=start, end=end, pages=pages, complete=False, next_offset=offset)


def history(dest, start, end, root=DEFAULT_ROOT):
    """单次只取一页。试用日10次，原通道预留6次，本研究最多3次。"""
    if not "20260101" <= start <= end < "20261210":
        raise ValueError("限原有窗口之前的2026报告")
    dest.mkdir(parents=True, exist_ok=True)
    with (
        _lock(root),
        closing(sqlite3.connect(f"file:{root}/forecasts.db?mode=ro", uri=True)) as db,
    ):
        cursor = history_cursor(dest, start, end)
        if cursor["complete"]:
            return dict(reused=True, source=cursor["pages"][-1]["source"])
        offset = cursor["next_offset"]
        page = dest / f"{start}-{end}-{offset}.json"
        day = now()[:10]
        (used,) = db.execute(
            "SELECT count(*) FROM attempts WHERE day=?", (day,)
        ).fetchone()
        attempts = list(dest.glob(f"attempt-{day}*.json"))
        if len(attempts) >= 3 or used + len(attempts) >= 9:
            raise RuntimeError("独立额度用尽")
        gate = root / "raw/report_rc/next_call.json"
        if gate.exists() and read(gate) > time.time():
            raise RuntimeError("主链间隔未到")
        if (dest / "next_call.json").exists() and read(
            dest / "next_call.json"
        ) > time.time():
            raise RuntimeError("未到下一请求时间")
        receipt = dest / f"attempt-{now()}.json"
        rec = dict(at=now(), source=str(page), offset=offset, original_used=used)
        atomic_json(receipt, rec)
        # 与主链共用分钟时钟；不往它的 pages、attempts 或研究预算写记录。
        atomic_json(gate, time.time() + 61)
        t = time.monotonic()
        try:
            data = fetch(
                page,
                "report_rc",
                start_date=start,
                end_date=end,
                offset=offset,
                limit=3000,
                fields=FIELDS,
            )
            rec.update(
                rows=len(data["rows"]),
                received=data["fetched_at"],
                more=data["has_more"] or len(data["rows"]) >= 3000,
            )
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            rec["error"] = str(exc)
            raise
        finally:
            rec["seconds"] = time.monotonic() - t
            atomic_json(receipt, rec)
        return rec


def documents(base, dest, parent, ids, codes, events):
    """复用母版索引；仅为新增公司按股取索引。单写，不重取已到件。"""
    with lock(base / "writer", blocking=False):
        s = Source(base, 480, 60)
        s.base = dest
        s.log = dest / "requests.jsonl"
        dest.mkdir(parents=True, exist_ok=True)
        book = read(parent / "actions.json")
        org = read(base / "orgs.json")

        def get(row, key):
            out = dest / (key + ".json")
            if not out.exists():
                doc = convert(s.materialize(row))
                atomic_json(out, doc)

        for key in ids:
            a = book[key]
            if a["stage"] != "仅索引":
                raise ValueError(f"非待核原文 {key}")
            get(dict(a, ann_date=a["day"].replace("-", "")), key)
        for event in events:
            c, key = event.split(":")
            get(read(dest / f"{c}-actions.json")[key], key)
        for c in codes:
            rows = {}
            for i in range(1, 7):
                path = dest / "index" / f"{c}-{i}.json"
                if not path.exists():
                    s.request(
                        QUERY,
                        path,
                        dict(
                            pageNum=i,
                            pageSize=30,
                            column="szse",
                            tabName="fulltext",
                            stock=c[:6] + "," + org[c[:6]],
                            searchkey="",
                            seDate=(
                                "2026-09-23~2026-09-23"
                                if c == "000411.SZ"
                                else "2026-10-01~2026-12-25"
                            ),
                            isHLtitle="false",
                        ),
                    )
                data = read(path)
                lines, more = index_page(data["response"], i)
                for r in lines:
                    u = r["adjunctUrl"]
                    if r["secCode"] == c[:6]:
                        rows[r["announcementId"]] = dict(
                            code=c,
                            doc=r["announcementId"],
                            ann_date=u.split("/")[1].replace("-", ""),
                            source=STATIC + u,
                            title=r["announcementTitle"],
                            index=str(path),
                            index_seen=data["request"]["received_at"],
                        )
                if not more:
                    break
            if more:
                raise Issue("分页", "索引未完")
            atomic_json(dest / f"{c}-actions.json", rows)
            if c == "000411.SZ":
                (debt,) = [
                    v
                    for v in rows.values()
                    if "第二期超短期融资券发行完成" in v["title"]
                ]
                get(debt, debt["doc"])
                continue
            (q,) = [
                v
                for v in rows.values()
                if v["title"]
                .replace(" ", "")
                .endswith(("2026年第三季度报告", "2026年三季度报告"))
            ]
            get(q, c)
        return dict(requests=s.requests, daily=s.state)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--history", nargs=2)
    p.add_argument("--base", type=Path)
    p.add_argument("--parent", type=Path)
    p.add_argument("--ids", nargs="*", default=[])
    p.add_argument("--codes", nargs="*", default=[])
    p.add_argument("--events", nargs="*", default=[])
    args = p.parse_args()
    result = (
        history(args.dest, *args.history)
        if args.history
        else documents(
            args.base, args.dest, args.parent, args.ids, args.codes, args.events
        )
    )
    print(json.dumps(result, ensure_ascii=False))
