"""港股：自然季度序列；按当次公告口径，三月年结流量差分。"""

from statistics import mean


def calculate(x, flow=None, perpetuity=None):
    rows = []
    hist = x["hist"]
    for t in range(hist[0]["i"], hist[-1]["i"]):
        cut = str(t // 4) + ("0331", "0630", "0930", "1231")[t % 4]
        visible = {r["i"]: r for r in hist if r["i"] < t and r["ann"] <= cut}
        if len(visible) < 5:
            continue
        j = max(visible)
        a = visible[j]
        p = visible[j - 1]
        # 首季公告中的同期基准可能重分类，不能用它改写旧季原数。
        if a["break_before"]:
            continue
        for target in hist:
            h = target["i"] - t
            if not 1 <= h <= 8:
                continue
            season = [r for i, r in visible.items() if i % 4 == target["i"] % 4]
            if not season:
                continue
            movement = a["inv"] - p["inv"] + a["ar"] - p["ar"]
            rows.append(
                dict(
                    cut=cut,
                    anchor=a["q"],
                    last_clock=max(r["ann"] for r in visible.values()),
                    season_q=season[-1]["q"],
                    target=target["q"],
                    h=h,
                    last=a["cash"],
                    actual=target["cash"],
                    model=a["op"] - 0.2 * max(a["op"], 0),
                    season=season[-1]["cash"],
                    new=a["op"] - a["capex"] - movement,
                )
            )
    scores = []
    for h in range(1, 9):
        group = [r for r in rows if r["h"] == h]
        for k in ("new", "model", "season"):
            scores.append(
                dict(
                    h=h,
                    method=k,
                    n=len(group),
                    mae=mean(abs(r[k] - r["actual"]) for r in group) if group else None,
                    sign=sum((r[k] > 0) == (r["actual"] > 0) for r in group),
                    direction=sum(
                        (r[k] - r["last"]) * (r["actual"] - r["last"]) > 0
                        for r in group
                    ),
                )
            )
    return dict(code=x["code"], rows=rows, scores=scores)
