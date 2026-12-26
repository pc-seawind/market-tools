"""V2.6 独立研究入口。只读原登记；工作端无凭据、无磁盘输入、无发布权。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import inspect
import json
from pathlib import Path
import shlex
import sqlite3
import subprocess
import zlib

from . import value_outlook_model as model
from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_intrinsic import RF, LONG, AAA, ERP, CRP, RATES, SEEN, flow, perpetuity
from .value_note_compute import resources, run
from .value_note_source import now
from .value_note_versions import as_of
from .value_outlook_inputs import eligible, shares, reports, build_item
from .value_shadow import round_robin

VERSION = "mt1.v2.6.0"
HOSTS = ("local", "wsl", "5090", "Dual5090")


def prepare(base, epoch, note_at, at, work, relative):
    cut = instant(at)
    v25 = ROOT / "financial" / epoch / "v25"
    ref = read(v25 / "cohort.json")
    day = ref["price_day"]
    source = Path(ref["source"])
    if day != "2026-12-25" or not instant(ref["frozen_at"]) <= instant(
        note_at
    ) <= cut <= instant(now()):
        raise ValueError("需在价格冻结后、观察时间内选取V2.5整版")
    vintage = as_of(v25, "summary.json", note_at)
    if vintage is None or instant(vintage["at"]) != instant(note_at):
        raise ValueError("无该时点V2.5登记")
    frozen = read(source / "value_v2_shadow.json")
    cohort = []
    inputs = {}
    member = {x["code"]: x for x in ref["companies"]}
    registry = {c: i for i, c in enumerate(frozen["members"], 1)}
    for rank, c in enumerate(round_robin(frozen["routes"]), 1):
        entry = member[c]
        row = as_of(v25, "companies/" + c + ".json", vintage["at"])
        reason = frozen["findings"][c]
        if eligible(row):
            inputs[c] = row
        cohort.append(
            dict(
                rank=rank,
                registered_rank=registry[c],
                code=c,
                name=entry["name"],
                industry=entry["industry"],
                group=entry["group"],
                routes=reason["routes"],
                risk=reason["risk"],
                status=row["status"],
                included=c in inputs,
                conditional_only=bool(row.get("conditional_history")),
            )
        )
    profiles = read(work / "profiles.json")
    if inputs.keys() != profiles.keys():
        raise ValueError(
            f"经营分部登记与本版新增双齐不符：{inputs.keys() ^ profiles.keys()}"
        )
    capital = shares(read(v25.parent / "catalog.json"), day, cut, inputs)
    relative_rows = read(relative)
    evidence = read(source / "evidence.json")
    rates = dict(rf=RF, long=LONG, aaa=AAA, erp=ERP, crp=CRP)
    macro = dict(
        rates=rates, links=RATES, seen={k: SEEN[k] for k in ("rates.html", "erp.html")}
    )
    if any(instant(t) > cut for t in macro["seen"].values()):
        raise ValueError("宏观原件晚于观察截点")
    clocks = {}
    with closing(
        sqlite3.connect(f"file:{ROOT}/evidence/forecasts.db?mode=ro", uri=True)
    ) as db:
        for code, note in inputs.items():
            path = base / "inputs" / (code + ".json")
            if path.exists():
                continue
            original = evidence[code]
            profile = profiles[code]
            if "index" in profile:
                idx = read(work / "q3" / profile["index"])
                profile["index_seen"] = idx["request"]["received_at"]
                if instant(profile["index_seen"]) > cut:
                    raise ValueError("公告索引晚于观察截点")
            item = build_item(
                code,
                original,
                note,
                relative_rows[code],
                work / "q3",
                profile,
                capital[code],
                reports(db, code, day, cut),
                cut,
                rates,
            )
            for name in item["raw_sources"]:
                if name not in clocks:
                    raw = read(Path(name))
                    clocks[name] = (
                        raw["checked_at"] if "checked_at" in raw else raw["fetched_at"]
                    )
            item["source_clocks"] = {p: clocks[p] for p in item["raw_sources"]}
            item["seller_at_freeze"] = reports(
                db,
                code,
                day,
                min(instant(original["frozen_at"]), instant(ref["frozen_at"])),
            )
            atomic_json(path, item)
    logs = (work / "q3/requests.jsonl").read_text().splitlines()
    requests = [r for r in map(json.loads, logs) if instant(r["at"]) <= cut]
    atomic_json(base / "requests.json", requests)
    atomic_json(base / "cohort.json", cohort)
    record = dict(
        version=VERSION,
        epoch=epoch,
        source=str(source),
        day=day,
        frozen_at=ref["frozen_at"],
        note_at=note_at,
        evidence_at=at,
        registered_at=now(),
        work=str(work),
        macro=macro,
        relative=str(relative),
        codes=list(inputs),
        total=len(cohort),
        requests=len(requests),
        failures=[r for r in requests if "error" in r],
        conditional_excluded=sum(r["conditional_only"] for r in cohort),
    )
    atomic_json(base / "manifest.json", record)
    return record


RUNNER = """
import sys,json,socket,zlib,time
from datetime import datetime,timezone
p=json.loads(zlib.decompress(sys.stdin.buffer.read()))
exec(compile(p['model'],'value_outlook_model','exec'))
for x in p['items']:
    started=time.monotonic()
    try:
        output=calculate(x,flow,perpetuity)
    except (ArithmeticError,ValueError,KeyError) as exc:
        output=dict(code=x['code'],error=repr(exc))
    output.update(host=socket.gethostname(),computed_at=datetime.now(timezone.utc).isoformat(),
                  seconds=time.monotonic()-started)
    print(json.dumps(output,ensure_ascii=False,allow_nan=False),flush=True)
