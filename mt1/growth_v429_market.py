"""研究名单端点，行业不由行情定义。行情原页、公司行为与结果分开。"""

from collections import defaultdict
from pathlib import Path
import sys

from .growth_v428_worker import horizons
from .growth_v429_collect import pages, codes, receipt, atomic_json, lock, now
from .growth_v429_sources import read, ROOT, DOC, save, table

ENDS = ("20241231", "20251231")
INDEX = "000300.SH"
FIELDS = {
    "daily": "close,vol",
    "daily_basic": "ps_ttm,pe_ttm,total_mv,total_share",
    "adj_factor": "adj_factor",
    "suspend_d": "suspend_type,suspend_timing",
}


def windows(dates):
    for end in ENDS:
        for h, day in horizons(end).items():
            yield dict(
                horizon=h,
                day=day,
                end=end,
                begin=min(d for d in dates if d > day),
                finish=max(d for d in dates if d <= end),
            )


def cache():
    """仅开发准备。已定位完整指数日历、两个完整日截面，其余按代码补局部缓存。"""
    keep = ROOT / "cached.json"
    if keep.exists():
        return
    pool = set(codes())
    base = Path.home() / ".homespace/cache/market-tools"
    found = {}
    dates = set()
    for api, cols in {"index_daily": "close", **FIELDS}.items():
        want = ["ts_code", "trade_date", *cols.split(",")]
        for p in sorted((base / api).glob("*.json")):
            obj = read(p)
            data = obj["data"]
            if not set(want) <= set(data["fields"]):
                continue
            ix = [data["fields"].index(k) for k in want]
            for n, line in enumerate(data["items"], 1):
                c, d = line[ix[0]], line[ix[1]]
                if api == "index_daily":
                    if c != INDEX or not "20230630" <= d <= "20251231":
                        continue
                elif c not in pool or d not in dates:
                    continue
                found.setdefault(
                    (api, c, d),
                    dict(
                        api=api,
                        request=obj["request_id"],
                        row=n,
                        source=f"{api}/{p.name}",
                        **dict(zip(want, [line[j] for j in ix])),
                    ),
                )
        if api == "index_daily":
            dates = {
                w[k]
                for w in windows({d for _, _, d in found})
                for k in ("begin", "finish")
            }
    atomic_json(keep, dict(read_at=now(), rows=list(found.values())))
    print(len(found))


def acquire(online):
    pool = set(codes())
    cached = read(ROOT / "cached.json")
    rows, req = [], []
    known = {(r["api"], r["ts_code"], r["trade_date"]) for r in cached["rows"]}

    def ingest(plan):
        for p, d in pages(plan, online):
            req.append(receipt(p, d))
            for i, r in enumerate(d["rows"], 1):
                if (
                    r["ts_code"] in pool
                    and (d["api"], r["ts_code"], r.get("trade_date")) not in known
                ):
                    if (
                        d["api"] != "dividend"
                        or "20230630" <= (r["ex_date"] or "") <= ENDS[-1]
                    ):
                        rows.append(
                            dict(
                                api=d["api"],
                                request=d["request_id"],
                                row=i,
                                source=p.name,
                                **r,
                            )
                        )

    rows.extend(cached["rows"])
    win = list(windows({r["trade_date"] for r in rows if r["api"] == "index_daily"}))
    for day in sorted({w[k] for w in win for k in ("begin", "finish")}):
        for api, cols in FIELDS.items():
            if api == "daily" and day in ("20250707", "20251231"):
                continue  # 既有完整日页；不为缺行再抓一次
            ingest(
                [
                    (
                        api + "-" + day,
                        api,
                        dict(trade_date=day, fields="ts_code,trade_date," + cols),
                    )
                ]
            )
    ingest(
        (
            (
                "div-" + c,
                "dividend",
                dict(
                    ts_code=c,
                    fields="ts_code,end_date,ann_date,div_proc,stk_div,cash_div_tax,record_date,ex_date,pay_date,imp_ann_date",
                ),
            )
            for c in sorted(pool)
        )
    )
    save("行情请求", req)
    save("市场原值", rows)
    save("端点", win)
    print(len(req), len(rows), win)


def payoff(a, b):
    return (b["close"] * b["adj_factor"]) / (a["close"] * a["adj_factor"]) - 1


def market():
    obs = defaultdict(dict)
    events = defaultdict(list)
    for r in table(DOC / "市场原值.csv"):
        c = r["ts_code"]
        if r["api"] == "dividend":
            events[c].append(r)
            continue
        x = obs[c, r["trade_date"]]
        if r["api"] == "suspend_d":
            x["suspend"] = r["suspend_type"] + r["suspend_timing"]
        else:
            for k in (
                "close",
                "vol",
                "adj_factor",
                "ps_ttm",
                "pe_ttm",
                "total_share",
                "total_mv",
            ):
                if r[k] != "":
                    x[k] = float(r[k])
    return obs, events


def security(c, w, obs, events, delist, merger):
    start, stop = w["begin"], w["finish"]
    action = [x for x in events[c] if start < x["ex_date"] <= stop]
    a, b = obs[c, start], obs[c, stop]
    y = dict(
        code=c,
        **w,
        **{"a_" + k: v for k, v in a.items()},
        **{"b_" + k: v for k, v in b.items()},
        idx0=obs[INDEX, start]["close"],
        idx1=obs[INDEX, stop]["close"],
        ex=";".join(sorted({x["ex_date"] for x in action})),
        dividend_rows=len(action),
    )
    y["index_return"] = y["idx1"] / y["idx0"] - 1
    bad = []
    if delist and delist <= stop:
        bad.append("退市")
    if merger:
        bad.append("交割")
    for key, x in (("起", a), ("末", b)):
        if x.get("suspend", "").startswith("S"):
            bad.append(key + "停牌")
        if any(x.get(f) is None or x[f] <= 0 for f in ("close", "vol", "adj_factor")):
            bad.append(key + "无有效价量因子")
    if bad:
        y.update(gap=";".join(bad), lo=-1, hi="+∞")
    else:
        ret = payoff(a, b)
        y.update(
            gap="",
            ret=ret,
            raw=b["close"] / a["close"] - 1,
            excess=ret - y["index_return"],
            factor=b["adj_factor"] / a["adj_factor"],
            lo=ret,
            hi=ret,
        )
        if a["adj_factor"] != b["adj_factor"] and not action:
            y["event_gap"] = "因子变化无除权明细"
        if a.get("ps_ttm", 0) > 0 and b.get("ps_ttm", 0) > 0:
            y["ps_change"] = b["ps_ttm"] / a["ps_ttm"] - 1
            y["sales_per_share_change"] = (1 + y["raw"]) / (1 + y["ps_change"]) - 1
    return y


if __name__ == "__main__":
    if sys.argv[1] == "cache":
        cache()
    else:
        with lock(ROOT):
            acquire({"collect": True, "register": False}[sys.argv[1]])
