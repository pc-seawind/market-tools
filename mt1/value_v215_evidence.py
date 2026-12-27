"""登记原件、版本及行动，增量解析仅写本版。"""

import csv
import json
import re
from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_outlook import compute
from .value_v213 import table
from .value_v215_market import VERSION
from . import value_note_statements, value_v215_quarter

CONFIG = Path(__file__).parents[1] / "docs/value-v215"
FULL = re.compile(
    r"2026年第?三季度报告(?:全文)?(?:[（(][^()（）]*(?:更正|修订|更新|补充|修正)[^()（）]*[）)])?$"
)
NOTICE = re.compile("季度报告|三季报|差错|修订|更正|延期|重述|补充公告")
ACT = re.compile(
    "回购|减资|注销|归属|转股|分派|增资|配股|发行|募集资金|融资租赁|股本|质押|股利|资助|利润分配|分红|行权|实付|偿还|划转"
)


def merge_record(records, item):
    code, doc = item["code"], item["doc"]
    if code not in records or not "20261001" <= item["ann_date"] <= "20261225":
        return
    # 同一公告从多股页、单股页和按 ID 归档的正文合流。目录与正文各取首次。
    old = records[code].setdefault(doc, {})
    for k, t in (("index", "index_seen"), ("pdf", "first_seen_at")):
        if old.get(t) and (not item.get(t) or old[t] <= item[t]):
            item = {
                x: y
                for x, y in item.items()
                if x not in (k, t)
                and not (k == "pdf" and x == "text" and "text" in old)
            }
    old.update(item)


def archived_actions(records, dirs):
    codes = {c[:6]: c for c in records}
    for d in dict.fromkeys(dirs):
        paths = [
            *d.glob("*.json"),
            *(d / "index").glob("*.json"),
            *(d / "documents").glob("*.json"),
        ]
        for path in sorted(paths):
            r = read(path)
            if not isinstance(r, dict):
                continue
            if "doc" in r and "text" in r and "code" in r:
                merge_record(records, r)
            elif "response" in r:
                for row in r["response"]["announcements"] or []:
                    c = codes.get(row["secCode"])
                    url = row["adjunctUrl"]
                    if c and url and url.startswith("finalpage/"):
                        merge_record(
                            records,
                            dict(
                                code=c,
                                doc=row["announcementId"],
                                title=row["announcementTitle"],
                                ann_date=url.split("/")[1].replace("-", ""),
                                source="https://static.cninfo.com.cn/" + url,
                                index=str(path),
                                index_seen=r["request"]["received_at"],
                            ),
                        )
        ledger = d / "study/actions.json"
        if ledger.exists():
            for v in read(ledger).values():
                merge_record(
                    records,
                    dict(v, ann_date=v["day"].replace("-", ""), ledger=str(ledger)),
                )


def directory(intake, root, codes):
    config = read(intake / "intake.json")
    prior = Path(config["prior_r1"])
    dirs = [Path(p).parent for p in read(intake / "plan-q3.json")["archives"]]
    docs = {}
    q = intake / "q3"
    records = {c: {} for c in codes}
    for c in codes:
        for d in dirs:
            f = d / (c + ".json")
            if f.exists():
                item = read(f)
                if "doc" in item and "text" in item:
                    docs[item["doc"]] = item
                    records[c][item["doc"]] = item
            path = d / (c + "-actions.json")
            if path.exists():
                records[c].update(read(path))
        for d in (prior / "raw", q):
            for path in d.glob(c + "-2026-1*.json"):
                records[c].update(read(path))
    for d in (prior / "raw", q):
        for path in (d / "documents").glob("*.json"):
            r = read(path)
            if r["code"] in codes:
                docs[r["doc"]] = r
                records[r["code"]][r["doc"]] = r
    for c, h in config["local_q3"].items():
        if c not in codes:
            continue
        path = Path(h["evidence"])
        if h["doc"] == "601798-Q3":
            e = next(
                s
                for s in map(
                    json.loads,
                    (path.parent.parent / "supplement.jsonl").read_text().splitlines(),
                )
                if s["id"] == h["doc"]
            )
            r = dict(
                code=c,
                doc=h["doc"],
                source=e["url"],
                ann_date="20261029",
                first_seen_at=e["saved_at"],
                pdf=e["raw"],
                text=str(path),
                title="2026年第三季度报告",
            )
        else:
            r = read(path)
        docs[r["doc"]] = r
        records[c][r["doc"]] = r
    archived_actions(records, [*dirs, q])
    for rec in records.values():
        docs.update({doc: r for doc, r in rec.items() if r.get("text")})
    for path in (root / "scans").glob("*.json"):
        info = read(path)
        for c, rec in records.items():
            if path.stem in rec:
                docs[path.stem] = dict(
                    rec[path.stem],
                    pdf=info["pdf"],
                    first_seen_at=info["seen"]["first_seen_at"],
                    scan=True,
                )
    return records, docs


