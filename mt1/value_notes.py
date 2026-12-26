"""mt1 V2.5 只增补冻结研究证据。python3 -m mt1.value_notes --help"""

import argparse
import json
from pathlib import Path
import time

from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_note_calculation import calculate
from .value_note_compute import collect
from .value_note_source import acquire, DAY, now, order


def register(base, cohort, seeds, stocks):
    if (base / "registration.json").exists():
        raise FileExistsError("已登记，不覆盖原名单或检查点")
    cfg = read(cohort)
    rows = cfg["companies"]
    codes = {r["code"] for r in rows}
    if (
        cfg["scope_epoch"] != base.parent.name
        or cfg["price_day"] != DAY
        or len(rows) != 450
        or len(codes) != 450
    ):
        raise ValueError("非本期冻结名单")
    originals = read(seeds)
    orgs = {r["code"]: r["orgId"] for r in read(stocks)["stockList"]}
    queue = [r["code"] for r in order([r for r in rows if r["group"] == "new"])]
    if any(c[:6] not in orgs for c in queue):
        raise ValueError("巨潮登记表缺代码")
    for key, data in [("orgs", orgs), ("queue", queue), ("cohort", dict(cfg, reference=str(cohort)))]:
        path = base / (key + ".json")
        if not path.exists():
            atomic_json(path, data)
    for code, doc in originals.items():
        atomic_json(base / "ready" / (code + ".json"), doc)
    # 只读一次既有审计，取可对照的供应商原列，不把人工数或其他期数送入提取。
    snapshot = Path(cfg["audit_path"]) / "facts.jsonl"
    prior = {}
    for line in snapshot.open():
        row = json.loads(line)
        code = row["code"]
        if code not in codes and code not in originals:
            continue
        after = row["after"]
        observed = {}
        for p in after["periods"]:
            if p["period"] != "20260630":
                continue
            for api, table in p["tables"].items():
                for key, value in table["values"].items():
                    observed[key] = dict(value=value, api=api, ann=table["actual"])
        prior[code] = dict(provider=observed, before=row["before"]["flags"], after=after["flags"])
    atomic_json(base / "prior.json", prior)
    atomic_json(
        base / "registration.json",
        dict(
            at=now(),
            seeds=str(seeds),
            source=str(snapshot),
            stocks=str(stocks),
            extra=sorted(originals.keys() - codes),
        ),
    )
    atomic_json(base / "active.json", dict(asof=DAY, frozen_at=cfg["frozen_at"], pending=len(queue)))


def account(code, doc, extracted, prior):
    item = dict(
        code=code,
        document=doc,
        period="20260630",
        opening_period="20251231",
        currency="CNY",
        unit="元",
        scope="合并",
        flow_basis="年初至六月累计",
        **{k: v for k, v in extracted.items() if k != "code"},
    )
    if "error" not in extracted:
        cells = extracted["cells"]
        diffs = {}
        conflicts = list(extracted["conflicts"])
        provider = prior["provider"] if prior is not None else {}  # 池外对照无审计归档
        for k, other in provider.items():
            val = cells.get(k, {}).get("value")
            if val is not None and abs(other["value"] - val) > 0.005:
                diffs[k] = dict(other, report=val)
                conflicts.append(k + " 与同期归档列不符")
        if any(r["ann"] > doc["ann_date"] for r in provider.values()):
            conflicts.append("存在晚于所取全文的同期披露")
        if not doc.get("first_seen_at"):
            conflicts.append("原件无可靠首见时钟")
        elif instant(doc["first_seen_at"]) > instant(extracted["extracted_at"]):
            conflicts.append("首见晚于提取")
        result = calculate(dict(extracted, conflicts=conflicts))
        item.update(result, provider_differences=diffs)
    item["verified_at"] = now()
    return item


def supplement(base, codes, prior):
    for code in codes:
        path = base / "extracted" / (code + ".json")
        dest = base / "workpapers" / (code + ".json")
        if path.exists() and not dest.exists():
            doc = read(base / "ready" / (code + ".json"))
            result = account(code, doc, read(path), prior.get(code))
            atomic_json(dest, result)


def run(base, seconds, limit, peers):
    from .value_note_audit import publish

    start = time.monotonic()
    started = now()
    with lock(base / "publisher", blocking=False):
        cfg = read(base / "cohort.json")
        reg = read(base / "registration.json")
        codes = [r["code"] for r in cfg["companies"] if r["group"] != "financial"] + reg["extra"]
        issued = 0
        if limit:
            with lock(base / "writer", blocking=False):
                issued = acquire(base, max(0, seconds - 100), limit)
        collect(base, codes, start + seconds, peers)
        prior = read(base / "prior.json")
        supplement(base, codes, prior)
        changed = []
        summary = publish(base, cfg, reg["extra"], prior, changed=changed)
        receipt = dict(
            at=now(),
            published_at=summary["at"],
            changed=changed,
            started=started,
            elapsed=time.monotonic() - start,
            requests=issued,
            pending=summary["pending"],
            text=summary["text"],
        )
        atomic_json(base / "runs" / (started + ".json"), receipt)
        return receipt


def main():
    from .value_daily import ROOT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--epoch", required=True)
    parser.add_argument("--register", type=Path, metavar="COHORT")
    parser.add_argument("--seeds", type=Path, help="已有原件登记，不含数值或验收答案")
    parser.add_argument("--stocks", type=Path, help="巨潮 new/data/szse_stock.json")
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--limit", type=int, default=60, help="公开请求数上限，0 仅处理已到件")
    args = parser.parse_args()
    base = args.root / "financial" / args.epoch / "v25"
    if args.register:
        if not args.seeds or not args.stocks:
            parser.error("--register 需 --seeds 和 --stocks")
        with lock(base / "publisher", blocking=False):
            register(base, args.register, args.seeds, args.stocks)
    print(json.dumps(run(base, args.seconds, args.limit, ["wsl", "5090", "Dual5090"]), ensure_ascii=False))


if __name__ == "__main__":
    main()
