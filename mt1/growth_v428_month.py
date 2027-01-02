"""有日期的规上工业原月表，绝不由销售额反推数量。"""

import re
from datetime import date
from calendar import monthrange
from bs4 import BeautifulSoup
from .growth_v428_sources import DOC, ROOT, save, read

LABEL = {
    "ic": "集成电路",
    "phone": "移动通信手持机",
    "pc": "微型计算机设备",
    "auto": "汽车",
    "smart": "智能手机",
}


def pages():
    base = ROOT / "free"
    for m in read(DOC / "月页.json"):
        meta = read(base / (m + ".meta"))
        if meta["rc"] == 0:
            yield m, base / m, meta["url"], meta["seen"]
    prior = ROOT.parent / "growth-v419"
    for line in (prior / "log").read_text().splitlines():
        seen, i, url, rc, size = line.split()
        if rc == "0" and i.isdigit() and 8088 <= int(i) <= 8106:
            yield (
                str(int(i) // 4) + f"{3 * (int(i) % 4 + 1):02d}",
                prior / "raw" / i,
                url,
                seen + "+08:00",
            )


def extract(m, p, url, seen):
    t = BeautifulSoup(p.read_text(), "html.parser")
    head = "".join(t.stripped_strings)[:220]
    if (
        "growth-v419" not in p.parts
        and str(int(m[:4])) + "年" + str(int(m[4:])) + "月" not in head
    ):
        raise ValueError((m, head[:55]))
    ann = (
        re.search(r"20\d\d[-/]\d\d[-/]\d\d", head)[0].replace("/", "").replace("-", "")
    )
    last = date(int(m[:4]), int(m[4:]), monthrange(int(m[:4]), int(m[4:]))[1])
    found = {}
    for n, tr in enumerate(t.select("tr"), 1):
        a = [
            "".join("".join(td.stripped_strings).split())
            .replace("（", "(")
            .replace("）", ")")
            for td in tr.select("td")
        ]
        if len(a) < 5:
            continue
        for key, label in LABEL.items():
            if a[0].split("(")[0].split("：")[-1] != label:
                continue
            if key in found:
                if found[key] != a[1:5]:
                    raise ValueError("重复表冲突" + m)
                continue
            found[key] = a[1:5]
            yield dict(
                month=m,
                series=key,
                product=a[0],
                region="中国规上工业产量",
                level=a[1],
                pct=a[2],
                ytd=a[3],
                ytd_pct=a[4],
                ann=ann,
                lag=(date.fromisoformat(ann) - last).days,
                seen=seen,
                url=url,
                tr=n,
                cols="2-5",
                version="迁站重建" if "/202302/" in url else "日期原表·后采",
                file=str(p.relative_to(ROOT.parent)),
            )


if __name__ == "__main__":
    rows = [r for x in pages() for r in extract(*x)]
    save("月表", rows)
    from collections import Counter

    print(Counter(r["series"] for r in rows))