def identify(rows):
    selected = []
    notices = []
    for r in rows.values():
        title = re.sub(r"\s|<[^>]+>", "", r["title"])
        if FULL.search(title) and not re.search(
            "无法|未能|延期|推迟|提示|取消|关于", title
        ):
            selected.append(r)
        elif NOTICE.search(title):
            notices.append(r)
    selected.sort(
        key=lambda r: (
            r["ann_date"],
            bool(re.search("更正|修订|更新|补充|修正", r["title"])),
            r["doc"],
        )
    )
    return selected, notices


def build(job, doc):
    job.update(doc=doc, model_version=VERSION)
    if not doc.get("scan"):
        job["text"] = Path(doc["text"]).read_text()
    else:
        with (CONFIG / (doc["doc"] + ".psv")).open() as f:
            job["manual"] = list(csv.DictReader(f, delimiter="|"))
        job["text"] = ""
        job["headers"] = {
            t: [[page, 0, t + " 单位：元 " + col]]
            for t, page, col in [
                ("合并资产负债表", 5, "2026年9月30日 期末余额 期初余额"),
                ("合并利润表", 7, "年初到报告期末 本期发生额 上期发生额"),
                ("合并现金流量表", 9, "年初到报告期末 本期发生额 上期发生额"),
            ]
        }
    return job


def parse(root, intake, peers=False, issuers=False):
    folder = root / ("peer-statements" if peers else "quarter")
    codes = [r["code"] for r in table(intake / "quarter-75.csv")]
    if peers:
        plan = read(root / "peers/plan.json")
        codes = sorted(
            {k for v in plan["peers"].values() for k in v["members"]} - set(codes)
        )
    if issuers:
        folder = root / "issuers"
        # 五家另有 V2.12 原底稿，已经做双列的同业复用。
        old = read(
            Path(read(intake / "intake.json")["prior_r1"]).parent
            / "value-ca71/study/published.json"
        )
        codes = [
            r["code"]
            for r in table(intake / "capital-22.csv")
            if r["layer"] == "原每股条件"
            and not (root / "peer-statements/results" / (r["code"] + ".json")).exists()
            and "q3" not in read(Path(old["recheck"]["items"][r["code"]]["workpaper"]))
        ]
    with lock(folder, blocking=False):
        records, docs = directory(intake, root, codes)
        manifest = {}
        jobs = []
        for c, rec in records.items():
            versions, notices = identify(rec)
            obj = manifest[c] = dict(
                versions=versions,
                notices=notices,
                actions=[r for r in rec.values() if ACT.search(r["title"])],
                index_count=len(rec),
                checked=now(),
            )
            if not versions:
                obj["status"] = "索引未匹配全文" if rec else "缺索引"
                continue
            key = versions[-1]["doc"]
            if key not in docs:
                obj["status"] = "索引有件未取全文"
                continue
            doc = docs[key]
            if doc.get("scan") and not (CONFIG / (key + ".psv")).exists():
                obj.update(status="扫描件待转录", source=doc)
                continue
            obj.update(status="扫描双列" if doc.get("scan") else "全文", source=doc)
            jobfile = folder / "inputs" / (c + ".json")
            if not jobfile.exists():
                atomic_json(jobfile, dict(at=now(), facts=build(dict(code=c), doc)))
            jobs.append(c)
        atomic_json(folder / "registry.json", manifest)
        compute(
            folder, jobs, extension=value_note_statements, layers=(value_v215_quarter,)
        )


if __name__ == "__main__":
    import sys

    parse(
        *map(Path, sys.argv[1:3]),
        peers="--peers" in sys.argv,
        issuers="--issuers" in sys.argv,
    )
