"""冻结 118 的逐股增量。工作端只取登记的中报文本；协调端负责查原始路径和发布。"""

from pathlib import Path
from collections import Counter
from . import value_v211_books as books
from .data import atomic_json
from .research_work import read
from .review_time import instant
from .value_daily import ROOT
from .value_financial_facts import DEBT, NONOP
from .value_note_source import now
from .value_outlook import compute
from .value_outlook_inputs import shares
from .value_panel_inputs import revisions
from .value_range_evidence import reconcile
from .value_range_report import csv_rows

VERSION = "mt1.v2.11.0"
FOCUS = ("000680.SZ", "000729.SZ", "600309.SH")
PATTERNS = {
    "缺权益桥": "^.*(货币资金|租赁负债|长期应付|现金及现金等价物余额|应付债券|预计负债|一年内到期)",
    "账面桥": "投资性房地产|计提或摊销|使用权资产折旧|固定资产折旧|利息费用|长期待摊费用摊销|新增租赁|公允价值变动收益|资产处置收益",
    "历史条件": "(应付.*(工程|设备|购建|材料|采购|其他)|工程.*应付|购建.*未付|租赁新增|新增租赁|租赁变更)",
}


def prepare_inputs(dest, rows):
    for r in rows:
        c = r["code"]
        file = dest / "inputs" / (c + ".json")
        if file.exists():
            continue
        p = read(Path(r["evidence"]))
        pages = Path(p["document"]["text"]).read_text().split("\f")
        facts = dict(
            code=c,
            scope=p["scope"],
            model_version=VERSION,
            target={str(n): s for n, s in enumerate(pages, 1) if s.strip()},
            pattern=PATTERNS.get(
                r["subset"],
                "稀释每股收益|股本变动|库存股|可转债转股|回购注销|利润分配方案",
            ),
        )
        if c in books.READING:
            spec, comment = books.READING[c]
            facts.update(
                lines={
                    f"{n}:{k}": pages[n - 1].splitlines()[k - 1]
                    for n, k in books.locations(spec)
                },
                cells=p["cells"],
                debt=DEBT,
                nonop=NONOP,
            )
        if c in books.PROPERTY:
            n, k = books.PROPERTY[c]
            facts.update(
                charge=pages[n - 1].splitlines()[k - 1],
                cells={
                    key: p["cells"][key] for key in ("depr_fa_coga_dpba", "fa_accrued")
                },
            )
        atomic_json(file, dict(facts=facts))
    compute(dest, [r["code"] for r in rows], extension=books)


def new_cases(r, p, z):
    # 只解除已被当期计提行解释的这一条差异，原现金流附表含此项，不再加回。
    c = r["code"]
    detail = z["property_charge"]
    n, k = books.PROPERTY[c]
    pages = Path(p["document"]["text"]).read_text().split("\f")
    detail.update(
        page=n,
        line=k,
        evidence=pages[n - 1].splitlines()[k - 1],
        basis="投资性房地产当期计提或摊销，非原值或增加合计；只解释现金附表差额，不二次加回",
    )
    if not detail["column"]:
        return None
    prior = read(Path(r["v210_paper"]))
    proof = prior["proof"]
    inc = proof.get("roll", {}).get("increase")
    diffs = [s for s in p["differences"] if not s.startswith("depr_fa_coga_dpba ")]
    h = reconcile(
        dict(p, differences=diffs), proof, sorted({0, inc}) if inc is not None else None
    )
    h.update(split=proof.get("breakdown"), prior=r["v210_paper"])
    if detail["column"] == "房屋":
        h["gaps"].append("仅房屋折旧配平；另核土地摊销与无形口径")
    return h


