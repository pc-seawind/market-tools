"""mt1 V2.9｜固定 V2.8 R2 读端，在隔离目录补证；本入口不访问供应商。"""

import argparse
from pathlib import Path
import json
import re

from . import value_joint_model, value_panel_model
from .data import HERE, atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_joint_evidence import windows
from .value_joint_r2 import VERSION as PARENT
from .value_note_source import now
from .value_outlook import compute
from .value_outlook_inputs import build_item, quarter, shares
from .value_panel_inputs import revisions, comparison
from .value_recheck_evidence import extract, reconcile
from .value_recheck_tables import MONEY, number

VERSION = "mt1.v2.9.0"
REGISTRY = HERE / "docs/value-recheck-v29.json"


def scope(parent, intake):
    pub = read(parent / "published.json")
    seller = read(Path(intake["seller"]))
    if (
        pub["version"] != PARENT
        or pub["day"] != "2026-12-25"
        or parent != Path(intake["parent"])
        or pub["seller_cut"] != seller["evidence_at"]
    ):
        raise ValueError("需原价格日、更正视图及对应卖方截点")
    pop = read(parent / "ranked.json")
    pool = {r["code"]: r for r in pop if r["bucket"] == "未覆盖机会" and r["marked"]}
    one = {c for c, r in pool.items() if r["historical"] != r["bridge"]}
    issuers = seller["after"]["issuers"]
    full = {c for c in pool if c in issuers and issuers[c]["full_min"] >= 2}
    wanted = one & full
    supplied = [r["code"] for r in intake["codes"] if r["focus"]]
    if (len(pop), len(pool), len(one), len(full), len(wanted)) != (
        450,
        103,
        34,
        27,
        10,
    ) or sorted(wanted) != sorted(supplied):
        raise ValueError("冻结交集不符")
    return (
        pub,
        {c: pool[c] for c in supplied},
        dict(
            marked=sorted(pool),
            single=sorted(one),
            forecast=sorted(full),
            focus=supplied,
        ),
    )


def line_record(pages, label, prefix):
    hits = [
        (p, i, line) for p, i, line in pages if re.match(prefix, "".join(line.split()))
    ]
    ((p, i, row),) = hits
    raw = MONEY.findall(row)[0]
    return dict(
        page=p,
        line=i,
        row=label,
        evidence=row,
        raw=raw,
        value=float(number(raw)),
        unit="元",
    )


def nine_months(text):
    q = quarter(text)
    lines = [
        (p, i, s)
        for p, page in enumerate(text.split("\f"), 1)
        for i, s in enumerate(page.splitlines(), 1)
    ]
    cells = q["cells"]
    if "revenue" not in cells:
        # 利润表仅列总收入，需与首页累计营业收入一致，不把单季替代累计。
        first = line_record(
            [v for v in lines if v[0] == 1], "营业收入（元）", "营业收入（元）"
        )
        total = line_record(lines, "营业总收入", "一、营业总收入")
        if MONEY.findall(first["evidence"])[2] != total["raw"]:
            raise ValueError("总收入与首页累计营业收入不符")
        cells["revenue"] = dict(
            total,
            table="合并年初到报告期末利润表",
            column="20260101-20260930",
            cross=first["evidence"],
        )
    return q


def debt_limits(q, text):
    # 仅在中报已发现混合债务的公司试算；圈定合并段，不串入母公司。
    first = q["cells"]["non_cur_liab_due_1y"]
    end = q["cells"]["capital"]["page"]
    rows = [
        (p, i, s)
        for p, page in enumerate(text.split("\f"), 1)
        if first["page"] <= p <= end
        for i, s in enumerate(page.splitlines(), 1)
    ]
    items = {
        k: dict(line_record(rows, k, k), table="合并资产负债表", column="20260930")
        for k in ("其他流动负债", "长期应付款")
    }
    items["一年内到期的非流动负债"] = first
    return items


