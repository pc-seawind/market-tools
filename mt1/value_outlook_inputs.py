"""V2.6：只读已登记的中报、三季报、逐表时钟和研报原始版本。"""

from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from statistics import median

from .research_work import read
from .value_financial_facts import DEBT, NONOP, WC, EBIT, TAX, CAPEX
from .value_note_statements import (
    BS,
    FIELDS,
    FACTOR,
    UNIT,
    TITLE,
    _rows,
    _number,
    _exclude,
    _record,
)


def quarter(text):
    """深交所年初到报告期末、上交所前三季度；只读当期列，保留页和原行。"""
    if "2026年第三季度报告" not in "".join(text.split())[:300]:
        raise ValueError("非2026年第三季度报告")
    lines = [
        (i, s)
        for i, page in enumerate(text.split("\f"), 1)
        for s in page.splitlines()
        if s.strip() and not re.fullmatch(r"\s*\d+(?:\s*/\s*\d+)?\s*", s)
    ]
    titles = []
    for i, (_, line) in enumerate(lines):
        title = "".join(line.split())
        match = TITLE.fullmatch(title.replace("年初到报告期末", ""))
        if match:
            titles.append((i, match[1], title))
    out, conflicts = {}, []
    for j, (start, table, title) in enumerate(titles):
        if table not in FIELDS:
            continue
        end = titles[j + 1][0] if j + 1 < len(titles) else len(lines)
        part = lines[start + 1 : end]
        pos = next(
            i for i, (_, s) in enumerate(part[:12]) if "项目" in "".join(s.split())
        )
        hdr = "".join("".join(s.split()) for _, s in part[: pos + 1])
        unit = UNIT.search(hdr)
        if not unit or re.search("币种[:：](?!人民币)", hdr):
            raise ValueError(hdr)
        if table == BS:
            period = "20260930"
            valid = re.search("期末余额.*期初余额|2026年0?9月30日.*2025年12月31日", hdr)
        else:
            period = "20260101-20260930"
            valid = (
                "年初到报告期末" in title
                and "本期发生额上期发生额" in hdr
                or re.search("2026年1[-—]9月.*2026年前三季度.*2025年前三季度", hdr)
            )
        if not valid:
            raise ValueError(hdr)
        found = {}
        data = [(p, s) for p, s in part[pos + 1 :] if "第三季度报告" not in s]
        for name, page, line, (raw, _) in _rows(data, table, False):
            u = "元/股" if "每股" in name else unit[1]
            value = _number(raw)
            cell = dict(
                page=page,
                table=table,
                column=period,
                unit=u,
                row=name,
                raw=raw,
                value=float(value * FACTOR[u]) if value is not None else None,
                evidence=line,
            )
            _record(found, name, cell, conflicts)
        _exclude(table, found)
        for label, key in FIELDS[table].items():
            if label in found:
                out[key] = found[label]
        if table == BS:
            for label, key in (
                ("固定资产", "fixed"),
                ("在建工程", "construction"),
                ("无形资产", "intangibles"),
                ("所有者权益合计", "equity"),
            ):
                if label in found:
                    out[key] = found[label]
    return dict(cells=out, conflicts=conflicts)


def amounts(cells):
    return {
        k: cell["value"] if cell["value"] is not None else 0
        for k, cell in cells.items()
        if cell["value"] is not None or cell.get("excluded")
    }


REQUIRED = (
    *EBIT,
    *TAX,
    CAPEX,
    *DEBT,
    *NONOP,
    *WC,
    "c_cash_equ_end_period",
    "money_cap",
    "minority_int",
    "capital",
    "fixed",
    "intangibles",
    "equity",
    "use_right_assets",
    "revenue",
    "basic_eps",
    "diluted_eps",
    "n_income_attr_p",
    "n_income",
)


def stats(values):
    if not values:
        return dict(n=0, median=None, low=None, high=None, spread=None)
    mid = median(values)
    spread = (max(values) - min(values)) / abs(mid) if len(values) > 1 and mid else None
    return dict(
        n=len(values), median=mid, low=min(values), high=max(values), spread=spread
    )


def seller(rows, price_day, at):
    """同机构+财年仅取最新整条；同版异值不混用，留全部可见原行。"""
    versions = defaultdict(list)
    year = int(price_day[:4])
    for r in rows:
        x = r["raw"]
        name = "".join((x["org_name"] or "").split())
        if not name or not x["quarter"].endswith("Q4"):
            continue
        if (
            x["report_date"] > price_day.replace("-", "")
            or datetime.fromisoformat(r["first_seen_at"]) > at
        ):
            continue
        versions[name, x["quarter"][:4]].append(r)

    keys = ("op_rt", "np", "eps")
    result = {}
    for y in range(year, year + 4):
        selected = []
        for (org, fy), group in sorted(versions.items()):
            if fy != str(y):
                continue

            def version(row):
                x = row["raw"]
                return (
                    x["report_date"],
                    x["create_time"] or "",
                    datetime.fromisoformat(row["first_seen_at"]),
                )

            newest = max(map(version, group))
            same = [r["raw"] for r in group if version(r) == newest]
            conflict = len({tuple(x[k] for k in keys) for x in same}) > 1
            vals = {
                k: None
                if conflict or same[0][k] is None
                else same[0][k] * (1 if k == "eps" else 10000)
                for k in keys
            }
            selected.append(
                dict(
                    org=org,
                    versions=sorted(group, key=version, reverse=True),
                    conflict=conflict,
                    **vals,
                )
            )
        metrics = {k: stats([x[k] for x in selected if x[k] is not None]) for k in keys}
        full = [x["org"] for x in selected if all(x[k] is not None for k in keys)]
        result[str(y)] = dict(records=selected, full=full, **metrics)
    return result


