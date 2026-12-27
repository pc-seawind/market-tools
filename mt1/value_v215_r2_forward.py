"""R2 只创建独立读本及显式续读；原观察、原队列和原发布目录只读。"""

from collections import Counter, defaultdict
from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_daily import ROOT
from .value_note_source import now
from .value_v213 import table
from .value_v213_forward import snapshot, attach
from .value_v215_forward import disclosure_tail
from .value_v215_r2_credit import VERSION
from .value_v215_r2_annex import AP, sample_summary


def quarter_summary(q, union, local):
    prior = {r["code"] for r in union if r["prior"] == "合并表"}
    focus = {r["code"] for r in union if r["prior"] == "本轮未增季报"}
    added = {r["code"] for r in union if r["now"] in ("全文", "扫描双列")}
    return dict(
        q,
        before=len(prior),
        focus_count=len(focus),
        added=len(added),
        reused=len(added & local),
        fetched=len(added - local),
        after=len(prior | added),
        distinct=len(prior | focus),
        delayed=len(focus - added),
    )


def project(root, parent):
    f = root / "annex"
    src = parent / "forward/final/published.json"
    view = read(src)
    msg = f"{VERSION} 12/25价独立研究｜季报原37，本次75取得74（复用7、新取67），合并111/112，延期1。行情134行，136槽：116完整、10同日有缺、10上市不足。仅补周频信用90点及证据，分层与队列不变。"
    view.update(version=VERSION, model_version=VERSION, text=msg)
    summary = view["summary"]
    axes = table(f / "axes.csv")
    weekly = table(f / "weekly.csv")
    summary["capital"].update(
        sample_summary(table(parent / "annex/windows.csv"), axes),
        weekly_credit=Counter(r["result"] for r in weekly if r["stress"] == "基档"),
        weekly_stresses=Counter(r["result"] for r in weekly),
    )
    intake = Path(read(root / "actions-plan.json")["archives"][0]).parents[1]
    summary["quarter"] = quarter_summary(
        summary["quarter"],
        table(parent / "annex/union.csv"),
        set(read(intake / "intake.json")["local_q3"]),
    )
    runs = [
        read(path)
        for phase in ("source", "audit")
        for path in (root / phase / "runs").glob("*.json")
    ]
    tasks = {
        stage: Counter(
            read(p)["host"] for p in (root / stage / "results").glob("*.json")
        )
        for stage in ("credit", "notes")
    }
    summary.update(
        parent=str(src),
        parent_at=view["published_at"],
        version=VERSION,
        reviewed_at=now(),
        revision=dict(
            tasks=tasks,
            runs=sorted(runs, key=lambda r: r["start"]),
            requests=sum(r["requests"] for r in runs),
            directory=str(f),
        ),
    )
    for name in ("recheck", "capital", "condition"):
        view[name].update(version=VERSION, text=msg)
    for section in (view, view["recheck"], view["capital"], view["condition"]):
        for obj in section["items"].values():
            obj.update(
                version=VERSION, text=VERSION + " " + obj["text"].split(" ", 1)[1]
            )
    grouped = defaultdict(list)
    actions = defaultdict(list)
    for row in weekly:
        grouped[row["code"]].append(row)
    for row in table(f / "actions.csv"):
        actions[row["code"]].append(row)
    for r in table(f / "quarter-final.csv"):
        c = r["code"]
        obj = view["recheck"]["items"][c]
        ev = obj["review"]["evidence_v215"]
        if c in AP:
            obj["text"] = obj["text"].replace(
                ev["gap"] + "；下查" + ev["next"], "AP两期已分；" + r["remaining"]
            )
        for k in (
            "actions",
            "index_count",
            "versions",
            "notices",
            "checked",
            "gap",
            "next",
            "unpriced",
        ):
            ev[k] = r[k]
        if c == "300514.SZ":
            for k in ("debt_with_long", "cash_after_claims"):
                ev.pop(k + "_open", None)
            obj["text"] += (
                "；扣债及少数后现金"
                + ev["cash_after_claims"]
                + "元，EBIT与长期股权投资仍缺。"
            )
            obj["review"]["cross_page"] = read(
                parent / "supplement/reconciliation.json"
            )
        obj["review"]["actions_r2"] = actions[c]
        for k in (
            "buyback_ids",
            "buyback_count",
            "cash_leg",
            "after_paid_only",
            "inventory",
            "asof_paid",
            "basis",
            "verified",
            "remaining",
            "bodies",
            "pending_docs",
            "payment_scope",
        ):
            if r[k]:
                ev[k] = r[k]
        obj["text"] += (
            f"；行动索引{r['actions']}条、已定位正文{r['bodies']}条，未取不推定无事。"
        )
        if r["buyback_count"]:
            obj["text"] += "其中回购" + r["buyback_count"] + "条。"
        if r["verified"]:
            obj["text"] += r["verified"] + "。"
        if r["share_face_diff"] and float(r["share_face_diff"]):
            obj["text"] += r["basis"] + "。"
        if r["cash_leg"]:
            obj["text"] += (
                f"9月底扣债少数后仅计该实付一次为{r['after_paid_only']}元，非期末余现。"
            )
    for r in table(f / "capital-22.csv"):
        c = r["code"]
        obj = view["capital"]["items"][c]
        obj["issuer_review"] = dict(
            row=r, actions=actions[c], source=str(f / "evidence.json.gz")
        )
        obj["text"] += "；" + r["remaining"] + "。" + r["alternate_review"]
        if c in grouped:
            obj["weekly_credit"] = dict(source=str(f / "weekly.csv"), rows=grouped[c])
            bases = [v for v in grouped[c] if v["stress"] == "基档"]
            obj["text"] += (
                "周频补算（元/股）："
                + "；".join(
                    f"{v['key']} {v['period']} {v['sample']} {v['scenario'][3:]} "
                    + (f"{float(v['value']):.4f}" if v["value"] else v["result"])
                    for v in bases
                )
                + "。"
            )
    item = view["capital"]["items"]["000419.SZ"]
    item["audit_2025"] = read(f / "audit.json")
    item["text"] += (
        "；1225117554 扫描原件p49–50、53–54与年报核对相符，递延税负不重扣，非退出回款。"
    )
    return view


