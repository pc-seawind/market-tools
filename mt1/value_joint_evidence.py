"""冻结 12/25，V2.8 增量底稿。原历史与原桥分别只补缺的那一侧。"""

from pathlib import Path
from statistics import median

from .data import atomic_json, HERE
from .research_work import read
from .review_time import instant
from .value_financial_facts import NONOP, DEBT
from .value_note_source import now
from .value_note_calculation import calculate
from .value_outlook_inputs import amounts, quarter
from .value_panel_inputs import slope


def ambiguous(cells):
    for pre in ("opening.", ""):
        for key in ("ap_project", "ap_operating"):
            part = cells.get(pre + key)
            if part is None:
                return "应付性质缺分项"
            if any(word in part["row"] for word in ("其他", "其它", "及费用款")):
                return pre + part["row"] + "未拆"
    return None


def roll_forward(cells, edit):
    """按原值表两期与增减两栏，不将处置或汇兑减少视为负资本开支。"""
    start, deduct, end = edit["gross"]
    if abs(start - deduct - end) > 0.005 or "rou_additions" in cells:
        raise ValueError("原值增加栏不支持排除")
    cells["rou_net"] = dict(
        table="使用权资产原值",
        column="合计",
        unit="元",
        row="本期增加金额",
        page=edit["page"],
        value=None,
        raw="",
        excluded=edit["basis"],
        components=edit["gross"],
    )


def supplement(note, edit, out):
    if out.exists():
        return read(out)["row"]
    if note.get("conditional_history") or note["conflict"] and "gross" in edit:
        raise ValueError("不得补算既有条件或冲突历史")
    p = read(Path(note["evidence"]))
    cells = p["cells"]
    if "gross" in edit:
        if "ap" in edit:
            for i, pre in enumerate(("opening.", "")):
                for k, (name, values) in edit["ap"].items():
                    cells[pre + k] = dict(
                        table="应付账款列示",
                        page=edit["ap_page"],
                        column="期初" if pre else "期末",
                        row=name,
                        value=values[i],
                        unit="元",
                        raw=f"{values[i]:,.2f}",
                    )
        roll_forward(cells, edit)
        if ambiguous(cells) or note["history"]:
            raise ValueError("非明确的新增历史")
        p.update(calculate(p, history_only=True))
    else:
        # 只补桥，原历史沿用。冻结附注明细优先于“不适用”的空表。
        if note["bridge"] or not note["history"]:
            raise ValueError("非单一桥缺口")
        if "due" in edit:
            if (
                p["bridge_issues"] != ["一年内到期未完全拆为计息本金、息及租赁"]
                or p["missing_bridge"]
            ):
                raise ValueError("不止到期项待拆")
        elif (p["missing_bridge"], p["bridge_issues"]) not in [
            ([], ["货币资金与现金等价物差额未由附注勾平"]),
            (["excluded_total"], []),
        ]:
            raise ValueError("非单一受限差额补证")
        for i, pre in enumerate(("opening.", "")):
            col = "期初" if pre else "期末"
            if "due" in edit:
                v = edit["due"][i]
                cells[pre + "current_lt"] = dict(
                    page=edit["page"],
                    table="一年内到期的非流动负债",
                    row="一年内到期的长期借款[注]",
                    column=col,
                    value=v,
                    unit="元",
                    raw=f"{v:,.2f}",
                )
                if (
                    abs(
                        v
                        + cells[pre + "current_lease"]["value"]
                        - cells[pre + "current_total"]["value"]
                    )
                    > 0.005
                ):
                    raise ValueError("借款和租赁未闭合")
                continue
            cash = {k: v[i] for k, v in edit["cash"].items()}
            if (
                abs(
                    sum(cash.values())
                    + cells[pre + "note_cash"]["value"]
                    - cells[pre + "money_cap"]["value"]
                )
                > 0.005
            ):
                raise ValueError("受限项两期未闭合")
            for k, v in {
                **{"excluded_cash." + n: u for n, u in cash.items()},
                "excluded_total": sum(cash.values()),
            }.items():
                cells[pre + k] = dict(
                    table="所有权或使用权受限资产",
                    page=edit["page"],
                    row=k,
                    column=col,
                    value=v,
                    unit="元",
                    raw=f"{v:,.2f}",
                )
        a = amounts(cells)
        debt = sum(a[k] for k in DEBT)
        avail = a["note_cash"]
        p.update(
            missing_bridge=[],
            bridge=dict(
                period=note["period"],
                debt=debt,
                net_debt=debt - avail,
                cash=avail,
                current_lease_included=a["current_lease"],
                money=a["money_cap"],
                excluded_cash={
                    k: v for k, v in a.items() if k.startswith("excluded_cash.")
                },
                nci=a["minority_int"],
                nonop=sum(a[k] for k in NONOP),
                shares=a.get("shares"),
                excess_cash=None,
                excess_cash_bounds=[0, avail],
                outside_bridge=a.get("oth_non_cur_fin_assets"),
            ),
            bridge_issues=[],
        )
    if not p["history"] or not p["bridge"]:
        raise ValueError(f"{note['code']} 本次增补仍缺项")
    row = dict(
        note,
        evidence=str(out),
        history=p["history"],
        bridge=p["bridge"],
        status="V2.8独立补证",
        conflict=False,
        complete=True,
        gaps=[],
        at=now(),
    )
    p.update(parent=note["evidence"], row=row, edit=edit, reviewed_at=row["at"])
    atomic_json(out, p)
    return row


