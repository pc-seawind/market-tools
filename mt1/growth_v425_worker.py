"""随424分片层传送。原库只投影新增栏，避免重做已登记的截面。"""

from collections import defaultdict

if __package__:
    from .growth_v424_worker import calculate as base24
else:
    base24 = calculate  # noqa: F821  分片前置层

EXTRA25 = (
    "contract_liab",
    "adv_receipts",
    "contract_assets",
    "r_and_d",
    "cip",
    "cip_total",
    "fix_assets",
    "fix_assets_total",
    "invest_income",
    "fv_value_chg_gain",
    "asset_disp_income",
    "oth_income",
)


def extras25(rows, cut, year):
    vals, refs, conflict = {}, [], []
    for k in EXTRA25:
        vis = [
            r
            for r in rows
            if r["clock"]
            and r["clock"] <= cut
            and r["typ"] in ("1", "4")
            and r[k] not in (None, "")
        ]
        vals[k] = None
        if not vis:
            continue
        latest = max(r["clock"] for r in vis)
        same = [r for r in vis if r["clock"] == latest]
        if len({float(r[k]) for r in same}) > 1:
            conflict.append(k)
            continue
        vals[k] = float(same[0][k]) / 1e8
        refs.append(k + ":" + same[0]["id"])
    # 观察同一口径的存量，不把应交税费、旧预收与新合同负债相加
    key = (
        "contract_liab"
        if year >= 2020 or vals["contract_liab"] is not None
        else "adv_receipts"
    )
    for group in ("cip", "fix_assets"):
        src = group + "_total" if vals[group + "_total"] is not None else group
        vals[group + "_basis"] = src
        vals[group + "_one"] = vals[src]
    return dict(
        vals,
        advance_basis=key,
        advance=vals[key],
        extra_refs=";".join(refs),
        extra_conflict=";".join(conflict),
    )


def calculate(x, flow=None, perpetuity=None):
    by = defaultdict(list)
    for r in x["versions"]:
        by[int(r["year"])].append(r)
    panel = x["prior"] if x["prior"] is not None else base24(x)
    for o in panel["origins"]:
        m = o["meta"]
        for j, k in enumerate(("b", "a")):
            if o[k]:
                year = m["year"] - j
                o[k].update(extras25(by[year], m["cut"], year))
    return panel
