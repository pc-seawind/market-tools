"""八家公司：经营资本、增长消退、兑现分布与价格反推；独立读本。"""

import sys
from math import log, log1p, expm1
from statistics import median
from collections import Counter
from pathlib import Path

from .growth_v34_bridge import table
from .growth_v34 import DOC
from .growth_v48 import write48
from .value_v216 import dispatch
from .value_note_source import now
from .research_work import lock, read
from .data import atomic_json
from .growth_v411_hk import hk_history
from .growth_v411_fit import slope411
from .growth_v411_panel import annual411
from . import growth_v412_worker as paths

SRC = DOC / "growth-v43"
NOTES = DOC / "growth-v411"
VERSION = "mt1.growth.4.12"
HK = {
    "01810.HK": ("issuer_dec_same", "reported"),
    "00992.HK": ("issuer_sep_sep", "issue28"),
}


def hk_inputs(c, old, root, history):
    case, claim = HK[c]
    rec = next(v for v in table(SRC / "hknew/hk.csv") if v["case"] == case)
    val = next(
        v
        for v in table(SRC / "hknew/hkvalue.csv")
        if v["case"] == case and v["claim"] == claim and float(v["w"]) == 0.10
    )
    note = read(SRC / "notes-hk.json")[c]
    profit = read(NOTES / "notes.json")["hk"][c]
    inv = next(v for v in table(root / "facts/hk.csv") if v["ticker"] == c)
    s1 = float(rec["sales"])
    if c == "01810.HK":
        s2 = note["later"] * 1e6
        shift = profit["fop2"] / note["later"] - profit["fop1"] / note["next"]
    else:
        frac = float(
            next(
                v["share"]
                for v in table(SRC / "hknew/anchors.csv")
                if v["case"] == case
            )
        )
        s2 = (frac * note["next"] + (1 - frac) * note["later"]) * 1e6
        shift = (frac * profit["fop1"] + (1 - frac) * profit["fop2"]) * 1e6 / s2 - (
            frac * profit["fop0"] + (1 - frac) * profit["fop1"]
        ) * 1e6 / s1
    annual = [v for v in history if v["ticker"] == c]
    growth = [log(v["s"] / a["s"]) for a, v in zip(annual, annual[1:])]
    fit = [dict(x=a, y=b) for a, b in zip(growth, growth[1:])]
    f = annual[-1]
    prior = dict(
        kf=f["pfa"] / f["s"], kd=f["ar"] / f["s"], ki=(f["inv"] - f["ap"]) / (-f["c"])
    )
    margin = float(rec["core"]) / s1
    return dict(
        group="self",
        sales=s1,
        s0=float(old["base"]),
        margin=margin,
        kind="core",
        net=float(rec["net"]),
        cash=float(rec["cash"]),
        core=float(rec["core"]),
        ex=0,
        base_s=s2,
        base_m=margin,
        h=median(v["core_rate"] for v in annual[-3:]),
        rho=0.0,
        alpha=1.0,
        n_fit=0,
        self_rho=slope411(fit, "x", "y"),
        self_points=len(fit),
        shift=shift,
        pair_n=1,
        ids=note["url"],
        prior=prior,
        claim=claim,
        ppe=float(inv["ppe"]),
        recv=float(old["recv"]),
        stock=float(old["netstock"]),
        skipped="不含其他应收应付",
        shares=float(val["shares"]),
        bridge=float(val["bridge"]),
        basis="发行人分部+单份UOB自然年收入",
        donors=[],
        rows=[],
    )


