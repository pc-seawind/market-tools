"""425 单批传输实测超时：按小包限时、压缩逐项回传。复用原准入与排他 CPU 租约。"""

import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import inspect
import json
import shlex
import subprocess
import zlib

from .growth_v425_sources import read, lock, now, atomic_json
from .value_outlook import HOSTS, probe, run, pending

RUN = """
import base64, json, socket, sys, time, zlib
from datetime import datetime,timezone
src,items=json.loads(zlib.decompress(sys.stdin.buffer.read()))
exec(compile(src,"v425_worker","exec"))
for x in items:
    start=time.monotonic()
    result=calculate(x)
    result.update(host=socket.gethostname(),computed_at=datetime.now(timezone.utc).isoformat(),seconds=time.monotonic()-start)
    print(base64.b64encode(zlib.compress(json.dumps(result,allow_nan=False).encode())).decode(),flush=True)
"""


def send(folder, host, keys, src, version):
    area = "sry/data" if "5090" in host else "work/data"
    cmd = f'exec flock -n "$HOME/{area}/.mt1-v25-cpu.lock" ' + shlex.join(
        ["timeout", "90", "nice", "python3", "-I", "-c", RUN]
    )
    for i in range(0, len(keys), 10):
        part = keys[i : i + 10]
        items = [read(folder / "inputs" / (c + ".json"))["facts"] for c in part]
        body = zlib.compress(json.dumps([src, items], allow_nan=False).encode())
        failed = False
        try:
            response = run(host, ["sh", "-c", cmd], body, seconds=105)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            failed = True
            response = exc.stdout or b""
            atomic_json(
                folder / "errors" / (now() + "-" + host + ".json"),
                dict(
                    codes=part,
                    unsent=keys[i + 10 :],
                    error=type(exc).__name__,
                    rc=getattr(exc, "returncode", None),
                    stderr=(exc.stderr or b"").decode()[-600:],
                ),
            )
        for c, row in zip(part, response.splitlines(keepends=True)):
            if not row.endswith(b"\n"):
                break
            d = json.loads(zlib.decompress(base64.b64decode(row)))
            if d["code"] != c:
                raise ValueError("回执公司错位")
            atomic_json(
                folder / "results" / (c + ".json"),
                dict(d, version=version, received_at=now()),
            )
        print(host, part[0], len(part), len(body), len(response), failed, flush=True)
        if failed:
            break


def dispatch(root, stage, worker, jobs, *, layers=(), version):
    folder = root / stage
    with lock(folder, blocking=False):
        started = now()
        keys = []
        for c, facts in jobs:
            keys.append(c)
            p = folder / "inputs" / (c + ".json")
            if not p.exists():
                atomic_json(
                    p, dict(at=now(), facts=dict(facts, code=c, model_version=version))
                )
        todo = pending(folder, keys)
        if todo:
            src = "\n".join(inspect.getsource(layer) for layer in (worker, *layers))
            with ThreadPoolExecutor(len(HOSTS)) as pool:
                probes = dict(zip(HOSTS, pool.map(probe, HOSTS)))
                atomic_json(folder / "hosts" / (now() + ".json"), probes)
                hosts = [h for h in HOSTS if probes[h]["eligible"]]
                tasks = [
                    pool.submit(send, folder, h, todo[i :: len(hosts)], src, version)
                    for i, h in enumerate(hosts)
                    if i < len(todo)
                ]
                for task in tasks:
                    task.result()
        left = pending(folder, keys)
        done = {
            c: read(folder / "results" / (c + ".json")) for c in keys if c not in left
        }
        counts = Counter(x["host"] for x in done.values())
        atomic_json(
            folder / "runs" / (started + ".json"),
            dict(
                started=started,
                finished=now(),
                results=counts,
                new=len(todo) - len(left),
                left=left,
            ),
        )
        print(stage, counts, flush=True)
        if left:
            raise RuntimeError(f"未完成{len(left)}项，见分片回执")
        return done
