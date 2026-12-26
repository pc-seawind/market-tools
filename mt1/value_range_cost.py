"""同行独立切片：同一经营约束下重新估计资本成本，不反推行业溢价。"""

from statistics import median

if __package__:
    from .value_joint_model import weighted, relever, scenario
    from .value_outlook_model import operating_path


def estimate(group, sample, d, mv, t):
    valid = []
    invalid = {}
    for p in group:
        c = p["code"]
        if "reason" in p:
            invalid[c] = p["reason"]
        elif c not in sample or sample[c] is None:
            invalid[c] = "窗口观测不足"
        else:
            b = sample[c]
            valid.append(
                dict(
                    code=c,
                    beta=b,
                    de=p["de"],
                    tax=p["tax"],
                    asset=b / (1 + (1 - p["tax"]) * p["de"]),
                    kd=p["observed"],
                )
            )
    return dict(relever(valid, d / mv, t), members=valid, invalid=invalid)


def calculate(job, flow, perpetuity):
    x, a = job["x"], job["a"]
    d, mv, t = a["interest_base"], x["market_equity"], a["tax"]
    rates = x["rates"]

    def cost(beta, kd, shield):
        return weighted(rates, beta, d, mv, kd, shield)

    def project(w, g, roc, stress=False):
        # g 仅控制经营收敛、再投资与永续，不回写基准利率或重新定价风险。
        if roc is None:
            return dict(reason="缺回报样本", value=None, wacc=w, g=g)
        test = scenario(
            dict(x, rates=dict(rates, rf=g)),
            a,
            operating_path(x, a, 0, g),
            loss=0.01 if stress else 0,
            days=30 if stress else 0,
            extra=0.01 if stress else 0,
            wacc=w,
            steady=roc,
        )
        test.pop("flows", None)
        return test

    results = {}
    for stage, group in job["groups"].items():
        windows = results[stage] = {}
        for n, window in x["windows"].items():
            item = estimate(group, window["peers"], d, mv, t)
            windows[n] = item
            beta = item["beta"]
            if beta is None:
                continue
            members = item["members"]
            observed = [r["kd"] for r in members if r["kd"] is not None]
            item.update(
                finance_n=len(observed),
                finance_median=median(observed) if observed else None,
            )
            params = item["parameters"] = {
                "同批权益": cost(median(p["beta"] for p in members), a["kd"], t),
                "再杠杆": cost(beta, a["kd"], t),
                "仅AAA": cost(beta, rates["aaa"], t),
                "仅去利息盾": cost(beta, a["kd"], 0),
                "无目标盾": cost(item["asset"] * (1 + d / mv), a["kd"], 0),
            }
            if len(observed) >= 3:
                params["同批融资"] = cost(beta, median(observed), t)
            w = params["再杠杆"]["wacc"]
            item["fixed"] = project(w, rates["rf"], a["steady"])
            item["stress"] = project(w, rates["rf"], w + 0.01, True)
            item["grid"] = [
                dict(project(w, g, roc), rule=label)
                for g in (0, rates["rf"], rates["long"])
                for label, roc in (
                    ("收敛", w),
                    ("存量效率", a["roic_proxy"]),
                    ("同行FY25", x["risk_sample"]["peer_roic"]),
                )
            ]
    return dict(code=x["code"], original=job["old"], stages=results)
