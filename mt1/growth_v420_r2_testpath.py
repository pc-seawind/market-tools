"""随 V4.18 R2 冻结纯函数下发，模型只吃可见历史，完整标签限评分。"""

from statistics import mean
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 分片源码由 dispatch 在同一命名空间内拼接
    from .growth_v418_r2_worker import cut, evaluate


def calculate(x, flow=None, perpetuity=None):
    hist = x["hist"]
    rows = []
    skipped = []
    for t in range(hist[0]["i"], hist[-1]["i"]):
        item = evaluate(hist, {}, t, {})
        if not item:
            continue
        known = {r["i"]: r for r in hist if r["visible"] <= cut(t) and r["i"] < t}
        j = max(known)
        for b in item[0]:
            if b["metric"] != "cash":
                continue
            row = {
                k: b[k]
                for k in "origin cut anchor last_clock season_q target h last actual model season".split()
            }
            if j - 1 not in known:
                skipped.append(row)
                continue
            a, p = known[j], known[j - 1]
            d = a["inv"] - p["inv"] + a["ar"] - p["ar"]
            rows.append(
                dict(
                    **row,
                    prev=p["q"],
                    prev_at=p["visible"],
                    net_use=d,
                    new=a["op"] - a["capex"] - d,
                )
            )
    scores = []
    for h in range(1, 9):
        group = [r for r in rows if r["h"] == h]
        for method in ["new", "model", "season"]:
            scores.append(
                dict(
                    h=h,
                    method=method,
                    n=len(group),
                    lost=sum(r["h"] == h for r in skipped),
                    mae=mean(abs(r[method] - r["actual"]) for r in group)
                    if group
                    else None,
                    sign=sum((r[method] > 0) == (r["actual"] > 0) for r in group),
                    direction=sum(
                        (r[method] - r["last"]) * (r["actual"] - r["last"]) > 0
                        for r in group
                    ),
                )
            )
    return dict(code=x["code"], rows=rows, scores=scores, skipped=skipped)
