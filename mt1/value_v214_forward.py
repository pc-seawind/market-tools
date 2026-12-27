"""初版和续读各用独立发布时钟。原预测不重登记，新增情景不进入原误差分母。"""

from collections import Counter, defaultdict
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_note_source import now
from .value_v213 import table
from .value_v213_forward import attach, snapshot
from .value_v214_notes import VERSION
from .value_v214_projection import project
from .value_v214_r2 import VERSION as R2


def decorate(view, folder, summary):
    version = summary["version"]
    groups = defaultdict(list)
    trials = defaultdict(list)
    for p in table(folder / "patterns.csv"):
        if p["stress"] == "联合":
            groups[p["code"]].append(p)
    for p in table(folder / "windows.csv"):
        if p["layer"] in ("新增条件试算", "迁移"):
            trials[p["code"]].append(p)
    finance = {p["code"]: p for p in table(folder / "finance.csv")}
    cross = defaultdict(list)
    for p in table(folder / "asset-cross.csv") if version != R2 else ():
        if (
            p["window"] == "3Y"
            and p["cost"] == "全窗"
            and p["stress"] == "联合"
            and p["asset"] == "九月账面"
            and p["origin"] == "原格"
        ):
            cross[p["code"]].append(p)
    count = summary["status"]
    msg = (
        f"{version} 12/25冻结价事后研究｜112家补查，独立迁移{count['独立迁移']}家、"
        f"新增条件试算{count['新增条件试算']}家，不并入完整组。原分层、排名和指派不动。"
        "联合顺序3年日/5年日/3年周/5年周，1覆盖、0未盖、负为非正、×无效、缺为缺样本。"
    )
    view.update(text=msg, summary=summary, version=version, model_version=version)
    for name in ("capital", "condition", "recheck"):
        view[name].update(version=version, text=msg)
    for section in (view, view["condition"], view["capital"]):
        for obj in section["items"].values():
            obj.update(version=version, text=f"{version} 沿用｜" + obj["text"])
    for c, obj in view["recheck"]["items"].items():
        review = obj["review"]
        text = f"{version} {review['name']} {review['layer']}｜"
        if c in finance:
            r = finance[c]
            review["evidence_v214"] = r
            label = "双期闭合" if r["ap_closed"] == "True" else "未齐"
            text += (
                f"{r['stage']}；应付性质{label}，{r['quarter']}。"
                + (r["evidence"] or "")
                + (r["condition"] or r["gap"])
            )
        else:
            text += review["reason"]
        obj.update(version=version, text=text + "；下查" + review["next"])
        if c in groups:
            cap = view["capital"]
            if c not in cap["items"]:
                cap["codes"].append(c)
                cap["items"][c] = dict(
                    code=c,
                    version=version,
                    note_at=view["note_at"],
                    source=str(folder / "windows.csv"),
                    text=version + " " + finance[c]["stage"],
                )
            row = cap["items"][c]
            row["joint"] = groups[c]
            row["text"] += "；联合 " + " / ".join(p["sequence"] for p in groups[c])
            if c in trials:
                row["trial"] = trials[c]
                for t in trials[c] if version != R2 else ():
                    if (
                        t["period"] not in ("3Y", "缓存短段")
                        or t["method"] != "全窗"
                        or t["stress"] != "基档"
                        or not t["value"]
                    ):
                        continue
                    row["text"] += (
                        f"；{t['key']} {t['period']}日基档{float(t['value']):.4f}（非晋级）"
                    )
            if c in cross:
                row["asset"] = cross[c]
                for t in cross[c]:
                    label = "认" if t["recognize_cash"] == "True" else "不认"
                    row["text"] += (
                        f"；3年日联合{label}余现需净值{float(t['required_net']) / 1e8:.4f}亿"
                    )
    if version == R2:
        project(view, folder)
    return view


def publish(root, *, initial=False, append=(), clearances=()):
    folder = root / "forward"
    if root.resolve().is_relative_to(ROOT):
        raise ValueError("须用独立研究目录")
    with lock(folder, blocking=False):
        target = root / "published.json"
        if initial:
            manifest = read(root / "annex/summary.json")
            if manifest["version"] not in (VERSION, R2) or target.exists():
                raise ValueError("初版只建一次，请在V2.14独立目录续读")
            src = Path(manifest["parent"])
            view = decorate(read(src), root / "annex", manifest)
        else:
            src = target
            target = folder / "reader/published.json"
            view = read(src)
            if view["version"] not in (VERSION, R2):
                raise ValueError("仅续接V2.14独立读本")
        view.update(reader=True, parent=str(src), parent_at=view["published_at"])
        version = view["version"]
        extra = root / "supplement/review.json"
        if version == R2:
            extra = Path(view["summary"]["supplement"])
        if (initial and version == R2) or (
            not initial and version == VERSION and extra.exists()
        ):
            evidence = read(extra)
            for code, entry in evidence["items"].items():
                line = view["recheck"]["items"][code]
                line["supplement"] = entry
                line["text"] += "；增补：" + entry["text"]
            view["summary"]["supplement_at"] = evidence["at"]
        progress = snapshot(view, folder, append, clearances=clearances)
        s = progress["summary"]
        s.update(
            version=version,
            metrics_n=sum(m["n"] for m in s["metrics"]),
            mape_n=sum(m["mape_n"] for m in s["metrics"]),
            vintage=Counter(
                e["vintage"] for r in progress["items"].values() for e in r["errors"]
            ),
        )
        attach(view, progress)
        obs = view["observation"]
        obs["version"] = version
        for item in obs["items"].values():
            item.update(
                version=version, text=item["text"].replace("mt1.v2.13.0", version, 1)
            )
        view["recheck"]["text"] = view["recheck"]["text"].replace(
            "mt1.v2.13.0", version
        )
        stamp = now()
        s["published_at"] = stamp
        view["summary"].update(published_at=stamp, observation=s)
        for section in (view, obs, view["capital"], view["condition"], view["recheck"]):
            section["published_at"] = stamp
            for obj in section["items"].values():
                obj["published_at"] = stamp
        atomic_json(folder / "history" / (stamp + ".json"), progress)
        atomic_json(folder / "progress.json", progress)
        atomic_json(target, view)
        return s


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--initial", action="store_true")
    cli.add_argument("--append", type=Path)
    cli.add_argument("--clearances", type=Path)
    args = cli.parse_args()
    print(
        publish(
            args.root,
            initial=args.initial,
            append=read(args.append) if args.append else (),
            clearances=read(args.clearances) if args.clearances else (),
        )
    )
