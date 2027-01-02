"""428 研究附表。只聚合已存记录，不采集、拟合或追加预测。"""

from collections import defaultdict
from .growth_v428_sources import DOC, ROOT, R2, table, save, read
from .growth_v428_report import measures, interval
from .growth_v428_revision import revisions, revision_features, paper

HISTORY = R2.parent


def chains():
    lines = defaultdict(list)
    for n, r in enumerate(table(HISTORY / "growth-v425/事件.csv"), 2):
        lines[r["code"], r["chain"]].append((n, r))
    for day in ("20220630", "20230630", "20240101", "20240630", "20241231", "20261229"):
        for (c, k), rows in lines.items():
            a = [(n, r) for n, r in rows if max(r["doc_day"], r["clock"]) <= day]
            by_stage = defaultdict(list)
            for n, r in a:
                by_stage[r["stage"]].append(str(n))
            yield dict(
                code=c,
                chain=k,
                day=day,
                den=len(lines),
                documents=len({r["doc"] for n, r in a}),
                stages=";".join(by_stage),
                refs=";".join(str(n) for n, r in a),
                last_doc=max((r["doc_day"] for _, r in a), default=None),
                **{s: ";".join(v) for s, v in by_stage.items()},
            )


def costs():
    a = defaultdict(list)
    for x in table(HISTORY / "growth-v424/中期原行.csv"):
        if x["end_date"] == "20260930" and x["report_type"] == "1":
            a[x["code"]].append(x)
    hk = {
        r["code"]: r
        for r in table(HISTORY / "growth-v420/r2/港股季度.csv")
        if r["i"] == "8106"
    }
    for r in table(R2 / "八股.csv"):
        c = r["code"]
        v = dict(
            code=c,
            name=r["name"],
            unit=r["unit"],
            report=r["asof"],
            single_s=r["s"],
            single_net=r["net"],
            margin=r["margin"],
            dm=r["dm"],
        )
        if c in hk:
            x = hk[c]
            yield dict(
                v,
                scope="Q",
                inv=float(x["inv"]) / 1e8,
                ar=float(x["ar"]) / 1e8,
                op=float(x["op"]) / 1e8,
                cfo=float(x["cfo"]) / 1e8,
                buy=float(x["capex"]) / 1e8,
                refs=x["url"] + x["lines"],
                seen=x["seen"],
            )
        else:
            items = a[c]
            data = {
                k: float(x[k]) / 1e8
                for x in items
                for k in "revenue oper_cost operate_profit inventories accounts_receiv prepayment acct_payable n_cashflow_act c_pay_acq_const_fiolta c_fr_sale_sg".split()
                if x[k]
            }
            d = data
            w = (
                d["inventories"]
                + d["accounts_receiv"]
                + d["prepayment"]
                - d["acct_payable"]
            )
            yield dict(
                v,
                scope="9M",
                inv=d["inventories"],
                ar=d["accounts_receiv"],
                work_proxy=w,
                inv_to_sales=d["inventories"] / d["revenue"],
                work_to_sales=w / d["revenue"],
                op=d["operate_profit"],
                cfo=d["n_cashflow_act"],
                buy=d["c_pay_acq_const_fiolta"],
                refs=";".join(x["id"] for x in items),
                seen=max(x["seen"] for x in items),
                **d,
            )


def bridges():
    # 德福：只合并电子电路铜箔和锂电铜箔；以制造总销量近似分母，不拼其他收入。
    for year, q, e, b, me, mb in [
        (2024, 92701, 1809092360.20, 5644633606.28, 1532965655.10, 4567614158.75),
        (2025, 140892, 1781064728.66, 10025598879.08, 1503156035.87, 8246568381.47),
    ]:
        yield dict(
            year=year,
            ton=q,
            electronic=e,
            battery=b,
            e_material=me,
            b_material=mb,
            sales_per_t=(e + b) / q,
            materials_per_t=(me + mb) / q,
            gap_per_t=(e + b - me - mb) / q,
            battery_mix=b / (e + b),
            ann="20260425",
            seen="2026-12-29T03:07:01.940488+08:00",
            url="https://static.cninfo.com.cn/finalpage/2026-04-25/1225182172.PDF#page=17",
            locator="p17 L22–23 及 p18 L35、62–70；元、吨",
        )


