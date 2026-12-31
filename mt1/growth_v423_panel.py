"""公告版本、历史抽样和按起点构造预测输入。"""

import re
import json
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from .growth_v423_sources import (
    DATA,
    DOC,
    SRC,
    OLD,
    FIELDS,
    table,
    save,
    calendar,
    select,
    read,
)
from .research_work import lock


def hk():
    quarters = table(DOC.parent / "growth-v420/r2/港股季度.csv")
    extra = []
    for r in table(OLD.parent / "path/hk-annual.csv"):
        mi = r["ticker"] == "01810.HK"
        y = int(r["end"][:4]) - int(not mi)
        text = (
            DATA.parent
            / ("growth-v411" if y < 2025 else "growth-v31")
            / "hk"
            / (("mi" if mi else "ln") + str(y)[2:] + ".txt")
        ).read_text()
        at = (
            r["ann"]
            if "/" not in r["ann"]
            else datetime.strptime(r["ann"], "%d/%m/%Y %H:%M").strftime("%Y%m%d")
        )

        def value(label, idx=0, unit=1000):
            matches = [
                (i, j, s)
                for i, p in enumerate(text.split("\f"), 1)
                for j, s in enumerate(p.split("\n"), 1)
                if re.match(r"^\s*" + label + r"\s+\(?[0-9,]+", s, re.I)
            ]
            i, j, line = matches[-1]
            v = re.findall(r"[0-9][0-9,.]*", line)[idx]
            extra.append(
                dict(
                    code=r["ticker"],
                    end=r["end"],
                    ann=r["ann"],
                    seen=r["seen"],
                    url=r["source"],
                    page=i,
                    line=j,
                    original=line.strip(),
                    index=idx,
                    unit=unit,
                    amount=v,
                )
            )
            return float(v.replace(",", "")) * unit

        a = value("Total assets")
        cash = value("Cash and cash equivalents")
        lia = value("Total liabilities")
        if not mi:
            cap = sum(
                value(s)
                for s in (
                    "Purchase of property, plant and equipment",
                    "Payment for construction-in-progress",
                    "Payment for intangible assets",
                )
            )
        elif y >= 2024:
            cap = value("Total +(?:3,528.9|5,178.3)", 2, 1e6)
        elif y == 2023:
            by_q = {
                i["q"]: float(i["capex"]) for i in quarters if i["code"] == r["ticker"]
            }
            cap = sum(by_q[f"2023Q{n}"] for n in range(1, 5))
        else:
            cap = None
        yield dict(
            code=r["ticker"],
            year=y,
            end=r["end"],
            api="HK",
            url=r["source"],
            ann=r["ann"],
            clock=at,
            seen=r["seen"],
            typ=1,
            unit=r["currency"],
            revenue=r["s"],
            operate_profit=r["core"],
            oper_cost=-float(r["c"]),
            rd_exp=-float(r["rd"]),
            admin_exp=-float(r["admin"]),
            sell_exp=-float(r["selling"]),
            total_assets=a,
            money_cap=cash,
            acct_payable=r["ap"],
            total_hldr_eqy_inc_min_int=a - lia,
            n_cashflow_act=r["cfo"],
            c_pay_acq_const_fiolta=cap,
        )
    save("港股增补", extra)


def raw():
    docs = table(OLD / "registry.csv")
    plan = read(DATA / "plan.json")
    files = [DATA.parent / r["source"] for r in docs]
    for c in plan["revisions"]:
        for api in FIELDS:
            if c not in plan["legacy"]:
                files.append(SRC / (c + "-" + api + ".json"))
            files.append(SRC / (c + "-" + api + "-4.json"))
    pages = []
    for p in files:
        d = read(p)
        api = d["api"]
        url = (
            "https://tushare.pro/document/2?doc_id="
            + dict(income="33", cashflow="44", balancesheet="36")[api]
        )
        keys = [
            k for k in FIELDS[api].split(",") if k in d["params"]["fields"].split(",")
        ]
        pages.append(
            dict(
                source=str(p.relative_to(DATA.parent)),
                api=api,
                request=d["request_id"],
                seen=d["fetched_at"],
                url=url,
                rows=len(d["rows"]),
                more=d["has_more"],
                params=json.dumps(d["params"]),
            )
        )
        if not keys:
            continue
        seen = set()
        for i, r in enumerate(d["rows"], 1):
            end = r["end_date"]
            if not end.endswith("1231") or not "2016" <= end[:4] <= "2025":
                continue
            ann, f = r["ann_date"], r["f_ann_date"]
            fields = {k: r[k] for k in keys}
            key = (end, r["report_type"], ann, f, *fields.values())
            if key in seen:
                continue
            seen.add(key)
            yield dict(
                code=r["ts_code"],
                year=int(end[:4]),
                end=end,
                api=api,
                url=url,
                ann=ann,
                actual=f,
                clock=max(ann, f or ann) if ann else None,
                seen=d["fetched_at"],
                typ=r["report_type"],
                request=d["request_id"],
                row=i,
                unit="CNY",
                **fields,
            )
    for p in [
        *sorted(SRC.glob("850*.json")),
        SRC / "out.json",
        *sorted((DATA.parent / "value-v2/evidence/raw/2026-12-29").glob("sw-*.json")),
    ]:
        d = read(p)
        pages.append(
            dict(
                source=str(p.relative_to(DATA.parent)),
                api=d["api"],
                request=d["request_id"],
                seen=d["fetched_at"],
                url="https://tushare.pro/document/2?doc_id=335",
                rows=len(d["rows"]),
                more=d["has_more"],
                params=json.dumps(d["params"]),
            )
        )
    save("页回执", pages)
    yield from hk()