def product_data(paper, docs, review):
    seg = paper["proof"]["lines"]["segment"]
    raw = list(map(number, seg["raw"]))
    profile = dict(
        review["profile"],
        sales=float(raw[0]),
        cost=float(raw[1]),
        page=seg["page"],
        actions=paper["review"]["actions"],
    )
    if profile["segment"] == "黄酒":
        text = Path(docs[0]["text"]).read_text()
        rows = [
            s
            for s in text.splitlines()
            if re.match("^(中高端黄酒|普通黄酒)", s.strip())
        ]
        high, ordinary = [list(map(number, MONEY.findall(s))) for s in rows]
        profile["yoy_pct"] = float(
            ((high[0] + ordinary[0]) / (high[1] + ordinary[1]) - 1) * 100
        )
        plan = Path(docs[-1]["text"]).read_text()
        profile.update(
            yoy_source=dict(page=1, rows=rows, unit="万元", doc=docs[0]["doc"]),
            treasury=int(
                re.search(r"交易方式回购公司股份([\d,]+)万股", plan)[1].replace(",", "")
            )
            * 10000,
        )
    elif "provision" in paper["proof"]["lines"]:
        profile["yoy_pct"] = float(raw[3])
    else:
        profile["yoy_pct"] = float((raw[0] / raw[2] - 1) * 100)
    return profile


def prepare(dest, parent, pub, focus, selection, registry):
    v28 = Path(pub["parent"])
    v27r = Path(read(v28 / "manifest.json")["parent"])
    v27 = Path(read(v27r / "manifest.json")["parent"])
    relative = Path(
        read(Path(read(v27 / "manifest.json")["parent"]) / "manifest.json")["relative"]
    )
    source = read(Path(pub["source"]) / "evidence.json")
    raw = read(v27 / "seller-rows.json")
    q3 = dest.parent / "q3"
    labels = {}
    risk = read(Path(pub["risk"]))
    early = read(Path(pub["early"]))
    price = {r["ts_code"]: r for r in read(Path(pub["quotes"]))["rows"]}
    relatives = read(relative)
    cutfile = dest / "cut.json"
    if not cutfile.exists():
        atomic_json(cutfile, dict(at=now()))
    at = read(cutfile)["at"]
    cut = instant(at)
    if not instant(pub["published_at"]) < cut <= instant(now()):
        raise ValueError("补证时钟须晚于母版且不晚于现在")
    capitals = shares(
        read(ROOT / "financial" / pub["epoch"] / "catalog.json"), pub["day"], cut, focus
    )
    for c, entry in focus.items():
        name = c + ".json"
        path = dest / "notes" / name
        paper = read(path)
        sheet = dest / "checks" / name
        if sheet.exists():
            labels[c] = read(sheet)["stage"]
            continue
        reports, omitted = revisions(raw[c], pub["day"], instant(pub["seller_cut"]))
        full = {
            y: s["full"] for y, s in reports.items() if y in ("2026", "2027", "2028")
        }
        if len(full) != 3 or min(map(len, full.values())) < 2:
            raise ValueError(f"{c} 预测不齐")
        docs = [read(q3 / (k + ".json")) for k in registry[c].get("actions", [])]
        if (
            max(instant(s["first_seen_at"]) for s in [paper["document"], *docs]) > cut
            or instant(paper["reviewed_at"]) > cut
        ):
            raise ValueError("证据晚于登记截点")
        data = dict(
            code=c,
            prior=entry["evidence"],
            evidence=str(path),
            shares=capitals[c],
            reports=reports,
            units="卖方原文万元/万元/元每股，选用元/元/元每股",
            omitted=omitted,
            full=full,
            actions=docs,
            seller_at_freeze=revisions(raw[c], pub["day"], instant(pub["frozen_at"]))[
                0
            ],
        )
        stage = "历史条件"
        if paper["resolved"]:
            doc = read(q3 / name)
            text = Path(doc["text"]).read_text()
            q = nine_months(text)
            profile = product_data(paper, docs, registry[c])
            note = dict(
                code=c,
                history=paper["history"],
                bridge=paper["bridge"],
                period="20260630",
                industry=entry["industry"],
                evidence=str(path),
                at=paper["reviewed_at"],
            )
            item = build_item(
                c,
                source[c],
                note,
                relatives[c],
                q3,
                profile,
                capitals[c],
                reports,
                cut,
                pub["macro"]["rates"],
                prepared_quarter=q,
            )
            sample = comparison(risk, source[c]["sw"], c, source)
            actions = read(q3 / (c + "-actions.json"))
            index = {
                k: r
                for k, r in actions.items()
                if instant(r["index_seen"]) <= cut
                and r["ann_date"] < pub["day"].replace("-", "")
            }
            item.update(
                risk_sample=sample,
                announcement_index=index,
                excluded_reports=omitted,
                seller_at_freeze=data["seller_at_freeze"],
            )
            facts = item["facts"]
            if (
                q["cells"]["capital"]["value"] != facts["shares"]
                or facts["basic"] != facts["diluted"]
            ):
                raise ValueError(f"{c} 股数或摊薄需另拆")
            facts.update(
                risk_sample={
                    k: v for k, v in sample.items() if k not in ("capital", "peers")
                },
                windows=windows(risk, early, c, sample),
                model_version=VERSION,
                market_equity=price[c]["total_mv"] * 10000,
                peer_planned=False,
                levered=[],
            )
            stage = "新增研究"
            jobs = {"study": item}
            if "bridges" in paper["proof"]:
                stage = "九月条件"
                details = debt_limits(q, text)
                # 账面全列/窄界/宽界均为独立条件，不能把 H1 明细平移至 9M。
                base = facts["debt"]
                low = base - details["一年内到期的非流动负债"]["value"]
                high = (
                    base
                    + details["其他流动负债"]["value"]
                    + details["长期应付款"]["value"]
                )
                data.update(debt_lines=details)
                choices = {"as_listed": base, "narrow": low, "wide": high}
                jobs = {
                    k: dict(
                        item, condition=k, debt_lines=details, facts=dict(facts, debt=v)
                    )
                    for k, v in choices.items()
                }
            for key, job in jobs.items():
                out = (
                    (dest if key == "study" else dest / "conditional" / key)
                    / "inputs"
                    / name
                )
                if not out.exists():
                    atomic_json(out, job)
            data.update(jobs=list(jobs))
        labels[c] = data["stage"] = stage
        atomic_json(sheet, data)
    return dict(
        version=VERSION,
        parent=str(parent),
        parent_at=pub["published_at"],
        day=pub["day"],
        epoch=pub["epoch"],
        evidence_at=at,
        registered_at=now(),
        frozen_at=pub["frozen_at"],
        note_at=pub["note_at"],
        source=pub["source"],
        seller_cut=pub["seller_cut"],
        seller_rows=str(v27 / "seller-rows.json"),
        relative=str(relative),
        macro=pub["macro"],
        quotes=pub["quotes"],
        risk=pub["risk"],
        early=pub["early"],
        selection=selection,
        stages=labels,
        actual_new=[],
        external_delivery=False,
    )


