"""冻结组合与经营输入不改。窗口、信用与同业分别记账。"""

from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .value_outlook import compute
from .value_note_source import now
from .value_v213 import table
from .value_v215_market import VERSION
from .value_joint_model import relever
from .value_joint_evidence import leverage
from .value_financial_facts import DEBT
from .value_outlook_inputs import amounts
from . import (
    value_panel_model,
    value_joint_model,
    value_v211_model,
    value_v212_model,
    value_v213_model,
    value_v215_model,
)


def origin(row, key, root, m):
    source = next(
        d
        for d in [
            Path(m["prior_r2"]).parent,
            Path(m["prior_r1"]),
            Path(m["prior_r1"]).parent / "value-eb76/v213",
        ]
        if (d / "model/inputs" / (key + ".json")).exists()
    )
    p = source / "model/inputs" / (key + ".json")
    res = source / "model/results" / (key + ".json")
    risk = (
        root / "market/risk/results" / (row["code"] + ".json")
        if row["window"] == "缓存短段待补"
        else Path(row["risk"])
    )
    return p, res, risk


def peer_sheet(root, c):
    for d in ("quarter", "peer-statements"):
        path = root / d / "results" / (c + ".json")
        if path.exists():
            return read(path)
    return None


def evidence(root, plan, peer_rows):
    records = {}
    for c in sorted(
        {code for group in plan["peers"].values() for code in group["members"]}
    ):
        p = next(
            d / "risk/results" / (c + ".json")
            for d in [Path(plan["parent"]), root / "peers"]
            if (d / "risk/results" / (c + ".json")).exists()
        )
        w = read(p)["windows"]
        company = peer_rows[c]
        info = records[c] = dict(
            name=company["name"],
            sector=company["sector"],
            industry=company.get("industry"),
            cycle=company.get("adapter"),
            business=company.get("business"),
            quote=company["basic"],
            risk=str(p),
            windows=w,
        )
        q = peer_sheet(root, c)
        if not q:
            info["reason"] = "缺同口径合并原表"
            continue
        cols = (*DEBT, "income_tax", "total_profit")
        info.update(
            source=q["source"],
            cells={k: q["cells"][k] for k in cols if k in q["cells"]},
        )
        a = amounts(info["cells"])
        missing = set(cols) - a.keys()
        if (
            missing
            or q["notes"]
            or any(float(v) for v in q["checks"]["cells"].values())
        ):
            info.update(reason="缺列或同列冲突", missing=sorted(missing))
            continue
        quote = company["basic"]
        if quote.get("price_asof") != "20261225" or not quote.get("total_mv"):
            info.update(reason="缺12/25股权市值")
            continue
        info["data"] = a
    return records


def peer_sample(peers, codes, period, method, job):
    use = []
    gaps = {}
    for k in codes:
        p = peers[k]
        w = p["windows"][period]
        fit = w["daily" if method == "全窗" else "weekly"]
        if w["short_listing"] or w["daily"]["n"] != w["required"] or "beta" not in fit:
            gaps[k] = "上市不足或非完整窗"
        elif "reason" in p:
            gaps[k] = p["reason"]
        else:
            rec = leverage(p["data"], p["quote"]["total_mv"] * 10000, fit["beta"])
            if "reason" in rec:
                gaps[k] = rec["reason"]
            else:
                use.append(dict(code=k, n=fit["n"], hc1=fit["hc1"], **rec))
    result = relever(use, job["debt"] / job["x"]["market_equity"], job["a"]["tax"])
    return dict(result, rows=use, excluded=gaps)


def stage(root, intake, peers=False):
    dest = root / ("relever" if peers else "cost")
    with lock(dest, blocking=False):
        m = read(intake / "intake.json")
        plan = read(root / "peers/plan.json")
        if peers:
            path = dest / "evidence.json"
            if not path.exists():
                atomic_json(path, evidence(root, plan, read(Path(plan["relative"]))))
            pool = read(path)
        jobs = []
        for row in table(intake / "capital-22.csv"):
            for key in row["keys"].split(";"):
                if not peers and row["layer"] == "原每股条件":
                    continue
                jobs.append(key)
                target = dest / "inputs" / (key + ".json")
                if target.exists():
                    continue
                inp, source, risk = origin(row, key, root, m)
                prev = read(source)
                job = read(inp)["facts"]
                job.update(
                    a=prev["assumptions"],
                    stress=prev["specific"],
                    project=job.get("project", job["x"]["project_h1"]),
                    model_version=VERSION,
                )
                for field in ("reference", "windows", "groups", "relative", "risk"):
                    job.pop(field, None)
                short = prev["windows"].get("缓存短段")
                parent = prev["windows"]
                if short:
                    if peers:
                        parent = read(root / "cost/results" / (key + ".json"))[
                            "windows"
                        ]
                    else:
                        job["short"] = {k: v["sides"]["基"] for k, v in short.items()}
                samples = read(risk)["windows"]
                tasks = job["tasks"] = {}
                for period, w in samples.items():
                    if w["short_listing"] and not short:
                        continue
                    if w["short_listing"] and (peers or period == "5Y"):
                        continue
                    label = "上市以来" if w["short_listing"] else period
                    work = tasks[label] = {}
                    cases = parent.get(label, {})
                    known = {
                        str(z["capital"]["wacc"]): n
                        for n, z in cases.items()
                        if "wacc" in z.get("capital", {})
                    }
                    for name, freq in [("全窗", "daily"), ("周频", "weekly")]:
                        fit = w[freq]
                        if peers:
                            fit = peer_sample(
                                pool,
                                plan["peers"][row["code"]]["members"],
                                period,
                                name,
                                job,
                            )
                            if fit["beta"] is None:
                                del fit["beta"]
                            work[name + "·再杠杆"] = dict(
                                method=name,
                                kind="再杠杆",
                                fit=fit,
                                reference=cases[name]["sides"]["基"],
                                known=known,
                            )
                        else:
                            if short:
                                work[name] = dict(method=name, kind="补窗", fit=fit)
                            for kind in ("无盾", "仅AAA"):
                                t = work[name + "·" + kind] = dict(
                                    method=name, kind=kind, fit=fit, known=known
                                )
                                if not short:
                                    t["reference"] = cases[name]["sides"]["基"]
                atomic_json(
                    target,
                    dict(
                        source=str(source),
                        input=str(inp),
                        risk=str(risk),
                        at=now(),
                        facts=job,
                    ),
                )
        compute(
            dest,
            jobs,
            extension=value_panel_model,
            layers=(
                value_joint_model,
                value_v211_model,
                value_v212_model,
                value_v213_model,
                value_v215_model,
            ),
        )


if __name__ == "__main__":
    import sys

    stage(*map(Path, sys.argv[1:3]), peers="--peers" in sys.argv)
