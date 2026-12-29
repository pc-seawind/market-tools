"""仅开发验收。用 CSV 和独立的现金序列重算临界值，不 import 原估值模块。
python3 tests/test_growth_v411_delivery.py [原始研报缓存目录]
"""

import csv
import json
import sys
from collections import defaultdict
from decimal import Decimal as D, localcontext
from math import isclose
from pathlib import Path
from statistics import median, mean

DOC = Path(__file__).resolve().parents[1] / "docs"
BASE = DOC / "growth-v411"
OLD = DOC / "growth-v43"


def read(k, folder=BASE):
    with (folder / (k + ".csv")).open(encoding="utf-8-sig") as h:
        return list(csv.DictReader(h))


def close(a, b, abs_tol=2e-9):
    assert isclose(float(a), float(b), rel_tol=5e-10, abs_tol=abs_tol), (a, b)


def match(records, **keys):
    (a,) = [r for r in records if all(r[k] == str(v) for k, v in keys.items())]
    return a


def dec(a, cols):
    return [D(a[k]) for k in cols.split()]


def cash415(base, year, path, case="price"):
    """按年逐步走，不用生产公式的等比和或望远镜。"""
    s, m, h, ex, v, kd, ki, tax = dec(base, "sales margin h ex variable kd ki tax")
    z = s * (1 - m)
    q = h + (m - h) * path**year
    cur = s if case == "cost" else z / (1 - q)
    cost = cur * (1 - q)
    n = (cur - cost - (ex - v) * s - v * cur) * (1 - tax)
    use = cur * kd + ki * cost
    return n, use


def cashpath415(p, mode, w, keep=None, q=None):
    cash, adj, units = dec(p, "cash bridge units")
    d = 1 + w
    pv = cash / d
    n, k = cash415(p, 0, D(1), mode)
    steps = 600 if keep is None else keep + 1
    for j in range(1, steps + 1):
        if keep is None:
            nn, kk = cash415(p, j, q, mode)
        else:
            nn, kk = cash415(p, j, D(1 if j <= keep else 0), mode)
        pv += (nn / d - (kk - k)) / d**j
        n, k = nn, kk
    return (pv + n / w / d ** (steps + 1) + adj) / units


def check_reports(cache):
    reports = read("facts/reports")
    assert len(reports) == len(set(r["key"] for r in reports)) == 221
    for a in reports:
        assert a["url"].startswith("https://")
        if cache and a["s2"]:
            doc = (
                cache
                / ("evidence" if a["held"] == "True" else "public")
                / (a["key"] + ".txt")
            )
            text = doc.read_text().split("\f")
            for field, scale, ref in (
                ("s", "scale", "sales_ref"),
                ("c", "cost_scale", "cost_ref"),
                ("flow", "scale", "flow_ref"),
                ("invest", "scale", "invest_ref"),
            ):
                if not a[field + "2"]:
                    continue
                p, ln = a[ref].split("|")[0].replace("p", "").split(":L")
                line = (
                    text[int(p) - 1]
                    .split("\n")[int(ln) - 1]
                    .replace(",", "")
                    .replace(" ", "")
                )
                # 仅有一处跨行数字，原页码和人工接列原因已归档。
                if field == "c" and a["key"] == "AP202411061640737906":
                    rows = text[int(p) - 1].split("\n")
                    top = rows[int(ln) - 2].split()
                    bottom = rows[int(ln)].split()
                    assert "营业成本" in line
                    for j in (0, 1, 2):
                        assert D(a["c" + str(j)]) == D(top[j - 3] + bottom[j - 3]) * D(
                            a[scale]
                        )
                    continue
                for j in ("1", "2"):
                    b = abs(D(a[field + j]) / D(a[scale]))
                    val = format(b, ".7f")
                    if "." in val:
                        val = val.rstrip("0").rstrip(".")
                    assert val in line, (a["key"], ref, p, ln, val, line)
        for j in ("1", "2"):
            if a["cash" + j]:
                close(D(a["flow" + j]) - abs(D(a["invest" + j])), a["cash" + j])
    for r in read("check/pairs"):
        use = [t for t in reports if t["key"] in r["ids"].split(";")]
        assert len(use) == int(r["n"]) == len({t["org"] for t in use})
        assert max(t["date"] for t in use) <= r["known"] <= r["cut"]
        for j in ("1", "2"):
            denom = sum(D(t["s" + j]) for t in use)
            close(D(r["base"]) * denom / sum(D(t["s0"]) for t in use), r["p" + j])
            close(1 - sum(D(t["c" + j]) for t in use) / denom, r["m" + j])
    return dict(
        reports=len(reports),
        complete=sum(bool(r["s2"] and r["c2"]) for r in reports),
        with_cash=sum(bool(r["cash1"] and r["cash2"]) for r in reports),
    )


