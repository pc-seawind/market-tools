"""仅开发交叉复核：两个行业逐份核对公司公告。沿用巨潮原门控。"""

import re
import sys
from .growth_v427_sources import DOC, ROOT, read, save, table
from .value_note_source import Source, QUERY, STATIC, index_page, convert
from .research_work import lock

PAPER = ROOT / "paper"
CASES = {"002351": "9900010447", "002594": "gshk0001211", "600066": "gssh0600066"}


def fetch():
    gate = Source(PAPER, 450, 42)
    found = []
    for c, org in CASES.items():
        for n in range(1, 7):
            p = PAPER / f"{c}-{n}.json"
            if not p.exists():
                gate.request(
                    QUERY,
                    p,
                    dict(
                        pageNum=n,
                        pageSize=30,
                        column="szse",
                        tabName="fulltext",
                        stock=c + "," + org,
                        category="category_ndbg_szsh;category_bndbg_szsh;category_yjdbg_szsh;category_sjdbg_szsh",
                        seDate="2019-10-01~2025-04-30",
                        isHLtitle="false",
                    ),
                )
            rows, more = index_page(read(p)["response"], n)
            for r in rows:
                title = re.sub(r"\s+|<[^>]+>", "", r["announcementTitle"])
                m = re.search(
                    r"(20\d\d)年(第一季度|半年度|第三季度|年度)报告(全文)?$", title
                )
                if m and r["secCode"] == c:
                    q = ["第一季度", "半年度", "第三季度", "年度"].index(m[2]) + 1
                    y = int(m[1])
                    if (
                        y == 2019
                        and q < 3
                        or y >= 2022
                        and q != 4
                        or y == 2021
                        and q == 3
                    ):
                        continue
                    found.append(
                        dict(
                            code=c,
                            year=y,
                            q=q,
                            title=title,
                            doc=str(r["announcementId"]),
                            source=STATIC + r["adjunctUrl"],
                        )
                    )
            if not more:
                break
    if not found:
        raise RuntimeError("未找到原件")
    save("索引", found)
    for doc in found:
        print(convert(gate.materialize(doc))["pdf"], flush=True)


def supplement():
    """事后核实已有业务证据的原文；不补新公司或替换盲测的距离。"""
    gate = Source(PAPER, 150, 9)
    codes = {
        r["id"].split(":")[0]
        for r in table(DOC / "折外.csv")
        if r["key"] == "20220630:合并"
    }
    for r in table(DOC / "业务.csv") + table(DOC / "消费补证.csv"):
        if r["code"] in codes and r["clock"] <= "20170630" and len(r["period"]) == 4:
            url = r["source"].split("#")[0]
            print(
                convert(
                    gate.materialize(
                        dict(doc=url.split("/")[-1].split(".")[0], source=url)
                    )
                )["pdf"],
                flush=True,
            )


if __name__ == "__main__":
    with lock(PAPER, blocking=False):
        if sys.argv[1:] == ["supplement"]:
            supplement()
        else:
            fetch()
