"""首次杠杆样本不足的行业，固定完整120日同业余集，原有有效行直接沿用。"""

import argparse
import json
from pathlib import Path

from . import value_joint_model, value_joint_peers, value_panel_model
from .data import atomic_json
from .research_work import read, lock
from .review_time import instant
from .value_note_source import now
from .value_outlook import compute
from .value_joint_evidence import peer_set


def update(work):
    parent = work / "study"
    dest = work / "extra"
    with lock(dest, blocking=False):
        report = dest / "published.json"
        if report.exists():
            return dict(reused=True, published_at=read(report)["published_at"])
        registration = dest / "manifest.json"
        if not registration.exists():
            old = read(parent / "published.json")
            plan = read(dest / "peers/plan.json")
            if instant(plan["at"]) <= instant(old["published_at"]):
                raise ValueError("补证须在首版之后另行登记")
            peer = read(parent / "peer.json")
            inputs = {
                c: read(parent / "inputs" / (c + ".json"))["facts"]
                for c in plan["groups"]
            }
            at = now()
            path = dest / "delta.json"
            if not path.exists():
                quotes = {q["ts_code"]: q for q in read(Path(old["quotes"]))["rows"]}
                atomic_json(
                    path,
                    peer_set(
                        dest,
                        {c: x["windows"] for c, x in inputs.items()},
                        quotes,
                        instant(at),
                    ),
                )
            more = read(path)
            for c, x in inputs.items():
                if len(x["levered"]) >= 3:
                    raise ValueError("本期只接续缺格组")
                x["levered"].extend(
                    {k: v[k] for k in ("code", "de", "asset", "beta")}
                    for v in more[c]
                    if "asset" in v
                )
                x["model_version"] = "mt1.v2.8.0-peer2"
                atomic_json(
                    dest / "inputs" / (c + ".json"),
                    dict(facts=x, prior=[p["code"] for p in peer[c]]),
                )
            atomic_json(
                registration,
                dict(
                    parent_at=old["published_at"],
                    plan_at=plan["at"],
                    evidence_at=at,
                    registered_at=now(),
                    codes=list(inputs),
                ),
            )
        reg = read(registration)
        compute(
            dest,
            reg["codes"],
            extension=value_panel_model,
            layers=(value_joint_model, value_joint_peers),
        )
        rec = dict(
            reg,
            items={c: read(dest / "results" / (c + ".json")) for c in reg["codes"]},
            published_at=now(),
            external_delivery=False,
        )
        atomic_json(report, rec)
        return dict(published_at=rec["published_at"], codes=reg["codes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    print(json.dumps(update(parser.parse_args().work)))