def publish(root, parent=None, append=(), clearances=()):
    folder = root / "forward"
    if root.resolve().is_relative_to(ROOT):
        raise ValueError("须用独立研究目录")
    with lock(folder, blocking=False):
        first = root / "published.json"
        src = parent / "forward/final/published.json" if parent else first
        target = first if parent else folder / "reader/published.json"
        if parent and target.exists():
            raise FileExistsError(target)
        view = project(root, parent) if parent else read(src)
        if view["version"] != VERSION:
            raise ValueError("仅续接本版")
        view.update(reader=True, parent=str(src), parent_at=view["published_at"])
        tail = disclosure_tail(view)
        progress = snapshot(view, folder, append, clearances=clearances)
        s = progress["summary"]
        s.update(
            version=VERSION,
            disclosures=tail,
            metrics_n=sum(m["n"] for m in s["metrics"]),
            mape_n=sum(m["mape_n"] for m in s["metrics"]),
            vintage=Counter(
                e["vintage"] for r in progress["items"].values() for e in r["errors"]
            ),
        )
        attach(view, progress)
        obs = view["observation"]
        obs["version"] = VERSION
        for item in obs["items"].values():
            item.update(
                version=VERSION, text=item["text"].replace("mt1.v2.13.0", VERSION, 1)
            )
        view["recheck"]["text"] = view["recheck"]["text"].replace(
            "mt1.v2.13.0", VERSION
        )
        stamp = view["published_at"]
        s["published_at"] = stamp
        view["summary"].update(published_at=stamp, observation=s)
        atomic_json(folder / "history" / (stamp + ".json"), progress)
        atomic_json(folder / "progress.json", progress)
        if parent:
            atomic_json(root / "annex/summary.json", view["summary"])
        atomic_json(target, view)
        return stamp


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--parent", type=Path)
    p.add_argument("--append", type=Path)
    p.add_argument("--clearances", type=Path)
    a = p.parse_args()
    print(
        publish(
            a.root,
            a.parent,
            read(a.append) if a.append else (),
            read(a.clearances) if a.clearances else (),
        )
    )
