"""研报成本位置候选：按同表收入确定列与量纲；未匹配的不得改作0成本。"""

import re
from .growth_v48_read import columns48

COST = re.compile(
    r"主\s*营\s*业务成本|营业成本|经营成本|销售成本|主营成本|Cost of sales|Cost of goods sold|COGS",
    re.I,
)
REVENUE = re.compile(
    r"营业总?收入|主\s*营\s*业务收入|销售收入|主营收入|Revenue|Sales", re.I
)


def digits49(line, field):
    hit = field.search(line)
    if not hit:
        return []
    terms = line[hit.end() :].replace(",", "").split()
    numbers = []
    for term in terms:
        if re.fullmatch(r"[-(]?[0-9]+(?:\.[0-9]+)?\)?", term):
            numbers.append(term.strip("()-"))
        elif numbers:
            break
    return numbers


def costs49(raw, t, sales, unit):
    for page, chunk in enumerate(raw.split("\f"), 1):
        rows = chunk.split("\n")
        for i, line in enumerate(rows):
            cs = digits49(line, COST)
            if len(cs) < 3:
                continue
            for j in range(i - 1, max(-1, i - 6), -1):
                rev = digits49(rows[j], REVENUE)
                if len(rev) != len(cs):
                    continue
                for h in range(j - 1, max(-1, j - 9), -1):
                    years = columns48(rows[h], t)
                    if len(years) != len(cs):
                        continue
                    col = years.index(t)
                    for scale in [1000000, 100000000, 10000, 1000, 1]:

                        def aligned(q, idx=col, s=scale, values=rev):
                            v = float(values[q + idx]) * s
                            # 两个表格的末位舍入允许区间相交才核为同组。
                            tolerance = 0.5 * s * 10 ** (
                                -len(values[q + idx].partition(".")[2])
                            ) + 0.5 * unit * 10 ** (-len(sales[q].partition(".")[2]))
                            return abs(v - float(sales[q]) * unit) <= tolerance + 0.001

                        if not all(aligned(q) for q in (0, 1)):
                            continue
                        return dict(
                            page=page,
                            line=i + 1,
                            header=h + 1,
                            sales_line=j + 1,
                            scale=scale,
                            base=cs[col],
                            next=cs[col + 1],
                            field=COST.search(line)[0],
                        )
    return None
