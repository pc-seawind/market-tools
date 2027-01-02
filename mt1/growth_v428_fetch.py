"""补公开页。与419/420同为单写低速 curl；每URL只请求一次，不碰已存成功页。"""

import subprocess
import time
import sys
from .growth_v428_sources import ROOT, DOC, table, read
from .growth_v425_sources import lock, atomic_json, now
from .value_note_source import save_bytes


def plan(stage):
    if stage == "breadth":
        # 开卷后独立核对：主窗同有CHR三股，目录顺序另两家、各末两版。不得入模。
        for c, indices in (("300666", [7, 11, 8, 13]), ("600584", [8, 18, 10, 13])):
            a = read(ROOT / "free" / (c + "-2023"))["data"]
            for n in indices:
                key = a[n - 1]["infoCode"]
                yield key + ".pdf", "https://pdf.dfcfw.com/pdf/H3_" + key + "_1.pdf"
    if stage == "client":
        yield (
            "1225002214.pdf",
            "https://static.cninfo.com.cn/finalpage/2026-03-10/1225002214.PDF",
        )
    if stage == "stats":
        yield from read(DOC / "月页.json").items()
    if stage == "catalog":
        base = read(ROOT.parent / "growth-v420/delta/688195.SH-prior.json")["url"]
        # 预先固定的跨行业文档样本，不用结局选公司，目录仅用于定位原件。
        for c in "000725 600584 002371 300666 688396 300308 300458 002139 300433 601633 002281 300223".split():
            for start, end in [
                ("2023-01-01", "2025-06-30"),
                ("2017-01-01", "2022-12-31"),
            ]:
                yield (
                    c + "-" + start[:4],
                    base.replace("688195", c)
                    .replace("2026-07-26", start)
                    .replace("2026-10-23", end),
                )
    if stage == "broker":
        for k in dict.fromkeys(
            x[f]
            for x in table(DOC.parent / "growth-v420/修订.csv")
            for f in ["prior", "current"]
        ):
            yield k + ".pdf", "https://pdf.dfcfw.com/pdf/H3_" + k + "_1.pdf"
    if stage == "more":
        yield from read(DOC / "补件.json").items()


def get(stage):
    base = ROOT / "free"
    with lock(base, blocking=False):
        for key, url in plan(stage):
            dest = base / key
            log = base / (key + ".meta")
            if log.exists():
                if read(log)["rc"]:
                    print("原请求失败", key)
                continue
            time.sleep(5.1 if stage != "stats" else 2.1)
            p = subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--max-time",
                    "15",
                    "--max-filesize",
                    "12000000",
                    url,
                ],
                capture_output=True,
                timeout=20,
            )
            if not p.returncode:
                save_bytes(dest, p.stdout)
            atomic_json(
                log,
                dict(
                    key=key,
                    url=url,
                    seen=now(),
                    rc=p.returncode,
                    size=len(p.stdout),
                    error=p.stderr.decode(),
                ),
            )
            print(key, p.returncode, len(p.stdout), flush=True)
            if p.returncode and any(s in p.stderr for s in [b"429", b"403", b"401"]):
                raise RuntimeError("暂停:" + key)


if __name__ == "__main__":
    for stage in sys.argv[1:]:
        get(stage)
