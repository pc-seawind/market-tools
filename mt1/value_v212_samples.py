"""按登记的两个面板提取增量日线与行动；不请求行情。"""

from .data import atomic_json, HERE
from .research_work import read
from .value_outlook import compute
from . import value_v212_beta
from .value_v211_capital import SCOPE
from .value_v211_compare import NEAR
from .value_note_source import now

VERSION = "mt1.v2.12.0"
REVISION = "mt1.v2.12.1"


def panel(dest, codes):
    path = dest / "panel.json"
    if path.exists():
        return read(path)
    market = {}
    clocks = {}
    tapes = {c: {} for c in sorted(codes)}

    def load(p):
        page = read(p)
        clocks[str(p)] = page["fetched_at"]
        return page["rows"]

    for vintage, end in [("2026-09-11", "20260910"), ("2026-12-25", "20261224")]:
        root = HERE / ".cron_state/mt1/parallel-panels" / vintage
        for r in sorted(
            load(root / f"index_daily-{end}.json"), key=lambda r: r["trade_date"]
        ):
            d = r["trade_date"]
            if d in market:
                continue
            market[d] = float(r["pct_chg"])
            factor = {
                t["ts_code"]: float(t["adj_factor"])
                for t in load(root / f"adj_factor-{d}.json")
                if t["ts_code"] in codes and t["adj_factor"]
            }
            for t in load(root / f"daily-{d}.json"):
                c = t["ts_code"]
                if c in tapes:
                    tapes[c][d] = dict(
                        close=float(t["close"]),
                        pre=float(t["pre_close"]),
                        vol=float(t["vol"]),
                        pct=float(t["pct_chg"]),
                        factor=factor.get(c),
                    )
    data = dict(
        days=sorted(market),
        market=market,
        clocks=clocks,
        tapes=tapes,
        at=now(),
        index="000300.SH",
        units="日涨跌百分点，收盘/前收元，量手，adj_factor乘收盘；日期YYYYMMDD，键ts_code/trade_date，原件含请求参数",
    )
    atomic_json(path, data)
    return data


def risks(dest, base, v, raw):
    codes = v["recheck"]["base_codes"] + v["condition"]["codes"] + v["v211"]["bridges"]
    older = base / "value-a56f/v28/study/peer.json"
    peers = read(older)
    jobs = {}
    universe = set(codes)
    planned = base / "value-0541/study/peers/inputs"
    for c in codes:
        sw = raw[c]["sw"]
        group = {"原杠杆组": peers[c]} if c in peers else {}
        scope = SCOPE.get(
            c, sw["l3_name"] + "：仅申万三级横截面；规模、周期和杠杆未匹配"
        )
        source = str(older) if group else None
        ref = planned / (c + ".json")
        if ref.exists():
            anchor = read(ref)["facts"]
            group, scope, source = anchor["groups"], anchor["scope"], str(ref)
        if c == "000411.SZ":
            scope = "医药流通，原大型分销组；批零比、应收及短融续作不同"
        near = NEAR.get(c, [])
        members = [t for t in sw["peer_codes"] if t != c]
        selected = {
            c,
            *near,
            *members,
            *(t["code"] for rows in group.values() for t in rows),
        }
        universe.update(selected)
        jobs[c] = (
            dict(
                code=c,
                groups=group,
                scope=scope,
                near=near,
                members=members,
                model_version=VERSION,
                source=source,
            ),
            sorted(selected),
        )
    p = panel(dest, universe)
    for c, (facts, selected) in jobs.items():
        path = dest / "inputs" / (c + ".json")
        if not path.exists():
            atomic_json(
                path,
                dict(
                    panel=str(dest / "panel.json"),
                    facts=dict(
                        facts,
                        days=p["days"],
                        market=p["market"],
                        tapes={t: p["tapes"][t] for t in selected},
                    ),
                ),
            )
    compute(dest, codes, extension=value_v212_beta)
    return {c: read(dest / "results" / (c + ".json")) for c in codes}
