"""仅补六家三季报前90天及12月末两天目录，不下载PDF。"""

import json
import subprocess
import time
from datetime import date, timedelta

from .data import atomic_json
from .growth_v420 import ROOT, facts, read
from .research_work import lock
from .value_note_source import now


def collect():
    dest = ROOT / "growth-v420/delta"
    with lock(dest, blocking=False):
        for c in facts:
            if c.endswith("HK"):
                continue
            template = read(ROOT / f"growth-v43/evidence/{c}-2026.json")["url"]
            since = template.split("beginTime=")[1][:10]
            start = date.fromisoformat(since)
            for tag, a, b in [
                ("late", "2026-12-29", "2026-12-30"),
                (
                    "prior",
                    str(start - timedelta(days=90)),
                    str(start - timedelta(days=1)),
                ),
            ]:
                path = dest / f"{c}-{tag}.json"
                if path.exists():
                    continue
                url = template.replace(since, a).replace("2026-12-28", b)
                time.sleep(5.1)
                p = subprocess.run(
                    [
                        "curl",
                        "-fsS",
                        "--max-time",
                        "10",
                        "--max-filesize",
                        "1500000",
                        url,
                    ],
                    capture_output=True,
                )
                entry = dict(
                    url=url, seen=now(), rc=p.returncode, stderr=p.stderr.decode()
                )
                if not p.returncode:
                    try:
                        entry["payload"] = json.loads(p.stdout)
                    except json.JSONDecodeError as e:
                        entry["error"] = str(e)
                atomic_json(path, entry)


if __name__ == "__main__":
    collect()