"""


def probe(host):
    result = resources(host)
    if result["eligible"]:
        try:
            result["leases"] = run(
                host,
                [
                    "sh",
                    "-c",
                    "lslocks -n -o PID,PATH | grep -E 'lease|cpu|market-tools' | head -20",
                ],
                seconds=15,
            ).decode()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            result.update(eligible=False, error=str(exc))
    return result


def shard(base, host, codes, src):
    area = "sry/data" if "5090" in host else "work/data"
    # 与 V2.5 共用 CPU 锁，租约冲突不抢占；只传计算所需字段。
    cmd = f'exec flock -n "$HOME/{area}/.mt1-v25-cpu.lock" ' + shlex.join(
        ["timeout", "25", "nice", "python3", "-I", "-c", RUNNER]
    )
    jobs = [read(base / "inputs" / (c + ".json"))["facts"] for c in codes]
    data = zlib.compress(
        json.dumps(dict(model=src, items=jobs), allow_nan=False).encode()
    )
    try:
        response = run(host, ["sh", "-c", cmd], data, seconds=38)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        atomic_json(
            base / "errors" / (now() + "-" + host + ".json"),
            dict(
                codes=codes, error=str(exc), stderr=(exc.stderr or b"").decode()[-1500:]
            ),
        )
        response = exc.stdout or b""
    for line, c, job in zip(response.splitlines(keepends=True), codes, jobs):
        if not line.endswith(b"\n"):
            break
        result = json.loads(line)
        if result["code"] != c:
            raise ValueError("分片返回非当前公司")
        if "error" in result:
            atomic_json(base / "errors" / (now() + "-" + c + ".json"), result)
        else:
            atomic_json(
                base / "results" / (c + ".json"),
                dict(
                    result, version=job.get("model_version", VERSION), received_at=now()
                ),
            )


def pending(base, codes):
    return [c for c in codes if not (base / "results" / (c + ".json")).exists()]


def compute(base, codes, *, extension=None, layers=()):
    todo = pending(base, codes)
    if not todo:
        return
    with ThreadPoolExecutor(len(HOSTS)) as pool:
        probes = dict(zip(HOSTS, pool.map(probe, HOSTS)))
        atomic_json(base / "hosts" / (now() + ".json"), probes)
        hosts = [h for h in HOSTS if probes[h]["eligible"]]
        # V2.3 的两条纯函数原样随分片发送；不加载远端 checkout 或供应商模块。
        src = "\n".join(map(inspect.getsource, (model, flow, perpetuity)))
        if extension is not None:
            src += "\n" + inspect.getsource(extension)
        for layer in layers:
            src += "\n" + inspect.getsource(layer)
        jobs = [
            pool.submit(shard, base, h, todo[i :: len(hosts)], src)
            for i, h in enumerate(hosts)
            if i < len(todo)
        ]
        for j in jobs:
            j.result()
    if left := pending(base, codes):
        raise RuntimeError(f"未完成：{left}；见 hosts/、errors/，原命令续接")


def batch(dest, epoch, note_at, at, work, relative):
    if dest.resolve().is_relative_to(ROOT):
        raise ValueError("不得写入生产数据根")
    with lock(dest, blocking=False):
        # 同一输出目录只代表一个时点请求，避免半途续接混用不同版本的公司。
        path = dest / "manifest.json"
        request = dest / "request.json"
        key = dict(
            epoch=epoch,
            note_at=note_at,
            evidence_at=at,
            work=str(work.resolve()),
            relative=str(relative.resolve()),
        )
        receipt = dest / "published.json"
        state = next((f for f in (receipt, path, request) if f.exists()), None)
        if state is None:
            atomic_json(request, key)
        else:
            record = read(state)
            if any(record[k] != v for k, v in key.items()):
                raise ValueError("不同研究请求须独立目录，不能跨截点续算")
            if state == receipt:
                record.pop("items")
                return dict(record, reused=True)
        if state != path:
            record = prepare(
                dest, epoch, note_at, at, work.resolve(), relative.resolve()
            )
        compute(dest, record["codes"])
        from .value_outlook_report import publish

        return publish(dest, record)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--relative", type=Path, required=True)
    for key in ("epoch", "note-at", "at"):
        p.add_argument("--" + key, required=True)
    print(json.dumps(batch(**vars(p.parse_args())), ensure_ascii=False))
