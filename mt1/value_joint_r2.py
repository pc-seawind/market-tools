"""V2.8 R2：只发布原版的更正视图，不重排、计算估值或登记观察。"""

import argparse
import json
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_joint_rank import comparable_changes
from .value_joint_report import render
from .value_note_source import now

VERSION = "mt1.v2.8.1"


def correct(dest, parent):
    dest, parent = dest.resolve(), parent.resolve()
    if (
        dest.is_relative_to(ROOT)
        or dest.is_relative_to(parent)
        or parent.is_relative_to(dest)
    ):
        raise ValueError("更正读端须独立于原版和正式数据目录")
    with lock(dest, blocking=False):
        output = dest / "published.json"
        path = dest / "manifest.json"
        if path.exists():
            m = read(path)
            if m["parent"] != str(parent):
                raise ValueError("跨版须另用目录")
            if output.exists():
                return dict(reused=True, published_at=read(output)["published_at"])
        else:
            old = read(parent / "published.json")
            registered = now()
            if instant(old["published_at"]) >= instant(registered):
                raise ValueError("读端登记须晚于原版发布")
            m = dict(
                read(parent / "manifest.json"),
                version=VERSION,
                model_version=old["version"],
                parent=str(parent),
                parent_at=old["published_at"],
                model_registered_at=old["registered_at"],
                registered_at=registered,
                observation=old["observation"],
                original_hosts=old["hosts"],
            )
            atomic_json(path, m)
        atomic_json(dest / "formal.json", read(parent / "formal.json"))
        groups = read(parent / "comparison.json")
        for group in groups.values():
            for side in group["control"].values():
                comparable_changes(side["rows"])
        items, text, split = render(
            dest,
            parent,
            m,
            read(parent / "ranked.json"),
            groups,
            read(parent / "coverage.json"),
            read(parent / "uncovered.json"),
            read(parent / "history.json"),
            {c: read(parent / "results" / (c + ".json")) for c in m["codes"]},
        )
        stamp = now()
        atomic_json(
            output,
            dict(m, items=items, text=text, uncovered_groups=split, published_at=stamp),
        )
        return dict(text=text, published_at=stamp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--parent", type=Path, required=True)
    print(json.dumps(correct(**vars(parser.parse_args())), ensure_ascii=False))
