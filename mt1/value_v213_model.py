"""CPU 只读模型：保持 V2.12 经营与股权桥；新折现参数下重接现金流。"""

from statistics import median, mean, variance

if __package__:
    from .value_v212_model import cell, pressure, coordinates, delta
    from .value_joint_model import weighted, relever
    from .value_panel_model import margins
    from .value_outlook_model import assumptions, operating_path, discount, relative
    from .value_intrinsic import perpetuity


def comparable(w, group):
    pool = group["industry"]
    sector = shrunk = None
    if len(pool) >= 3:
        sector = median(pool)
        between = max(0, variance(pool) - mean(group["noise"]))
        within = w["daily"]["hc1"] ** 2
        if between + within:
            weight = between / (between + within)
            shrunk = weight * w["daily"]["beta"] + (1 - weight) * mean(pool)
    return sector, shrunk


def capital(job, w, group):
    x = job["x"]
    d, e, t = job["debt"], x["market_equity"], job["a"]["tax"]
    kd = x["interest"] * 4 / 3 / d if d else None

    def at(b, n, shield=t, credit=kd):
        if b is None:
            return dict(n=n, reason="未取得可估样本或不足原三家可比口径")
        return dict(weighted(x["rates"], b, d, e, credit, shield), n=n)

    daily = w["daily"]
    n = daily["n"]
    b = daily.get("beta")
    out = {
        "全窗": at(b, n),
        "周频": at(w["weekly"].get("beta"), w["weekly"]["n"]),
        "稳健": at(w["sen"], n),
        "周稳健": at(w["week_sen"], w["weekly"]["n"]),
        "无盾": at(b, n, 0),
        "仅AAA": at(b, n, credit=x["rates"]["aaa"]),
    }
    if b is not None:
        out.update(HC下=at(daily["interval"][0], n), HC上=at(daily["interval"][1], n))
    for key, label in [
        ("early", "前半"),
        ("late", "后半"),
        ("event_free", "行动日外"),
        ("raw", "原始价"),
    ]:
        out[label] = at(w[key].get("beta"), w[key]["n"])
    if group:
        industry, shrink = comparable(w, group)
        out.update(
            行业=at(industry, len(group["industry"])),
            收缩=at(shrink, len(group["industry"])),
        )
        if group["near"]:
            stage = group["stage"]
            out["同阶段"] = at(median(stage) if len(stage) >= 3 else None, len(stage))
        for label, items in group["assets"].items():
            re = relever(items, d / e, t)
            out["再杠杆·" + label] = dict(at(re["beta"], re["n"]), calculation=re)
    return out


def cross(job, tests):
    """先重算本窗各路径，再替换桥中资产；不从已算每股值做加减。"""
    x = job["x"]
    rows = []
    for tag in ("基档", "联合", "回报联动", "专项", "专项联合"):
        trial = tests[tag]
        for name, asset in job["assets"].items():
            # 通程原专项就是资产全剔除；非零列不能一边剔除又一边补回。
            if tag in ("专项", "专项联合") and job["asset_special"] and name != "剔除":
                continue
            r = dict(stress=tag, asset=name, net=asset)
            if "flows" not in trial:
                rows.append(
                    dict(r, reason=trial["reason"], **margins(x["price"], None))
                )
                continue
            b = trial["paths"][0]
            for keep in (True, False):
                free = b["balance"] - b["reserve"]
                retained = free if keep else min(0, free)
                adjustment = retained + asset - b["debt"] - b["nci"]
                calc = discount(
                    trial["flows"],
                    dict(b, adjustment=adjustment),
                    trial["wacc"],
                    trial["g"],
                    trial["roic"],
                    perpetuity,
                )
                required = (
                    x["price"] * b["shares"]
                    - calc["ev"]
                    - retained
                    + b["debt"]
                    + b["nci"]
                )
                rows.append(
                    dict(
                        r,
                        recognize_cash=keep,
                        free=retained,
                        ev=calc["ev"],
                        adjustment=adjustment,
                        required_net=required,
                        headroom=asset - required,
                        **margins(x["price"], calc["value"]),
                    )
                )
    return rows


def slim(z):
    return {
        k: v
        for k, v in z.items()
        if k not in ("flows", "payments", "pv", "parts", "paths")
    }


def experiment(job, window, curves):
    x, a = job["x"], job["a"]
    g = x["rates"]["rf"]
    ref = job.get("reference")
    cases = {}
    for label, rate in curves.items():
        w = rate.get("wacc")
        grid = []
        entry = cases[label] = dict(capital=rate, grid=grid)
        if w is not None:
            base = cell(job, w, g, w, full=True)
            tests = pressure(job, w, base)
            entry["tests"] = {k: slim(v) for k, v in tests.items()}
            if label in ("全窗", "周频"):
                entry["sides"] = {
                    "基": base,
                    **{
                        side: cell(job, w, g, w, side, full=True)
                        for side in ("熊", "牛")
                    },
                }
            if job.get("assets"):
                entry["assets"] = cross(job, tests)
                entry["operating"] = {
                    tag: tests[tag]
                    for tag in ("基档", "联合", "回报联动", "专项", "专项联合")
                }
            if ref:
                before = ref["基档"]
                if "flows" in before:
                    pure = cell(
                        dict(
                            job,
                            old=dict(
                                flows={"基": before["flows"]}, paths=before["paths"]
                            ),
                        ),
                        w,
                        g,
                        before["roic"],
                        fixed=True,
                    )
                    entry["attribution"] = dict(
                        old=before["value"],
                        pure=pure,
                        discount=delta(pure["value"], before["value"]),
                        reinvest=delta(base["value"], pure["value"]),
                        operating=0,
                        evidence=0,
                    )
                for tag, z in entry["tests"].items():
                    if tag in ref:
                        prior = ref[tag]
                        z.update(
                            previous=prior["value"],
                            delta=delta(z["value"], prior["value"]),
                            flip=z["covers"] != prior["covers"]
                            if None not in (prior["covers"], z["covers"])
                            else None,
                        )
        for side, growth, rule, roc in coordinates(label, w, x, a):
            meta = dict(
                side=side, g=growth, rule=rule, roic=roc, wacc=w, computed=w is not None
            )
            if w is None:
                grid.append(
                    dict(meta, reason=rate["reason"], **margins(x["price"], None))
                )
                continue
            if growth == g and rule == "联动" and (side == "基" or "sides" in entry):
                z = entry["sides"][side] if side != "基" else base
            else:
                z = cell(job, w, growth, roc, side)
            grid.append({**meta, **slim(z)})
    return cases


def calculate(job, flow, perpetuity):
    x = job["x"]
    if "a" not in job:
        a = assumptions(x)
        job.update(
            a=a,
            stress=operating_path(x, a, 0, x["rates"]["rf"])["margin_stress"],
            project=x["project_h1"],
        )
    windows = {}
    for period, w in job["windows"].items():
        curves = capital(job, w, job["groups"].get(period))
        windows[period] = experiment(job, period, curves)
    return dict(
        code=job["code"],
        issuer=x["code"],
        price=x["price"],
        windows=windows,
        relative=job["relative"] if "relative" in job else relative(x),
        assumptions=job["a"],
        specific=job["stress"],
    )