def support():
    obs = {(x["id"], x["horizon"]): x for x in table(DOC / "时点.csv")}
    groups = defaultdict(list)
    for x in table(DOC / "切分.csv"):
        groups[x["task"], x["day"], x["horizon"], "训练"].append(
            obs[x["id"], x["horizon"]]
        )
    for r in obs.values():
        if r["role"] != "训练" and r["status"] == "成熟" and not r["problem"]:
            groups["hc", r["day"], r["horizon"], r["role"]].append(r)
    for (t, d, h, role), a in sorted(groups.items()):
        out = dict(
            task=t,
            day=d,
            horizon=h,
            role=role,
            n=len(a),
            firms=len({r["code"] for r in a}),
        )
        for k in (
            "donor_cap",
            "donor_sales",
            "liability",
            "receipt",
            "monthly",
            "non_migrated",
            "speed",
            "dispersion",
            "all_three",
        ):
            if k == "non_migrated":
                available = [
                    r for r in a if r["monthly"] and r["vintage"] != "迁站重建"
                ]
            elif k == "all_three":
                available = [r for r in a if r["coverage"] == "CHR"]
            else:
                available = [r for r in a if r[k]]
            out[k] = len(available)
            out[k + "_firms"] = len({r["code"] for r in available})
        yield out


def flow():
    scored = defaultdict(list)
    for x in table(DOC / "逐笔.csv"):
        if x["arm"] == "BCHR" and x["outcome"] == "成熟":
            scored[x["role"], x["horizon"]].append(x)
    for (role, h), xs in scored.items():
        a = [
            x
            for x in table(DOC / "分母.csv")
            if x["role"] == role and x["status"] == "成熟" and x["origin"] <= "20220630"
        ]
        for group, drop in [
            ("全体", set()),
            ("并购后验敏感", {"002289.SZ", "600584.SH", "000725.SZ"}),
        ]:
            den = [r for r in a if r["code"] not in drop]
            ok = [
                dict(x, value=int(x["call"]))
                for x in xs
                if x["code"] not in drop and x["call"]
            ]
            yield dict(
                role=role,
                horizon=h,
                group=group,
                arm="BCHR",
                all_firms=len({r["code"] for r in den}),
                all_pos=sum(int(r["hc"]) for r in den),
                **measures(ok, len(den)),
            )


def monthly():
    a = {(r["series"], r["month"]): r for r in table(DOC / "月表.csv")}
    for (s, m), x in sorted(a.items()):
        prev = s, str(int(m) - 1)
        if m.endswith("01") or prev not in a:
            continue
        p = a[prev]
        delta = float(x["ytd"]) - float(p["ytd"])
        yield dict(
            series=s,
            product=x["product"],
            month=m,
            visible=max(x["ann"], p["ann"]),
            prior=p["ytd"],
            ytd=x["ytd"],
            diff=delta,
            printed=x["level"],
            gap=delta - float(x["level"]),
            prev=p["url"],
            url=x["url"],
        )


def resources():
    for p in sorted((ROOT / "rm").glob("*.receipt.json")):
        r = read(p)
        spec = read(p.with_name(p.name.replace(".receipt", "")))
        v = spec["candidates"][0]["binding"]
        yield dict(
            task=spec["task"],
            deadline=spec["deadline"],
            cores=v["cpu_cores"],
            memory=v["memory_mib"],
            request=r["request_id"],
            state=r["state"],
            **{k: r["result"][k] for k in ("unit", "host", "returncode")},
        )


def contrast():
    # 主结果之外的配对差，仅使用已经锁定的预测。
    g = defaultdict(dict)
    for x in table(DOC / "金额.csv"):
        if x["group"] not in ("总体", "同有CHR", "缺R", "非车"):
            continue
        g[x["role"], x["horizon"], x["group"], x["metric"]].setdefault(x["arm"], {})[
            x["id"]
        ] = float(x["error"])
    for (role, h, group, metric), m in g.items():
        for key, a in m.items():
            for name in ("B", "动态"):
                if name not in m or name == key:
                    continue
                b = m[name]
                ids = sorted(a.keys() & b.keys())
                avg, lo, hi = interval(
                    [(i.split(":")[0], abs(a[i]) - abs(b[i])) for i in ids]
                )
                yield dict(
                    role=role,
                    horizon=h,
                    group=group,
                    metric=metric,
                    arm=key,
                    base=name,
                    n=len(ids),
                    delta_mae=avg,
                    lo=lo,
                    hi=hi,
                )


