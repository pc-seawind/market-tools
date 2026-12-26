"""传文本而非 PDF 或 URL。工作端只跑本仓两段 stdlib 解析器，不读研究库。"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shlex
import subprocess
from time import monotonic
import zlib

from . import value_note_statements, value_note_tables, value_note_worker
from .data import atomic_json
from .research_work import read
from .value_note_source import now

# -I 不加载远端工作树。不向子进程提供供应商数据、验收答案、凭据或可写目标。
RUNNER = """
import json, sys, zlib, time, socket
p = json.loads(zlib.decompress(sys.stdin.buffer.read()))
def load(src, name):
    module = {'__name__':name}
    exec(compile(src, name, 'exec'),module)
    return module
main, notes, worker = [load(src, name) for name,src in p['modules']]
for code,text,gap in p['items']:
    start = time.monotonic()
    if gap is None:
        result = worker['parse'](code,text,main['extract'],notes['extract'])
    else:
        result = notes['extract_gap'](text, **gap)
        result['host'] = socket.gethostname()
    print(json.dumps(dict(result,code=code,seconds=time.monotonic()-start),ensure_ascii=False),flush=True)
"""


def command(host, args):
    if host == "local":
        return args
    for hop in [host, "office"] if host in ("5090", "Dual5090") else [host]:
        args = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", hop, shlex.join(args)]
    return args


def run(host, args, data=None, seconds=20):
    return subprocess.run(
        command(host, args), input=data, timeout=seconds, check=True, capture_output=True
    ).stdout


def resources(host):
    check = """import os,socket,sys,shutil,json
mem=int(open('/proc/meminfo').read().split('MemAvailable:')[1].split()[0])
print(json.dumps(dict(host=socket.gethostname(), python=sys.version, available_kib=mem,
                      load=os.getloadavg()[0],cores=os.cpu_count(),
                      eligible=sys.version_info[:2]>=(3,10) and mem>512*1024 and
                      os.getloadavg()[0]<os.cpu_count() and bool(shutil.which('flock')))))"""
    try:
        return json.loads(run(host, ["python3", "-I", "-c", check], seconds=14))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        return dict(eligible=False, error=str(exc), stderr=(exc.stderr or b"").decode()[-500:])


def compute(base, todo, deadline, peers, *, gaps=None):
    if not todo:
        return
    targets = ["local", *peers]
    with ThreadPoolExecutor(len(targets)) as pool:
        info = dict(zip(targets, pool.map(resources, targets)))
        atomic_json(base / "hosts" / (now() + ".json"), info)
        hosts = [h for h in targets if info[h]["eligible"]]
        if not hosts:
            return
        modules = [
            (m.__name__, Path(m.__file__).read_text())
            for m in (value_note_statements, value_note_tables, value_note_worker)
        ]

        def shard(host, items):
            # 独占同机本通道单份 CPU 槽；执行中不会申请或占用 GPU。
            args = ["timeout", "25", "nice", "python3", "-I", "-c", RUNNER]
            area = "sry/data" if host in ("5090", "Dual5090") else "work/data"
            args = ["sh", "-c", f'exec flock -n "$HOME/{area}/.mt1-v25-cpu.lock" ' + shlex.join(args)]
            body = zlib.compress(
                json.dumps(dict(modules=modules, items=items), ensure_ascii=False).encode(), 2
            )
            try:
                response = run(host, args, body, seconds=36)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                atomic_json(
                    base / "compute-errors" / (now() + "-" + host + ".json"),
                    dict(
                        error=str(exc),
                        stderr=(exc.stderr or b"").decode()[-1000:],
                        codes=[item[0] for item in items],
                    ),
                )
                response = exc.stdout or b""
            for line, (code, _, _) in zip(response.splitlines(keepends=True), items):
                if not line.endswith(b"\n"):
                    break  # 中断只收完整行，余项未登记
                data = json.loads(line)
                if data["code"] != code:
                    raise ValueError("解析回执非当前工作项")
                atomic_json(base / "extracted" / (code + ".json"), dict(data, extracted_at=now()))

        step = 12 * len(hosts)
        for i in range(0, len(todo), step):
            if monotonic() + 36 > deadline:
                break
            jobs = []
            for n, host in enumerate(hosts):
                items = []
                for code, doc in todo[i : i + step][n :: len(hosts)]:
                    try:
                        items.append((code, Path(doc["text"]).read_text(), gaps.get(code) if gaps else None))
                    except (OSError, UnicodeError) as exc:
                        atomic_json(
                            base / "compute-errors" / (now() + "-" + code + ".json"),
                            dict(error=str(exc), codes=[code]),
                        )
                if items:
                    jobs.append(pool.submit(shard, host, items))
            for job in jobs:
                job.result()


def collect(base, codes, deadline, peers):
    todo = []
    for c in codes:
        path = base / "ready" / (c + ".json")
        if path.exists() and not (base / "extracted" / (c + ".json")).exists():
            todo.append((c, read(path)))
    compute(base, todo, deadline, peers)