def reports(db, code, day, at):
    cursor = db.execute(
        "SELECT source,first_seen_at,data FROM reports WHERE code=? "
        "AND fiscal_year BETWEEN ? AND ? ORDER BY report_date,first_seen_at,data",
        (code, int(day[:4]), int(day[:4]) + 3),
    )
    return seller(
        (dict(source=p, first_seen_at=t, raw=json.loads(x)) for p, t, x in cursor),
        day,
        at,
    )


def eligible(row):
    return bool(
        row["group"] == "new"
        and row.get("history")
        and row.get("bridge")
        and not row.get("conditional_history")
        and not row.get("conflict")
    )


def shares(book, day, cut, codes):
    out = {}
    for g in book["market"][day]:
        if "total_share" in g["missing"] or datetime.fromisoformat(g["seen"]) > cut:
            continue
        for path in g["paths"]:
            page = read(Path(path))
            if datetime.fromisoformat(page["fetched_at"]) > cut:
                continue
            for r in page["rows"]:
                if (
                    r["ts_code"] in codes
                    and r["trade_date"] == day.replace("-", "")
                    and r["total_share"]
                ):
                    out[r["ts_code"]] = dict(
                        raw=r,
                        unit="万股",
                        shares=round(r["total_share"] * 10000),
                        source=path,
                        first_seen_at=page["fetched_at"],
                    )
    return out


def build_item(
    code, frozen, note, relative, supplement, profile, capital, forecasts, cutoff, rates,
    *, prepared_quarter=None,
):
    day = frozen["asof"]
    if (
        relative["price_day"] != day.replace("-", "")
        or datetime.fromisoformat(relative["snapshot"]) > cutoff
    ):
        raise ValueError(f"{code} 相对锚不属于本次截点")
    paper = read(Path(note["evidence"]))
    doc = read(supplement / (code + ".json"))
    actions = [read(supplement / (k + ".json")) for k in profile.get("actions", [])]
    for source in [paper["document"], doc, *actions]:
        if (
            source["ann_date"] >= day.replace("-", "")
            or datetime.fromisoformat(source["first_seen_at"]) > cutoff
        ):
            raise ValueError(f"{code} 原件晚于截点：{source['source']}")
    if (
        note["period"] != "20260630"
        or paper["currency"] != "CNY"
        or paper["unit"] != "元"
    ):
        raise ValueError(f"{code} 非本期人民币中报")
    q = (
        quarter(Path(doc["text"]).read_text())
        if prepared_quarter is None else prepared_quarter
    )
    a = amounts(q["cells"])
    missing = [k for k in REQUIRED if k not in a]
    if q["conflicts"] or missing:
        raise ValueError(f"{code} 季报需另行补证：{missing} {q['conflicts']}")
    h = note["history"]
    h1 = amounts(paper["cells"])
    periods = {r["end_date"]: r for r in frozen["periods"]}
    ttm = a["revenue"] + periods["20251231"]["revenue"] - periods["20250930"]["revenue"]
    ebit = a["operate_profit"] + a["fin_exp_int_exp"] - sum(a[k] for k in EBIT[2:])
    gross_wc = sum(a[k] for k in WC[:6]) - sum(a[k] for k in WC[6:])
    facts = dict(
        day=day,
        code=code,
        profile=profile,
        price=frozen["current"]["close"],
        industry=note["industry"],
        shares=capital["shares"],
        periods=periods,
        history=h,
        h1_sales=h1["revenue"],
        project_h1=h1["ap_project"],
        sales=a["revenue"],
        ttm=ttm,
        ebit=ebit,
        tax=a["income_tax"] / a["total_profit"],
        capex=a[CAPEX],
        gross_wc=gross_wc,
        debt=sum(a[k] for k in DEBT),
        equity=a["equity"],
        cash=a["c_cash_equ_end_period"],
        money=a["money_cap"],
        nonop=sum(a[k] for k in NONOP),
        outside=a.get("oth_non_cur_fin_assets"),
        nci=a["minority_int"],
        interest=a["fin_exp_int_exp"],
        productive=a["fixed"] + a["intangibles"],
        rou=a["use_right_assets"],
        basic=a["basic_eps"],
        diluted=a["diluted_eps"],
        rates=rates,
        seller={
            y: {k: v for k, v in s.items() if k != "records"}
            for y, s in forecasts.items()
        },
        relative={
            k: relative.get(k)
            for k in (
                "industry",
                "adapter",
                "history",
                "peer",
                "windows",
                "gaps",
                "relative",
                "normal_parent",
                "anchors",
            )
        },
    )
    return dict(
        facts=facts,
        note=note,
        document=paper["document"],
        h1_cells=paper["cells"],
        q3=dict(document=doc, **q),
        actions=actions,
        share_source=capital,
        reports=forecasts,
        quote=frozen["current"],
        raw_sources=frozen["sources"],
        frozen_at=frozen["frozen_at"],
        source_times=frozen["fetched_by_table"],
        relative_original=relative,
    )
