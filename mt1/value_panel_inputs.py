"""冻结输入的旁路投影。日期、时钟和累计源原行单列，不改 V2.5/6。"""

from collections import defaultdict
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from statistics import median

from .data import atomic_json
from .research_work import read
from .review_time import instant
from .value_note_calculation import calculate
from .value_note_source import now
from .value_outlook_inputs import seller


def supplement(row, edit, path):
    if path.exists():
        return read(path)["row"]
    paper = read(Path(row["evidence"]))
    cells = paper["cells"]
    if row.get("conditional_history") or row.get("conflict"):
        raise ValueError("不得从条件或冲突历史晋级")

    def add(key, label, raw, value, col="期末", excluded=None):
        cells[key] = dict(
            table=edit["table"],
            page=edit["page"],
            row=label,
            unit="元",
            raw=raw,
            value=value,
            column=col,
            excluded=excluded,
            evidence=edit["basis"],
        )

    if "cash" in edit:
        for j, pre in enumerate(("opening.", "")):
            excluded = sum(v[j] for v in edit["cash"].values())
            if (
                abs(
                    cells[pre + "money_cap"]["value"]
                    - edit["equivalents"][j]
                    - excluded
                )
                > 0.005
            ):
                raise ValueError("两期受限差额未闭合")
        for name, (_, end) in edit["cash"].items():
            add("excluded_cash." + name, name, f"{end:,.2f}", end)
        add("excluded_total", "受限合计", f"{excluded:,.2f}", excluded)
    elif "available" in edit:
        if abs(sum(edit["available"]) - cells["money_cap"]["value"]) > 0.005:
            raise ValueError("可用分项未闭合")
        add("excluded_total", "现等差额", "", None, excluded=edit["basis"])
    elif "supplier" in edit:
        for pre, amount, col in zip(
            ("opening.", ""), edit["supplier"], ("期初", "期末"), strict=True
        ):
            add(pre + "ap_total", "合计", f"{amount:,.2f}", amount, col)
            add(pre + "ap_operating", "供应商货款", f"{amount:,.2f}", amount, col)
            add(
                pre + "ap_project", "工程设备款（未另列）", "", None, col, edit["basis"]
            )
    else:
        if abs(sum(edit["reconcile"]) - cells["n_cashflow_act"]["value"]) > 0.005:
            raise ValueError("经营现金流未闭合")
        cells["lt_amort_deferred_exp"]["excluded"] = edit["basis"]
        for pre in ("opening.", ""):
            parts = cells[pre + "ap_operating"]["components"]
            cells[pre + "ap_other"] = next(p for p in parts if p["row"] == "其他")
    result = calculate(paper)
    h, b = (
        row.get("history") or result["history"],
        row.get("bridge") or result["bridge"],
    )
    gaps = (
        result["conflicts"]
        + result["bridge_issues"]
        + result["missing"]
        + result["missing_bridge"]
    )
    updated = dict(
        row,
        evidence=str(path),
        history=h,
        bridge=b,
        conflict=bool(gaps),
        complete=not result["missing"],
        gaps=gaps,
        status="独立补证双齐" if h and b else "独立补证待核",
    )
    paper.update(
        result, row=updated, parent=row["evidence"], edit=edit, reviewed_at=now()
    )
    atomic_json(path, paper)
    return updated


def market(panel, universe, cut):
    """12/24截止。股票和指数采用供应商同日涨跌幅（百分点），不拼接停牌两端。"""
    days = read(panel / "sessions.json")
    index = panel / ("index_daily-" + days[-1] + ".json")
    data = read(index)
    market = {r["trade_date"]: float(r["pct_chg"]) for r in data["rows"]}
    samples = defaultdict(list)
    clocks = {str(index): data["fetched_at"]}
    for d in days:
        p = panel / f"daily-{d}.json"
        page = read(p)
        clocks[str(p)] = page["fetched_at"]
        for r in page["rows"]:
            if (
                r["ts_code"] in universe
                and r["pct_chg"] is not None
                and float(r["vol"]) > 0
            ):
                samples[r["ts_code"]].append((d, market[d], float(r["pct_chg"])))
    if days[-1] >= "20261225" or any(instant(t) > cut for t in clocks.values()):
        raise ValueError("风险窗口晚于截点")
    return dict(
        index="000300.SH", unit="百分点", days=days, samples=samples, clocks=clocks
    )


