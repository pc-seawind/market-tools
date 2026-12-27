"""已审原表到独立条件研究，原三家、独立样本及新增试算不并池。"""

from pathlib import Path
from . import (
    value_panel_model,
    value_joint_model,
    value_v211_model,
    value_v212_model,
    value_v213_model,
    value_v214_model,
)
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .value_v212_evidence import amounts, tables, issuer, WC, DEBT, NONOP, EBIT
from .value_note_statements import BS, GROUPS, _rows, _number
from .value_v214_notes import VERSION
from .value_outlook import compute


def long_claim(text, q):
    """原窄表未标记长期应付排除，严格用同列非流动合计。"""
    row = q["cells"].get("long_payable")
    if row and row["value"] is not None:
        return row["value"], row
    start = q["headers"][BS][0][0]
    lines = [
        (i, s)
        for i, page in enumerate(text.split("\f"), 1)
        if i >= start
        for s in page.splitlines()
        if s.strip()
    ]
    total = "非流动负债合计"
    parts = {}
    for name, page, evidence, pair in _rows(lines, BS, False):
        if name == total:
            if parts and sum(_number(t["raw"]) for t in parts.values()) == _number(
                pair[0]
            ):
                return 0, dict(
                    excluded="非流动同列闭合，未列长期应付款，非报零",
                    page=page,
                    total=pair[0],
                    evidence=evidence,
                    parts=parts,
                )
            break
        if name in GROUPS[total].split() and _number(pair[0]) is not None:
            parts[name] = dict(page=page, raw=pair[0], evidence=evidence)
    raise ValueError("长期应付未列且同列未闭合")


def excerpts(raw, proof):
    records = []
    for s in proof:
        key, p, span = s.split(":")
        doc = read(raw / "documents" / (key + ".json"))
        lo, hi = map(int, span.split("-"))
        lines = Path(doc["text"]).read_text().split("\f")[int(p) - 1].splitlines()
        records.append(dict(doc=doc, location=s, lines=lines[lo - 1 : hi]))
    return records


def quarter(doc):
    text = Path(doc["text"]).read_text()
    q = tables(text)
    return dict(q, source=doc, observed_at=now())


def prepare(root, parent, study, review):
    base = read(study / "published.json")
    raw = read(Path(base["source"]) / "evidence.json")
    rel = read(Path(base["relative"]))
    jobs = []
    for docid, case, i in (
        (k, v, i) for k, v in review.items() for i in v.get("cases", [None])
    ):
        doc = read(root / "raw/documents" / (docid + ".json"))
        c = doc["code"]
        key = c if i is None else f"{c}-{i}"
        name = key + ".json"
        path = root / "model/inputs" / name
        jobs.append(key)
        if path.exists():
            continue
        src = study / "coverage" / (c + ".json")
        h = read(src)
        hist = read(Path(h["source"]["evidence"]))["history"]
        gate = read(study / "gates" / (c + ".json"))
        if i is not None:
            hist = h["conditional_history"]["cases"][i]
        q = quarter(doc)
        a = amounts(q["cells"])
        prior = amounts(q["prior"])
        opening = amounts(h["cells"])
        page, line, segment, sales, cost = case["driver"]
        driver = dict(
            page=page,
            line=line,
            segment=segment,
            sales=sales,
            cost=cost,
            evidence=Path(h["document"]["text"])
            .read_text()
            .split("\f")[page - 1]
            .splitlines()[line - 1],
            fail=case["review"],
        )
        action = case["action"]
        periods = {r["end_date"]: r for r in raw[c]["periods"]}
        extra, proof = long_claim(Path(doc["text"]).read_text(), q)
        debt = sum(a[k] for k in DEBT) + extra
        wc = sum(a[k] for k in WC[:6]) - sum(a[k] for k in WC[6:])
        b = dict(
            market=gate["shares"],
            basic=a["basic_eps"],
            diluted=a["diluted_eps"],
            h1_basic=opening["basic_eps"],
            h1_diluted=opening["diluted_eps"],
            h1_capital=opening["capital"],
            q3_capital=a["capital"],
            post_share_delta=gate["shares"]["shares"] - a["capital"],
            debt=debt,
            debt_rows={k: a[k] for k in DEBT},
            long_claim=proof,
            nonop=sum(a[k] for k in NONOP),
            nci=a["minority_int"],
            cash=a["c_cash_equ_end_period"],
            excluded=a["money_cap"] - a["c_cash_equ_end_period"],
            post_9m_paid=action["paid"],
            project_proxy=opening["ap_project"] if i is None else hist["end_project"],
            wc_gross=wc,
            ebit=a["operate_profit"]
            + a["fin_exp_int_exp"]
            - sum(a[k] for k in EBIT[2:]),
            q4_25=periods["20251231"]["revenue"] - prior["revenue"],
            q3=a["revenue"] - opening["revenue"],
        )
        paper = dict(
            code=c,
            quote=raw[c]["current"],
            q3=q,
            periods=periods,
            bridge=b,
            driver=driver,
            action=action,
            h1_history=hist,
            h1_cells=h["cells"],
            sellers=h["forecasts"],
            relative=rel[c],
            source=str(src),
            action_sources=excerpts(root / "raw", action["proof"]),
            reviewed_at=now(),
            group=h["summary"]["group"],
            version=VERSION,
        )
        x = issuer(paper, raw, base["macro"]["rates"])
        risk = parent / "risk/results" / (c + ".json")
        if risk.exists():
            windows = read(risk)["windows"]
        else:
            risk = root / "cache/results" / (c + ".json")
            windows = {"缓存短段": read(risk)["windows"]["3Y"]}
        atomic_json(root / "papers" / name, paper)
        atomic_json(
            path,
            dict(
                at=now(),
                risk=str(risk),
                source=str(root / "papers" / name),
                facts=dict(
                    x=x, code=key, windows=windows, debt=debt, model_version=VERSION
                ),
            ),
        )
    return jobs


def price(root, parent, study, reviews):
    dest = root / "model"
    with lock(dest, blocking=False):
        jobs = prepare(root, parent, study, read(reviews))
        run_models(dest, jobs)


def run_models(dest, jobs):
    compute(
        dest,
        jobs,
        extension=value_panel_model,
        layers=(
            value_joint_model,
            value_v211_model,
            value_v212_model,
            value_v213_model,
            value_v214_model,
        ),
    )


if __name__ == "__main__":
    import sys

    price(*map(Path, sys.argv[1:]))
