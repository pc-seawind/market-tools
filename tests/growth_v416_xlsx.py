"""导出离线输入给独立的表格计算引擎，既不更新工作簿也不写回估计。"""

from pathlib import Path
import json
import csv
import sys

from openpyxl import load_workbook

DOC = Path(__file__).resolve().parents[1] / "docs/growth-v411"


def sheet_data(values):
    book = load_workbook(DOC / "growth-8.xlsx", data_only=values)
    return {sheet.title: list(sheet.values) for sheet in book}


def read(name):
    with (DOC / "path" / name).open(encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


if __name__ == "__main__":
    json.dump(
        {
            "src": sheet_data(False),
            "cached": sheet_data(True),
            "reference": {
                row["ticker"] + "-" + row["case"] + "-" + row["w"]: float(row["value"])
                for row in read("values.csv")
                if row["value"]
            },
            "tickers": [r["ticker"] for r in read("inputs.csv")],
        },
        sys.stdout,
        ensure_ascii=False,
    )