def slope(rows):
    if not rows:
        return None
    mean = sum(r[1] for r in rows) / len(rows)
    ss = sum((m - mean) ** 2 for _, m, _ in rows)
    return sum((m - mean) * s for _, m, s in rows) / ss if ss else None


def comparison(market, sw, code, contemporaries):
    sample = market["samples"][code]
    latest = [r for r in sample if r[0] >= market["days"][-60]]
    peers = []
    for c in sw["peer_codes"]:
        if c == code:
            continue
        rows = market["samples"].get(c, [])
        peers.append(dict(code=c, n=len(rows), beta=slope(rows)))
    comparable = [
        v["beta"]
        for v in peers
        if v["n"] == len(market["days"]) and v["beta"] is not None
    ]
    returns = []
    for c, other in contemporaries.items():
        if (
            c == code
            or not sw["l3_code"]
            or other.get("sw", {}).get("l3_code") != sw["l3_code"]
        ):
            continue
        for period in other["periods"]:
            if period["end_date"] == "20251231" and period.get("roic") is not None:
                returns.append(
                    dict(code=c, ann=period["ann_date"], roic=period["roic"] / 100)
                )
    return dict(
        industry=sw["l3_name"],
        l3=sw["l3_code"],
        n=len(sample),
        beta=slope(sample),
        short=slope(latest),
        short_n=len(latest),
        peers=peers,
        peer_n=len(comparable),
        peer_beta=median(comparable) if len(comparable) >= 3 else None,
        capital=returns,
        peer_roic=median(v["roic"] for v in returns) if len(returns) >= 3 else None,
    )


def accumulated(root, folder, pool, cut):
    """按原始行复用最早首见；旧库未纳入的空机构另从已登记页保留。"""
    rows = defaultdict(dict)

    def include(path, seen, raw, origin):
        if raw["ts_code"] not in pool or instant(seen) > cut:
            return
        key = json.dumps(raw, sort_keys=True)
        tab = rows[raw["ts_code"]]
        if key not in tab or instant(seen) < instant(tab[key]["first_seen_at"]):
            tab[key] = dict(
                raw=raw,
                source=str(path),
                first_seen_at=seen,
                origin=origin,
                currency="CNY",
                unit="万元/万元/元每股",
            )

    with closing(sqlite3.connect(f"file:{root}/forecasts.db?mode=ro", uri=True)) as db:
        for source, t, data in db.execute(
            "SELECT source,first_seen_at,data FROM reports"
        ):
            include(source, t, json.loads(data), "累计库")
        paths = [Path(p) for (p,) in db.execute("SELECT source FROM pages")]
    for path in paths + sorted(folder.glob("2*.json")):
        page = read(path)
        for raw in page["rows"]:
            include(
                path,
                page["fetched_at"],
                raw,
                "历史补录" if path.parent == folder else "原页",
            )
    return {c: list(v.values()) for c, v in rows.items()}


def revisions(rows, day, cut):
    records, omitted = [], []
    for row in rows:
        r = row["raw"]
        if instant(row["first_seen_at"]) > cut or r["report_date"] > day.replace(
            "-", ""
        ):
            continue
        if (row["currency"], row["unit"]) != ("CNY", "万元/万元/元每股"):
            omitted.append(dict(row, reason="币种或单位不同"))
        elif not (r["org_name"] or "").strip() or not (r["quarter"] or "").endswith(
            "Q4"
        ):
            omitted.append(dict(row, reason="空机构或非全年"))
        else:
            records.append(row)
    result = seller(records, day, cut)
    for days in (30, 90):
        prior = seller(records, day, cut - timedelta(days=days))
        for fy, entry in result.items():
            old = {r["org"]: r for r in prior[fy]["records"]}
            for r in entry["records"]:
                before = old.get(r["org"])
                r[f"pair_{days}d"] = (
                    None
                    if not before
                    else dict(
                        base=before["versions"][0],
                        changes={
                            k: (r[k] - before[k]) / abs(before[k])
                            if before[k] and r[k] is not None
                            else None
                            for k in ("op_rt", "np", "eps")
                        },
                    )
                )
    return result, omitted
