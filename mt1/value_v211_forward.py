"""独立观察册。仅登记研究结果，行情复用 value_forward 交易日切片，不拉行情、不下单。"""

import argparse
from collections import Counter, defaultdict
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import median
from .data import atomic_json
from .research_work import lock, read
from .review_time import CN, instant
from .value_daily import ROOT
from .value_forward import CONTRACT, observe
from .value_note_source import now
from .value_panel_inputs import revisions
from .value_v211_capital import load_old, old_profiles
from .value_v211_coverage import VERSION, FOCUS
from .value_v211_projection import REVISION

UNITS = {
    "revenue": "CNY",
    "seller_np": "CNY",
    "seller_eps": "CNY/share",
    "ebit": "CNY",
    "margin": "ratio",
    "capex": "CNY",
    "delta_wc": "CNY",
    "fcff": "CNY",
}
SELLER = {"op_rt": "revenue", "np": "seller_np", "eps": "seller_eps"}
# 首批卖方预测登记使用了过窄的名称，原数原行不覆盖。实际归母、基本EPS不得直接配对。
SELLER_LABELS = {"n_income_attr_p": "seller_np", "basic_eps": "seller_eps"}


def prediction(method, profile, year, metric, basis, values, point):
    return dict(
        method=method,
        profile=profile,
        end_date=str(year) + "1231",
        scope="合并",
        basis=basis,
        metric=metric,
        unit=UNITS[metric],
        point=point,
        values=values,
        low=min(values.values()),
        high=max(values.values()),
    )


def forecasts(key, sides):
    paths = {k: z["flows"] for k, z in sides.items() if "flows" in z}
    if "基" not in paths:
        return
    for j, base in enumerate(paths["基"]):
        y = base["year"]
        for field in ("annual", "sales", "ebit", "margin", "capex", "delta_wc", "fcff"):
            if field == "sales" and j:
                continue
            basis = "Q4" if not j and field != "annual" else "FY"
            metric = "revenue" if field in ("annual", "sales") else field
            yield prediction(
                "模型",
                key,
                y,
                metric,
                basis,
                {k: p[j][field] for k, p in paths.items()},
                base[field],
            )


def seller_points(fy):
    for year, summary in fy.items():
        for attr, metric in SELLER.items():
            values = {
                r["org"]: r[attr]
                for r in summary["records"]
                if r[attr] is not None and not r["conflict"]
            }
            if values:
                yield prediction(
                    "卖方",
                    "机构分布",
                    year,
                    metric,
                    "FY",
                    values,
                    median(values.values()),
                )


def freeze(dest, v, source, ranked, sellers, results):
    """逐股落件，研究可见时刻以最后发布为准。"""
    registry = dest / "forward"
    counts = Counter()
    for row in ranked:
        c = row["code"]
        target = registry / "frozen" / (c + ".json")
        if not target.exists():
            raw = source[c]
            sw = raw["sw"]
            layer = v["summary"]["classification"][c]
            fy, omit = revisions(sellers.get(c, []), v["day"], instant(v["seller_cut"]))
            points = list(seller_points(fy))
            profiles = {}
            if layer in ("完整基档", "每股条件"):
                for key, prior in old_profiles(v, c):
                    if c in FOCUS:
                        z = results[key]
                        sides = z["sides"]
                        model_path = str(dest / "cost/results" / (key + ".json"))
                        tests = z["tests"]
                    else:
                        _, ext, old = load_old(prior)
                        sides = ext["cases"]
                        model_path = prior["result"]
                        tests = prior["tests"] if "paths" in prior else old["tests"]
                    points.extend(forecasts(key, sides))
                    profiles[key] = dict(
                        base=tests["基档"]["value"],
                        tests={k: t["value"] for k, t in tests.items()},
                        scenarios={
                            k: (
                                z.get("value")
                                if c in FOCUS
                                else prior["cases"][k].get("value")
                                if "paths" in prior
                                else z.get("dcf", {}).get("value")
                            )
                            for k, z in sides.items()
                        },
                        source=model_path,
                        inputs=prior["inputs"],
                        relative=results[key]["relative"]
                        if c in FOCUS
                        else ext["relative"],
                    )
            frozen = dict(
                code=c,
                name=row["name"],
                layer=layer,
                status={"完整基档": "有估值", "每股条件": "条件"}.get(layer, "缺估值"),
                known=[r for r in raw["periods"] if r["end_date"] == "20260930"],
                retrospective=raw["current"],
                peers=[p for p in sw["peer_codes"] if p != c],
                sw=sw["l3_code"],
                valuations=profiles,
                targets=points,
                seller=fy,
                omitted=omit,
                seller_cut=v["seller_cut"],
                version=VERSION,
                registered_at=now(),
                invalidation="股本、分红、债务偿付、并表/分类及经营路径变化另登记失效事件；旧价格只供回看",
            )
            atomic_json(target, frozen)
        counts[read(target)["status"]] += 1
    return dict(counts=dict(counts), contract=CONTRACT, registry=str(registry))


