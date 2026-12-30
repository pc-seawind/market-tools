"""只读冻结页；有界补四家空季度、八家公告目录。"""

import gzip
import json
import time
from urllib.parse import parse_qs, urlsplit

import requests

from .data import atomic_json
from .growth_v417_collect import cols, meta, url
from .growth_v418_r2_worker import cut
from .growth_v420 import ROOT, facts, read
from .research_work import lock
from .value_note_source import now

R = ROOT / "growth-v420/r2"
A = [c for c in facts if c[:3] not in ("603", "001") and not c.endswith("HK")]


def fetch(name, uri, params):
    p = R / (name + ".json")
    if p.exists():
        return read(p)["body"]
    time.sleep(2.5)
    r = requests.get(uri, params=params, timeout=12)
    r.raise_for_status()
    data = r.json()
    if "reportName" in params and not data.get("result"):
        raise ValueError(str(data)[:200])
    atomic_json(
        p, dict(url=r.url, params=params, seen=now(), status=r.status_code, body=data)
    )
    return data


def statements():
    for tab in cols:
        path = R / f"base-{tab}.json"
        if not path.exists():
            old = []
            for p in sorted((ROOT / "growth-v417/statements").glob(tab + "-*.json.gz")):
                with gzip.open(p) as f:
                    j = json.load(f)
                for a in j["result"]["data"]:
                    if a["SECUCODE"] in A:
                        old.append(dict(a, url=j["url"], seen=j["received"]))
            atomic_json(path, old)
        existing = read(path)
        dates = [
            cut(i)
            for i in range(2017 * 4, 2026 * 4 + 3)
            if not any(a["REPORT_DATE"][:10] == cut(i) for a in existing)
        ]
        names = ",".join('"' + c + '"' for c in A)
        periods = ",".join("'" + d + "'" for d in dates)
        data = fetch(
            tab,
            url,
            dict(
                reportName="RPT_F10_FINANCE_G" + tab,
                columns=",".join((meta + cols[tab]).split()),
                pageSize=500,
                pageNumber=1,
                source="WEB",
                client="WEB",
                filter=f"(SECUCODE in ({names}))(REPORT_DATE in ({periods}))",
                sortColumns="REPORT_DATE",
                sortTypes="1",
            ),
        )
        print(tab, len(existing), data["result"]["count"], flush=True)


def notices():
    for c in facts:
        if c.endswith("HK"):
            u = urlsplit(read(ROOT / f"growth-v411/hk/{c[:5]}-titles.json")["url"])
            params = {k: v[0] for k, v in parse_qs(u.query).items()}
            params.update(fromDate="20261101", toDate="20261230", title="")
            res = fetch(c, u._replace(query="").geturl(), params)
            print(c, res.keys(), flush=True)
        else:
            params = dict(
                sr=-1,
                page_size=100,
                page_index=1,
                ann_type="A",
                stock_list=c[:6],
                begin_time="2026-11-01" if c in A else "2026-12-29",
                end_time="2026-12-30",
            )
            b = fetch(
                c, "https://np-anotice-stock.eastmoney.com/api/security/ann", params
            )
            print(c, b["data"]["total_hits"], flush=True)


if __name__ == "__main__":
    with lock(R, blocking=False):
        statements()
        notices()


def additions():
    import subprocess

    for key in ["AN202612291833313517", "AN202611091831557965", "2026120700586"]:
        p = R / (key + ".pdf")
        target = (
            "https://pdf.dfcfw.com/pdf/H2_" + key + "_1.pdf"
            if key.startswith("AN")
            else "https://www.hkexnews.hk/listedco/listconews/sehk/2026/1207/"
            + key
            + ".pdf"
        )
        if not p.exists():
            time.sleep(3)
            output = subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--max-time",
                    "14",
                    "--max-filesize",
                    "12000000",
                    target,
                ],
                capture_output=True,
            )
            ok = output.stdout.startswith(b"%PDF") and output.returncode == 0
            atomic_json(
                R / (key + ".json"),
                dict(
                    url=target,
                    seen=now(),
                    ok=ok,
                    rc=output.returncode,
                    err=output.stderr.decode(),
                ),
            )
            if not ok:
                print(key, "failed", output.stderr[:120])
                continue
            p.write_bytes(output.stdout)
        if not p.with_suffix(".txt").exists():
            subprocess.run(
                ["pdftotext", "-layout", p, p.with_suffix(".txt")],
                timeout=10,
                check=True,
            )


