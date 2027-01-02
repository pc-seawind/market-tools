"""CPU统计拟合与预测必须由 Resource Manager 运行。一次性任务号，不改变原截止。"""

import json
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import site
import socket
import subprocess
import sys


def schedule(stage, task):
    from mt1.data import atomic_json
    from mt1.growth_v427_sources import ROOT, read

    runtime = Path.home() / ".local/bin/resource-manager"
    spec = ROOT / "rm" / (task + ".json")
    if spec.exists():
        request = read(spec)
        if request["args"] != [stage]:
            raise ValueError("任务号已占用")
    else:
        binding = dict(
            host=socket.gethostname(),
            placement="local",
            code=str(Path.cwd()),
            python=sys.executable,
            resource_runtime=str(runtime.resolve()),
            cpu_cores=1,
            memory_mib=3072,
            memory_max="3G",
            cpu_quota="100%",
            leases=[str(ROOT.parents[1] / ".mt1-v25-cpu.lock")],
        )
        request = dict(
            project="market-tools",
            task=task,
            priority="background",
            deadline=(datetime.now(timezone.utc) + timedelta(seconds=600)).isoformat(),
            script="mt1/growth_v427_run.py",
            args=[stage],
            asset_paths=[str(ROOT)],
            candidates=[dict(candidate_id="cpu", binding=binding)],
        )
        atomic_json(spec, request)
    p = subprocess.run(
        [runtime, "run"],
        input=json.dumps(request),
        text=True,
        capture_output=True,
        timeout=660,
    )
    print(p.stderr[-1800:], p.stdout, flush=True)
    p.check_returncode()
    receipt = json.loads(p.stdout)
    if receipt.get("reused"):
        atomic_json(ROOT / "runs" / (task + "-reuse.json"), receipt)
    else:
        atomic_json(spec.with_suffix(".receipt.json"), receipt)
    if receipt.get("result", {}).get("returncode") != 0:
        raise SystemExit(1)


def execute(action):
    import fcntl
    import runpy

    # 由受管工作目录启动，统计包安装在当前用户site中。
    sys.path[0] = site.getusersitepackages()
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo))
    os.chdir(repo)
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = "1"
    from mt1.growth_v427_sources import ROOT

    with (ROOT.parents[1] / ".mt1-v25-cpu.lock").open("a") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == "test":
            sys.argv = [
                "unittest",
                "discover",
                "-s",
                "tests",
                "-p",
                "test_growth_v42*.py",
            ]
            runpy.run_module("unittest", run_name="__main__")
        else:
            import sklearn
            import numpy
            import scipy

            print(
                socket.gethostname(),
                sys.version,
                sklearn.__version__,
                numpy.__version__,
                scipy.__version__,
                flush=True,
            )
            if action == "consumer":
                from mt1.growth_v427_industry import fill_consumer

                return fill_consumer()
            if action == "industry":
                from mt1.growth_v427_industry import main

                return main()
            if action == "fit":
                from mt1.growth_v427_fit import main

                main()
            elif action == "verify":
                from mt1.growth_v427_verify import main

                main()
            elif action != "env":
                raise ValueError(action)


if __name__ == "__main__":
    if __package__:
        schedule(*sys.argv[1:])
    elif os.environ["OWNED_COMPUTE_PROJECT"] == "market-tools":
        execute(sys.argv[1])