def extended_sample(parent, out, cut):
    """只拼接早于 R1 的 60 个交易日；不改 R1 的 120 日。"""
    risk = read(parent)
    if not out.exists():
        folder = HERE / ".cron_state/mt1/parallel-panels/2026-09-11"
        days = [d for d in read(folder / "sessions.json") if d < risk["days"][0]][-60:]
        idx = folder / "index_daily-20260910.json"
        head = read(idx)
        m = {r["trade_date"]: float(r["pct_chg"]) for r in head["rows"]}
        clocks = {str(idx): head["fetched_at"]}
        samples = {c: [] for c in risk["samples"]}
        for day in days:
            p = folder / f"daily-{day}.json"
            page = read(p)
            clocks[str(p)] = page["fetched_at"]
            for r in page["rows"]:
                c = r["ts_code"]
                if c in samples and r["pct_chg"] is not None and float(r["vol"]) > 0:
                    samples[c].append([day, m[day], float(r["pct_chg"])])
        if any(instant(t) > cut for t in clocks.values()):
            raise ValueError("行情首次可见晚于登记")
        atomic_json(out, dict(days=days, clocks=clocks, samples=samples))
    return risk, read(out)


def windows(risk, early, c, summary):
    peers = {p["code"]: p for p in summary["peers"]}
    out = {}
    for n in (60, 120, 180):
        days = (early["days"] + risk["days"])[-n:]

        def series(k):
            return [
                v
                for v in early["samples"].get(k, []) + risk["samples"].get(k, [])
                if v[0] >= days[0]
            ]

        if n == 120:
            values = {
                k: v["beta"]
                for k, v in peers.items()
                if v["n"] == 120 and v["beta"] is not None
            }
            own = summary["beta"]
        else:
            values = {
                k: b
                for k in peers
                if len(v := series(k)) == n and (b := slope(v)) is not None
            }
            own = summary["short"] if n == 60 else slope(series(c))
        out[str(n)] = dict(
            start=days[0],
            end=days[-1],
            n=len(series(c)),
            beta=own,
            peers=values,
            peer_n=len(values),
            median=median(values.values()) if len(values) >= 3 else None,
        )
    return out


def leverage(row, mv, beta):
    debt = sum(row[k] for k in DEBT)
    if mv <= 0 or debt < 0 or row["total_profit"] <= 0:
        return dict(reason="非正权益或利润，或负有息债")
    t = row["income_tax"] / row["total_profit"]
    if not 0 <= t < 1:
        return dict(reason="有效税率不适用")
    de = debt / mv
    return dict(
        beta=beta, debt=debt, mv=mv, de=de, tax=t, asset=beta / (1 + (1 - t) * de)
    )


def peer_set(work, risk, quotes, cut):
    folder = work / "peers"
    plan = read(folder / "plan.json")
    out = {}
    for code, peers in plan["groups"].items():
        group = out[code] = []
        for c in peers:
            path = folder / (c + ".json")
            if not path.exists():
                group.append(dict(code=c, reason="无唯一季报全文"))
                continue
            doc = read(path)
            if instant(doc["first_seen_at"]) > cut or doc["ann_date"] >= "20261225":
                raise ValueError("同业季报越界")
            entry = dict(code=c, document=doc)
            group.append(entry)
            try:
                sheet = quarter(Path(doc["text"]).read_text())
            except (ValueError, StopIteration) as exc:
                entry.update(reason=f"合并列无法识别：{exc!r}")
                continue
            cols = (*DEBT, "income_tax", "total_profit")
            entry["cells"] = {k: v for k, v in sheet["cells"].items() if k in cols}
            a = amounts(entry["cells"])
            if sheet["conflicts"] or not set(cols) <= a.keys():
                entry.update(
                    reason="缺列或冲突",
                    gaps=sorted(set(cols) - a.keys()),
                    conflicts=sheet["conflicts"],
                )
                continue
            entry.update(
                leverage(
                    a, quotes[c]["total_mv"] * 10000, risk[code]["120"]["peers"][c]
                )
            )
    return out
