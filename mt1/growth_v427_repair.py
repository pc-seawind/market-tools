"""R2 单次历史勘误；只读 R1 固定版与原始日志，不在续读或运行路径扫描。"""

from collections import defaultdict
import csv
import io
import json
import subprocess

from .data import atomic_json
from .growth_v425_dispatch import dispatch
from .growth_v425_sources import lock
from .growth_v427_batch import apply_batch
from .growth_v427_clock import qi
from .growth_v427_dynamic import KEYS, summary, totals
from .growth_v427_readout import get, detail
from .growth_v427_report import dynamic, index
from .growth_v427_sources import ROOT, read, save

R1 = "b92d557c2414d7705579e6b1b1033da2c5db27e8"
STAGE = "r2-batch"


def original(name):
    raw = subprocess.check_output(
        ["git", "show", f"{R1}:docs/growth-v427/{name}.csv"], timeout=30
    )
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def split(paths, visible):
    # R1 的实际额、来源及原期可见钟不变，只丢弃错位的预期和传递结果。
    tasks = defaultdict(dict)
    errors = []
    remain = {(r["id"], r["day"]) for r in original("剩余逐版")}
    for k, rows in index(
        (r for r in paths if r["method"] == "动态"), lambda r: r["id"]
    ).items():
        meta = visible[k]
        base = int(meta["cut"][:4]) * 4
        known = set(range(qi(meta["origin"]) - base + 1))
        before = json.loads(rows[0]["path"])
        job = None
        for r in rows[1:]:
            obs = json.loads(r["surprise"])
            for u in obs:
                j = qi(u["q"]) - base
                if u["pred"] != before[j]:
                    errors.append(
                        dict(
                            id=k,
                            day=r["day"],
                            role=meta["role"],
                            q=u["q"],
                            old=u["pred"],
                            prior=before[j],
                            obs=u["obs"],
                            in_remaining=int((k, r["day"]) in remain),
                        )
                    )
                    if job is None:
                        job = dict(path=before, known=sorted(known), days={})
                        tasks[meta["code"]][k] = job
            if job is not None:
                job["days"][r["day"]] = [
                    (qi(u["q"]) - base, u["q"], u["obs"], u["refs"]) for u in obs
                ]
            known.update(qi(u["q"]) - base for u in obs)
            before = json.loads(r["path"])
    save("R2原错位", errors)
    return [(c, dict(windows=w)) for c, w in sorted(tasks.items())]


def calculate(item):
    fixed = {}
    for k, w in item["windows"].items():
        path = w["path"]
        fixed[k] = {}
        for day, rows in sorted(w["days"].items()):
            actual = {j: v for j, q, v, ref in rows}
            source = {j: (q, ref) for j, q, v, ref in rows}
            diff = []
            for j, revision, before, value, delta in apply_batch(
                path, w["known"], actual
            ):
                q, ref = source[j]
                diff.append(
                    dict(
                        q=q,
                        revision=revision,
                        pred=before,
                        obs=value,
                        innovation=delta,
                        refs=ref,
                    )
                )
            fixed[k][day] = dict(path=path.copy(), surprise=diff)
    return dict(code=item["code"], fixed=fixed)


def publish(paths, results):
    corrections = {}
    for result in results.values():
        for k, days in result["fixed"].items():
            for day, r in days.items():
                compact = {
                    key: json.dumps(v, separators=(",", ":")) for key, v in r.items()
                }
                corrections[k, day] = dict(compact, **summary(r["path"]))
    for r in paths:
        key = r["id"], r["day"]
        if r["method"] != "动态" or key not in corrections:
            continue
        patch = corrections[key]
        for col in ("bridge", "sales", "profit", "cash3", "g3", "decision"):
            r[col] = ""
        r.update(patch)
        if r["actual_s"]:
            path = json.loads(r["path"])
            for col, v in zip(KEYS, totals(path[-int(r["remain"]) :])):
                r["remain_" + col] = v

    # 冻结原日志；只接续受影响的固定动态分支，滚动、游标、实绩和其余对照原样留存。
    for c in sorted(
        {r["code"] for r in get("区间") if not r["reason"] and r["role"] != "训练"}
    ):
        src = ROOT / "journals" / (c + ".json")
        journal = read(src)
        if src.stem in results:
            for r in journal["versions"]:
                key = r["id"], r["day"]
                if r["method"] == "动态" and key in corrections:
                    for col in ("bridge", "sales", "profit", "cash3", "g3", "decision"):
                        r.pop(col, None)
                    r.update(corrections[key])
            for book in journal["books"]:
                k = src.stem + ":" + book["start"]
                if k in results[src.stem]["fixed"]:
                    days = results[src.stem]["fixed"][k]
                    book["动态"] = days[max(days)]["path"]
        atomic_json(ROOT / "journals-r2" / src.name, journal)
    save("动态", paths)


def receipts(results):
    folder = ROOT / STAGE
    save(
        "R2分片",
        [
            dict(
                code=c,
                **{k: v for k, v in d.items() if k not in ("code", "fixed")},
                points=len(d["fixed"]),
                versions=sum(map(len, d["fixed"].values())),
            )
            for c, d in results.items()
        ],
    )
    save("R2执行", [read(p) for p in sorted((folder / "runs").glob("*.json"))])
    save(
        "R2设备",
        [
            dict(
                at=p.stem,
                device=label,
                **{k: v for k, v in d.items() if k != "leases"},
                locks=len(d.get("leases", "").splitlines()),
            )
            for p in sorted((folder / "hosts").glob("*.json"))
            for label, d in read(p).items()
        ],
    )


def main():
    paths = original("动态")
    x = {r["id"]: r for r in get("可见")}
    y = {r["id"]: r for r in get("实绩年")}
    tasks = split(paths, x)
    results = dispatch(
        ROOT, STAGE, calculate, tasks, layers=(apply_batch,), version="427.batch.r2"
    )
    receipts(results)
    publish(paths, results)
    dynamic(x, y, get("动态"))
    detail()


if __name__ == "__main__":
    with lock(ROOT / "journals", blocking=False):
        main()
