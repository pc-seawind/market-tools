"""V2.11 按旧结果寻址；每家复用原三法和风险窗，不再跑旧模型。"""

from pathlib import Path
from . import value_joint_model, value_panel_model, value_v211_model
from .data import atomic_json
from .research_work import read
from .value_outlook import compute
from .value_range_report import csv_rows
from .value_v211_coverage import FOCUS, VERSION
from .value_v211_books import locations
from .value_range_debt import quoted

SCOPE = {
    "000680.SZ": "工程机械整机；徐工、柳工、中联、三一为多品种成熟整机参照，出口和挖机周期、信用销售不同。诺力偏仓储。全组含小市值，不视为纯推土机。",
    "000729.SZ": "啤酒；青啤、重啤、珠啤为成熟品牌参照。区域酒厂结构、淡旺季与提价阶段异质，上市壳和转型样本未剔除。业务参照不等于税盾样本。",
    "600309.SH": "聚氨酯；与小型聚醚及下游制品的资本强度不同。石化与新材料已占重要份额，乙烯技改投产期不同。宽组不等于一体化MDI。",
}
LOC = {
    "000680.SZ": (
        "18:8-16 20:10-12 20:41-55 21:4-46 22:19-24",
        "12:31-34 13:7-23 14:11",
    ),
    "000729.SZ": (
        "12:4-8 12:37-45 14:28-37 16:22-27 17:7-11 17:36 17:57 43:29-31 43:44 44:22 98:39-48 99:4-12 104:46-49 105:13-18 128:3-12",
        "7:5-8 9:12-35 9:56",
    ),
    "600309.SH": (
        "8:15-21 8:49-55 9:11-21 10:41-43 81:32-42 104:10 127:36-47 137:48-53 138:4-12 178:8-11",
        "6:39-41 7:5-23 7:43 11:39-44 12:6",
    ),
}


def operating_evidence(v, c):
    ref = v["recheck"]["items"][c]
    h = read(Path(ref["workpaper"]))
    if c == "600309.SH":
        path = Path(v["parent"]) / "focus" / (c + ".json")
        book = read(path)
        ck = read(Path(book["inputs"]))
    else:
        path = Path(ref["checks"])
        ck = read(path)
        book = None
    q = ck["q3"]
    hloc, qloc = LOC[c]
    return dict(
        original=ref,
        scope=SCOPE[c],
        h1=quoted(h["document"], locations(hloc)),
        h1_cells=h["cells"],
        split=h["proof"]["breakdown"],
        q3=quoted(q["document"], locations(qloc)),
        q3_cells=q["cells"],
        checks=str(path),
        book=book,
    )


def old_profiles(v, c):
    if c in v["condition"]["items"]:
        yield from read(Path(v["condition"]["items"][c]["source"]))["values"].items()
    else:
        yield c, v["items"][c]


def load_old(row):
    x = read(Path(row["inputs"]))["facts"]
    if "issuer" in x:
        x = x["issuer"]
    result = read(Path(row["result"]))
    model = x.pop("saved") if "saved" in x else result["extension"]
    return x, model, result


