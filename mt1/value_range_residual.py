"""原底稿补充勾稽：不改第一次读表记录，不把未拆增量升为报表实绩。"""

from pathlib import Path
from . import value_recheck_tables, value_range_tables, value_range_roll
from .data import atomic_json
from .research_work import read
from .value_note_source import now
from .value_outlook import compute
from .value_range_evidence import VERSION, reconcile


def lines(page, start, end):
    return [[(page, i)] for i in range(start, end + 1)]


CONTINUATIONS = {
    "000034.SZ": lines(152, 9, 10),
    "688766.SH": lines(143, 39, 43),
    "000650.SZ": lines(127, 11, 17),
    "301658.SZ": lines(112, 48, 53),
    "603210.SH": lines(135, 50, 51) + [[(136, 4), (136, 5), (136, 6)], [(136, 7)]],
}


def resolve(dest, m):
    folder = dest / "residual"
    rows = {}
    for c in m["codes"]:
        n = read(dest / "notes" / (c + ".json"))
        if n["protected"] or ("rou_net" not in n["gaps"] and c not in CONTINUATIONS):
            continue
        rows[c] = n
        target = folder / "inputs" / (c + ".json")
        if target.exists():
            continue
        cells = n["cells"]
        page = next(
            (
                cells[k]["page"]
                for k in ("rou_accrued", "rou_additions", "rou_reductions")
                if k in cells
            ),
            None,
        )
        pages = Path(n["document"]["text"]).read_text().split("\f")
        loc = CONTINUATIONS.get(c, [])
        atomic_json(
            target,
            dict(
                facts=dict(
                    code=c,
                    model_version=VERSION,
                    locations=loc,
                    lease={p: pages[p - 1] for p in range(page - 1, page + 2)}
                    if page and "rou_net" in n["gaps"]
                    else {},
                    pages={p: pages[p - 1] for row in loc for p, _ in row},
                    total=[
                        cells[k + "acct_payable"]["value"] for k in ("", "opening.")
                    ],
                )
            ),
        )
    compute(
        folder,
        list(rows),
        layers=(value_recheck_tables, value_range_tables, value_range_roll),
    )
    for c, n in rows.items():
        target = dest / "supplement" / (c + ".json")
        if target.exists():
            continue
        result = read(folder / "results" / target.name)
        proof = dict(n["proof"], **result)
        if "breakdown" in result:
            proof.pop("gap")
        paper = read(Path(n["source"]))
        inc = result.get("roll", {}).get("increase")
        r = reconcile(
            paper, proof, lease_choices=sorted({0, inc}) if inc is not None else None
        )
        if inc is not None:
            r["resolved"].append(result["roll"]["basis"])
        if c in CONTINUATIONS:
            r["resolved"].append(result["exclusion"])
        atomic_json(target, dict(n, proof=proof, **r, updated_at=now()))


def note(dest, c):
    path = dest / "supplement" / (c + ".json")
    return read(path if path.exists() else dest / "notes" / path.name)
