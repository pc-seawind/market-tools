"""用既有 Resource Manager 和 CPU 租约跑合并回归或协调统计。"""

import os
import sys
import subprocess
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path


def run(stage, name):
    from .growth_v430_sources import ROOT, read, save
    from .data import atomic_json
    from .growth_v429_sources import ROOT as OLD

    path = ROOT / "rm" / (name + ".json")
    if not path.exists():
        request = read(OLD / "rm/v429-test-04.json")
        request.update(
            task=name,
            script="mt1/growth_v430_run.py",
            args=[stage],
            asset_paths=[str(ROOT)],
            deadline=(datetime.now(timezone.utc) + timedelta(seconds=600)).isoformat(),
        )
        atomic_json(path, request)
    req = read(path)
    if req["args"] != [stage]:
        raise ValueError("旧任务号")
    r = subprocess.run(
        [Path.home() / ".local/bin/resource-manager", "run"],
        input=json.dumps(req),
        text=True,
        capture_output=True,
        timeout=660,
    )
    print(
        r.stderr
        if r.returncode
        else "\n".join(
            x
            for x in r.stderr.splitlines()
            if "Ran " in x or "FAILED" in x or x == "OK"
        ),
        r.stdout[-850:],
        flush=True,
    )
    r.check_returncode()
    result = json.loads(r.stdout)
    if not result.get("reused"):
        atomic_json(path.with_suffix(".receipt.json"), result)
    receipts = []
    for p in sorted(path.parent.glob("*.receipt.json")):
        x = read(p)
        receipts.append(
            dict(
                task=p.name.split(".")[0],
                request=x["request_id"],
                state=x["state"],
                **{
                    k: x["result"][k]
                    for k in ("host", "unit", "returncode", "cleanup_pending")
                },
            )
        )
    save("资源", receipts)
    if result["result"]["returncode"]:
        raise SystemExit(1)


def execute(stage):
    import fcntl
    import runpy
    import site
    import unittest

    root = Path(__file__).resolve().parents[1]
    sys.path[:1] = [str(root), site.getusersitepackages()]
    os.chdir(root)
    from mt1.growth_v430_sources import ROOT

    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = "1"
    with (ROOT.parents[1] / ".mt1-v25-cpu.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if stage == "test":
            suite = unittest.TestSuite(
                unittest.defaultTestLoader.discover("tests", pattern)
                for pattern in ("test_growth_v42*.py", "test_growth_v430.py")
            )
            if not unittest.TextTestRunner().run(suite).wasSuccessful():
                raise SystemExit(1)
        elif stage == "report":
            runpy.run_module("mt1.growth_v430_report", run_name="__main__")
        else:
            raise ValueError(stage)


if __name__ == "__main__":
    if __package__:
        run(*sys.argv[1:])
    elif os.environ["OWNED_COMPUTE_PROJECT"] == "market-tools":
        execute(sys.argv[1])
