"""低成本组的独立补充，原窗失败不续算；同步汇总同口径经营对照。"""

import re

if __package__:
    from .value_v216_cycle import pivot


def calculate(job, flow, perpetuity):
    periods = job["periods"]
    shifts = {}
    if job["low"] and job["code"] != "000529.SZ":
        shifts["九月同比回摆"] = (
            periods["20250930"]["grossprofit_margin"]
            - periods["20260930"]["grossprofit_margin"]
        ) / 100
        if job["pool5"] is not None and job["pool3"] is not None:
            shifts["五年相对三年"] = job["pool5"] - job["pool3"]
    paths = []
    for z in job["cases"]:
        for label, t in z.get("tests", {}).items():
            if label not in ("基档", "联合", "专项", "专项联合", "回报联动"):
                continue
            head = dict(
                code=job["code"], slot=z["slot"], stress=label, price=job["price"]
            )
            if t.get("value") is None:
                paths.append(dict(head, status="沿用失败", reason=t["reason"]))
            else:
                for name, shift in shifts.items():
                    metrics = pivot(
                        t, z["base"]["flows"][-1], shift, job["shares"], job["price"]
                    )
                    paths.append(dict(head, scenario=name, **metrics))
    pairs = {}
    for k, x in job["cells"].items():
        nums = re.findall(r"-?[\d,]+\.\d{2}", x["evidence"])
        if len(nums) == 2:
            current, prior = [float(v.replace(",", "")) for v in nums]
            pairs[k] = dict(current=current, prior=prior, change=current - prior)
    return dict(code=job["code"], paths=paths, pairs=pairs)