def identity(r):
    return tuple(r[k] for k in ("end_date", "scope", "basis", "metric", "unit"))


def record(events, rows, codes, clock):
    """只接受已取得的事实。同一来源版本追加一次；更正另给 id、revision。"""
    for r in rows:
        uid = r["id"]
        if (
            not isinstance(uid, str)
            or not uid
            or not r["source"]
            or r["code"] not in codes
        ):
            raise ValueError("缺来源、事件ID或非本批")
        if uid in events:
            if events[uid]["row"] != r:
                raise ValueError("事件ID已占用，修订请追加")
            continue
        if r["kind"] == "actual":
            identity(r)
            if r["vintage"] not in ("original", "revision") or not isfinite(r["value"]):
                raise ValueError("缺实值或修订类型")
            if not r["locator"]:
                raise ValueError("缺披露表行")
            if r["metric"] in SELLER_LABELS.values() and not r["basis_source"]:
                raise ValueError("缺卖方原报告同口径依据")
            if (
                date.fromisoformat(r["end_date"])
                > instant(r["announced_at"], date_bound="end").astimezone(CN).date()
            ):
                raise ValueError("未结束期间不是实绩")
        elif r["kind"] != "invalid" or not r["reason"]:
            raise ValueError("未知事件或无失效依据")
        announced = instant(r["announced_at"], date_bound="end")
        seen = instant(r["first_seen_at"])
        events[uid] = dict(
            row=r,
            recorded_at=clock,
            visible_at=max(announced, seen, instant(clock)).isoformat(),
        )


def measurement_points(frozen):
    return [
        dict(p, metric=SELLER_LABELS.get(p["metric"], p["metric"]))
        if p["method"] == "卖方"
        else p
        for p in frozen["targets"]
    ]


def score(frozen, events, visible, cut):
    visible, cut = instant(visible), instant(cut)
    data = defaultdict(list)
    excluded = []
    invalid = []
    points = frozen["targets"]
    target = {identity(p) for p in points}
    for e in events:
        if instant(e["visible_at"]) > cut:
            continue
        r = e["row"]
        if r["kind"] == "invalid":
            invalid.append(r)
            continue
        key = identity(r)
        if key not in target:
            excluded.append(
                dict(id=r["id"], reason="期间、合并范围、口径、指标或单位不匹配")
            )
        elif (
            instant(r["announced_at"], date_bound="start") <= visible
            or instant(r["first_seen_at"]) <= visible
        ):
            excluded.append(dict(id=r["id"], reason="事前已知或后见补录，不评兑现"))
        else:
            data[key].append(r)
    scores = []
    gaps = Counter()
    for p in points:
        rows = data[identity(p)]
        for vintage in ("original", "revision"):
            subset = [r for r in rows if r["vintage"] == vintage]
            if not subset:
                if vintage == "original":
                    gaps[(p["method"], p["metric"], p["end_date"], p["basis"])] += 1
                continue
            # 多次修订各留误差，统计只取同一预测最新可见版本一次。
            subset.sort(
                key=lambda r: (
                    instant(r["announced_at"], date_bound="end"),
                    instant(r["first_seen_at"]),
                )
            )
            for j, r in enumerate(subset):
                d = p["point"] - r["value"]
                scores.append(
                    dict(
                        method=p["method"],
                        profile=p["profile"],
                        metric=p["metric"],
                        unit=p["unit"],
                        basis=p["basis"],
                        end_date=p["end_date"],
                        id=r["id"],
                        vintage=vintage,
                        latest=j == len(subset) - 1,
                        point=p["point"],
                        actual=r["value"],
                        error=d,
                        absolute=abs(d),
                        ape=abs(d / r["value"]) if r["value"] else None,
                        hit=p["low"] <= r["value"] <= p["high"],
                        individual={k: v - r["value"] for k, v in p["values"].items()},
                    )
                )
    return dict(
        errors=scores,
        missing=[
            dict(method=k[0], metric=k[1], end_date=k[2], basis=k[3], count=n)
            for k, n in gaps.items()
        ],
        excluded=excluded,
        invalid=invalid,
    )


def statistics(items):
    groups = defaultdict(list)
    missing = Counter()
    for c, z in items.items():
        for r in z["missing"]:
            k = tuple(r[t] for t in ("method", "metric", "end_date", "basis")) + (
                "original",
            )
            missing[k] += r["count"]
        for r in z["errors"]:
            if r["latest"]:
                k = tuple(
                    r[t] for t in ("method", "metric", "end_date", "basis", "vintage")
                )
                groups[k].append((c, r))
    for k in sorted(groups.keys() | missing.keys()):
        obs = groups[k]
        yield dict(
            method=k[0],
            metric=k[1],
            end_date=k[2],
            basis=k[3],
            vintage=k[4],
            companies=len({c for c, r in obs}),
            forecasts=len(obs),
            missing=missing[k] if k[4] == "original" else None,
            mae=sum(r["absolute"] for c, r in obs) / len(obs) if obs else None,
            hit_rate=sum(r["hit"] for c, r in obs) / len(obs) if obs else None,
        )