def candidates():
    rows = table(DOC / "行业区间.csv")
    chosen = list(select(rows))
    yield from chosen
    present = {(r["code"], r["year"]) for r in chosen}
    basic = read(
        Path.home()
        / ".homespace/cache/market-tools/stock_basic/49826eb8b84d85d4a94c11b9fa01dced.json"
    )
    dates = {
        r[0]: r[basic["data"]["fields"].index("list_date")]
        for r in basic["data"]["items"]
    }
    dates.update({"00992.HK": "19940214", "01810.HK": "20180709"})
    old = {r["ticker"]: r["group"] for r in table(OLD / "annual.csv")}
    old.update({"00992.HK": "整机", "01810.HK": "终端车"})
    for c, g in old.items():
        for y in range(2017, 2025):
            if (c, y) not in present:
                yield dict(
                    code=c,
                    year=y,
                    cut=calendar(y),
                    group=g,
                    rank=None,
                    layer="观察",
                    list_date=dates[c],
                    delist=None,
                )


def snapshot(rows, cut, latest):
    vals = {}
    used = []
    for k in ",".join(FIELDS.values()).split(","):
        data = [
            r
            for r in rows
            if r[k]
            and r["clock"]
            and r["clock"] <= cut
            and (r["typ"] == "1" or (latest and r["typ"] == "4"))
        ]
        if not data:
            continue
        stamp = (max if latest else min)(r["clock"] for r in data)
        numbers = {float(r[k]) for r in data if r["clock"] == stamp}
        if len(numbers) != 1:
            return None, "同日冲突:" + k
        vals[k] = numbers.pop() / 1e8
        used.append(stamp)
    for k in (
        "revenue",
        "operate_profit",
        "oper_cost",
        "n_cashflow_act",
        "c_pay_acq_const_fiolta",
        "total_assets",
        "money_cap",
        "acct_payable",
        "total_hldr_eqy_inc_min_int",
    ):
        if k not in vals:
            return None, "缺版:" + k
    a = vals["total_assets"]
    s = vals["revenue"]
    cap = a - vals["money_cap"] - vals["acct_payable"]
    if min(s, cap) <= 0:
        return None, "收入或资本非正"
    return dict(
        at=max(used),
        s=s,
        op=vals["operate_profit"],
        cash=vals["n_cashflow_act"] - vals["c_pay_acq_const_fiolta"],
        cap=cap,
        gm=1 - vals["oper_cost"] / s,
        lev=1 - vals["total_hldr_eqy_inc_min_int"] / a,
        ap=vals["acct_payable"] / s,
        rd=vals["rd_exp"] / s if "rd_exp" in vals else None,
        fee=(vals["admin_exp"] + vals["sell_exp"]) / s
        if "admin_exp" in vals and "sell_exp" in vals
        else None,
    ), ""


def prepare():
    by = defaultdict(list)
    for r in table(DOC / "版本原值.csv"):
        by[r["code"], int(r["year"])].append(r)
    events = table(DOC.parent / "growth-v40/scope.csv") + table(DOC / "边界.csv")
    for o in table(DOC / "候选.csv"):
        c, y, cut = o["code"], int(o["year"]), o["cut"]
        if o["list_date"] > cut:
            reason = "尚未上市"
        elif o["list_date"] > str(y - 1) + "0101":
            reason = "上市短"
        elif any(
            r["ticker"] == c and int(r["year"]) == y and r["public_by"] <= cut
            for r in events
        ):
            reason = "起点重组"
        elif c == "000927.SZ" and cut >= "20201203":
            reason = "主营已置出"
        else:
            reason = ""
        prev, ep = snapshot(by[c, y - 1], cut, True)
        anchor, ea = snapshot(by[c, y], cut, True)
        reason = reason or ea or ep
        path = []
        for h in range(1, 6):
            row, error = snapshot(by[c, y + h], "20261229", False)
            if row:
                path.append(row)
            if h not in (1, 3, 5):
                continue
            maturity = calendar(y + h)
            end = str(y + h) + "1231"
            if reason:
                status = reason
            elif maturity > "20261229":
                status = "未成熟"
            elif o["delist"] and o["delist"] <= end:
                status = "退市删失"
            elif any(r["ticker"] == c and y < int(r["year"]) <= y + h for r in events):
                status = "跨重组"
            elif len(path) < h:
                status = "删失:" + (error or "中间缺版")
            else:
                status = "可比"
            meta = dict(**o, h=h, status=status, eligible=not reason, maturity=maturity)
            if status == "可比":
                meta["label"] = max([maturity] + [v["at"] for v in path])
            yield dict(
                meta=meta,
                prev=prev,
                anchor=anchor,
                path=path[:] if status == "可比" else [],
            )


if __name__ == "__main__":
    with lock(DATA, blocking=False):
        save("候选", candidates())
        save("版本原值", raw())
