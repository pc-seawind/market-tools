"""从原始格按型别取数，不重算模型，不把四个窗口当四次试验。"""

from collections import Counter, defaultdict
from pathlib import Path

from .research_work import read
from .value_panel_model import margins
from .value_v213 import table

SLOTS = (("3Y", "全窗"), ("5Y", "全窗"), ("3Y", "周频"), ("5Y", "周频"))
TESTS = ("基档", "单压", "联合", "回报联动", "专项", "专项联合")


def state(z, price):
    if z is None:
        return "缺样本"
    v = z["value"]
    if v is None:
        return "无效"
    return "非正" if v <= 0 else "覆盖" if v >= price else "未覆盖"


def pattern(rows):
    counts = Counter(r["state"] for r in rows)
    valid = sum(counts[k] for k in ("非正", "覆盖", "未覆盖"))
    return dict(
        sequence="".join(
            {"缺样本": "缺", "无效": "×", "非正": "负", "覆盖": "1", "未覆盖": "0"}[
                r["state"]
            ]
            for r in rows
        ),
        valid=valid,
        missing=counts["缺样本"],
        invalid=counts["无效"],
        nonpositive=counts["非正"],
        cover=counts["覆盖"],
        all_cover=counts["覆盖"] == 4,
        flip=0 < counts["覆盖"] < valid if valid == 4 else None,
    )


def portfolio(patterns):
    groups = defaultdict(list)
    for p in patterns:
        groups[p["layer"], p["stress"]].append(p)
    rows = []
    for (layer, test), group in groups.items():
        by = defaultdict(list)
        for p in group:
            by[p["code"]].append(p)
        for code, items in list(by.items()) + [("组合", group)]:
            rows.append(
                dict(
                    layer=layer,
                    stress=test,
                    code=code,
                    companies=len({i["code"] for i in items}),
                    profiles=len(items),
                    all_profiles_cover=all(i["all_cover"] for i in items),
                    unanimous_companies=sum(
                        all(i["all_cover"] for i in ps)
                        for c, ps in by.items()
                        if code in ("组合", c)
                    ),
                    flips=sum(i["flip"] is True for i in items),
                    incomplete=sum(i["valid"] < 4 for i in items),
                    **{
                        k: sum(i[k] for i in items)
                        for k in ("valid", "missing", "invalid", "nonpositive", "cover")
                    },
                )
            )
    return rows


def windows(root, parent, cohort, *, replacements=()):
    sources = {
        i["key"]: Path(i["source"]) for i in table(parent / "annex/profiles.csv")
    }
    risk = {(r["code"], r["period"]): r for r in table(parent / "annex/risk.csv")}
    series = []
    patterns = []
    grids = []
    models = {}
    trials = {p.stem: p for p in sorted((root / "model/results").glob("*.json"))}
    trials.update((p.stem, p) for p in replacements)
    for path in [*sources.values(), *trials.values()]:
        model = read(path)
        c, key, price = model["issuer"], model["code"], model["price"]
        old = key in sources
        company = cohort[c]
        layer = (
            company["layer"]
            if old
            else ("迁移" if company["group"] != "new" else "新增条件试算")
        )
        base = dict(code=c, name=company["name"], layer=layer, key=key, price=price)
        modes = model["windows"]
        short = "缓存短段" in modes
        if not old:
            models[key] = model
            for period, cases in modes.items():
                for method, case in cases.items():
                    for g in case["grid"]:
                        grids.append(dict(base, period=period, method=method, **g))
        sample = (
            read(root / "cache/results" / (c + ".json"))["windows"]["3Y"]
            if short
            else None
        )
        for test in TESTS:
            group = []
            for period, method in (
                *SLOTS,
                *((("缓存短段", "全窗"), ("缓存短段", "周频")) if short else ()),
            ):
                case = modes.get(period, {}).get(method, {})
                fit = case.get("capital", {})
                attr = case.get("attribution", {})
                specs = case.get("tests", {})
                z = specs.get(test)
                val = z["value"] if z else None
                detail = (
                    specs[z["driver"]] if z and z.get("driver") in specs else z or {}
                )
                inv = detail.get("reverse", {})
                sample_info = sample if short else risk[c, period]
                item = dict(
                    base,
                    period=period,
                    method=method,
                    stress=test,
                    state=state(z, price),
                    reason=detail.get(
                        "reason", fit.get("reason", "仅缓存短段" if not case else "")
                    ),
                    first=sample_info["first"],
                    last=sample_info["last"],
                    n=fit.get("n"),
                    beta=fit.get("beta"),
                    wacc_base=fit.get("wacc"),
                    driver=(z or {}).get("driver"),
                    **margins(price, val),
                    **{
                        k: detail.get(k)
                        for k in (
                            "wacc",
                            "g",
                            "spread",
                            "roic",
                            "retained",
                            "terminal_weight",
                            "explicit",
                            "terminal_pv",
                            "ev",
                            "equity",
                        )
                    },
                    reverse=inv.get("status"),
                    margin=inv.get("margin"),
                    check=inv.get("check"),
                    source=str(path),
                )
                if test == "基档":
                    item.update(
                        prior=attr.get("old"),
                        pure=attr.get("pure", {}).get("value"),
                        discount=attr.get("discount"),
                        reinvest=attr.get("reinvest"),
                        peer=model["relative"].get("peer", {}).get("value"),
                        history=model["relative"].get("history", {}).get("value"),
                    )
                series.append(item)
                if period != "缓存短段":
                    group.append(item)
            patterns.append(dict(base, stress=test, **pattern(group)))
    return series, patterns, portfolio(patterns), models, grids
