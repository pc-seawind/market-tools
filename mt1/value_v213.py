"""独立研究协调端。不调用正式发现、调仓或发布。"""

import csv
from pathlib import Path
from . import value_v212_beta, value_v213_risk
from .value_outlook import compute
from .value_note_source import now
from .data import atomic_json
from .research_work import read, lock
from .value_v213_market import VERSION, FIELDS, page


def table(path):
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def assemble(root, c, market, old, detail, expected):
    a = read(root / "cache" / f"{c}.json")
    rows = a["rows"]
    origin = {}
    diff = []
    for ep, fields in FIELDS.items():
        path = page(root, dict(code=c, api=ep))
        if (c, ep) not in expected:
            continue
        origin[ep] = str(path)
        data = read(path)["body"]["data"]
        for vals in data["items"]:
            row = dict(zip(data["fields"], vals))
            d = row["trade_date"]
            v = [float(row[k]) for k in fields]
            t = rows.setdefault(d, {})
            if ep in t and t[ep][1:] != v:
                diff.append((d, ep, "缓存/补页", t[ep], v))
            t.setdefault(ep, [str(path), *v])
    tape = {}
    sources = {}
    for d, r in rows.items():
        if d not in market or "daily" not in r:
            continue
        src, close, pre, vol, pct = r["daily"]
        f, factor = r.get("adj_factor", (None, None))
        tape[d] = dict(close=close, pre=pre, vol=vol, pct=pct, factor=factor)
        sources[d] = [src, f]
    # 原窗口按登记交易日锁定，不用本次补页事后填回该段停牌或缺报。
    old_tape = old["tapes"].get(c)
    overlap = 0
    if old_tape is not None:
        for d in old["days"]:
            cached = tape.pop(d, None)
            sources.pop(d, None)
            prior = old_tape.get(d)
            if cached:
                overlap += 1
                if prior != cached:
                    diff.append((d, "panel", "原/此次", prior, cached))
            if prior:
                tape[d] = prior
                sources[d] = "panel"
    return dict(
        facts=dict(
            code=c,
            market=market,
            tape=tape,
            listed=a["listed"],
            detail=detail,
            model_version=VERSION,
        ),
        sources=sources,
        origin=origin,
        overlap=overlap,
        differences=diff,
        assembled=now(),
    )


def risk(root, dest):
    p = read(root / "plan.json")
    cal = read(root / "calendar.json")
    expected = {(r["code"], r["api"]) for r in cal["missing"]}
    pending = {r["code"] for r in cal["missing"] if not page(root, r).exists()}
    market = {d: r for d, r in p["market"].items() if d not in cal["excluded"]}
    old = read(Path(p["s"]) / "beta/panel.json")
    todo = []
    for c in p["order"]:
        target = dest / "inputs" / f"{c}.json"
        if c in pending or (dest / "results" / target.name).exists():
            continue
        if not target.exists():
            atomic_json(
                target, assemble(root, c, market, old, c in p["codes"], expected)
            )
        todo.append(c)
    if todo:
        compute(dest, todo, extension=value_v212_beta, layers=(value_v213_risk,))
    return pending


def prepare(root, dest):
    from .value_v213_focus import paper

    p = read(root / "plan.json")
    s = Path(p["s"])
    profiles = (
        [r["key"] for r in table(Path(p["b"]) / "profiles.csv")]
        if "extra" not in p
        else p["codes"]
    )
    samples = {f.stem: read(f) for f in (root / "risk/results").glob("*.json")}
    ready = []
    for key in profiles:
        target = dest / "inputs" / f"{key}.json"
        if target.exists():
            ready.append(key)
            continue
        if "extra" in p:
            c = key
            src = Path(p["extra"][c]["inputs"])
            x = read(src)["facts"]
            job = dict(x=x, code=c, debt=x["debt"], layer="仅财务")
        else:
            src = s / "inputs" / f"{key}.json"
            job = read(src)["facts"]
            c = job["x"]["code"]
            prev = read(s / "results" / f"{key}.json")
            job.update(reference=prev["tests"], relative=prev["relative"])
        if c not in samples:
            continue
        groups = {}
        if c in p["peers"]:
            peers = p["peers"][c]
            if not set(peers["selected"]) <= samples.keys():
                continue
            groups = {
                w: value_v213_risk.peers(peers, samples, w)
                for w in samples[c]["windows"]
            }
        if c in ("600210.SH", "000419.SZ"):
            path = root / "papers" / f"{c}.json"
            if not path.exists():
                atomic_json(path, paper(p, c))
            job.update(assets=read(path)["assets"], asset_special=c == "000419.SZ")
        job.update(windows=samples[c]["windows"], groups=groups, model_version=VERSION)
        atomic_json(
            target,
            dict(
                source=str(src),
                risk=str(root / "risk/results" / f"{c}.json"),
                at=now(),
                facts=job,
            ),
        )
        ready.append(key)
    return profiles, ready


def price(root, dest):
    from . import (
        value_v213_wire as wire,
        value_panel_model,
        value_joint_model,
        value_v211_model,
        value_v212_model,
        value_v213_model,
    )

    profiles, ready = prepare(root, dest)
    # wire 仅作临时收割区。逐件落盘，失败续接不重复发送已收到的结果。
    spool = dest / "wire"
    todo = []
    for k in ready:
        path = dest / "results" / f"{k}.json"
        if path.exists():
            continue
        packet = spool / "inputs" / path.name
        if not packet.exists():
            atomic_json(packet, read(dest / "inputs" / path.name))
        todo.append(k)
    compute(
        spool,
        todo,
        extension=value_panel_model,
        layers=(
            value_joint_model,
            value_v211_model,
            value_v212_model,
            value_v213_model,
            wire,
        ),
    )
    for k in todo:
        path = dest / "results" / f"{k}.json"
        r = read(spool / "results" / path.name)
        obj = wire.json.loads(
            wire.zlib.decompress(wire.base64.b64decode(r.pop("payload")))
        )
        atomic_json(path, {**obj, **r})
    return sorted(set(profiles) - set(ready))


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    dest = root / "risk"
    with lock(dest, blocking=False):
        print("行情待补", len(risk(root, dest)))
    if "--price" in sys.argv:
        with lock(root / "model", blocking=False):
            print("缺上游", price(root, root / "model"))