def hand415():
    inputs = {r["ticker"]: r for r in read("path/inputs")}
    assert len(inputs) == 8
    old = {r["ticker"]: r for r in read("bridges", DOC / "growth-v40")}
    annual = read("path/annual")
    operating = read("path/values")
    source = read("facts/annual")
    transitions = read("check/transitions")
    current = read("check/pairs")
    hk = read("path/hk-annual")
    hk_links = json.loads((OLD / "notes-hk.json").read_text())
    old_hk = read("hknew/hkvalue", OLD)
    rebase = read("rebase/paths", OLD)
    results = {}
    for t, p in inputs.items():
        origin = old[t]
        close(origin["price"], p["price"])
        is_a = p["kind"] == "gross"
        if is_a:
            for k in ("shares", "bridge"):
                close(p[k], origin[k])
            reb = match(rebase, ticker=t, method="rebased")
            for k in ("core", "cash", "net", "margin", "sales"):
                close(reb[k], p[k])
            raw = match(source, ticker=t, end="20260930")
            ppe = sum(dec(raw, "fix_assets_total cip_total"))

            def value(k):
                return D(raw[k]) if raw[k] else D(0)

            cash_in = (
                value("accounts_receiv")
                + value("notes_receiv")
                - value("contract_liab")
            )
            chain = (
                value("inventories")
                + value("prepayment")
                - value("acct_payable")
                - value("notes_payable")
            )
            close(cash_in, p["recv"], 0.001)
            close(chain, p["stock"], 0.001)
            close(ppe, p["ppe"], 0.001)
            margins = [
                1 - D(r["oper_cost"]) / D(r["revenue"])
                for r in source
                if r["ticker"] == t and r["end"] in ("20231231", "20241231", "20251231")
            ]
            assert len(margins) == 3
            close(median(margins), p["h"])
            donors = [
                r
                for r in transitions
                if r["group"] == p["group"] and r["held"] == "False"
            ]
            assert len(donors) == int(p["n_fit"])
            for x, y, z in (("x", "y", "rho"), ("dev", "ret", "alpha")):
                close(
                    sum(D(q[x]) * D(q[y]) for q in donors)
                    / sum(D(q[x]) ** 2 for q in donors),
                    p[z],
                )
            if int(p["pair_n"]):
                q = match(current, ticker=t, origin="2026")
                close(D(q["r2"]) * D(p["sales"]) / D(q["r1"]), p["base_s"])
                close(q["m2"], p["base_m"])
            else:
                close((1 + D(p["g1"])) ** D(p["rho"]) - 1, p["base_g"])
                close(
                    D(p["h"]) + (D(p["margin"]) - D(p["h"])) * D(p["alpha"]),
                    p["base_m"],
                )
        else:
            doc = hk_links[t]
            hkrow = match(
                old_hk,
                case="issuer_dec_same" if t == "01810.HK" else "issuer_sep_sep",
                claim=p["claim"],
                w="0.1",
            )
            close(p["bridge"], hkrow["bridge"])
            close(p["shares"], hkrow["shares"])
            fraction = (
                D(0)
                if t == "01810.HK"
                else D(
                    match(read("hknew/anchors", OLD), case="issuer_sep_sep")["share"]
                )
            )
            close(
                (D(doc["next"]) * fraction + D(doc["later"]) * (1 - fraction)) * 10**6,
                p["base_s"],
            )
            for r in [v for v in hk if v["ticker"] == t]:
                close(D(r["s"]) + D(r["c"]), r["gp"])
                close(sum(dec(r, "gp selling admin rd")), r["core"])
        run, rate, kf, kd, ki = dec(p, "run cost_rate kf kd ki")
        close(D(p["ppe"]) / run, kf)
        close(D(p["recv"]) / run, kd)
        close(D(p["stock"]) / run / rate, ki)
        s, g, m, net, cash = dec(p, "sales g1 margin net cash")
        w, br, units = D(".1"), D(p["bridge"]), D(p["shares"]) * D(p["fx"])
        op_pv = cash / (1 + w)
        peak = max(s, run)
        fee_peak = s
        previous_cost = s * (1 - m if is_a else rate)
        for j in range(1, 7):
            r = match(annual, ticker=t, year=2027 + j, case="link")
            g = D(p["base_s"]) / s - 1 if j == 1 else (1 + g) ** D(p["rho"]) - 1
            h = D(p["h"])
            m = D(p["base_m"]) if j == 1 else h + (m - h) * D(p["alpha"])
            s1 = s * (1 + g)
            fee_peak = max(s1, fee_peak)
            core = s1 * m
            if is_a:
                core -= (
                    D(p["variable"]) * s1 + (D(p["ex"]) - D(p["variable"])) * fee_peak
                )
            new_n = core - max(core, 0) * D(p["tax"])
            c = s1 * (1 - m if is_a else rate)
            new_k = (s1 - s) * kd + (c - previous_cost) * ki + max(0, s1 - peak) * kf
            for k, z in (
                ("n", new_n),
                ("s", s1),
                ("cash", new_n - new_k),
                ("k", new_k),
                ("m", m),
            ):
                close(z, r[k], 0.002)
            if new_k > 0:
                close((new_n - net) / new_k, r["delta_roc"], 2e-8)
            op_pv += (new_n / (1 + w) - new_k) / (1 + w) ** j
            net, s, previous_cost, peak = new_n, s1, c, max(peak, s1)
        equity = (br + op_pv + net / w / (1 + w) ** 7) / units
        a = match(operating, ticker=t, w="0.1", case="link")
        close(equity, a["value"])
        results[t] = dict(pv_10=float(equity), gap=float(abs(equity - D(a["value"]))))
    return results


