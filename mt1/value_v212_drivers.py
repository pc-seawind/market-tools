"""首发之外的经营证据反事实。只改变增量经营输入，不动估值读本、排序和观察。"""

from pathlib import Path

if __package__:
    from .value_outlook_model import assumptions
    from .value_v212_model import cell


def calculate(job, flow, perpetuity):
    x = job["x"]
    c = x["code"]
    a = assumptions(x)
    job.update(a=a)
    g = x["rates"]["rf"]
    w = job["w"]
    out = dict(
        code=c,
        source=job["evidence"],
        reference=job["reference"],
        base=job["base"],
        cases={},
    )

    def add(label, variant, **params):
        value = cell(variant, w, g, w, full=True, **params)
        if value["value"] is not None:
            value.update(delta=value["value"] - job["base"])
        out["cases"][label] = value

    if c == "688580.SH":
        # 不将非个股策略报告当销量指引。先去卖方，另将单季扰动延续一季。
        seller = {y: dict(t, op_rt=dict(n=0)) for y, t in x["seller"].items()}
        new = dict(job, x=dict(x, seller=seller))
        add("去单机构，回到季节桥", new)
        q4 = (x["ttm"] - x["sales"]) * (1 - 0.1441)
        seller["2026"]["op_rt"] = dict(n=1, median=x["sales"] + q4)
        add("无卖方，Q3同比延续至Q4", new)
        out["cases"]["无卖方，Q3同比延续至Q4"]["flows"][0]["basis"] = (
            "Q3 p1 营收同比-14.41%，非机构预测"
        )
        out["reason"] = (
            "Q3 p1及12671106 L224–230，康复单品扰动；后两年用历史增长中位，不把-14.41%永续。"
        )
    else:
        p = x["profile"]
        margin = 1 - p["cost"] / p["sales"]
        weight = p["sales"] / x["h1_sales"]
        group = x["periods"]["20260630"]["grossprofit_margin"] / 100
        rest = (group - weight * margin) / (1 - weight)
        if c == "688183.SH":
            new_weight = 1
            out["reason"] = (
                "H1 p156:16，保持集团规模，但全部仅赚印制电路板毛利，排除高毛利其他业务的结构贡献。"
            )
        else:
            # 用原分部相对集团增速，仅推一次赔率。与原固定结构/连推三步分开。
            yoy = {
                "001339.SZ": 245.51,
                "000810.SZ": 52.45,
                "002531.SZ": -11.57,
                "002999.SZ": 14.99,
            }[c]
            tilt = (1 + yoy / 100) * x["periods"]["20250630"]["revenue"] / x["h1_sales"]
            new_weight = weight * tilt / (1 - weight + weight * tilt)
            out.update(yoy_pct=yoy, tilt=tilt)
            out["reason"] = (
                "H1 "
                + p["segment"]
                + "相对集团增速只改变一次分部赔率，此后保持。非订单或产能兑现。"
            )
        shift = (new_weight - weight) * (margin - rest)
        out.update(
            share=weight,
            alternative=new_weight,
            segment_margin=margin,
            other_margin=rest,
            shift=shift,
        )
        add("替换分部结构", job, loss=-shift)
        if c == "002531.SZ":
            add(
                "替换结构且不延续信用减值转回",
                job,
                loss=141279759.42 / x["sales"] - shift,
            )
    return out


def run(study):
    from . import (
        value_panel_model,
        value_joint_model,
        value_v211_model,
        value_v212_model,
    )
    from .data import atomic_json
    from .research_work import lock, read
    from .value_daily import ROOT
    from .value_note_source import now
    from .value_outlook import compute
    from .value_v212_samples import VERSION
    import sys

    if study.resolve().is_relative_to(ROOT):
        raise ValueError("只写独立目录")
    dest = study / "drivers"
    path = dest / "receipt.json"
    with lock(dest, blocking=False):
        if path.exists():
            return read(path)
        codes = []
        for paper in sorted((study / "papers").glob("*.json")):
            c = paper.stem
            if read(paper)["layer"] == "仅财务":
                continue
            codes.append(c)
            target = dest / "inputs" / paper.name
            if target.exists():
                continue
            source = study / "results" / paper.name
            ref = read(source)["tests"]["基档"]
            facts = read(study / "inputs" / paper.name)["facts"]
            facts.update(
                w=ref["wacc"],
                base=ref["value"],
                reference=str(source),
                model_version=VERSION,
            )
            atomic_json(target, dict(facts=facts, prepared_at=now()))
        compute(
            dest,
            codes,
            extension=value_panel_model,
            layers=(
                value_joint_model,
                value_v211_model,
                value_v212_model,
                sys.modules[__name__],
            ),
        )
        results = {k: read(dest / "results" / (k + ".json")) for k in codes}
        receipt = dict(
            version=VERSION,
            at=now(),
            codes=codes,
            base_projection=str(study / "published.json"),
            hosts={k: t["host"] for k, t in results.items()},
            seconds=sum(t["seconds"] for t in results.values()),
            scope="仅经营反事实；不写回观察、读本、资本假设或队列",
        )
        atomic_json(path, receipt)
        return receipt


if __name__ == "__main__" and __package__:
    import sys

    print(run(Path(sys.argv[1])))
