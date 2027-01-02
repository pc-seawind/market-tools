"""东方财富历史事件旁证，不取现价，不作预测特征。"""

import json
import subprocess
import time
from urllib.parse import urlencode

from .growth_v430_sources import ROOT, codes, read, save
from .growth_v430_collect import atomic_json, now


def query(p, report, sort, filters):
    if p.exists():
        return read(p)
    params = dict(
        reportName=report,
        columns="ALL",
        source="WEB",
        client="WEB",
        sortColumns=sort,
        sortTypes="-1",
        pageSize=500,
        pageNumber=1,
        filter=filters,
    )
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urlencode(params)
    time.sleep(1)
    d = json.loads(
        subprocess.check_output(["curl", "-fsS", "--max-time", "18", url], timeout=20)
    )
    if not d["success"] or d["result"]["pages"] != 1:
        raise RuntimeError(report + "未取得单页: " + str(d["message"]))
    atomic_json(p, dict(at=now(), url=url, **d))
    return read(p)


def collect():
    pool = {c[:6] for c in codes()}
    out = []
    p = ROOT / "rights.json"
    d = query(
        p,
        "RPT_IPO_ALLOTMENT",
        "EQUITY_RECORD_DATE",
        "(EQUITY_RECORD_DATE>='2019-07-01')(EQUITY_RECORD_DATE<='2025-12-31')",
    )
    out.append(
        dict(
            source=p.name,
            url=d["url"],
            at=d["at"],
            records=d["result"]["count"],
            matched=sum(x["SECURITY_CODE"] in pool for x in d["result"]["data"]),
        )
    )
    save(
        "配股核查",
        (
            dict(
                row=i,
                code=r["SECUCODE"],
                record=r["EQUITY_RECORD_DATE"],
                ex=r["EX_DIVIDEND_DATE"],
                match=int(r["SECURITY_CODE"] in pool),
            )
            for i, r in enumerate(d["result"]["data"], 1)
        ),
    )
    for name, report, sort, code in [
        ("增发", "RPT_SEO_DETAIL", "ISSUE_LISTING_DATE", "SECURITY_CODE"),
        ("回购", "RPTA_WEB_GETHGLIST_NEW", "UPD", "DIM_SCODE"),
    ]:
        records = []
        for i in range(0, len(pool), 48):
            part = ",".join(json.dumps(c) for c in sorted(pool)[i : i + 48])
            p = ROOT / (name + str(i) + ".json")
            f = f"({code} in ({part}))({sort}>='2019-07-01')({sort}<='2025-12-31')"
            d = query(p, report, sort, f)
            data = d["result"]["data"]
            out.append(
                dict(
                    source=p.name,
                    url=d["url"],
                    at=d["at"],
                    records=len(data),
                    matched=len(data),
                )
            )
            fields = (
                "SECUCODE ISSUE_DATE ISSUE_LISTING_DATE ISSUE_NUM ISSUE_PRICE NET_RAISE_FUNDS ISSUE_WAY ISSUE_SHARE_BEFORE ISSUE_SHARE_AFTER"
                if name == "增发"
                else "SECUCODE REPURPROGRESS DIM_DATE FINISHDATE UPD REPURNUM REPURAMOUNT REPUROBJECTIVE"
            )
            records.extend(
                dict(source=p.name, row=n, **{k: r[k] for k in fields.split()})
                for n, r in enumerate(data, 1)
            )
        save(name, records)
    save("权益请求", out)


if __name__ == "__main__":
    collect()