def underlying415():
    values = read("path/values")
    by_t = {v["ticker"]: v for v in read("path/inputs")}
    flows = defaultdict(list)
    for r in read("path/annual"):
        flows[r["ticker"], r["case"]].append(r)
    for p in values:
        c = p["ticker"]
        x = by_t[c]
        w = D(p["w"])
        a = flows[
            c, "link" if p["case"] in ("end_paid", "terminal_reset") else p["case"]
        ]
        assert len(a) == 7
        net, cash = dec(a[0], "n cash")
        eq = D(x["bridge"]) + (cash + net / w) / (1 + w)
        for j, r in enumerate(a[1:], 1):
            # 净利润变化资本化 - 新增资本；与逐笔折现应相等
            updated = D(r["n"])
            eq += (
                (updated - net) / w
                - D(r["k"]) / (1 + w if p["case"] == "end_paid" else 1)
            ) / (1 + w) ** j
            net = updated
        eq += ((D(p["end_net"]) - net) / w - D(p["reset_k"])) / (1 + w) ** 7
        if D(p["end_net"]) > 0:
            close(eq / D(x["units"]), p["value"])
        else:
            assert p["value"] == "" and p["reason"]
    for p in read("frontier/component"):
        if p["year"] == "2033":
            close(
                sum(dec(p, "stop27 scale profitability investment")),
                match(values, ticker=p["ticker"], case="link", w=p["w"])["value"],
            )
    for p in read("frontier/strength"):
        price = by_t[p["ticker"]]["price"]
        close(p["fully_solved"], price)
        if p["need_gm"]:
            close(p["gm_check"], price)
    for p in read("path/duration"):
        x = by_t[p["ticker"]]
        if p["hold"]:
            if int(p["hold"]) > 0:
                assert D(p["prior"]) < D(x["price"]) <= D(p["value"])
            else:
                assert D(p["immediate"]) >= D(x["price"])
            close(p["algebra_gap"], 0)
    for p in read("path/required"):
        if p["delta"] and p["already"] == "False":
            close(p["delta"], 0)
    for p in read("joint/funding"):
        for k in ("residual", "cash_gm_check"):
            if p[k]:
                close(p[k], 0, 0.001)
    for p in read("path/cycle"):
        x = by_t[p["ticker"]]
        close(cashpath415(x, p["shock"], D(p["w"]), keep=int(p["keep"])), p["value"])
    for p in read("duration/memory"):
        x = by_t[p["ticker"]]
        close(cashpath415(x, p["mode"], D(p["w"]), q=D(p["reference"])), p["ref_value"])
        if p["half"]:
            close(cashpath415(x, p["mode"], D(p["w"]), q=D(p["alpha"])), x["price"])
    for p in read("duration/fade"):
        if not p["half"]:
            continue
        x = by_t[p["ticker"]]
        s, net, k = dec(flows[p["ticker"], "link"][1], "s n k")
        w, f = D(p["w"]), D(p["alpha"])
        acc = D(x["bridge"]) + (D(x["cash"]) - k + net / (1 + w)) / (1 + w)
        rate = net / s
        cap = D(flows[p["ticker"], "link"][1]["unit_k"])
        for j in range(1, int(p["years"]) + 1):
            sale = s * (1 + D(x["base_g"])) ** (f**j)
            acc += (sale * rate / (1 + w) - cap * (sale - s)) / (1 + w) ** (1 + j)
            s = sale
        acc += s * rate / w / (1 + w) ** (int(p["years"]) + 2)
        close(acc / D(x["units"]), x["price"])
        close(s, p["end"])
    return dict(
        paths=len(flows),
        discounted=len(values),
        steps=len(read("path/cycle")),
        fade_solutions=sum(bool(x["half"]) for x in read("duration/fade")),
        memory_solutions=sum(bool(x["half"]) for x in read("duration/memory")),
    )


