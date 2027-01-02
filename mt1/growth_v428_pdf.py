"""从研究报告PDF确定预测列，手工按表头指定列；未能定位的保留。"""

import re
import subprocess
from .growth_v428_sources import ROOT, DOC, table


def lines(key):
    p = ROOT / "free" / (key + ".pdf")
    a = p.with_suffix(".layout")
    if not a.exists():
        res = subprocess.run(
            ["pdftotext", "-layout", str(p), "-"],
            capture_output=True,
            check=True,
            timeout=15,
        )
        a.write_bytes(res.stdout)
    for page, body in enumerate(a.read_text().split("\f"), 1):
        for line, text in enumerate(body.splitlines(), 1):
            yield page, line, " ".join(text.split())


if __name__ == "__main__":
    import sys

    for i, r in enumerate(table(DOC / "研报取样.csv"), 1):
        if not int(sys.argv[1]) <= i <= int(sys.argv[2]):
            continue
        key = r["id"]
        if not (ROOT / "free" / (key + ".pdf")).exists():
            print(i, "缺")
            continue
        header = ""
        for page, n, line in lines(key):
            if re.search("20[12]\\d[AEeF]", line):
                header = line
            if re.search(
                r"(营业总?收入|营收|营业额|主营收入|收入|主營收入|營業收入|Revenue)\s*[(（]?[^()（）0-9]{0,12}[)）]?\s*\d[\d,.]*\s+[\d,.]+\s+",
                line,
                re.I,
            ):
                print(i, r["ann"], page, n, header[:62], line[:145])
                break
        else:
            print(i, r["ann"], "无")
