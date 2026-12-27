"""使用原登记的全文、索引和实付账。补证与估值分离。"""

from pathlib import Path
import re
from . import value_v215_r2_notes
from .data import atomic_json
from .research_work import read, lock
from .value_outlook import compute
from .value_note_source import now
from .value_v213 import table
from .value_v214_annex import compressed
from .value_v214_projection import archived
from .value_v215_r2_credit import VERSION
from .value_v215_evidence import directory, identify, ACT, merge_record

ACTION = re.compile(
    ACT.pattern
    + "|重组|股份变动|权益分派|激励|置换|证券变动|担保|并购|收购|可转债|授予|可交换|股份支付|股权转让"
)


def register(root, intake, parent):
    stage = root / "notes"
    with lock(stage, blocking=False):
        index = stage / "registry.json"
        if not index.exists():
            gate = Path(read(intake / "intake.json")["gate"])
            codes = [
                v["code"]
                for f in ["capital-22", "quarter-75"]
                for v in table(intake / (f + ".csv"))
            ]
            old = archived(parent / "annex", "statements")["registry"]
            ref = archived(parent / "annex", "refs")["statements"]
            records, docs = directory(intake, parent, codes)
            for path in (root / "source/documents").glob("*.json"):
                r = read(path)
                merge_record(records, r)
            batch = {}
            for code in codes:
                paper = gate / "workpapers" / (code + ".json")
                h = read(paper)
                r = (
                    old[code].copy()
                    if code in old
                    else dict(source=ref[code]["source"], status="既有条件")
                )
                q = r.get("source")
                if q and "doc" in q:
                    merge_record(records, q)
                scope = {
                    k: v
                    for k, v in records[code].items()
                    if "20261001" <= v["ann_date"] <= "20261225"
                }
                for k, v in scope.items():
                    if not v.get("text") and k in docs and docs[k].get("scan"):
                        v.update(docs[k])
                versions, notices = identify(scope)
                actions = [
                    v
                    for v in scope.values()
                    if ACTION.search(v["title"])
                    or v.get("topic") in ("回购注销", "发行重组")
                ]
                r.update(
                    versions=versions,
                    notices=notices,
                    index_count=len(scope),
                    actions=actions,
                    checked=now(),
                    paper=str(paper),
                    h1=h["document"],
                    scope="20261001–20261225 原档，独立来源另列",
                    records=scope,
                )
                batch[code] = r
            atomic_json(index, batch)
        batch = read(index)
        for code, r in batch.items():
            path = stage / "inputs" / (code + ".json")
            if path.exists():
                continue
            texts = {}
            for v in [r["h1"], *r["records"].values()]:
                if v.get("text"):
                    texts[v["doc"]] = Path(v["text"]).read_text()
            atomic_json(
                path,
                dict(
                    at=now(), facts=dict(code=code, texts=texts, model_version=VERSION)
                ),
            )
        compute(stage, list(batch), extension=value_v215_r2_notes)
        matches = {c: read(stage / "results" / (c + ".json")) for c in batch}
        # 早片由通用 runner 盖执行器版本；保留该字段，研究归属另记。
        for item in matches.values():
            item["research_version"] = VERSION
        compressed(root / "annex/locations.json.gz", matches)
        print(len(batch), sum(len(m["matches"]) for m in matches.values()))


if __name__ == "__main__":
    import sys

    register(*map(Path, sys.argv[1:]))
