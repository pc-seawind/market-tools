"""427 纯公司分片。输入只含报表披露/区间，季度序号=4*年+季-1。"""

from collections import defaultdict
from math import log

FIELDS27 = dict(
    s="revenue",
    op="operate_profit",
    cfo="n_cashflow_act",
    buy="c_pay_acq_const_fiolta",
    rd="rd_exp",
    inv="inventories",
    ar="accounts_receiv",
    assets="total_assets",
    invest="invest_income",
    fv="fv_value_chg_gain",
    receipt="c_fr_sale_sg",
)
FLOW = ("s", "op", "cfo", "buy")
END = ("0331", "0630", "0930", "1231")


def qi(day):
    return int(day[:4]) * 4 + (int(day[4:6]) - 1) // 3


def qend(i):
    return str(i // 4) + END[i % 4]


def visible(r, d):
    return (
        r["list_date"] <= d
        and r["in_date"] <= d
        and (not r["out_date"] or d < r["out_date"])
        and (not r["delist_date"] or d < r["delist_date"])
    )


def events27(rows, freeze):
    events = defaultdict(list)
    for r in rows:
        if (
            r["clock"]
            and r["clock"] <= freeze
            and r["report_type"] in ("1", "4")
            and r["end_date"][4:] in END
        ):
            events[max(r["clock"], r["end_date"])].append(r)
    return events


def ingest(state, batch, day, first=False):
    values = defaultdict(dict)
    for r in batch:
        if first and r["report_type"] != "1":
            continue
        q = qi(r["end_date"])
        for key, col in FIELDS27.items():
            if r.get(col) not in ("", None):
                values[q, key][float(r[col])] = r["ref"]
    for (q, k), v in values.items():
        if first and k in state.get(q, {}):
            continue
        val, ref = next(iter(v.items()))
        state.setdefault(q, {})[k] = (
            val / 1e8 if len(v) == 1 else None,
            day,
            str(ref) if len(v) == 1 else "冲突",
        )
    return sorted({q for q, k in values})


def period(state, q, annual=False):
    parts = [state.get(q, {})]
    if not annual and q % 4:
        parts.append(state.get(q - 1, {}))
    vals = {}
    used = []
    dates = []
    for k in FIELDS27:
        cells = [
            p[k]
            for p in (parts[:1] if k in ("ar", "inv", "assets") else parts)
            if k in p
        ]
        if len(cells) != (1 if k in ("ar", "inv", "assets") else len(parts)) or any(
            c[0] is None for c in cells
        ):
            if k in FLOW:
                return None
            vals[k] = None
            continue
        vals[k] = cells[0][0] - (cells[1][0] if len(cells) > 1 else 0)
        if k in FLOW:
            dates.extend(c[1] for c in cells)
        used.extend(c[2] for c in cells)
    vals.update(
        net=vals["cfo"] - vals["buy"], at=max(dates), refs=",".join(dict.fromkeys(used))
    )
    return vals


def ratio(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def yoy(x, base):
    if x and base and base["s"] > 0:
        return x["s"] / base["s"] - 1


def features(hist, q):
    x = hist[q]
    a = hist.get(q - 4)
    p = hist.get(q - 1)
    g = yoy(x, a)
    pg = yoy(p, hist.get(q - 5))
    if g is None or x["s"] <= 0:
        return None
    s = x["s"]
    f = dict(
        log_s=log(s),
        g=g,
        low=int(a["s"] < 1),
        turnprofit=int(x["op"] > 0 >= a["op"]),
        mom=yoy(x, p),
        acc=g - pg if pg is not None else None,
        turn=ratio(s, x.get("assets")),
        stage="亏损"
        if x["op"] < 0
        else "收缩"
        if g < 0
        else "扩张"
        if g >= 0.15
        else "平稳",
        refs=";".join(hist[j]["refs"] for j in sorted(hist) if hist[j]),
    )
    for k in ("op", "cfo", "net", "buy", "rd", "inv", "ar", "fv", "invest", "receipt"):
        f[k] = ratio(x.get(k), s)
    for k in ("op", "cfo", "net"):
        f["d" + k] = f[k] - a[k] / a["s"]
    return f


def extrapolate(hist, q, end, season=False):
    """逐个桥季先预测而非填入实际。每季增速按距离而非未来可见日计算。"""
    f = features(hist, q)
    if f is None:
        return {}
    result = {}
    for i in range(q + 1, end + 1):
        a = hist.get(i - 4) if i - 4 <= q else result.get(i - 4)
        if not a or a["s"] <= 0:
            break
        decay = 0 if season else 0.5 ** ((i - q - 1) // 4)
        g = max(-0.5, min(0.5, f["g"] + (f["acc"] or 0) * 0.5)) * decay
        s = a["s"] * (1 + g)
        result[i] = dict(
            s=s,
            **{
                k: s * (a[k] / a["s"] + 0.5 * decay * f["d" + k])
                for k in ("op", "cfo", "net")
            },
        )
    return result


def signals(hist, q, start, h, path):
    vals = []
    g0 = yoy(hist[q], hist[q - 4])
    for i in range(start, start + h):
        x = path.get(i)
        a = hist.get(i - 4) if i - 4 <= q else path.get(i - 4)
        if not x or not a or min(x["s"], a["s"]) <= 0:
            return None
        dg = yoy(x, a) - g0
        dm = x["op"] / x["s"] - a["op"] / a["s"]
        vals.append(
            dict(
                dg=dg,
                dm=dm,
                cf=x["cfo"] / x["s"],
                cash=x["net"] / x["s"],
                accel=int(dg >= 0.05),
                leap=int(dm >= 0.05 and x["op"] > 0),
                stall=int(dm <= -0.05 or x["op"] < 0),
                convert=int(x["cfo"] > 0),
            )
        )
    return dict(
        **vals[-1],
        persistent=int(all(v["accel"] and v["convert"] for v in vals)),
        sustained_g=int(all(v["accel"] for v in vals)),
        sustained_cf=int(all(v["convert"] for v in vals)),
    )


def crossing(changes, begin, end, clock):
    return any(
        begin <= int(e["year"]) <= end and e["public_by"] <= clock for e in changes
    )


def outcome27(first, events, meta, freeze):
    y = int(meta["cut"][:4])
    due = str(y + 4) + "0630"
    result = dict(end=str(y + 3) + "1231", maturity=due)
    if due > freeze:
        return dict(result, status="未成熟")
    if meta["delist"] and meta["delist"] <= result["end"]:
        return dict(result, status="退市删失")
    if crossing(events, y - 1, y + 3, freeze):
        return dict(result, status="重组删失")
    path = [period(first, t * 4 + 3, True) for t in range(y, y + 4)]
    if not all(path) or min(x["s"] for x in path) <= 0:
        return dict(result, status="缺版或收入非正")
    g = (path[-1]["s"] / path[0]["s"]) ** (1 / 3) - 1
    cash = [x["net"] for x in path[1:]]
    result.update(
        status="成熟",
        g3=g,
        hc=int(g >= 0.15 and sum(cash) > 0),
        cash3=sum(cash),
        trail=";".join(map(str, cash)),
        bridge=path[0]["s"],
        sales=path[-1]["s"],
        profit=path[-1]["op"],
        actual_refs=";".join(x["refs"] for x in path),
        maturity=max(due, *(x["at"] for x in path)),
    )
    return result


def calculate(item):
    c = item["code"]
    changes = item["changes"]
    freeze = item["freeze"]
    batches = events27(item["rows"], freeze)
    first = {}
    for d in sorted(batches):
        ingest(first, batches[d], d, True)
    role = item["intervals"][0]["role"]
    firstyear = 2013 if role == "训练" else 2021
    cuts = {str(y) + "0630" for y in range(firstyear, 2026)}
    state = {}
    panel = []
    near = []
    clocks = []
    annual = []
    seen_q = -1
    initial = {i: period(first, i) for i in first}
    for day in sorted(set(batches) | cuts):
        changed = ingest(state, batches[day], day)
        if changed:
            clocks.append(
                dict(
                    day=day,
                    affected=";".join(map(qend, changed)),
                    refs=";".join(str(r["ref"]) for r in batches[day]),
                    revision=int(any(r["report_type"] == "4" for r in batches[day])),
                )
            )
        newest = max(
            (
                i
                for i in changed + [i + 1 for i in changed]
                if i > seen_q and period(state, i)
            ),
            default=seen_q,
        )
        fresh = newest > seen_q
        seen_q = newest
        if not firstyear <= int(day[:4]) <= 2025 or not (fresh or day in cuts):
            continue
        matches = [r for r in item["intervals"] if visible(r, day)]
        row = dict(
            code=c,
            role=role,
            cut=day,
            id=c + ":" + day,
            annual=int(day in cuts),
            fresh=int(fresh),
        )
        if len(matches) != 1:
            panel.append(
                dict(row, problem="多区间冲突" if matches else "未上市/退出/非区间")
            )
            continue
        m = matches[0]
        b = m["list_date"]
        age = int(day[:4]) - int(b[:4]) - int(day[4:] < b[4:])
        y = int(day[:4])
        row.update(
            sector=m["sector"],
            industry=m["industry"],
            chain=m["group"],
            age=age,
            short=int(age <= 3),
            delist=m["delist_date"],
            name=m["name"],
            origin=qend(newest) if newest >= 0 else None,
        )
        if newest < 0 or newest < qi(day) - 3:
            panel.append(dict(row, problem="缺近季"))
            continue
        q = newest
        hist = {i: period(state, i) for i in range(q - 5, q + 1)}
        f = features(hist, q)
        if not f or crossing(changes, (q - 5) // 4, q // 4, day):
            panel.append(dict(row, problem="缺版/非正基数" if not f else "已知跨重组"))
            continue
        start = qi(day) + 1
        row.update(**f, problem="", bridge_n=start - q - 1)
        trend = extrapolate(hist, q, start + 3)
        season = extrapolate(hist, q, start + 3, True)
        for h in (1, 2, 4):
            end = start + h - 1
            sig = signals(hist, q, start, h, trend)
            naive = signals(hist, q, start, h, season)
            if sig:
                row.update(
                    {
                        k + str(h): sig[k]
                        for k in ("dg", "dm", "cf", "cash", "persistent")
                    }
                )
            if not fresh:
                continue
            obs = dict(id=row["id"], h=h, start=qend(start), end=qend(end))
            if sig:
                obs.update({"pred_" + k: v for k, v in sig.items()})
                obs.update({"season_" + k: v for k, v in naive.items()})
            if qend(end) > freeze:
                obs.update(status="未成熟")
            elif m["delist_date"] and m["delist_date"] <= qend(end):
                obs.update(status="退市删失")
            elif crossing(changes, (q - 4) // 4, end // 4, freeze):
                obs.update(status="重组删失")
            else:
                target = signals(hist, q, start, h, initial)
                if not target:
                    obs.update(status="缺版或非正基数")
                else:
                    needed = sorted(
                        set(range(start, end + 1))
                        | {i - 4 for i in range(start, end + 1) if i - 4 > q}
                    )
                    obs.update(
                        **target,
                        status="成熟",
                        maturity=max(initial[i]["at"] for i in needed),
                        actual_refs=";".join(initial[i]["refs"] for i in needed),
                    )
            near.append(obs)
        if day in cuts:
            last = period(state, y * 4 - 1, True)
            prev = period(state, y * 4 - 5, True)
            if (
                not last
                or not prev
                or min(last["s"], prev["s"]) <= 0
                or crossing(changes, y - 2, y - 1, day)
            ):
                row["year_problem"] = "缺年报或跨重组"
            else:
                row.update(
                    annual_g=yoy(last, prev),
                    annual_margin=last["op"] / last["s"],
                    annual_net=last["net"] / last["s"],
                    scale=last["s"],
                    year_refs=last["refs"] + ";" + prev["refs"],
                )
                annual.append(
                    dict(id=row["id"], **outcome27(first, changes, row, freeze))
                )
        panel.append(row)
    return dict(code=c, panel=panel, near=near, annual=annual, clocks=clocks)
