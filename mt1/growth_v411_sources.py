"""复用已登记的报告，向右读一年。新抽现金表须有逐行列头；缺项留缺。"""

from pathlib import Path
import re
from decimal import Decimal
from .growth_v34 import first, DOC
from .growth_v34_bridge import table
from .growth_v48 import write48
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .growth_v411_collect import BASE, V

DEST = DOC / "growth-v411"
FLOW_NAMES = {
    "flow": r"经营活动产生的现金流量净额|经营活动现金流量?净额|经营活动现金净流量?|经营活动现金流量?|经营活动产生的现金流|经营现金净流|经营性现金净流量|经营性现金流|经营活动现金|Net cash from operating",
    "invest": r"资本开支|资本支出|资本性支出|Capital expenditure|Capex",
    "stock": r"存货净额|存货",
    "rd": r"研发费用",
    "sales_cost": r"销售费用|营业费用",
    "admin": r"管理费用",
    "extra": r"营业税金及附加|税金及附加",
}
UNIT = {"income": "33", "balancesheet": "36", "cashflow": "44"}


def adjacent411(line, a, b):
    nums = [Decimal(q) for q in re.findall(r"\d+(?:\.\d+)?", line.replace(",", ""))]
    pos = [
        i
        for i in range(len(nums) - 1)
        if nums[i] == Decimal(str(a)) and nums[i + 1] == Decimal(str(b))
    ]
    return float(nums[pos[0] + 2]) if len(pos) == 1 and len(nums) > pos[0] + 2 else None


def read_pair411(pages, field, origin, note):
    if note.get("cash_exclude") and field in ("flow", "invest"):
        return
    match = re.compile(
        r"(?<!其他)(?<!每股)(?<!每股 )(?<!每 股 )("
        + FLOW_NAMES[field]
        + r")\s*[:：]?\s*(?=[(\d-])",
        re.I,
    )
    end = str(origin + 2)
    entries = []
    for page, lines in enumerate(pages, 1):
        header = None
        for n, line in enumerate(lines, 1):
            clean = " ".join(line.split())
            yr = re.findall(r"(?:20|FY)([12]\d)(?:[EA])?", clean)
            if (
                len(yr) >= 3
                and end[2:] in yr
                and ("20" + end[2:] in clean or "FY" + end[2:] in clean)
            ):
                if yr[-1] == end[2:] and yr[-2] == str(origin + 1)[2:]:
                    header = n
            f = match.search(clean)
            if f is None:
                continue
            part = (
                re.split(r"[A-Za-z\u4e00-\u9fff%]", clean[f.end(1) :])[0]
                .strip()
                .replace(",", "")
            )
            vals = re.findall(r"(?:\(\d+(?:\.\d+)?\)|-?\d+(?:\.\d+)?)", part)
            if len(vals) < 4 or not (header or note.get("cash_header")):
                continue
            nums = [float(q.replace("(", "-").replace(")", "")) for q in vals]
            entries.append(
                (nums, f"p{page}:L{n}|{header or note['cash_header']}|{f.group(1)}")
            )
    if entries and len({tuple(ns[-3:]) for ns, ref in entries}) == 1:
        return entries[-1]


def reports411(root):
    notes = read(DEST / "notes.json")["reports"]
    prev = {r["key"]: r for r in table(BASE / "cost-pairs.csv")}
    for src, name in [
        ("evidence", "forecast/reports"),
        ("public", "distribution/peer-reports"),
    ]:
        for v in table(BASE / (name + ".csv")):
            k = v["key"]
            year = int(v["origin"])
            h = prev.get(k)
            note = notes.get(k, {})
            entry = dict(
                ticker=v["ticker"],
                origin=year,
                held=src == "evidence",
                key=k,
                org=v["org"],
                broker=v["broker"],
                date=v["date"],
                seen=v["pdf_seen"],
                url=v["url"],
                memo=note.get("reason"),
            )
            if not v["current"]:
                yield dict(entry, status="前表收入对未取得")
                continue
            pp = [
                p.split("\n")
                for p in (root / src / (k + ".txt")).read_text().split("\f")
            ]

            def line(r, pages=pp):
                return pages[int(r["page"]) - 1][int(r["line"]) - 1]

            ss = int(v["scale"])
            s0, s1 = float(v["current"]), float(v["next"])
            s2 = adjacent411(line(v), s0 / ss, s1 / ss)
            entry.update(
                s0=s0,
                s1=s1,
                s2=s2 * ss if s2 else None,
                sales_ref="p" + v["page"] + ":L" + v["line"],
                scale=ss,
            )
            c2 = None
            if h:
                cs = int(h["scale"])
                c2 = note.get("cost") or adjacent411(line(h), h["base"], h["next"])
                entry.update(
                    c0=float(h["base"]) * cs,
                    c1=float(h["next"]) * cs,
                    c2=c2 * cs if c2 else None,
                    cost_scale=cs,
                    cost_ref="p" + h["page"] + ":L" + h["line"],
                )
            if s2 is not None:
                for field in FLOW_NAMES if year == 2026 else ["flow", "invest"]:
                    found = read_pair411(pp, field, year, note)
                    if found is None:
                        continue
                    nums, ref = found
                    entry[field + "_ref"] = ref
                    for j in range(3):
                        entry[field + str(j)] = nums[-3 + j] * ss
                for j in ("1", "2"):
                    if "flow" + j in entry and "invest" + j in entry:
                        entry["cash" + j] = entry["flow" + j] - abs(entry["invest" + j])
                    fs = ["sales_cost", "admin", "extra", "rd"]
                    if c2 and all(f + j in entry for f in fs):
                        entry["core" + j] = (
                            entry["s" + j]
                            - entry["c" + j]
                            - sum(abs(entry[f + j]) for f in fs)
                        )
            entry["status"] = (
                "收入成本三年齐"
                if s2 and c2
                else "缺第三年成本"
                if s2
                else "缺第三年收入"
            )
            yield entry


