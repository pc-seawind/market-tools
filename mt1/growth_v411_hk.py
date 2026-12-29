"""港股合并业绩公告：按发行人自身财年抽取，保留原列与追溯差异。"""

import re
from .research_work import read

LABELS = {
    "s": (0, "revenue"),
    "c": (0, "cost of sales"),
    "gp": (0, "gross profit"),
    "selling": (0, "selling and (?:distribution|marketing) expenses"),
    "admin": (0, "administrative expenses"),
    "rd": (0, "research and development expenses"),
    "ppe": (2, "property(?:, plant)? and equipment"),
    "cip": (2, "construction-in-progress"),
    "inv": (2, "inventories"),
    "ar": (2, "trade(?:, lease)?(?: and notes)? receivables"),
    "ap": (3, "trade(?: and notes)? payables"),
    "cfo": (
        4,
        r"net cash (?:generated from|used in|generated from/\(used in\)|\(used in\)/generated from) operating activities",
    ),
}
PAIR = (
    r"\s*(?:[0-9]+(?:, *[0-9]+)?(?:\([a-z]\))? *)?\s+(\(?[\d,]+\)?)\s+(\(?[\d,]+\)?)$"
)


def read_hk_annual(text, p):
    pages = text.split("\f")
    (first,) = [
        j
        for j, s in enumerate(pages)
        if "CONSOLIDATED INCOME STATEMENT" in s.upper()
        and re.search(r"(?im)^revenue\s+", s)
    ]
    for key, (off, label) in LABELS.items():
        if key == "cip" and p == "mi":
            continue
        found = []
        for i, s in enumerate(pages[first + off].split("\n"), 1):
            m = re.match("(" + label + ")" + PAIR, " ".join(s.split()), re.I)
            if m:
                amounts = [
                    int(x.replace("(", "-").rstrip(")").replace(",", ""))
                    for x in m.groups()[1:]
                ]
                found.append(
                    dict(
                        key=key,
                        page=first + off + 1,
                        line=i,
                        label=m[1],
                        current=amounts[0],
                        previous=amounts[1],
                    )
                )
        if len(found) != 1:
            raise ValueError((p, first, key, len(found)))
        yield found[0]


def hk_history(root):
    annual, fields = [], []
    for p, c in [("mi", "01810.HK"), ("ln", "00992.HK")]:
        last = {}
        for y in range(2018, 2026):
            path = (
                (root if y < 2025 else root.parent / "growth-v31")
                / "hk"
                / (p + str(y)[-2:] + ".txt")
            )
            doc = read(path.with_suffix(".json"))
            period = str(y) + "1231" if p == "mi" else str(y + 1) + "0331"
            meta = dict(
                ticker=c,
                end=period,
                currency="CNY" if p == "mi" else "USD",
                source=doc["url"],
                ann=doc.get("ann", "".join(doc["url"].split("/")[-3:-1])),
                seen=doc["first_seen_at"],
            )
            values = {}
            for f in read_hk_annual(path.read_text(), p):
                k = f["key"]
                fields.append(
                    dict(
                        **meta,
                        **f,
                        scale=1000,
                        prev_gap=f["previous"] - last[k] if last else None,
                    )
                )
                values[k] = f["current"]
            r = {k: a * 1000 for k, a in values.items()}
            cap = r["ppe"] + r["cip"] if p == "ln" else r["ppe"]
            demand = r["ar"] + r["inv"] - r["ap"]
            core = sum(r[k] for k in ("gp", "selling", "admin", "rd"))
            annual.append(
                dict(
                    **meta,
                    **r,
                    growth=r["s"] / last["s"] / 1000 - 1 if last else None,
                    gm=r["gp"] / r["s"],
                    core=core,
                    core_rate=core / r["s"],
                    cfo_rate=r["cfo"] / r["s"],
                    pfa=cap,
                    wc=demand,
                    intensity=(cap + demand) / r["s"],
                )
            )
            last = values
    return annual, fields