def batch(dest, intake):
    from .value_recheck_report import publish

    dest = dest.resolve()
    handover = read(intake)
    parent = Path(handover["parent"])
    if (
        dest.is_relative_to(ROOT)
        or dest.is_relative_to(parent.parent.parent)
        or parent.is_relative_to(dest)
    ):
        raise ValueError("只写独立研究目录")
    with lock(dest, blocking=False):
        request = dest / "request.json"
        args = dict(version=VERSION, intake=str(intake.resolve()), parent=str(parent))
        if request.exists() and read(request) != args:
            raise ValueError("不同版本须另起目录")
        if not request.exists():
            atomic_json(request, args)
        pubfile = dest / "published.json"
        if pubfile.exists():
            return dict(reused=True, published_at=read(pubfile)["published_at"])
        manifest = dest / "manifest.json"
        if not manifest.exists():
            pub, focus, selection = scope(parent, handover)
            registry = read(REGISTRY)
            extract(dest.parent / "extract", focus, registry)
            for c, entry in focus.items():
                path = dest / "notes" / (c + ".json")
                if not path.exists():
                    paper = read(Path(entry["evidence"]))
                    proof = read(dest.parent / "extract/results" / path.name)
                    atomic_json(path, reconcile(entry, paper, proof, registry[c]))
            atomic_json(
                manifest, prepare(dest, parent, pub, focus, selection, registry)
            )
        record = read(manifest)
        stages = record["stages"]
        for key in ("study", "as_listed", "narrow", "wide"):
            folder = dest if key == "study" else dest / "conditional" / key
            codes = [
                c
                for c, stage in stages.items()
                if stage == ("新增研究" if key == "study" else "九月条件")
            ]
            compute(
                folder, codes, extension=value_panel_model, layers=(value_joint_model,)
            )
        return publish(dest, record)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--intake", type=Path, required=True)
    print(json.dumps(batch(**vars(p.parse_args())), ensure_ascii=False))
