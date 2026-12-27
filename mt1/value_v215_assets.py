"""原件页行在本机提取，退出情景按公司和窗口分片，保留 R2 行号。"""

from pathlib import Path
from .research_work import lock, read
from .data import atomic_json
from .value_v214_projection import archived
from .value_v213 import table
from .value_v214_windows import SLOTS
from .value_note_source import now
from .value_v215_market import VERSION
from .value_outlook import compute
from . import value_v215_exit

ITEMS = {
    "000419.SZ": {
        "1225649254": "4:12-53",
        "1225489507": "1:30-49",
        "1225489506": "16:32-43 70:34-41 79:11-40 98:46-54 99:52-56 100:6-12",
        "1225619568": "4:1-29 6:12-21 9:50-58 10:49-54",
    },
    "600210.SH": {
        "1225224737": "12:3-12 13:31-44",
        "1225586599": "1:12-40",
        "1225628116": "1:11-25",
        "1225628126": "1:13-28 4:18-30 5:13-20",
        "1225691659": "1:36-49",
        "1225516247": "61:15-22 64:34-39 65:5-12 71:18-26 88:20-25 95:40-48 98:16-21 99:50-57 100:13-20",
        "1225628118": "4:47-55 5:13-19 7:11-15 8:37-41 9:39-46 12:10-18",
    },
    "000737.SZ": {
        "1225730236": "1:13-23 2:1-19 2:30-30",
        "1225182337": "5:1-55 6:1-30",
        "1225721001": "1:12-38",
    },
    "600630.SH": {"1225145675": "1:1-9"},
}


def run(root, intake):
    dest = root / "exit"
    with lock(dest, blocking=False):
        m = read(intake / "intake.json")
        folder = Path(m["prior_r2"])
        lots = archived(folder, "lots-evidence")
        refs = read(
            Path(m["prior_r1"]).parent / "value-eb76/v213/annex/references.json"
        )
        sources = {d["doc"]: d for d in refs["documents"]}
        for area in [Path(m["prior_r1"]) / "raw", intake / "q3"]:
            sources.update(
                {p.stem: read(p) for p in (area / "documents").glob("*.json")}
            )
        if not (dest / "proof.json").exists():
            proof = {}
            for code, items in ITEMS.items():
                proof[code] = {}
                for key, spans in items.items():
                    ref = sources[key]
                    text = Path(ref["text"]).read_text().split("\f")
                    lines = {}
                    for span in spans.split():
                        page, part = span.split(":")
                        a, b = map(int, part.split("-"))
                        lines[span] = text[int(page) - 1].splitlines()[a - 1 : b]
                    proof[code][key] = dict(source=ref, lines=lines, at=now())
            atomic_json(dest / "proof.json", proof)
        rows = table(folder / "asset-cross.csv")
        jobs = []
        for c, lot in lots.items():
            for period, method in SLOTS:
                key = "-".join((c, period, method))
                jobs.append(key)
                path = dest / "inputs" / (key + ".json")
                if path.exists():
                    continue
                sub = [
                    dict(r, line=i)
                    for i, r in enumerate(rows, 2)
                    if r["code"] == c and (r["window"], r["cost"]) == (period, method)
                ]
                atomic_json(
                    path,
                    dict(
                        at=now(),
                        facts=dict(
                            code=key,
                            rows=sub,
                            model_version=VERSION,
                            lot={
                                k: lot[k] for k in ("calculations", "input", "shares")
                            },
                        ),
                    ),
                )
        compute(dest, jobs, extension=value_v215_exit)


if __name__ == "__main__":
    import sys

    run(*map(Path, sys.argv[1:]))