def errors415():
    back = read("check/back")
    multi = read("check/multi")
    effects = read("frontier/valid")
    origins = read("joint/errors")
    for a in back + multi + effects + origins:
        for f in (
            "cut",
            "known",
            "fit_latest",
            "k_latest",
            "origin" if "method" in a else "last",
            "trained",
        ):
            if a.get(f):
                assert a[f] <= a["cut"]
        if "label" in a:
            assert a["cut"] < a["label"]
        if "margin_err" in a or "err_cash" in a:
            assert not a.get("last") or a["last"] <= a["cut"]
    for r in back:
        assert r["last"] <= r["cut"] < r["actual"]
    scores = {}
    for label, rows, metric, period, mode in [
        ("second_sales", multi, "s_err", 2, ("ratio", "again", "flat2", "quoted")),
        ("third_cumulative", back, "cum_err", 3, ("fit", "flat", "carry")),
        (
            "second_cash",
            effects,
            "cash_err",
            2,
            ("annual", "hold", "report", "no_capital"),
        ),
    ]:
        for held in ("False", "True"):
            pool = defaultdict(dict)
            for r in rows:
                if (
                    r["held"] == held
                    and r.get("steps", "2") == str(period)
                    and r[metric]
                ):
                    pool[r["method"]][r["ticker"], r.get("year") or r["origin"]] = (
                        float(r[metric])
                    )
            keys = set.intersection(*(set(pool[k]) for k in mode))
            scores[label + ("_held" if held == "True" else "_peers")] = dict(
                n=len(keys),
                firms=len({v[0] for v in keys}),
                **{m: mean(abs(pool[m][k]) for k in keys) for m in mode},
            )
    blocks = read("joint/blocks")
    for a in read("joint/forecast"):
        t = [
            p
            for p in blocks
            if all(p[k] == a[k] for k in ("ticker", "mode", "horizon"))
        ]
        assert len(t) == int(a["n_yrs"])
        for k in ("s", "n", "cash", "cumulative"):
            close(mean(D(d[k]) for d in t), a[k])
        close(
            mean(D(d["s"]) * D(d["m"]) for d in t),
            D(a["s"]) * D(a["m"]) + D(a["gross_cov"]),
        )
    combined = read("duration/linked")
    assert len(combined) == len({(p["ticker"], p["firm"], p["year"]) for p in combined})
    for a in read("duration/means"):
        z = [p for p in combined if p["ticker"] == a["ticker"] and p[a["field"]]]
        assert len(z) == int(a["used"])
        close(mean(D(p[a["field"]]) for p in z), a["mean"])
    for r in combined:
        assert r["known"] <= "20261228"
        if r["c2"]:
            close(sum(dec(r, "c1 c2")), r["c12"])
            close(D(r["s2"]) / D(r["s1"]) - 1, r["g2"])
    return scores


def verify415(cache=None):
    with localcontext() as d:
        d.prec = 38
        return dict(
            sources=check_reports(cache),
            base=hand415(),
            algebra=underlying415(),
            rolling=errors415(),
        )


if __name__ == "__main__":
    print(
        json.dumps(
            verify415(Path(sys.argv[1]) if len(sys.argv) > 1 else None),
            indent=2,
            ensure_ascii=False,
        )
    )
