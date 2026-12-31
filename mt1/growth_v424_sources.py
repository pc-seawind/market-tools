"""424 独立归集。仅 collect 显式联网；成功页、已登记截面均直接复用。"""

import csv
import json
from datetime import datetime
from pathlib import Path

from .data import atomic_json
from .growth_v423_sources import DOC as OLD, calendar, member, table, FIELDS
from .research_work import lock, read
from .value_evidence import fetch

DOC = Path("docs/growth-v424")
ROOT = Path.home() / "work/data/market-tools/growth-v424"
FREEZE = "20261229"
EXTRA = dict(
    income="fin_exp,biz_tax_surchg,income_tax,assets_impair_loss,credit_impa_loss",
    balancesheet="inventories,accounts_receiv,prepayment,goodwill",
    cashflow="depr_fa_coga_dpba,amort_intang_assets,lt_amort_deferred_exp,c_fr_sale_sg",
)
URL = dict(income=33, balancesheet=36, cashflow=44)


def save(name, rows):
    rows = list(rows)
    target = DOC / (name + ".csv")
    tmp = target.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)
    tmp.replace(target)


def roster():
    candidates = table(OLD / "候选.csv")
    old = {r["code"] for r in candidates}
    pool = {r["code"] for r in candidates if r["layer"] != "观察"}
    for r in table(OLD / "行业区间.csv"):
        c = r["ts_code"]
        if c in pool:
            layer = "原库"
        elif c in old:
            layer = "旧观察排除"
        elif int(c[:6]) % 3 == 0 or r["industry"] == "850952.SI":
            layer = "新增"
        else:
            layer = "未抽中"
        for y in range(2013, 2025):
            cut = calendar(y)
            reason = (
                ""
                if member(r, cut)
                else (
                    "上市日缺"
                    if not r["list_date"]
                    else "未上市"
                    if r["list_date"] > cut
                    else "已退市"
                    if r["delist_date"] and r["delist_date"] <= cut
                    else "区间外"
                )
            )
            yield dict(code=c, year=y, cut=cut, layer=layer, reason=reason, **r)


def collect():
    plan = ROOT / "plan.json"
    if not plan.exists():
        rows = list(roster())
        save("名单", rows)
        codes = {
            r["code"]
            for r in rows
            if not r["reason"] and r["layer"] in ("原库", "新增")
        }
        codes.update(
            c
            for c in read(OLD.parent / "growth-v421/输入.json")
            if not c.endswith(".HK")
        )
        atomic_json(plan, sorted(codes))
    codes = read(plan)
    print(len(codes), flush=True)
    for typ in ("1", "4"):
        for code in codes:
            for api, extra in EXTRA.items():
                page = ROOT / "source" / f"{code}-{typ}-{api}.json"
                if page.exists():
                    continue
                if 7 <= datetime.now().hour < 22:
                    raise RuntimeError("避开主链，夜间再续")
                params = dict(
                    ts_code=code,
                    report_type=typ,
                    start_date="20110101",
                    end_date=FREEZE,
                    fields="ts_code,end_date,report_type,ann_date,f_ann_date,"
                    + FIELDS[api]
                    + ","
                    + extra,
                )
                d = fetch(page, api, **params)
                print(
                    page.name,
                    len(d["rows"]),
                    d["has_more"],
                    d["fetched_at"],
                    flush=True,
                )


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        collect()


def register():
    """原字段优先沿用 423，扩展时间和投影另记 request；同日冲突留给截面处理。"""
    pages = []
    codes = read(ROOT / "plan.json")
    versions = []
    q3 = []
    current = read(OLD.parent / "growth-v421/输入.json")
    old_ids = set()
    for i, r in enumerate(table(OLD / "版本原值.csv"), 2):
        if r["code"] not in codes:
            continue
        old_ids.add(r["request"])
        versions.append(dict(id=f"423:{i}", **r))
    pages.extend(
        dict(origin="423", **r)
        for r in table(OLD / "页回执.csv")
        if r["request"] in old_ids
    )
    for code in codes:
        for typ in ("1", "4"):
            for api in EXTRA:
                p = ROOT / "source" / f"{code}-{typ}-{api}.json"
                d = read(p)
                url = f"https://tushare.pro/document/2?doc_id={URL[api]}"
                info = dict(
                    request=d["request_id"], api=api, seen=d["fetched_at"], url=url
                )
                pages.append(
                    dict(
                        origin="424",
                        source=str(p.relative_to(ROOT.parent)),
                        **info,
                        params=json.dumps(d["params"]),
                        rows=len(d["rows"]),
                        more=d["has_more"],
                    )
                )
                for i, r in enumerate(d["rows"], 1):
                    end = r["end_date"]
                    if code in current and end == "20260930" and typ == "1":
                        ann, real = r["ann_date"], r["f_ann_date"]
                        q3.append(
                            dict(
                                id=f"Q:{len(q3) + 2}",
                                code=code,
                                typ=typ,
                                clock=max(ann, real or ann) if ann else None,
                                row=i,
                                unit="CNY",
                                **info,
                                **r,
                            )
                        )
                    if not end.endswith("1231") or not "2011" <= end[:4] <= "2025":
                        continue
                    ann, real = r["ann_date"], r["f_ann_date"]
                    versions.append(
                        dict(
                            id=f"424:{len(versions) + 2}",
                            code=r["ts_code"],
                            year=end[:4],
                            end=end,
                            ann=ann,
                            actual=real,
                            clock=max(ann, real or ann) if ann else None,
                            typ=r["report_type"],
                            row=i,
                            unit="CNY",
                            **info,
                            **{
                                k: r[k]
                                for k in (FIELDS[api] + "," + EXTRA[api]).split(",")
                            },
                        )
                    )
    save("原始版本", versions)
    save("请求", pages)
    save("中期原行", q3)
