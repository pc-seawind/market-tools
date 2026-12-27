"""既有 V2.13 计算核；只接未算过的资本点，不选择最优窗口。"""

if __package__:
    from .value_joint_model import weighted
    from .value_v213_model import experiment
    from .value_v212_model import cell, pressure


def curve(job, beta, n, kind):
    x = job["x"]
    d = job["debt"]
    kd = x["interest"] * 4 / 3 / d if d else None
    if kind == "仅AAA":
        kd = x["rates"]["aaa"]
    return dict(
        weighted(
            x["rates"],
            beta,
            d,
            x["market_equity"],
            kd,
            0 if kind == "无盾" else job["a"]["tax"],
        ),
        n=n,
    )


def calculate(job, flow, perpetuity):
    x = job["x"]
    key = job["code"]
    out = dict(code=key, issuer=x["code"], price=x["price"], windows={})
    for period, work in job["tasks"].items():
        cases = out["windows"][period] = {}
        for name, t in work.items():
            method, kind = t["method"], t["kind"]
            fit = t["fit"]
            if "beta" not in fit:
                cases[name] = dict(reason=fit["reason"], n=fit["n"])
                continue
            rate = curve(job, fit["beta"], fit["n"], kind)
            if kind == "补窗":
                ref = job["short"][method]
                case = experiment(
                    dict(job, reference={"基档": ref}), period, {method: rate}
                )[method]
                cases[name] = case
                continue
            w = rate["wacc"]
            g = x["rates"]["rf"]
            # 同公司既有资本坐标只保留引用。既有现金流用于拆纯折现；不重算基准。
            ref = t.get("reference") or cases[method]["sides"]["基"]
            if str(w) in t["known"]:
                cases[name] = dict(capital=rate, alias=t["known"][str(w)])
                continue
            if w == ref["wacc"]:
                cases[name] = dict(capital=rate, alias=method)
                continue
            z = cell(job, w, g, w, full=True)
            result = dict(capital=rate, sides={"基": z}, tests=pressure(job, w, z))
            if "flows" in ref:
                prior = dict(flows={"基": ref["flows"]}, paths=ref["paths"])
                pure = cell(dict(job, old=prior), w, g, ref["roic"], fixed=True)
                result["attribution"] = dict(
                    old=ref["value"],
                    pure=pure,
                    discount=pure["value"] - ref["value"]
                    if pure["value"] is not None
                    else None,
                    reinvest=z["value"] - pure["value"]
                    if None not in (z["value"], pure["value"])
                    else None,
                )
            cases[name] = result
    return out
