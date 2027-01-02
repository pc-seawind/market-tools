"""揭盲后解释表。只读已发布样本、分组和端点，不能改变判定、总回报或归因原账。"""

from .growth_v430_market import observations
from .growth_v430_returns import attribution
from .growth_v430_worker import span, versions, qi
from .growth_v430_tables import load, save, groups, mean


def jizhi(rows):
    # 公告2025-039第1–2页：6月12日实施、每十转三、不派现；不回填供应商的空值。
    c = "300553.SZ"
    raw = [x for x in load("原行") if x["ts_code"] == c]
    quotes = observations()
    for r in rows:
        if r["code"] != c or r["year"] != "2022":
            continue
        x, y = [
            span(versions(raw, r[d]), qi(r[t]), "ttm")
            for d, t in (("begin", "ttm0"), ("finish", "ttm1"))
        ]
        z = attribution(
            quotes[c, r["begin"]],
            quotes[c, r["finish"]],
            x,
            y,
            dict(event_gap="", ex="20250612", split=1.3, per_share_cash=0),
        )
        yield dict(
            id=r["id"],
            day=r["day"],
            begin=r["begin"],
            finish=r["finish"],
            source="https://static.cninfo.com.cn/finalpage/2025-06-21/1223951466.PDF#page=2",
            announced="20250621",
            refs0=x["refs"],
            refs1=y["refs"],
            **z,
        )


def bridge():
    rows = load("归因")
    extra = list(jizhi(rows))
    save("集智补证", extra)
    source = {(r["id"], r["day"]): r for r in rows}
    for x in extra:
        source[x["id"], x["day"]] = dict(source[x["id"], x["day"]], **x)
    # 用同一批可分解点逐项求均值，PE/PS 不混加；缺价或无分母的行单列。
    data = []
    for pick in load("判定"):
        if pick["mode"] != "K" or pick["arm"] not in ("G", "sum", "dynamic", "I", "D"):
            continue
        r = source[pick["id"], pick["day"]]
        if pick["arm"] == "sum":
            data.append(dict(r, arm="共同"))
        if pick["call"] == "1":
            data.append(dict(r, arm=pick["arm"]))
    summary = []
    for (h, arm, basis), items in groups(data, "horizon", "arm", "basis").items():
        out = dict(horizon=h, arm=arm, basis=basis or "端点不可比", n=len(items))
        for k in (
            "fundamental",
            "multiple_effect",
            "share_effect",
            "cash_return",
            "other",
            "ret",
            "excess",
        ):
            if all(x[k] != "" for x in items):
                out[k] = mean([float(x[k]) for x in items])
        summary.append(out)
    save("回报拆项", summary)


if __name__ == "__main__":
    bridge()
