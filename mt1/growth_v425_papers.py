"""仅原件补缺命令。项目样本为定向追踪，并非随机事件总体。"""

import subprocess
import time
from .growth_v425_sources import ROOT, lock, now, atomic_json

PAPERS = {
    "688256.SH": """2022-04-16/1212944394 2020-12-11/1208886921 2020-12-22/1208953704 2021-05-26/1210087196
    2022-05-26/1213501909 2022-05-26/1213501911 2022-10-27/1214924847
    2022-11-21/1215159780 2023-04-29/1216711776 2024-04-30/1219923837""",
    "688195.SH": "2021-03-22/1209420396 2023-08-26/1217653183 2024-03-21/1219360346 2025-03-22/1222868017",
}


def get():
    d = ROOT / "paper"
    with lock(d, blocking=False):
        for c, items in PAPERS.items():
            for doc in items.split():
                day, key = doc.split("/")
                receipt = d / (key + ".json")
                if receipt.exists():
                    continue
                url = "https://static.cninfo.com.cn/finalpage/" + doc + ".PDF"
                pdf = d / (key + ".pdf")
                time.sleep(1)
                p = subprocess.run(
                    ["curl", "-fsS", "--max-time", "24", url, "-o", pdf],
                    timeout=30,
                    capture_output=True,
                )
                meta = dict(code=c, day=day, url=url, at=now(), rc=p.returncode)
                if p.returncode:
                    atomic_json(
                        d / "errors" / receipt.name, dict(meta, error=p.stderr.decode())
                    )
                else:
                    subprocess.run(
                        ["pdftotext", "-layout", pdf, d / (key + ".txt")],
                        timeout=18,
                        check=True,
                    )
                    atomic_json(receipt, meta)
                print(key, p.returncode, flush=True)


if __name__ == "__main__":
    get()