def previous():
    import subprocess

    for key, uri in [
        (
            "mi",
            "https://uobkh.com.hk/strapi-uploads/Xiaomi_Corp_1810_HK_afc008497a.pdf",
        ),
        (
            "ln",
            "https://uobkh.com.sg/strapi-uploads/Lenovo_Group_992_HK_8dbafd4aea.pdf",
        ),
    ]:
        p = R / (key + ".pdf")
        if not p.exists():
            time.sleep(3)
            output = subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--max-time",
                    "14",
                    "--max-filesize",
                    "10000000",
                    uri,
                ],
                capture_output=True,
            )
            ok = output.stdout.startswith(b"%PDF") and not output.returncode
            atomic_json(
                R / (key + ".json"),
                dict(
                    url=uri,
                    seen=now(),
                    ok=ok,
                    rc=output.returncode,
                    err=output.stderr.decode(),
                ),
            )
            if not ok:
                print(key, "failed", output.stderr[:120])
                continue
            p.write_bytes(output.stdout)
        if not p.with_suffix(".txt").exists():
            subprocess.run(
                ["pdftotext", "-layout", p, p.with_suffix(".txt")],
                timeout=10,
                check=True,
            )


def hk_titles():
    for c in ("01810", "00992"):
        u = urlsplit(read(R / f"{c}.HK.json")["url"])
        params = {k: v[0] for k, v in parse_qs(u.query).items()}
        params.update(fromDate="20230101", toDate="20261031", title="results")
        data = fetch(c + "-quarters", u._replace(query="").geturl(), params)
        for a in json.loads(data["result"]):
            print(c, a["DATE_TIME"][:10], a["TITLE"][:65])


def hk_docs():
    import subprocess

    for c in ("00992", "01810"):
        pages = json.loads(read(R / f"{c}-quarters.json")["body"]["result"])
        for a in pages:
            title = a["TITLE"].upper()
            if not (
                title.startswith("RESULTS ANNOUNCEMENT")
                or c == "00992"
                and ("QUARTER RESULTS" in title or "INTERIM RESULTS" in title)
                and a["DATE_TIME"][:10] != "17/02/2023"
            ):
                continue
            key = c + "-" + a["DATE_TIME"][6:10] + a["DATE_TIME"][3:5]
            uri = "https://www1.hkexnews.hk" + a["FILE_LINK"]
            p = R / (key + ".pdf")
            if not p.exists():
                time.sleep(3)
                result = subprocess.run(
                    [
                        "curl",
                        "-fsSL",
                        "--max-time",
                        "12",
                        "--max-filesize",
                        "10000000",
                        uri,
                    ],
                    capture_output=True,
                )
                ok = result.stdout.startswith(b"%PDF") and not result.returncode
                atomic_json(
                    R / (key + ".json"),
                    dict(
                        url=uri,
                        seen=now(),
                        ann=a["DATE_TIME"],
                        ok=ok,
                        rc=result.returncode,
                        err=result.stderr.decode(),
                    ),
                )
                if not ok:
                    print(key, "failed", result.stderr[:120])
                    continue
                p.write_bytes(result.stdout)
            if not p.with_suffix(".txt").exists():
                subprocess.run(
                    ["pdftotext", "-layout", p, p.with_suffix(".txt")],
                    timeout=10,
                    check=True,
                    stderr=subprocess.PIPE,
                )
