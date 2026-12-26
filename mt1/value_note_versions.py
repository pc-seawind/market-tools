"""单写端先归档旧行，再切换当前行；读端按时点选择整份记录。"""

from .data import atomic_json
from .research_work import read
from .review_time import instant


def store(base, name, previous, current):
    if previous is not None:
        archive = base / "versions" / name
        rows = read(archive) if archive.exists() else []
        # 归档成功、当前行切换前中断时，原版只登记一次。
        if not rows or rows[-1]["at"] != previous["at"]:
            atomic_json(archive, [*rows, previous])
    atomic_json(base / name, current)


def as_of(base, name, at):
    latest = read(base / name)
    if at is None or instant(latest["at"]) <= instant(at):
        return latest
    archive = base / "versions" / name
    if archive.exists():
        cut = instant(at)
        return next((r for r in reversed(read(archive)) if instant(r["at"]) <= cut), None)
    return None
