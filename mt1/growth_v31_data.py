"""离线从授权缓存构建财务状态。每年 12/28 截断公告，不能把历史回补当实时归档。"""

import gzip
import json
import sys
from pathlib import Path

FIELDS = {
    "income": ["revenue", "n_income_attr_p"],
    "cashflow": ["n_cashflow_act", "c_pay_acq_const_fiolta"],
    "balancesheet": ["inventories"],
}
HELD = {
    "603986.SH": "兆易创新",
    "001309.SZ": "德明利",
    "688195.SH": "腾景科技",
    "301511.SZ": "德福科技",
    "601138.SH": "工业富联",
    "688256.SH": "寒武纪",
}


def as_of(rows, year, mmdd, fields):
    candidates = {}
    for d in rows:
        if d["report_type"] != "1" or d["end_date"] != f"{year}{mmdd}":
            continue
        if not d["ann_date"]:
            continue
        effective = max(d["ann_date"], d["f_ann_date"] or d["ann_date"])
        if effective <= f"{year}1228":
            candidates.setdefault(effective, set()).add(tuple(d[k] for k in fields))
    if not candidates:
        return None
    date = min(candidates)
    if len(candidates[date]) != 1:
        return None
    values = next(iter(candidates[date]))
    if None in values:
        return None
    return date, values


def read_panel(root, raw):
    files = {}
    for api in FIELDS:
        for p in sorted(raw.glob(f"2026-12-*/{api}-*.json")):
            if p.parent.name > "2026-12-28":
                continue
            code = p.stem.split("-")[1]
            if code not in HELD:
                files.setdefault(code, {})[api] = p
        for code in HELD:
            files.setdefault(code, {})[api] = root / "history" / f"{code}-{api}.json"
    panel = {}
    for code, paths in files.items():
        if paths.keys() != FIELDS.keys():
            continue
        tables = {k: json.loads(p.read_text()) for k, p in paths.items()}
        years = {}
        for year in range(2022, 2027):
            records = [
                as_of(tables[k]["rows"], year, "0930", fields)
                for k, fields in FIELDS.items()
            ]
            records.append(as_of(tables["income"]["rows"], year, "0630", ["revenue"]))
            if None in records:
                continue
            (rev, np), (cfo, cap), (inv,), (half,) = [x[1] for x in records]
            if min(rev, rev - half, inv) <= 0:
                continue
            years[str(year)] = dict(
                sales=rev,
                q3=rev - half,
                inventory=inv,
                profit=np,
                cfo=cfo,
                capex=cap,
                dates=[e[0] for e in records],
            )
        panel[code] = dict(
            years=years,
            source={
                k: dict(file="/".join(p.parts[-2:]), seen=tables[k]["fetched_at"])
                for k, p in paths.items()
            },
        )
    return panel


def transition(data, year):
    cur = data.get(str(year))
    old = data.get(str(year - 1))
    if cur is None or old is None:
        return None
    s = cur["sales"]
    g = s / old["sales"] - 1
    return dict(
        year=year,
        sales=s,
        features=[
            g,
            cur["q3"] / old["q3"] - 1 - g,
            cur["inventory"] / s,
            cur["inventory"] / s - old["inventory"] / old["sales"],
            cur["profit"] / s,
            (cur["cfo"] - cur["capex"]) / s,
        ],
    )


def batches(panel):
    for y in [2024, 2025, 2026]:
        train = []
        tests = []
        for code, item in panel.items():
            data = item["years"]
            for t in range(2023, y + 1):
                row = transition(data, t)
                if not row:
                    continue
                row["ticker"] = code
                if t == y:
                    tests.append(row)
                elif code not in HELD:
                    nxt = transition(data, t + 1)
                    if nxt:
                        nf = nxt["features"]
                        row["outcome"] = [
                            nf[0],
                            nf[4] - row["features"][4],
                            nf[5] - row["features"][5],
                        ]
                        train.append(row)
        # 不给模型未来披露；本轮只发布持股预测，其他样本仅用于已过期的历史误差。
        if y == 2026:
            tests = [r for r in tests if r["ticker"] in HELD]
        for i in range(0, len(tests), 160):
            yield f"panel-{y}-{i}", dict(train=train, targets=tests[i : i + 160])


if __name__ == "__main__":
    root = Path(sys.argv[1])
    panel = read_panel(root, Path(sys.argv[2]))
    with gzip.open(root / "panel.json.gz", "wt") as f:
        json.dump(panel, f)
    print(len(panel), {k: list(panel[k]["years"]) for k in HELD})
    print([(key, len(x["train"]), len(x["targets"])) for key, x in batches(panel)])
