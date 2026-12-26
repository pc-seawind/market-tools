"""离散条件的可见投影；不对未知连续区间求伪极值。"""

from pathlib import Path

from . import value_joint_model, value_panel_model, value_range_model
from .data import atomic_json
from .research_work import read
from .value_outlook import compute
from .value_outlook_model import calendar
from .value_panel_model import invert, margins
from .value_range_inputs import put


def focus_jobs(dest, m):
    jobs = {}
    for c in m["priority"]:
        f = read(dest / "focus" / (c + ".json"))
        z = read(Path(f["inputs"]))
        x = z["facts"]
        ap9 = z["q3"]["cells"]["acct_payable"]["value"]
        project = ap9 * x["project_h1"] / z["h1_cells"]["acct_payable"]["value"]
        low, high = f["bounds"]["gross"]
        listed = x["debt"] + (f["book"]["cp"] if f["book"] else 0)
        if not 0 <= project <= ap9 or not low <= listed <= high:
            raise ValueError("应付或列示假设不相容")
        for n, (title, debt) in enumerate(
            [("混合最少", low), ("列示含已识别短融", listed), ("混合全列", high)]
        ):
            key = f"{c}-mix-{n}"
            jobs[key] = dict(issuer=c, project9=project, ap9=ap9, scenario=title)
            put(dest, key, dict(x, debt=debt, project_h1=project))
    return jobs


def settlement(b, book, tax, elapsed):
    """9M利息假定含CP且全费用化；移除按9M平摊的估计，改按合同实际天数。"""
    if not book:
        return [b]
    proxy = book["cp_interest"] / 3 * elapsed
    accrual = book["cp_q4"]
    result = []
    for paid in (False, True):
        due = book["notice"]["total_due"]
        debt = b["debt"] - book["cp"] + (0 if paid else due)
        cash_delta = proxy * (1 - tax) + accrual * tax - (due if paid else 0)
        balance = b["balance"] + cash_delta
        free = balance - b["reserve"]
        result.append(
            dict(
                b,
                assumed_paid=paid,
                replaced=proxy,
                incremental=accrual,
                debt=debt,
                balance=balance,
                net_debt=debt - balance,
                surplus=max(0, free),
                funding=max(0, -free),
                elapsed=b["elapsed"] + cash_delta,
                adjustment=free + b["nonop"] - b["nci"] - debt,
            )
        )
    return result


def envelope(cells):
    vals = [r["value"] for r in cells if r.get("value") is not None]
    return dict(
        valid=len(vals),
        missing=len(cells) - len(vals),
        covers=sum(r["covers"] is True for r in cells),
        smallest=min(vals) if vals else None,
        largest=max(vals) if vals else None,
    )


def cash_stress(price, base, paths):
    # 基档已按各支债现同变；压力只拿掉该支尚存的超额现金。
    out = {}
    for path in paths:
        test = margins(price, base - path["surplus"] / path["shares"])
        label = "不认剩余现等"
        if "assumed_paid" in path:
            label += "·假设已付" if path["assumed_paid"] else "·假设未付"
            test.update(
                assumed_paid=path["assumed_paid"],
                surplus=path["surplus"],
                shares=path["shares"],
            )
        out[label] = test
    return out


def matrix_summary(values):
    return dict(
        base=envelope([z["tests"]["基档"] for z in values.values()]),
        sensitivity=envelope(
            [p for z in values.values() for u in z["cases"].values() for p in u["grid"]]
        ),
    )


def project(dest, key, job, book):
    i = dest / "models/inputs" / (key + ".json")
    out = dest / "models/results" / i.name
    x = read(i)["facts"]["issuer"]
    r = read(out)
    ext = r["extension"]
    a = ext["assumptions"]
    main = ext["cases"]["基"]
    price = x["price"]
    paths = settlement(main["bridge"], book, a["tax"], 1 - calendar(x["day"])[1])
    b = paths[0]
    change = b["adjustment"] - main["bridge"]["adjustment"] if book else 0

    def updated(row):
        value = row.get("value")
        return margins(price, None if value is None else value + change / b["shares"])

    cases = {}
    for side, h in ext["cases"].items():
        grid = [dict(cell, **updated(cell)) for cell in h["grid"]]
        if "dcf" not in h:
            cases[side] = dict(reason=h["reason"], grid=grid)
            continue
        d = h["dcf"]
        bridge = dict(h["bridge"], adjustment=h["bridge"]["adjustment"] + change)
        reverse = (
            invert(x, a, h["flows"], bridge, d["wacc"], d["g"], d["roic"])
            if book
            else h["reverse"]
        )
        cases[side] = dict(
            updated(d),
            grid=grid,
            reverse=reverse,
            terminal_weight=d["terminal_weight"],
            roic=d["roic"],
            g=d["g"],
            retained=d["retained"],
            ev=d["ev"],
            equity=d["equity"] + change,
        )
    tests = {
        k: dict(updated(h), reason=h.get("reason"), driver=h.get("driver"))
        for k, h in r["tests"].items()
    }
    tests.update(cash_stress(price, tests["基档"]["value"], paths))
    tests["非经营不变现"] = margins(
        price, tests["基档"]["value"] - b["nonop"] / b["shares"]
    )
    tests["工程应付需另付"] = margins(
        price, tests["基档"]["value"] - job["project9"] / b["shares"]
    )
    return dict(
        job,
        inputs=str(i),
        result=str(out),
        host=r["host"],
        price=price,
        cases=cases,
        assumptions=a,
        relative=ext["relative"],
        tests=tests,
        paths=paths,
        correction=change,
        grid=envelope([cell for side in cases.values() for cell in side["grid"]]),
    )


def matrices(dest, m):
    mix = focus_jobs(dest, m)
    compute(
        dest / "models",
        [*m["jobs"], *mix],
        extension=value_panel_model,
        layers=(value_joint_model, value_range_model),
    )
    out = {}
    for key, job in {**m["jobs"], **mix}.items():
        c = job["issuer"]
        if c in m["priority"] and key not in mix:
            continue
        out.setdefault(c, {})[key] = job
    for c, jobs in out.items():
        path = dest / "matrix" / (c + ".json")
        if path.exists():
            continue
        f = read(dest / "focus" / path.name) if c in m["priority"] else None
        ref = {}
        if f:
            # 原六月应付绝对额仅作为旧对照；九月统一由当期应付×H1占比条件表示。
            for k, v in {
                **f["original"],
                **{
                    k: str(dest / "models/results" / (k + ".json"))
                    for k, j in m["jobs"].items()
                    if j["issuer"] == c
                },
            }.items():
                ref[k] = dict(source=v, tests=read(Path(v))["tests"]["基档"])
        values = {k: project(dest, k, v, f and f["book"]) for k, v in jobs.items()}
        metadata = {}
        if not f:
            ck = read(dest / "checks" / path.name)
            if "index_limit" in ck:
                metadata["index_limit"] = ck["index_limit"]
        atomic_json(
            path,
            dict(
                code=c,
                reference=ref,
                values=values,
                **matrix_summary(values),
                **metadata,
            ),
        )
    return list(out)