def files411(root, m):
    c = m["ticker"]
    held = m["held"] == "True"
    g = m["group"]
    base = root.parent
    home = base / (
        "growth-v31/history"
        if held
        else "growth-v37/industry"
        if c in read(base / "growth-v37/groups.json")[g]
        else "growth-v34/industry"
    )
    docs = [home / (c + "-" + k + ".json") for k in ("income", "balancesheet")]
    docs.append(
        home / (c + "-cashflow.json")
        if held
        else base / "growth-v40/cash" / (c + ".json")
    )
    docs.append(root / "history" / (c + "-balancesheet.json"))
    if not held:
        docs.append(root / "history" / (c + "-income.json"))
    return [(str(p.relative_to(base)), read(p)) for p in docs]


def assemble411(root):
    registry = []
    rows = []
    for m in read(root / "history/plan.json")["firms"]:
        c = m["ticker"]
        files = files411(root, m)
        for path, f in files:
            registry.append(
                dict(
                    ticker=c,
                    api=f["api"],
                    source=path,
                    fields=f["params"]["fields"],
                    seen=f["fetched_at"],
                    url="https://tushare.pro/document/2?doc_id=" + UNIT[f["api"]],
                )
            )
        for year in range(2014, 2027):
            for suffix in (["1231"] if year < 2026 else []) + (
                ["0930", "0630"] if year >= 2019 else []
            ):
                end = str(year) + suffix
                row = dict(
                    ticker=c,
                    held=m["held"] == "True",
                    group=m["group"],
                    year=year,
                    end=end,
                )
                for path, doc in files:
                    keys = doc["params"]["fields"].split(",")[5:]
                    for k in keys:
                        a = first(doc["rows"], end, "20261228", [k])
                        if a:
                            row[k] = a[1]
                            row["at_" + doc["api"]] = max(
                                a[0], row.get("at_" + doc["api"], "")
                            )
                if "revenue" not in row:
                    continue
                row["last"] = max(a for k, a in row.items() if k.startswith("at_"))
                rows.append(row)
    return registry, rows


def hk411(root):
    old = read(BASE / "hk.json")
    for ticker, p in read(DEST / "notes.json")["hk"].items():
        text = (root.parent / "growth-v31/hk" / (p["file"] + ".txt")).read_text()
        lines = text.split("\n")
        page = 1 + sum(q.count("\f") for q in lines[: p["rows"][0] - 1])
        yield dict(
            ticker=ticker,
            period="20260930",
            url=old[ticker]["url"],
            seen=old[ticker]["seen"],
            ann=old[ticker]["date"],
            page=page,
            field=p["name"],
            lines="/".join(map(str, p["rows"])),
            face="+".join(map(str, p["cols"])),
            currency=p["unit"],
            scale=1000,
            ppe=1000 * sum(p["cols"]),
        )


def source411(root):
    import collections

    out = root / "facts"
    with lock(out, blocking=False):
        if (out / "published.json").exists():
            print(read(out / "published.json"))
            return
        pairs = list(reports411(root.parent / "growth-v43"))
        registry, rows = assemble411(root)
        for name, data in [
            ("reports", pairs),
            ("registry", registry),
            ("annual", rows),
            ("hk", list(hk411(root))),
        ]:
            write48(out / (name + ".csv"), data)
        result = dict(
            version=V,
            at=now(),
            reg=len(registry),
            actual=len(rows),
            reports=len(pairs),
            status=collections.Counter(r["status"] for r in pairs),
            cash=sum("cash1" in r for r in pairs),
        )
        atomic_json(out / "published.json", result)
        print(result)


if __name__ == "__main__":
    import sys

    source411(Path(sys.argv[1]))
