"""研究读本的差量视图：从已算格与人工登记生成，不在消费端调用估值。"""

from collections import defaultdict
import gzip
import json
from .value_v213 import table
from .value_v214_windows import SLOTS, pattern, state


def archived(folder, name):
    with gzip.open(folder / (name + ".json.gz")) as f:
        return json.load(f)


def asset_panel(folder):
    lots = archived(folder, "lots-evidence")
    by = defaultdict(list)
    for line, r in enumerate(table(folder / "asset-cross.csv"), 2):
        if (r["window"], r["cost"]) in SLOTS:
            by[r["code"]].append(dict(r, line=line))
    panels = {}
    for code, rows in by.items():
        lot = lots[code]
        groups = defaultdict(dict)
        for r in rows:
            groups[r["stress"], r["asset"], r["origin"], r["recognize_cash"]][
                r["window"], r["cost"]
            ] = r
        comparisons = []
        for (stress, name, origin, cash), slots in groups.items():
            ordered = [slots.get(k) for k in SLOTS]
            entries = [
                dict(
                    state=state(
                        dict(value=float(t["value"]) if t["value"] else None),
                        float(t["price"]),
                    )
                    if t
                    else "缺样本"
                )
                for t in ordered
            ]
            comparisons.append(
                dict(
                    stress=stress,
                    asset=name,
                    origin=origin,
                    recognize_cash=cash,
                    lines=[t["line"] if t else None for t in ordered],
                    **pattern(entries),
                )
            )
        panels[code] = dict(
            asset=rows,
            asset_summary=comparisons,
            asset_evidence=dict(
                slots=SLOTS,
                detail=str(folder / "asset-cross.csv"),
                lots=str(folder / "lots-evidence.json.gz") + "#" + code,
                calculations=lot["calculations"],
                input=lot["input"],
                old=lot["old"],
                sources={k: v["source"] for k, v in lot["sources"].items()},
                at=lot["at"],
            ),
        )
    return panels


def asset_text(panel):
    rows = {r["line"]: r for r in panel["asset"]}
    joint = {
        (r["asset"], r["origin"], r["recognize_cash"]): r
        for r in panel["asset_summary"]
        if r["stress"] == "联合"
    }

    def line(key, origin="原格", cash="True"):
        return rows[joint[key, origin, cash]["lines"][0]]

    def quote(label, key, origin="原格"):
        t = line(key, origin)
        seq = joint[key, origin, "True"]["sequence"]
        v, p, h = map(float, (t["value"], t["price"], t["headroom"]))
        cmp = ">" if v > p else "=" if v == p else "<"
        return f"{label} {seq}，{v:.4f}{cmp}{p:.2f}（{'余' if h >= 0 else '缺'}{abs(h) / 1e4:.2f}万）"

    def need(cash):
        return float(line("九月账面", cash=cash)["required_net"]) / 1e8

    msg = (
        f"；资产×联合，三年日认/不认余现需净值{need('True'):.4f}/{need('False'):.4f}亿。以下认余现，四窗序列、三年日每股与余缺："
        + quote("九月账面", "九月账面")
    )
    ev = panel["asset_evidence"]
    if "market" in ev["input"]:
        both = "20261225逐项税后"
        only = "20261225银行独立税后"
        bank = ev["input"]["market"]
        rem = ev["input"]["remainder"]
        msg += (
            "；"
            + quote("九月税后", "九月税后")
            + "；"
            + quote("12/25逐项税后条件", both, "新条件")
        )
        msg += "；" + quote("只认银行税后", only, "新条件")
        msg += (
            f"。日频覆盖随资产口径翻转。假设长沙银行{bank['shares']}股延续、按{ev['calculations']['prices']['20261225']}元可售，"
            f"仅银行临界{float(line(only, '新条件')['critical']):.4f}元；"
            f"加长银五八余{rem['shares'] / 1e4:g}万股按旧价{rem['price']}元可售，银行临界{float(line(both, '新条件')['critical']):.4f}元。"
        )
    else:
        msg += "；" + quote("仅三笔权益工具税后", "权益工具税后")
        paid = float(ev["input"]["assistance_if_paid"]) / 1e4
        msg += "；" + quote(
            f"同口径若另付资助{paid:g}万元且未收回", "权益工具税后", "资助另付条件"
        )
        msg += "。仅三笔不含长股投，五年日由覆盖翻转为未覆盖；资助为另付条件，非已付。"
    return (
        msg
        + f"按增值{float(ev['input']['rate']):.0%}税后代理，费用前，转让、解押和上划未证，非到账。"
    )


def trial_text(key, model, segment):
    d = model["driver"]
    rate = segment["yoy_pct"]
    basis = segment["fixed"] if rate is None else f"收入同比{rate:+.4f}%（非销量）"
    period = next(iter(model["windows"]))
    tests = model["windows"][period]["全窗"]["tests"]
    base = tests["基档"]

    def value(t):
        return f"{t['value']:.4f}" if t["value"] is not None else t["reason"]

    peers = model["relative"]
    anchors = "/".join(
        value(peers[k]) if k in peers else "—" for k in ("peer", "history")
    )
    rev = base.get("reverse", {})
    inverse = (
        f"{rev['margin']:.4%}→{rev['check']:.4f}"
        if rev.get("margin") is not None
        else "—"
    )
    return (
        f"；{key} {segment['segment']}{basis}，tilt={d['tilt']:.8f}，首期结构贡献{d['rows'][0]['mix_effect'] * 100:+.4f}个百分点；"
        f"{period}日基档{value(base)}，联合{value(tests['联合'])}，专项联合{value(tests['专项联合'])}；同业/历史{anchors}，反解回代{inverse}（非晋级）"
    )


def project(view, folder):
    cap = view["capital"]["items"]
    reviews = view["recheck"]["items"]
    for code, panel in asset_panel(folder).items():
        cap[code].update(panel)
        cap[code]["text"] += asset_text(panel)
    audit = archived(folder, "audit")
    for code, record in audit.items():
        q = record["q3"]
        if q and "summary" in q:
            review = reviews[code]["review"]
            review.update(q3=q, reason=review["evidence_v214"]["gap"])
    cash = defaultdict(list)
    for r in table(folder / "cash.csv"):
        cash[r["key"]].append(r)
    for key, m in archived(folder, "models").items():
        code = m["issuer"]
        segment = audit[code]["segment_review"]
        entry = cap[code]
        entry.setdefault("trials", {})[key] = dict(
            segment=segment,
            driver=m["driver"],
            relative=m["relative"],
            cash=cash[key],
            version=m["version"],
            detail=str(folder / "models.json.gz") + "#" + key,
            grid=str(folder / "grid-increment.csv") + "#" + key,
        )
        entry["text"] += trial_text(key, m, segment)
