"""V2.13 协调端：登记在前，缓存拼接与缺段请求在后。不写行情公共缓存。"""

import json
import os
import time
from pathlib import Path

from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now

VERSION = "mt1.v2.13.0"
FIRST = ["600210.SH", "000419.SZ", "600309.SH", "000729.SZ", "300832.SZ"]
FIELDS = {
    "daily": ["close", "pre_close", "vol", "pct_chg"],
    "adj_factor": ["adj_factor"],
}
URL = "https://api.tushare.pro"


def register(dest, intake):
    m = read(intake / "intake.json")
    s = Path(m["prior_models"])
    jobs = {
        p.stem: read(p)["facts"] for p in sorted((s / "beta/inputs").glob("*.json"))
    }
    codes = FIRST + sorted(jobs.keys() - set(FIRST))
    peers = {}
    for c in codes:
        j = jobs[c]
        # 保留既有业务/资本组，行业只做固定顺序子样，不能称原全行业。
        selected = list(
            dict.fromkeys(
                j["near"]
                + [u["code"] for g in j["groups"].values() for u in g]
                + sorted(j["members"])[:5]
            )
        )
        peers[c] = dict(
            selected=selected,
            members=[k for k in selected if k in j["members"]],
            universe=len(j["members"]),
            near=j["near"],
            groups=j["groups"],
            scope=j["scope"],
            source=j["source"],
        )
    order = list(
        dict.fromkeys(codes + [k for c in codes for k in peers[c]["selected"]])
    )
    index = read(intake / "index.json")
    market = {
        d: r for d, close, pre, r in index["data"] if "20211224" <= d <= "20261224"
    }
    plan = dict(
        version=VERSION,
        registered=now(),
        intake=str(intake),
        s=str(s),
        b=m["base"],
        codes=codes,
        order=order,
        peers=peers,
        market=market,
        policy="12/24止；主对照3年日频兼顾结构变化与样本量，5年跨周期，完整周复利减非同步，日历中点分半，短窗引用原结果。个股收盘乘因子，沪深300用原价格指数pct_chg，均简单收益百分点，非同一分红口径；另列未复权。上市不足不当满窗，不跨缺日。行业为既有资本/阶段组加原行业代码序前5的并集与行业交集；要求同窗完整，三家沿旧定义。",
    )
    atomic_json(dest / "plan.json", plan)
    return plan


def cache(dest, p):
    import pyarrow.parquet as pq

    root = Path.home() / ".homespace/data/market-tools"
    listing = {
        r["ts_code"]: r["list_date"]
        for r in pq.read_table(
            root / "stock_basic", columns=["ts_code", "list_date"]
        ).to_pylist()
    }
    tapes = {c: {} for c in p["order"]}
    files = []
    for ep, cols in FIELDS.items():
        keys = ["ts_code", "trade_date"] + cols

        def add(row, i):
            c, d = row["ts_code"], row["trade_date"]
            if (
                c in tapes
                and d in p["market"]
                and all(row[k] is not None for k in cols)
            ):
                tapes[c].setdefault(d, {}).setdefault(
                    ep, [i, *[float(row[k]) for k in cols]]
                )

        for path in sorted(
            (Path.home() / ".homespace/cache/market-tools" / ep).glob("*.json")
        ):
            body = read(path)
            if body["code"] != 0:
                continue
            data = body["data"]
            if not set(keys) <= set(data["fields"]):
                continue
            files.append(str(path))
            for vals in data["items"]:
                add(dict(zip(data["fields"], vals)), len(files) - 1)
        files.append(str(root / ep))
        for row in pq.read_table(
            root / ep,
            columns=keys,
            filters=[
                ("trade_date", ">=", "20211224"),
                ("trade_date", "<=", "20261224"),
            ],
        ).to_pylist():
            add(row, len(files) - 1)
    for c, t in tapes.items():
        atomic_json(dest / "cache" / f"{c}.json", dict(listed=listing.get(c), rows=t))
    atomic_json(
        dest / "cache.json", dict(at=now(), source_first_seen=None, files=files)
    )


def calendar(dest, p):
    """指数缓存含非交易日，按 SSE 日历排除，保留原值和缺段变更。"""
    import pyarrow.parquet as pq

    source = Path.home() / ".homespace/data/market-tools/trade_cal"
    closed = {
        r["cal_date"]
        for r in pq.read_table(
            source, filters=[("exchange", "=", "SSE"), ("is_open", "=", 0)]
        ).to_pylist()
    }
    skipped = {d: r for d, r in p["market"].items() if d in closed}
    old = read(Path(p["s"]) / "beta/panel.json")
    missing = []
    for c in p["order"]:
        a = read(dest / "cache" / f"{c}.json")
        for ep in FIELDS:
            dates = [
                d
                for d in p["market"]
                if d not in skipped
                and d >= (a["listed"] or "")
                and ep not in a["rows"].get(d, {})
                and (c not in old["tapes"] or d not in old["days"])
            ]
            if dates:
                missing.append(
                    dict(
                        api=ep,
                        code=c,
                        start=min(dates),
                        end=max(dates),
                        missing=len(dates),
                    )
                )
    atomic_json(
        dest / "calendar.json",
        dict(at=now(), source=str(source), excluded=skipped, missing=missing),
    )


