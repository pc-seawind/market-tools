"""仅供开发复核，直接对已落地的工作簿副本替换参数。"""

from ast import literal_eval
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile
from openpyxl import load_workbook
from .growth_v421_sheet import evaluator
from .growth_v423_sources import DOC, save


def check():
    with TemporaryDirectory() as d:
        wb = load_workbook(copyfile(DOC / "可调423.xlsx", Path(d) / "副本.xlsx"))
    cells = {
        s.title: {
            x.coordinate: x.value for row in s for x in row if x.value is not None
        }
        for s in wb
    }
    from .growth_v423_sources import table

    for t in table(DOC / "稳态.csv"):
        name = t["公司"]
        patch = literal_eval(t["修正"])
        c = cells[name]
        g = evaluator(dict(c, **patch))
        err = max(
            abs(g("E" + str(i)) - float(t[c["D" + str(i)]])) for i in range(2, 19)
        )
        if err > 1e-7:
            raise AssertionError((name, t["情景"], err))
        yield dict(
            公司=name,
            情景=t["情景"],
            实改=patch,
            每股=g("E7"),
            融资后=g("E11"),
            最大差=err,
        )


if __name__ == "__main__":
    save("副本求值", check())