def crossing():
    rev = {(r["code"], r["new"], r["fy"]): r for r in table(DOC / "修订.csv")}
    projects = defaultdict(list)
    for n, x in enumerate(table(HISTORY / "growth-v425/事件.csv"), 2):
        if x["stage"] in (
            "批量交付",
            "验收",
            "收现",
            "失败",
            "存货",
            "在手",
            "收入",
            "客户认证",
            "价格",
        ):
            projects[x["code"]].append((n, x))
    for r in table(DOC / "八股修订.csv"):
        c = r["code"]
        m = rev.get((c, r["pair_ids"], r["fy"]))
        day = m["date"] if m else "20261229"
        linked = [
            (n, x) for n, x in projects[c] if max(x["doc_day"], x["clock"]) <= day
        ]
        yield dict(
            r,
            day=day,
            metric=m["metric"] if m else None,
            phase=m["phase"] if m else None,
            gap_days=m["lag"] if m else None,
            prior=m["v0"] if m else None,
            current=m["v1"] if m else None,
            stages=";".join(dict.fromkeys(x["stage"] for n, x in linked)),
            rows425=";".join(str(n) for n, x in linked),
        )
    for x in table(DOC / "时点.csv"):
        if not x["pair_ids"]:
            continue
        for pid in x["pair_ids"].split(";"):
            m = rev[x["code"], pid, str(int(x["day"][:4]) + 1)]
            yield dict(
                code=x["code"],
                fy=m["fy"],
                day=x["day"],
                id=x["id"],
                horizon=x["horizon"],
                role=x["role"],
                pair_ids=pid,
                metric=m["metric"],
                phase=m["phase"],
                gap_days=m["lag"],
                prior=m["v0"],
                current=m["v1"],
                speed=m["speed"],
                dm=x["dm"],
                report=x["at"],
                cap=x["donor_cap"],
                receipt=x["receipt"],
                liability=x["liability"],
                hc=x["hc"],
                status=x["status"],
            )


def breadth():
    # 固定原测试预测，不用此附表重判。每个补件取2025E人民币百万。
    extra = []
    for c, n, p, line, value in [
        ("300666", 7, 2, 19, 4754),
        ("300666", 11, 2, 21, 4754),
        ("300666", 8, 1, 97, 4427),
        ("300666", 13, 1, 103, 4324),
        ("600584", 8, 1, 73, 39954.40),
        ("600584", 18, 1, 77, 36583.71),
        ("600584", 10, 2, 16, 38302),
        ("600584", 13, 2, 20, 38302),
    ]:
        f = ROOT / "free" / (c + "-2023")
        r = read(f)["data"][n - 1]
        key = r["infoCode"]
        src = paper(key, p, line, value)
        extra.append(
            dict(
                code=c + (".SH" if c == "600584" else ".SZ"),
                org=r["orgCode"],
                broker=r["orgSName"],
                id=key,
                date=max(key[2:10], r["publishDate"][:10].replace("-", "")),
                fy=2025,
                value=value,
                unit="CNY百万",
                metric="主营收入" if r["orgSName"] == "中银证券" else "营业收入",
                problem="主营非营业" if r["orgSName"] == "中银证券" else "",
                catalog=n,
                catalog_url=read(f.with_suffix(".meta"))["url"],
                scope="揭晓后核列",
                seen=src["pdf_seen"],
                **src,
            )
        )
    save("分歧补件", extra)
    ann = defaultdict(set)
    for x in table(DOC / "原行.csv"):
        if x["report_type"] == "1" and x["revenue"] and x["clock"]:
            ann[x["ts_code"]].add(max(x["end_date"], x["clock"]))
    pairs = list(revisions(extra, ann))
    combined = []
    for x in table(DOC / "修订交叉.csv"):
        if x["role"] != "新链" or x["horizon"] != "365日":
            continue
        org = next(
            r
            for r in table(DOC / "修订.csv")
            if r["new"] == x["pair_ids"] and r["fy"] == "2025"
        )
        sub = [org] + [r for r in pairs if r["code"] == x["code"]]
        combined.append(
            dict(
                code=x["code"],
                day=x["day"],
                dm=x["dm"],
                sources=";".join(r["broker"] for r in sub),
                **revision_features(sub, x["day"], 2025),
            )
        )
    save("分歧修订", pairs)
    save("分歧旁算", combined)


def main():
    breadth()
    save("增量误差", contrast())
    save("修订交叉", crossing())
    save("项目交叉", chains())
    save("营运占用", costs())
    save("铜箔拆分", bridges())
    save("信号支持", support())
    save("全体流失", flow())
    save("累计桥", monthly())
    save("资源回执", resources())
    save(
        "续读回执",
        (
            r
            for p in sorted((ROOT / "prospective/receipts").glob("*.json"))
            for r in read(p)
        ),
    )
    save("免费取数", (read(p) for p in sorted((ROOT / "free").glob("*.meta"))))


if __name__ == "__main__":
    main()