def coverage(dest, rows, v, source, seller):
    folder = dest / "books"
    prepare_inputs(folder, rows)
    caps = shares(
        read(ROOT / "financial" / v["epoch"] / "catalog.json"),
        v["day"],
        instant(v["evidence_at"]),
        [r["code"] for r in rows],
    )
    summary = {}
    for r in rows:
        c = r["code"]
        name = c + ".json"
        target = dest / "coverage" / name
        if target.exists():
            summary[c] = read(target)["summary"]
            continue
        p = read(Path(r["evidence"]))
        z = read(folder / "results" / name)
        g = list(r["study_gaps"])
        history = None
        if c in books.READING:
            z.update(
                lines=read(folder / "inputs" / name)["facts"]["lines"],
                interpretation=books.READING[c][1],
            )
            g = [z["interpretation"]] + list(
                dict.fromkeys(
                    s
                    for t in z["periods"].values()
                    for s in t["reasons"]
                    if s != z["interpretation"]
                )
            )
        if c in books.PROPERTY:
            history = new_cases(r, p, z)
            if history:
                g = history["gaps"] or ["仅按原分类，需核两期采购合同"]
        q3 = next(
            (t for t in source[c]["periods"] if t["end_date"] == "20260930"), None
        )
        checks = r["v210_checks"]
        if checks:
            prior = read(Path(checks))
            forecast, omitted = prior["forecast"], prior["omitted"]
        else:
            forecast, omitted = revisions(
                seller.get(c, []), v["day"], instant(v["seller_cut"])
            )
        cap = caps.get(c)
        h1 = p["cells"].get("capital", {}).get("value")
        gates = dict(
            q3_summary=q3,
            capital_h1_cny=h1,
            shares=cap,
            archive=checks,
            action="按原检查和缺项续接"
            if checks and "q3" in prior
            else "无本批配套9月原表、期后行动与摊薄闭环，不能由市场总股本推定",
            seller={
                y: {k: t[k]["n"] for k in ("op_rt", "np", "eps")}
                | {"full": len(t["full"])}
                for y, t in forecast.items()
            },
        )
        delta = z.get("closed", False)
        add = len(history["cases"]) if history else 0
        if c == "002241.SZ":
            g.insert(0, "歌尔独立对照，不并入原三家")
        if delta:
            g.append("账面桥不外推；缺九月完整合并、期后行动和稀释，另核经营路径")
        s = summary[c] = dict(
            code=c,
            name=r["name"],
            group=r["group"],
            subset=r["subset"],
            historical=r["historical"],
            bridge=r["bridge"],
            new_bridge=delta,
            new_conditional=add,
            seller_full=[gates["seller"][str(y)]["full"] for y in (2026, 2027, 2028)],
            q3_summary=bool(q3),
            market_shares=cap and cap["shares"],
            gaps=g,
            paper=str(target),
            host=z["host"],
        )
        atomic_json(
            target,
            dict(
                version=VERSION,
                summary=s,
                reviewed_at=now(),
                source=r,
                document=p["document"],
                scope=p["scope"],
                unit=p["unit"],
                currency=p["currency"],
                periods=[p["period"], p["opening_period"]],
                cells=p["cells"],
                increment=z,
                conditional_history=history,
                gates=gates,
                forecasts=forecast,
                omitted=omitted,
            ),
        )
    csv_rows(dest / "financial-only.csv", summary.values())
    return summary


def cohort(dest, v, ranked, supp):
    rows = []
    for r in ranked:
        c = r["code"]
        old = c in v["summary"]["historical_added"] or r["historical"]
        item = dict(
            code=c,
            name=r["name"],
            group=r["group"],
            layer=v["summary"]["classification"][c],
            protected=r["conditional_only"],
            study=c in v["items"],
            base=c in v["recheck"]["base_codes"],
            rankable=c in v["recheck"]["rankable_codes"],
            historical=old,
            bridge=r["bridge"],
            both=old and r["bridge"],
            new_bridge=supp.get(c, {}).get("new_bridge", False),
        )
        item.update(
            after_bridge=item["bridge"] or item["new_bridge"],
            after_both=item["both"] or item["new_bridge"],
        )
        rows.append(item)
    csv_rows(dest / "cohort.csv", rows)

    def counts(group):
        return dict(
            n=len(group),
            layers=dict(Counter(r["layer"] for r in group)),
            **{
                k: sum(r[k] for r in group)
                for k in rows[0]
                if k not in ("name", "code", "group", "layer")
            },
        )

    return {
        str(len(pool)): counts(pool)
        for pool in (rows, [r for r in rows if r["group"] == "new"])
    }