def page(root, q):
    return root / "pages" / f"{q['code']}-{q['api']}.json"


def collect(root, requests, limit):
    import requests as http

    start = time.monotonic()
    attempts = []
    session = http.Session()
    for q in requests:
        if page(root, q).exists():
            continue
        if len(attempts) >= limit or time.monotonic() - start > 540:
            break
        ep = q["api"]
        params = dict(ts_code=q["code"], start_date=q["start"], end_date=q["end"])
        fields = ["ts_code", "trade_date"] + (
            ["suspend_type", "suspend_timing"] if ep == "suspend_d" else FIELDS[ep]
        )
        time.sleep(0.85)
        receipt = dict(at=now(), api=ep, params=params, endpoint=URL, fields=fields)
        log = root / "requests" / (receipt["at"] + ".json")
        atomic_json(log, receipt)
        attempts.append(receipt)
        try:
            with session.post(
                URL,
                json=dict(
                    api_name=ep,
                    token=os.environ["TUSHARE_TOKEN"],
                    params=params,
                    fields=",".join(fields),
                ),
                timeout=15,
            ) as resp:
                resp.raise_for_status()
                raw = resp.content
                body = json.loads(raw)
            receipt.update(end=now(), bytes=len(raw), rc=body["code"])
            if body["code"] or body["data"].get("has_more"):
                receipt.update(error=body.get("msg") or "未取全")
            else:
                receipt.update(
                    rows=len(body["data"]["items"]), request_id=body["request_id"]
                )
                if not receipt["rows"]:
                    receipt["gap"] = "供应商无行；不推定停牌"
                atomic_json(page(root, q), dict(receipt, body=body))
        except (http.RequestException, TimeoutError, json.JSONDecodeError) as exc:
            receipt.update(end=now(), error=str(exc))
        atomic_json(log, receipt)
        print(receipt, flush=True)
        if "error" in receipt:
            break
    print(
        "本次调用",
        len(attempts),
        "未完成",
        sum(not page(root, q).exists() for q in requests),
    )


def expansion(root):
    """从同口径既有证据选全体原入研但无有效每股结果者；不纳入旧独立样本。"""
    p = read(root / "plan.json")
    b = read(Path(p["b"]) / "published.json")
    dest = root / "extension"
    if not (dest / "plan.json").exists():
        import csv

        with (Path(p["b"]) / "cohort.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        extra = {}
        for r in rows:
            if not (
                r["group"] == "new"
                and r["current"] == "仅财务"
                and r["study"] == "True"
                and r["after_both"] == "True"
            ):
                continue
            c = r["code"]
            item = b["items"][c]
            x = read(Path(item["inputs"]))["facts"]
            if x["profile"].get("inapplicable"):
                continue
            extra[c] = dict(
                inputs=item["inputs"],
                prior=item["result"],
                prior_reason=item["reason"],
                profile=x["profile"],
            )
        atomic_json(
            dest / "plan.json",
            dict(
                p,
                registered=now(),
                order=list(extra),
                codes=list(extra),
                extra=extra,
                peers={},
            ),
        )
    plan = read(dest / "plan.json")
    if not (dest / "cache.json").exists():
        cache(dest, plan)
    if not (dest / "calendar.json").exists():
        calendar(dest, plan)
    return dest


if __name__ == "__main__":
    import sys

    dest, intake = map(Path, sys.argv[1:3])
    with lock(dest, blocking=False):
        plan = (
            read(dest / "plan.json")
            if (dest / "plan.json").exists()
            else register(dest, intake)
        )
        if not (dest / "cache.json").exists():
            cache(dest, plan)
        if not (dest / "calendar.json").exists():
            calendar(dest, plan)
        if "--extension" in sys.argv:
            dest = expansion(dest)
            plan = read(dest / "plan.json")
        if "--halts" in sys.argv:
            orders = []
            for c in plan["order"]:
                missing = read(dest / "risk/results" / f"{c}.json")["missing"]
                if missing:
                    orders.append(
                        dict(
                            code=c,
                            api="suspend_d",
                            start=min(missing),
                            end=max(missing),
                        )
                    )
        else:
            orders = read(dest / "calendar.json")["missing"]
        collect(dest, orders, int(sys.argv[3]))
