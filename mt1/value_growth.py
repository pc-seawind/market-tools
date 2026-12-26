"""V2.2 研究专用。金额元、股数股；经营假设的变动单位为百分点。"""
import json
from datetime import date, datetime, timezone
from pathlib import Path
import sys

from .value_growth_pool import CUT, audit, inputs

DAY = date(2026, 12, 25)
YEARS = [2027, 2028, 2029]
T = (date(2029, 12, 31) - DAY).days / 365
# 三季报合并表：成本、四费之和、税前、税、少数损益。情景依次 Q4收入系数、
# Q4归母率%、量增%、价格/组合%、毛利差、费用率差、年初新增股%。
CASES = {
    "688195.SH": (
        (431779913.49, 16637986.22+49710082.24+80486102.73+10511118.78,
         145199808.69, 20643144.69, 28452433.12),
        (27.2931, 39.9116, 63.7225),
        [(0.8, 9, [10, 6, 3], [-5, -4, -3], -3, 1, 2),
         (1, 13, [30, 22, 15], [0, 0, 0], 0, -1, 0),
         (1.2, 15, [45, 32, 22], [3, 2, 1], 2, -2, 0)]),
    "600132.SH": (
        (6233617079.13, 2070590766.02+431689458.34+10833456.79-9039207.84,
         2930331658.67, 700031131.69, 1111039681.44),
        (18.1146, 19.0665, 20.0184),
        [(0.9, -4, [-6, -4, -2], [-2, -1, 0], -2, 1, 0),
         (0.95, -0.6, [-2, 0, 1], [0, 1, 1], 0, 0, 0),
         (1, 2, [2, 3, 2], [2, 2, 2], 1, -1, 0)])
}


def reverse(path, price, multiple, rate):
    factor = (1 + rate)**T
    end = path[-1]
    target = price * factor * end["shares"] / multiple
    start = path[0]
    growth = (target/start["profit"])**(1/3)-1 if start["profit"] > 0 else None
    required = []
    previous = start["sales"]
    for i, row in enumerate(path[1:], 1):
        profit = target if i == 3 else (
            start["profit"]*(1+growth)**i if growth is not None else None)
        margin = row["margin"]
        sales = profit/margin if margin > 0 and profit is not None else None
        required.append(dict(year=row["year"], profit=profit, sales=sales,
                             sales_growth=sales/previous-1 if sales and previous else None,
                             margin=profit/row["sales"] if profit is not None else None,
                             eps=profit/row["shares"] if profit is not None else None,
                             profit_gap=profit-row["profit"] if profit is not None else None))
        previous = sales
    terminal = end["eps"]*multiple if end["eps"] > 0 else None
    return dict(pe=multiple, rate=rate, years=T, terminal=terminal,
                pv=terminal/factor if terminal is not None else None,
                required=required, profit_cagr=growth,
                sales_cagr=(sales/start["sales"])**(1/3)-1 if sales else None)


def point(year, sales, profit, shares):
    return dict(year=year, sales=sales, profit=profit, shares=shares,
                margin=profit/sales, eps=profit/shares)


def scenario(actual, anchor, shares, price, lines, multiples, assumptions):
    scale, qmargin, volumes, mix, dg, de, dilution = assumptions
    q4 = anchor*scale
    qprofit = q4*qmargin/100
    sales, profit = actual
    path = [point(2026, sales+q4, profit+qprofit, shares)]
    cost, fees, pretax, tax, minority = lines
    gross = 1-cost/sales
    expense = fees/sales
    other = pretax/sales-gross+expense
    tax_rate = tax/pretax
    minority_rate = minority/(pretax-tax)
    margin = (gross+dg/100-expense-de/100+other)*(1-tax_rate)*(1-minority_rate)
    for year, volume, asp in zip(YEARS, volumes, mix, strict=True):
        units = path[-1]["sales"]*volume/100
        pricing = (path[-1]["sales"]+units)*asp/100
        revenue = path[-1]["sales"]+units+pricing
        shares *= 1+dilution/100
        path.append(dict(point(year, revenue, revenue*margin, shares),
                         volume_delta=units, mix_delta=pricing))
    return dict(actual_9m=actual, q4_sales=q4, q4_profit=qprofit, assumptions=assumptions,
                gross=gross+dg/100, expense=expense+de/100, other=other,
                tax=tax_rate, minority=minority_rate, path=path,
                grid=[reverse(path, price, pe, rate)
                      for pe in multiples for rate in (0, .08, .12, .16)])


