import json
import time
import subprocess
import re
from pathlib import Path
from datetime import datetime
from bs4 import BeautifulSoup
from .research_work import lock

dest = Path("docs/growth-v419")
root = Path.home() / "work/data/market-tools/growth-v419"


def collect():
    rows = []
    for i, url in json.loads((dest / "pages.json").read_text()).items():
        f = root / "raw" / i
        f.parent.mkdir(exist_ok=True, parents=True)
        if not f.exists():
            time.sleep(2)
            res = subprocess.run(
                ["curl", "-fsSL", "--max-time", "10", url], capture_output=True
            )
            with (root / "log").open("a") as log:
                print(
                    datetime.now().isoformat(),
                    i,
                    url,
                    res.returncode,
                    len(res.stdout),
                    file=log,
                )
            res.check_returncode()
            f.write_bytes(res.stdout)
        s = BeautifulSoup(f.read_text(), "html.parser")
        head = "".join(s.stripped_strings)[:230]
        dt = re.search(r"20\d\d[-/]\d\d[-/]\d\d", head)
        rec = dict(i=int(i), url=url, visible=dt[0].replace("/", "-"))
        for t in s.select("tr"):
            a = ["".join(td.stripped_strings).replace(" ", "") for td in t.select("td")]
            if len(a) < 5:
                continue
            for k, label in zip(
                ["al", "auto", "cement", "phone", "pc", "coal", "hydro", "ic"],
                [
                    "原铝",
                    "汽车（万辆",
                    "水泥（万吨",
                    "智能手机",
                    "微型计算机",
                    "原煤（万吨",
                    "水力发电量",
                    "集成电路（亿块",
                ],
            ):
                if label in a[0] and "新能源" not in a[0]:
                    rec[k] = float(a[1])
                    rec[k + "_pct"] = float(a[2])
        print(i, head[:35], rec["visible"], len(rec))
        rows.append(rec)
    (dest / "months.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    with lock(root, blocking=False):
        collect()
