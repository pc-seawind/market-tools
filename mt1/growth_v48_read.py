"""券商原表校读。只生成定位和候选，不自动发布；保留原文在协调机。"""

import sys
import re
import subprocess
import json
from pathlib import Path
from .research_work import lock, read
from .data import atomic_json
from .value_note_source import now

YEARS = re.compile(r"(?<!\d)(?:20\d\d|\d\d(?=\s*[AaEeFf]))(?!\d)")
FIELD = re.compile(r"(?:营业总?|销售|主营业务|主营|总)?收\s*入(?!增|同|[：:%])")
NUM = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")


def columns48(line, t):
    # 双栏表头可能并排两次，按重复年重新切开。
    years = [int(x) if len(x) == 4 else int(x) + 2000 for x in YEARS.findall(line)]
    for start in range(len(years)):
        if not 2000 <= years[start] <= t:
            continue
        seq = [years[start]]
        for y in years[start + 1 :]:
            if y != seq[-1] + 1:
                break
            seq.append(y)
        if len(seq) >= 3 and t in seq and t + 1 in seq:
            return seq
    return []


def variants48(raw, origin):
    seen = set()
    for page, block in enumerate(raw.split("\f"), 1):
        lines = block.split("\n")
        for k, row in enumerate(lines):
            for hit in FIELD.finditer(row):
                piece = " ".join(row[hit.start() :].split())
                nums = []
                for term in piece.replace(",", "").split():
                    if NUM.fullmatch(term):
                        nums.append(term)
                    elif nums:
                        break
                if len(nums) < 3:
                    continue
                for i in range(k - 1, max(k - 10, -1), -1):
                    seq = columns48(lines[i], origin)
                    if not seq or len(nums) < len(seq):
                        continue
                    p = seq.index(origin)
                    key = nums[p], nums[p + 1]
                    if key in seen:
                        break
                    unit = (
                        piece[: piece.index(nums[0])]
                        if nums[0] in piece
                        else piece.split(" ")[0]
                    )
                    if "十亿元" in unit:
                        scale = 10**9
                    elif "亿元" in unit:
                        scale = 10**8
                    elif "百万" in unit:
                        scale = 10**6
                    elif "万元" in unit:
                        scale = 10**4
                    else:
                        scale = None
                    seen.add(key)
                    yield dict(
                        page=page,
                        line=k + 1,
                        header=i + 1,
                        year=seq,
                        current=key[0],
                        next=key[1],
                        scale=scale,
                        label=hit[0],
                        row=piece[:90],
                    )
                    break


def extract(directory):
    evidence = directory / "locator"
    with lock(evidence, blocking=False):
        picks = read(directory / "selected.json")
        done = {
            k["key"]
            for k in map(
                json.loads, (directory / "requests.jsonl").read_text().splitlines()
            )
            if k["ok"]
        }
        for item in picks:
            name = item["key"]
            out = evidence / (name + ".json")
            if out.exists() or name not in done:
                continue
            loc = directory / (name + ".txt")
            if not loc.exists():
                subprocess.run(
                    ["pdftotext", "-layout", str(loc.with_suffix(".pdf")), str(loc)],
                    check=True,
                    timeout=15,
                )
            opts = list(variants48(loc.read_text(), item["origin"]))
            atomic_json(out, dict(key=name, at=now(), candidates=opts))


if __name__ == "__main__":
    extract(Path(sys.argv[1]))