def reported(rows, end):
    pairs = {(r["revenue"], r["n_income_attr_p"]) for r in rows
             if r["end_date"] == end and max(r["ann_date"], r["f_ann_date"]) <= "20261225"}
    pair, = pairs
    return pair


# 开发取证登记：原 PDF 本地写完时刻，非公告时间，不在运行期扫描文件。
PDF = {
    "688195.SH": {
        "1225531148.pdf": ("2026-08-29", "2026-12-26T13:35:33.830387+08:00"),
        "1225619065.pdf": ("2026-10-24", "2026-12-26T13:35:35.724425+08:00"),
    },
    "600132.SH": {"beer.pdf": ("2026-10-30", "2026-12-26T13:35:55.085811+08:00")},
}


def unavailable(seen, at):
    if at.utcoffset() is None:
        raise ValueError("研究时点须有时区")
    gaps = []
    for key, stamp in seen.items():
        try:
            t = datetime.fromisoformat(stamp) if stamp else None
        except ValueError:
            gaps.append(key + " 首见时间格式错误")
            continue
        if t is None or t.utcoffset() is None:
            gaps.append(key + " 首见未知")
        elif t > at:
            gaps.append(key + " 尚不可见")
    return gaps


def sample(root, code, *, at, cached=None):
    raw = root / "value-f559/r2/raw"
    folder = raw if code == "688195.SH" else root/"value-v2/evidence/raw/2026-12-14"
    income = json.loads((folder/f"income-{code}.json").read_text())
    def values(end):
        return reported(income["rows"], end)

    quote = json.loads((raw/f"daily_basic-{code}.json").read_text())
    seen = {"income": income.get("fetched_at"), "quote": quote.get("fetched_at")}
    seen.update({name: stamp for name, (_, stamp) in PDF[code].items()})
    if cached is not None:
        seen.update(cache_income=cached.get("income_seen"), cache_quote=cached.get("quote_seen"))
    gaps = unavailable(seen, at)
    if at < CUT:
        gaps.append("原冻结尚不可见")
    meta = dict(research_at=at.isoformat(), seen=seen, gaps=gaps,
                disclosures={k: v[0] for k, v in PDF[code].items()})
    if gaps:
        return meta
    if cached is not None:
        return {**cached, **meta}
    price, shares = next((r["close"], r["total_share"]*10000) for r in quote["rows"]
                         if r["trade_date"] == "20261225")
    actual = values("20260930")
    anchor = (actual[0]-values("20260630")[0] if code == "688195.SH"
              else values("20251231")[0]-values("20250930")[0])
    lines, multiples, cases = CASES[code]
    return dict(**meta, price=price, income_seen=income["fetched_at"], quote_seen=quote["fetched_at"],
                cases={name: scenario(actual, anchor, shares, price, lines, multiples, a)
                       for name, a in zip(["熊", "基", "牛"], cases, strict=True)})


if __name__ == "__main__":
    root, dest = map(Path, sys.argv[1:])
    dest.mkdir()
    at = datetime.now(timezone.utc)
    pool, rows = inputs(root)
    for name, data in [
        ("pool", {c: audit(*args) for c, args in pool.items()}),
        ("seller", rows),
        ("sample", {c: sample(root, c, at=at) for c in CASES}),
    ]:
        (dest/f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
