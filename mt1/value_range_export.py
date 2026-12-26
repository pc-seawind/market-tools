"""开发交付用：将独立发布件展平，双栏PDF保留源物理行，绝不改写发布件。"""

import csv
from pathlib import Path
import sys

from .data import atomic_json
from .research_work import read
from .value_range_report import csv_rows


def positions(rows):
    pages = {}
    for row in rows:
        if row["line"]:
            continue
        path = row["text"]
        if path not in pages:
            pages[path] = Path(path).read_text().split("\f")
        page = pages[path][int(row["page"]) - 1]
        excerpt = "".join(row["evidence"].strip().split("\n")[0].split())
        hits = []
        for i, t in enumerate(page.splitlines(), 1):
            compact = "".join(t.split())
            if (excerpt and excerpt in compact) or (
                row["row"] and row["row"] in compact and row["raw"] in t
            ):
                hits.append(i)
        if len(hits) == 1:
            row["line"] = hits[0]
            row["physical_line"] = page.splitlines()[hits[0] - 1]
    return rows


def condition_rows(view):
    prices = []
    for c, item in view["condition"]["items"].items():
        for key, z in read(Path(item["source"]))["values"].items():
            d = z["cases"]["基"]
            a = z["assumptions"]
            p = z["relative"]
            prices.append(
                dict(
                    代码=c,
                    编号=key,
                    组合=z["scenario"],
                    九月资本应付=z["project9"],
                    计息口径=a["interest_base"],
                    融资成本=a["kd"],
                    WACC=a["wacc"],
                    增量回报=d["roic"],
                    永续增长=d["g"],
                    再投资率=d["retained"],
                    终值占比=d["terminal_weight"],
                    原价=z["price"],
                    原价覆盖=d["covers"],
                    安全边际=d["safety"],
                    反解=d["reverse"]["status"],
                    反解利润率=d["reverse"].get("margin"),
                    同行锚=(p.get("peer") or {}).get("value"),
                    自身锚=(p.get("history") or {}).get("value"),
                    **{k: h["value"] for k, h in z["tests"].items()},
                    缺格={
                        k: h["reason"] for k, h in z["tests"].items() if h.get("reason")
                    },
                    **{
                        k + "·安全边际": h["safety"]
                        for k, h in z["tests"].items()
                        if "assumed_paid" in h
                    },
                    **{
                        k + "·原价覆盖": h["covers"]
                        for k, h in z["tests"].items()
                        if "assumed_paid" in h
                    },
                    **{
                        k + "·剩余现等": h["surplus"]
                        for k, h in z["tests"].items()
                        if "assumed_paid" in h
                    },
                    索引缺口=item["index_limit"]["text"]
                    if "index_limit" in item
                    else None,
                    有效=z["grid"]["valid"],
                    无效=z["grid"]["missing"],
                    来源=item["source"],
                )
            )
    return prices


def export(study, dest):
    view = read(study / "published.json")
    dest.mkdir(exist_ok=False, parents=True)
    evidence = []
    prices = condition_rows(view)
    costs = []
    with (study / "register.csv").open(encoding="utf-8-sig") as index:
        papers = {
            row["code"]: Path(row["pack"]).with_suffix(".csv")
            for row in csv.DictReader(index)
        }
    for c in view["replay_codes"]:
        item = view["recheck"]["items"].get(c)
        if item and ("focus" in item or "checks" in item):
            with papers[c].open(encoding="utf-8-sig") as fp:
                evidence.extend(
                    positions([dict(code=c, **r) for r in csv.DictReader(fp)])
                )
    for c, item in view["capital"]["items"].items():
        cap = read(Path(item["source"]))
        for stage, windows in cap["stages"].items():
            for window, t in windows.items():
                row = dict(
                    代码=c,
                    口径=stage,
                    日窗=window,
                    有效=t["n"],
                    剔除=t["invalid"],
                    权益贝塔=t["beta"],
                    原资本成本=cap["original"]["dcf"]["wacc"],
                    原每股=cap["original"]["dcf"]["value"],
                    来源=item["source"],
                )
                if t["beta"] is not None:
                    row.update(
                        融资有效=t["finance_n"],
                        同行利息坐标=t["finance_median"],
                        资产贝塔=t["asset"],
                        固定回报每股=t["fixed"]["value"],
                        终值占比=t["fixed"].get("dcf", {}).get("terminal_weight"),
                        压力=t["stress"]["value"],
                        **{k: r["wacc"] for k, r in t["parameters"].items()},
                    )
                else:
                    row["缺因"] = t["reason"]
                costs.append(row)
    for name, rows in [("evidence", evidence), ("conditions", prices), ("cost", costs)]:
        csv_rows(dest / (name + ".csv"), rows)
    receipt = dict(
        published_at=view["published_at"],
        source=str(study),
        cells=len(evidence),
        missing_lines=sum(not r["line"] for r in evidence),
        price_rows=len(prices),
        cost_rows=len(costs),
    )
    atomic_json(dest / "receipt.json", receipt)
    return receipt


if __name__ == "__main__":
    print(export(Path(sys.argv[1]), Path(sys.argv[2])))
