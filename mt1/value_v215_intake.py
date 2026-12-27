"""原首片完成后同 writer 续接；补查只用本地公告索引和增量区间。"""

from pathlib import Path
from .research_work import read
from .data import atomic_json
from .value_note_source import now, Issue
from .value_v214_source import collect


def follow(intake, root):
    m = read(intake / "intake.json")
    plan = read(intake / "plan-q3.json")
    src = Path(m["prior_r1"]) / "raw"
    early = Path(m["local_q3"]["000529.SZ"]["evidence"]).parent
    jobs = []

    def archive(path, *ids):
        jobs.append(
            dict(
                code=path.name[:9],
                range="归档",
                archive=str(path),
                documents=list(ids),
                select=".",
            )
        )

    archive(src / "000419.SZ-2026-01-01~2026-09-30.json", "1225489507")
    archive(src / "600210.SH-2026-01-01~2026-09-30.json", "1225224737", "1225586599")
    archive(early / "600210.SH-actions.json", "1225628116")
    archive(src / "000737.SZ-2026-10-01~2026-12-25.json", "1225730236")
    jobs.append(
        dict(
            code="601577.SH",
            range="2026-10-01~2026-12-25",
            select="第三季度报告$|通程|长银五八|更正.*季度报告",
        )
    )
    for c in ("000419.SZ", "600210.SH", "601577.SH", "688613.SH"):
        jobs.append(
            dict(
                code=c,
                range="2026-12-26~" + now()[:10],
                select="转让|进展|更正|担保|三季度|处置|分红|质押|财务资助|变更",
            )
        )
    return dict(archives=plan["archives"], jobs=jobs)


def resume(root, intake, *, peers=False):
    gate = Path(read(intake / "intake.json")["gate"])
    dest = intake / "q3"
    runs = sorted((dest / "runs").glob("*.json"))
    if not runs:
        raise RuntimeError("先回收原片并处理错误")
    extra = root / "extra.json"
    if not extra.exists():
        atomic_json(extra, follow(intake, root))
    if peers:
        plan_file = root / "peer-plan.json"
        if not plan_file.exists():
            atomic_json(plan_file, peer_plan(root, intake))
        paths = [plan_file]
    else:
        paths = [intake / "plan-q3.json", extra]
    for path in paths:
        for _ in range(8):
            plan = read(path)
            # 本轮通程审计 PDF 超原 64 MiB，留失败凭据，不提高容量、不重取；年报原件已在母版。
            for j in plan["jobs"]:
                if "1225117554" in j.get("documents", []):
                    j["documents"].remove("1225117554")
                index = Path(
                    j.get("archive", dest / (j["code"] + "-" + j["range"] + ".json"))
                )
                if index.exists():
                    docs = read(index)
                    if any((root / "scans" / (doc + ".json")).exists() for doc in docs):
                        j["documents"] = [
                            doc
                            for doc in j.get("documents", docs)
                            if not (root / "scans" / (doc + ".json")).exists()
                        ]
            try:
                status = collect(gate, dest, plan)
            except Issue as exc:
                if exc.kind != "无文本层":
                    raise
                pdf = Path(str(exc))
                atomic_json(
                    root / "scans" / (pdf.stem + ".json"),
                    dict(
                        doc=pdf.stem,
                        pdf=str(pdf),
                        status=exc.kind,
                        seen=read(pdf.with_suffix(".seen")),
                        checked=now(),
                    ),
                )
                continue
            print(path, status, flush=True)
            if status == "完成":
                break
            last = read(sorted((dest / "runs").glob("*.json"))[-1])
            if last["requests"] < 60 or last["after"]["count"] >= 450:
                return
        else:
            return


def peer_plan(root, intake):
    """不抢75家主片：复用原同业全文，只对有同窗风险、尚无原件的申请补件。"""
    manifest = read(root / "peers/plan.json")
    src = read(intake / "plan-q3.json")
    dirs = [Path(d).parent for d in src["archives"]]
    covered = {r["code"] for r in src["jobs"]} | set(
        read(intake / "intake.json")["local_q3"]
    )
    order = {}
    for c, item in manifest["peers"].items():
        for pos, k in enumerate(item["members"]):
            if k in covered or k in order:
                continue
            path = next(
                d / "risk/results" / (k + ".json")
                for d in [Path(manifest["parent"]), root / "peers"]
                if (d / "risk/results" / (k + ".json")).exists()
            )
            w = read(path)["windows"]["3Y"]
            if w["required"] != w["daily"]["n"] and k not in manifest["order"]:
                continue
            if any(
                (d / (k + ".json")).exists() or (d / (k + "-actions.json")).exists()
                for d in dirs
            ):
                continue
            if list(dirs[-1].glob(k + "-2026-10*.json")):
                continue
            order[k] = -1 if k in manifest["order"] else pos
    return dict(
        archives=src["archives"],
        jobs=[
            dict(code=k, range="2026-10-01~2026-12-25", select=src["jobs"][0]["select"])
            for k in sorted(order, key=order.get)
        ],
    )


if __name__ == "__main__":
    import sys

    resume(*map(Path, sys.argv[1:3]), peers="--peers" in sys.argv)