def a_inputs(c, root, series, sept):
    rec = next(
        v
        for v in table(SRC / "rebase/paths.csv")
        if v["ticker"] == c and v["method"] == "rebased"
    )
    fit = next(v for v in table(root / "check/fits.csv") if v["ticker"] == c)
    a = sept["20260930"]
    h = median(series[y]["m"] for y in [2023, 2024, 2025])
    rho, alpha = float(fit["growth"]), float(fit["margin"])
    s, m, g = float(rec["sales"]), float(rec["margin"]), float(rec["g"])
    group = fit["group"]
    pairs = table(root / "check/pairs.csv")
    reports = [p for p in pairs if p["ticker"] == c and p["origin"] == "2026"]
    annual = [
        r
        for r in table(root / "check/transitions.csv")
        if r["held"] == "False" and r["group"] == group and r["at"] <= "20261228"
    ]
    donors = []
    if reports:
        (r,) = reports
        base_s = s * (1 + float(r["g2"]))
        base_m = float(r["m2"])
        n = int(r["n"])
        ids = r["ids"]
        basis = "同报告相邻年收入比及合并毛利"
        for v in pairs:
            if (
                v["group"] == group
                and v["held"] == "False"
                and v["last2"]
                and max(v["last1"], v["last2"]) <= "20261228"
            ):
                donors.append(
                    dict(
                        firm=v["ticker"],
                        year=int(v["origin"]),
                        label=v["last2"],
                        ds=log(
                            (float(v["actual2"]) / float(v["actual1"]))
                            / (float(v["p2"]) / float(v["p1"]))
                        ),
                        dm=(float(v["gm2"]) - float(v["gm1"]))
                        - (float(v["m2"]) - float(v["m1"])),
                    )
                )
    else:
        base_s = s * (1 + expm1(rho * log1p(g)))
        base_m = h + alpha * (m - h)
        n = 0
        ids = None
        basis = "无配对报告，年度转移"
        for v in annual:
            donors.append(
                dict(
                    firm=v["ticker"],
                    year=int(v["year"]),
                    label=v["at"],
                    ds=float(v["y"]) - rho * float(v["x"]),
                    dm=float(v["ret"]) - alpha * float(v["dev"]),
                )
            )
    f = series[2025]
    prior = dict(kf=f["pfa"] / f["s"], kd=f["recv"] / f["s"], ki=f["stock"] / f["c"])
    current_reports = []
    for v in table(root / "facts/reports.csv"):
        if v["ticker"] == c and v["origin"] == "2026" and v["s2"] and v["c2"]:
            current_reports.append(
                dict(
                    key=v["key"],
                    growth=float(v["s2"]) / float(v["s1"]) - 1,
                    margin=1 - float(v["c2"]) / float(v["s2"]),
                )
            )
    return dict(
        group=group,
        kind="gross",
        s0=float(rec["s0"]),
        sales=s,
        margin=m,
        core=float(rec["core"]),
        net=float(rec["net"]),
        cash=float(rec["cash"]),
        ex=m - float(rec["core"]) / s,
        ppe=a["pfa"],
        recv=a["recv"],
        stock=a["stock"],
        skipped=a["skipped"],
        h=h,
        rho=rho,
        alpha=alpha,
        n_fit=int(fit["size"]),
        pair_n=n,
        ids=ids,
        prior=prior,
        base_s=base_s,
        base_m=base_m,
        basis=basis,
        donors=donors,
        rows=current_reports,
    )


def inputs412(root, hk):
    p, q = annual411(root)
    for f in table(DOC / "growth-v40/bridges.csv"):
        c = f["ticker"]
        args = {
            k: float(f[k])
            for k in (
                "tax",
                "run",
                "cost_rate",
                "variable",
                "shares",
                "price",
                "fx",
                "bridge",
            )
        }
        args.update(
            ticker=c,
            name=f["name"],
            currency="USD" if c == "00992.HK" else "CNY",
            dates="20260930/20261229",
            sourced=f["seen"],
        )
        if c in HK:
            args.update(hk_inputs(c, f, root, hk))
        else:
            args.update(a_inputs(c, root, p[c], q[c]))
        r = args["run"]
        args.update(
            kf=args["ppe"] / r,
            kd=args["recv"] / r,
            ki=args["stock"] / (r * args["cost_rate"]),
            g1=args["sales"] / args["s0"] - 1,
            base_g=args["base_s"] / args["sales"] - 1,
            units=args["shares"] * args["fx"],
        )
        yield c, args


def run(root):
    out = root / "path"
    with lock(out, blocking=False):
        done = out / "published.json"
        if done.exists():
            print(read(done))
            return
        cfg = out / "plan.json"
        if not cfg.exists():
            hk, detail = hk_history(root)
            x = dict(inputs412(root, hk))
            write48(out / "hk-annual.csv", hk)
            write48(out / "hk-fields.csv", detail)
            atomic_json(
                cfg,
                dict(
                    version=VERSION,
                    as_of=now(),
                    origin="财报截至2026/12/28、12/29收盘对照，2027沿用V4.10，不倒灌",
                    base="保持原现金和经营利润，不以现价选参。2028同报告相邻收入比、合并毛利，无报告A股用年转移；港股UOB收入、经营利润率另测。",
                    invest="营运资本与净固定投资先于增长，27当年净额不重置；28以后按年初先投入，年末经营回款，2034起零增长，维护资本开支等于折摊。",
                    contrast="扩张资本按最近9月快照或上一完整财年。价格反解、高速延续和利润消退相互独立，不加概率或权重。",
                    donors="冻结2027。历史同公司年联合转移第二年的增长对数误差和毛利变化误差；无报告者用同组年转移残差；不将港股匹配至A股。",
                    jobs=x,
                ),
            )
        ledger = read(cfg)["jobs"]
        jobs = list(ledger.items())
        res = dispatch(out, "jobs", paths, jobs, version=VERSION)
        write48(
            out / "inputs.csv",
            [
                dict(
                    {
                        j: a
                        for j, a in x.items()
                        if j not in ("donors", "prior", "rows")
                    },
                    **{"fy_" + k: v for k, v in x["prior"].items()},
                )
                for _, x in jobs
            ],
        )
        cnt = {}
        for key in (
            "annual",
            "values",
            "duration",
            "required",
            "cycle",
            "replay",
            "expect",
            "reference",
        ):
            rows = [
                s
                for c, v in res.items()
                if key != "cycle" or ledger[c]["group"] == "memory"
                for s in v[key]
            ]
            write48(out / (key + ".csv"), rows)
            cnt[key] = len(rows)
        pub = dict(
            version=VERSION,
            closed=now(),
            hosts=Counter(a["host"] for a in res.values()),
            counts=cnt,
        )
        atomic_json(done, pub)
        print(pub)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
