"""R2 原件：复用原目录，逐个按已登记公告版本取件。"""

from pathlib import Path
from .data import atomic_json
from .research_work import read
from .value_v214_source import collect

# 首先处理两端不一致及现金实施；不以预案补足差额。
IDS = """1225665486 1225730505 1225708884 1225739971 1225619408
1225720966 1225619978 1225613629 1225611982 1225686537 1225609060
1225688638 1225720814 1225739197 1225703632 1225611017 1225680059
1225648802 1225603448 1225599677 1225614045 1225696032""".split()


def plan(intake, ids):
    q = intake / "q3"
    targets = {}
    for index in q.glob("*-2026-10-01~2026-12-25.json"):
        for k in read(index).keys() & set(ids):
            targets[k] = dict(
                code=index.name[:9],
                range="归档",
                archive=str(index),
                documents=[k],
                select=".",
            )
    return dict(
        archives=[str(q / "pdf"), *read(intake / "plan-q3.json")["archives"]],
        jobs=[targets[k] for k in ids],
    )


def run(root, intake, monthly=False):
    path = root / ("monthly-plan.json" if monthly else "actions-plan.json")
    if not path.exists():
        atomic_json(
            path, plan(intake, ["1225657772", "1225708516"] if monthly else IDS)
        )
    return collect(
        Path(read(intake / "intake.json")["gate"]), root / "source", read(path)
    )


if __name__ == "__main__":
    import sys

    print(run(*map(Path, sys.argv[1:3]), monthly=sys.argv[3:] == ["--monthly"]))