def progress(dest, append=(), session_dir=None):
    v = read(dest / "published.json")
    # 兼容原续接命令；资本切片落定后只续更正读本，不向初版回填。
    if v["version"] == VERSION and (dest / "added-cost/receipt.json").exists():
        from .value_v211_r2 import publish

        dest = publish(dest)
        v = read(dest / "published.json")
    if v["version"] not in (VERSION, REVISION):
        raise ValueError("不写旧观察")
    registry = dest / "forward"
    revision = v["version"] == REVISION
    frozen_registry = Path(v["observation"]["registry"]) if revision else registry
    with lock(registry):
        clock = now()
        published = v["observation_start"] if revision else v["published_at"]
        items = v["observation"]["items"]
        terms = frozen_registry / "measurement.json"
        if not revision and not terms.exists():
            atomic_json(
                terms,
                dict(
                    version=VERSION,
                    registered_at=clock,
                    seller=SELLER,
                    original_labels=SELLER_LABELS,
                    basis="np未标归属、eps未标基本或稀释。仅凭同口径原研报与披露指针另登记；不按名称猜测。",
                ),
            )
        event_file = registry / "events.json"
        events = read(event_file) if event_file.exists() else {}
        if append:
            record(events, append, items, clock)
            atomic_json(event_file, events)
        by = defaultdict(list)
        for e in events.values():
            by[e["row"]["code"]].append(e)
        day = instant(clock).astimezone(CN)
        folder = session_dir or ROOT / "sessions"
        if not folder.is_dir():
            raise FileNotFoundError(folder)
        start = instant(published).astimezone(CN).date().isoformat()
        today = day.date().isoformat()
        sessions = [
            read(p)
            for p in sorted(folder.glob("????-??-??.json"))
            if start < p.stem <= today and (p.stem != today or day.hour >= 15)
        ]
        asof = sessions[-1]["date"] if sessions else start
        rows = {}
        ledger = frozen_registry / "measurements.json"
        if revision or ledger.exists():
            register = read(ledger)["items"]
        else:
            register = {}
            for c in items:
                path = registry / "frozen" / (c + ".json")
                frozen = read(path)
                register[c] = dict(
                    status=frozen["status"],
                    targets=measurement_points(frozen),
                    peers=frozen["peers"],
                    sw=frozen["sw"],
                    source=str(path),
                )
            atomic_json(
                ledger,
                dict(
                    version=VERSION,
                    visible_at=published,
                    registered_at=clock,
                    terms=str(terms),
                    items=register,
                ),
            )
        for c, frozen in register.items():
            prices = observe(
                c,
                published,
                asof,
                sessions,
                sw=frozen["sw"],
                peers=frozen["peers"],
                peer_since=published,
            )
            rows[c] = dict(
                status=frozen["status"],
                market=prices,
                **score(frozen, by[c], published, clock),
            )
        summary = dict(
            version=v["version"],
            visible_at=published,
            asof=clock,
            session_dir=str(folder),
            latest_session=sessions[-1]["date"] if sessions else None,
            uncovered_through=today if asof < today else None,
            counts=dict(Counter(z["status"] for z in rows.values())),
            measurement=str(terms),
            targets_path=str(ledger),
            anchors=sum(bool(z["market"]["anchor_date"]) for z in rows.values()),
            targets=sum(
                sum(r["count"] for r in z["missing"])
                + sum(t["latest"] and t["vintage"] == "original" for t in z["errors"])
                for z in rows.values()
            ),
            errors=sum(len(z["errors"]) for z in rows.values()),
            invalid=sum(len(z["invalid"]) for z in rows.values()),
            observations=list(statistics(rows)),
            price_note="旧价不作起点；日历尾部未覆盖不认定休市；有价日才起算，缺价/停牌待分，行动、分红、费用未核，不报净收益",
            horizons={
                h: dict(
                    Counter(z["market"]["horizons"][h]["status"] for z in rows.values())
                )
                for h in CONTRACT["horizons"]
            },
        )
        atomic_json(registry / "progress.json", dict(summary=summary, items=rows))
        # 最新可见读本独立发布，禁止将后来事实写回观察起点。
        for c, item in items.items():
            row = rows[c]
            market = row["market"]
            item.update(asof=clock, progress=row)
            item["text"] += (
                f" 截至{clock}，起点{market['anchor_date'] or '—'}，"
                f"误差记录{len(row['errors'])}，失效{len(row['invalid'])}，不报净收益。"
            )
        v["observation"].update(
            visible_at=published, published_at=clock, summary=summary
        )
        if revision:
            v["observation"].update(version=REVISION, registration_version=VERSION)
            v.update(
                parent=str(dest / "published.json"),
                parent_at=v["published_at"],
                parent_registered_at=v["registered_at"],
            )
        v.update(published_at=clock, observation_start=published)
        atomic_json(registry / "reader/published.json", v)
        return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--append", type=Path)
    args = p.parse_args()
    s = progress(args.dest, read(args.append) if args.append else ())
    print({k: v for k, v in s.items() if k != "observations"})
