"""V2.14 仅输出独立研究和观察，不向原版本追加。"""

from pathlib import Path
from . import value_note_tables, value_v214_notes
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_outlook import compute
from .value_v213 import table
from .value_v214_notes import VERSION


def notes(dest, rows):
    with lock(dest, blocking=False):
        codes = []
        for r in rows:
            c = r["code"]
            codes.append(c)
            path = dest / "inputs" / (c + ".json")
            if path.exists():
                continue
            h = read(Path(r["prior_paper"]))
            doc = h["document"]
            reported = {
                k: v for k, v in h["cells"].items() if k.endswith("acct_payable")
            }
            atomic_json(
                path,
                dict(
                    facts=dict(
                        code=c,
                        doc=doc,
                        text=Path(doc["text"]).read_text(),
                        reported=reported,
                        model_version=VERSION,
                    ),
                    source=r["prior_paper"],
                    at=now(),
                ),
            )
        # 限制各机器每包的文本大小；成功件由原 compute 跳过。
        for i in range(0, len(codes), 16):
            compute(
                dest,
                codes[i : i + 16],
                extension=value_note_tables,
                layers=(value_v214_notes,),
            )


if __name__ == "__main__":
    import sys

    root, intake = map(Path, sys.argv[1:3])
    notes(root / "notes", table(intake / "finance-112.csv"))