def diagnostic(c, key, r, x, model, result, sw):
    a = model["assumptions"]
    main = model["cases"]["基"]
    t = main["dcf"]
    b = r["paths"][0] if "paths" in r else main["bridge"]
    w, g = t["wacc"], t["g"]
    d = a["interest_base"]
    own = {k: p["beta"] for k, p in x["windows"].items()}
    peer = {k: p["median"] for k, p in x["windows"].items()}
    universe = [k for k in sw["peer_codes"] if k != c]
    missing = {
        k: [p for p in universe if p not in win["peers"]]
        for k, win in x["windows"].items()
    }
    old_grid = main["grid"]
    row = dict(
        code=c,
        key=key,
        price=x["price"],
        old_value=r["tests"]["基档"]["value"] if "paths" in r else t["value"],
        beta=a["beta"],
        cost_basis=a["discount_basis"],
        wacc=w,
        g=g,
        spread_bp=(w - g) * 10000,
        high_g_spread_bp=(w - x["rates"]["long"]) * 10000,
        terminal_weight=t["terminal_weight"],
        terminal_pv=t["terminal_pv"],
        explicit=t["explicit"],
        roic=t["roic"],
        retained=t["retained"],
        debt=d,
        cash=x["cash"],
        net_at_bridge=b["debt"] - b["balance"],
        weight=a["debt_weight"],
        market_weight=d / (d + x["market_equity"]),
        tax=a["tax"],
        kd=a["kd"],
        annual_interest=x["interest"] * 4 / 3 / d if d else None,
        individual=own,
        industry=peer,
        peer_leverage_n=len(x["levered"]),
        old_invalid=sum(t.get("value") is None for t in old_grid),
        old_nonpositive=sum(
            t["value"] <= 0 for t in old_grid if t.get("value") is not None
        ),
    )
    return dict(
        summary=row,
        industry=sw["l3_name"],
        members=universe,
        missing=missing,
        windows=x["windows"],
        risk_sample=x["risk_sample"],
        levered=x["levered"],
        existing_cost=result["cost"],
        assumptions=a,
        inputs=r["inputs"],
        result=r["result"],
        existing_cases={
            s: dict(grid=u["grid"], reason=u.get("reason"))
            for s, u in model["cases"].items()
        },
    )


def capital(dest, v, source):
    folder = dest / "cost"
    jobs, rows = [], []
    for c in v["recheck"]["base_codes"] + v["condition"]["codes"]:
        path = dest / "risk" / (c + ".json")
        if not path.exists():
            audit = {}
            for key, r in old_profiles(v, c):
                x, model, result = load_old(r)
                audit[key] = diagnostic(c, key, r, x, model, result, source[c]["sw"])
                if c not in FOCUS:
                    continue
                out = folder / "inputs" / (key + ".json")
                if not out.exists():
                    atomic_json(
                        out,
                        dict(
                            facts=dict(
                                code=key,
                                model_version=VERSION,
                                x=x,
                                a=model["assumptions"],
                                main=model["cases"]["基"],
                                old=r["tests"]["基档"]["value"],
                                old_tests=r["tests"],
                                relative=model["relative"],
                                paths=r["paths"],
                                project=r["project9"],
                            )
                        ),
                    )
            atomic_json(
                path,
                dict(
                    code=c,
                    profiles=audit,
                    macro=v["macro"],
                    series=[v["early"], v["risk"]],
                    sources=source[c]["sources"],
                    existing=v["capital"]["items"].get(c),
                    evidence=operating_evidence(v, c) if c in FOCUS else None,
                ),
            )
        data = read(path)
        rows.extend(a["summary"] for a in data["profiles"].values())
        if c in FOCUS:
            jobs.extend(data["profiles"])
    csv_rows(dest / "diagnostics.csv", rows)
    compute(
        folder,
        jobs,
        extension=value_panel_model,
        layers=(value_joint_model, value_v211_model),
    )
    results = {key: read(folder / "results" / (key + ".json")) for key in jobs}
    csv_rows(
        dest / "sensitivity.csv",
        [dict(key=k, **row) for k, z in results.items() for row in z["grid"]],
    )
    csv_rows(
        dest / "waterfall.csv",
        [dict(key=k, **z["effects"]) for k, z in results.items()],
    )
    return results


def comparisons(dest, results):
    from . import value_v211_compare

    folder = dest / "compare"
    for key, z in results.items():
        path = folder / "inputs" / (key + ".json")
        if path.exists():
            continue
        x = read(dest / "cost/inputs" / path.name)["facts"]["x"]
        sellers = read(dest / "forward/frozen" / (x["code"] + ".json"))["seller"]
        atomic_json(
            path,
            dict(
                facts=dict(
                    code=key,
                    model_version=VERSION,
                    x=x,
                    seller=sellers,
                    base=z["tests"]["基档"],
                )
            ),
        )
    compute(
        folder,
        list(results),
        extension=value_panel_model,
        layers=(value_joint_model, value_v211_compare),
    )
    return {k: read(folder / "results" / (k + ".json")) for k in results}
