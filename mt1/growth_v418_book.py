"""仅收割已完成分片；独立公式表、机器可读底稿和执行回执。"""

import csv
import json
from pathlib import Path
from statistics import mean
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.chart import LineChart, Reference
from openpyxl.utils import get_column_letter
from .growth_v418_collect import ROOT, CODES, urls
from .research_work import read, lock

OUT = Path("docs/growth-v418")


def score(job, rows):
    h = {r["q"]: r for r in job["hist"]}
    for r in rows:
        last = h[r["known"]]
        # 最近可见利润率 × 最近可见收入按同比外推；非历史卖方预测。
        prev = next(
            (
                v
                for v in h.values()
                if v["i"] == last["i"] - 4 and v["visible"] <= r["cut"]
            ),
            None,
        )
        if prev:
            r["old_proxy"] = last["profit"] * last["sales"] / prev["sales"]
    sample = [r for r in rows if "old_proxy" in r]
    for k in ["season", "old_proxy", "trend", "cycle"]:
        if sample:
            yield dict(
                model=k,
                n=len(sample),
                mae=mean(abs(r[k] - r["actual"]) for r in sample),
                direction=mean(
                    (r[k] - r["last"]) * (r["actual"] - r["last"]) > 0 for r in sample
                ),
            )


def turns(job):
    h = {v["i"]: v["profit"] for v in job["hist"]}
    px = {int(i): v for i, v in job["prices"].items()}

    def extreme(a, t):
        if t - 1 not in a or t + 1 not in a:
            return 0
        return int(a[t] > max(a[t - 1], a[t + 1])) - int(a[t] < min(a[t - 1], a[t + 1]))

    for t, v in h.items():
        s = extreme(h, t)
        if not s:
            continue
        candidates = [t - i for i in px if abs(t - i) <= 2 and extreme(px, i) == s]
        yield dict(
            q=f"{t // 4}Q{t % 4 + 1}",
            kind="峰" if s > 0 else "谷",
            profit=v,
            stock_lead=min(candidates, key=lambda k: (abs(k), k))
            if candidates
            else None,
        )


def formulas(ws, a, result):
    ws.append(
        [
            "Q3收入",
            "Q3毛利率",
            "TTM收入",
            "TTM毛利率",
            "费率",
            "变动费率",
            "税率",
            "固定投入率",
            "客户",
            "库存",
            "余现",
            "债",
            "归母比",
            "股数",
            "正常毛利",
        ]
    )
    ws.append(
        [
            a[k]
            for k in "q3 q3_gm s0 gm ex variable tax kf kd ki excess debt share units h".split()
        ]
    )
    for case, w, delay in [("base", 0.1, 0), ("stress", 0.12, 30)]:
        ws.append(
            [
                case,
                "量指数",
                "售价变化",
                "单位成本增量/Q3收入",
                "收入",
                "成本",
                "毛利率",
                "分摊费用",
                "税后经营",
                "分摊投入",
                "现金",
            ]
        )
        q = ws.max_row + 1
        y = q + 10
        for i, r in enumerate(result[case][0]):
            n = q + i
            m = y + (i - 1) // 4
            ws.append(
                [
                    r["q"],
                    r["volume"],
                    r["price_delta"],
                    r["unit"],
                    f"=$A$2*B{n}*(1+C{n})",
                    f"=$A$2*B{n}*(1-$B$2+D{n})",
                    f"=1-F{n}/E{n}",
                    f"=E{n}/B{m}*E{m}"
                    if i
                    else f"=$F$2*E{n}+($E$2-$F$2)*MAX($C$2/4,E{n})",
                    f"=(E{n}-F{n}-H{n})*(1-IF(F{m}>0,$G$2,0))"
                    if i
                    else f"=E{n}-F{n}-H{n}-MAX(0,E{n}-F{n}-H{n})*$G$2",
                    f"=E{n}/B{m}*J{m}" if i else None,
                    f"=I{n}-J{n}" if i else None,
                ]
            )
        ws.append(
            [
                "年",
                "收入",
                "成本",
                "高水位",
                "费用",
                "税后经营",
                "新增固定",
                "客户",
                "存货",
                "投入",
                "现金",
                "折现净额",
                "回款天数",
                "折现率",
            ]
        )
        for i in range(7):
            n = y + i
            j = q + 1 + i * 4
            high = f"D{n - 1}" if i else "$C$2"
            prev = f"B{n - 1}" if i else "$C$2"
            cost = f"C{n - 1}" if i else "$C$2*(1-$D$2)"
            prior = f"-B{n - 1}*M{n - 1}/365" if i else ""
            ws.append(
                [
                    2027 + i,
                    f"=SUM(E{j}:E{j + 3})" if i < 2 else f"=B{n - 1}",
                    f"=SUM(F{j}:F{j + 3})" if i < 2 else f"=B{n}*(1-$O$2)",
                    f"=MAX({high},B{n})",
                    f"=B{n}*$F$2+D{n}*($E$2-$F$2)",
                    f"=B{n}-C{n}-E{n}-MAX(B{n}-C{n}-E{n},0)*$G$2",
                    f"=(D{n}-{high})*$H$2",
                    f"=(B{n}-{prev})*$I$2+B{n}*M{n}/365{prior}",
                    f"=(C{n}-{cost})*$J$2",
                    f"=G{n}+MAX(0,H{n}+I{n})",
                    f"=F{n}-J{n}",
                    f"=F{n}/(1+N{y})^{i + 1}-J{n}/(1+N{y})^{max(i, 1)}",
                    delay if i else 0,
                    w,
                ]
            )
        ws.append(
            [
                "每股值",
                f'=IF(F{y + 6}<=0,"无正终值",(SUM(L{y}:L{y + 6})+F{y + 6}/N{y}/(1+N{y})^7+K2-L2)*M2/N2)',
                "冻结值",
                result[case][2]["v"],
            ]
        )


def export():
    OUT.mkdir(exist_ok=True, parents=True)
    panel = read(ROOT / "panel.json")
    tables = {
        k: []
        for k in [
            "估值",
            "参数",
            "季度",
            "年度",
            "样本外",
            "逐期",
            "领先",
            "转折",
            "报表",
            "月价",
            "行业",
            "周期",
            "峰谷",
            "频谱",
            "来源",
            "增量",
            "准备",
        ]
    }
    book = Workbook()
    book.remove(book.active)
    receipts = {}
    for c, job in panel["jobs"].items():
        a = job["a"]
        r = read(ROOT / "six/results" / (c + ".json"))
        receipts[c] = {
            k: r[k]
            for k in ("host", "computed_at", "seconds", "received_at", "version")
        }

        def add(name, rows):
            tables[name].extend(dict(code=c, **v) for v in rows)

        result = read(ROOT / "delta/results" / (c + ".json"))
        receipts[c]["delta"] = {
            k: result[k]
            for k in ("host", "computed_at", "seconds", "received_at", "version")
        }
        d = result["out"]
        if "delay_only" in d:
            add("增量", [dict(case="只延30天", **d["delay_only"])])
            if "reserve" in d:
                add("准备", d["reserve"])
        else:
            formulas(book.create_sheet("神火半年报权重"), a, d)
            for case in ["base", "stress"]:
                q, y, v = d[case]
                label = "半年报" + case
                add("增量", [dict(case=label, **v)])
                add("季度", [dict(case=label, **t) for t in q])
                add(
                    "年度",
                    [dict(case=label, year=2027 + i, **t) for i, t in enumerate(y)],
                )
        add("报表", job["hist"])
        add(
            "月价",
            [
                dict(date=k, **v, adjusted=v["close"] * v["factor"])
                for k, v in sorted(job["px"].items())
            ],
        )
        add(
            "参数",
            [
                dict(
                    **a,
                    **{
                        k: json.dumps(v) if isinstance(v, list) else v
                        for k, v in job["p"].items()
                    },
                    source=job["source"],
                )
            ],
        )
        add("样本外", score(job, r["tests"]))
        add("逐期", r["tests"])
        add("领先", r["lags"])
        add("转折", turns(job))
        formulas(book.create_sheet(a["name"]), a, r)
        for case in ["base", "stress"]:
            q, y, v = r[case]
            add(
                "估值",
                [
                    dict(
                        name=a["name"],
                        case=case,
                        price=a["price"],
                        **v,
                        old=r["old"],
                        norm=r["norm"],
                        flat=r["flat"],
                        implied_base=r["implied"],
                    )
                ],
            )
            add("季度", [dict(case=case, **t) for t in q])
            add("年度", [dict(case=case, year=2027 + i, **t) for i, t in enumerate(y)])
    for k, v in sorted(panel["months"].items()):
        tables["行业"].append(dict(date=k, **v))
    for k, r in panel["cycles"].items():
        tables["周期"].append(
            dict(
                id=k,
                period=r["period"],
                acf=r["acf"],
                n=len(r["dates"]),
                falls=json.dumps(r["falls"]),
            )
        )
        for i, s in r["turns"]:
            tables["峰谷"].append(dict(id=k, date=r["dates"][i], sign=s))
        for metric in ("ac", "spectrum"):
            for t, value in r[metric].items():
                tables["频谱"].append(
                    dict(id=k, metric=metric, months=float(t), value=value)
                )
    for file, url in urls().items():
        tables["来源"].append(
            dict(file=file, url=url, received="2026-12-31 北京 03:11–03:14")
        )
    for k in ["INCOME", "BALANCE", "CASHFLOW"]:
        r = read(ROOT / (k + ".json"))
        tables["来源"].append(dict(file=k, url=r["url"], received=r["received"]))
    for c in CODES:
        for ext in [".json", ".adj.json"]:
            r = read(ROOT / (c + ext))
            tables["来源"].append(
                dict(
                    file=c + ext,
                    url=r["api"],
                    received=r["fetched_at"],
                    params=json.dumps(r["params"]),
                    request=r["request_id"],
                )
            )
    for row in tables["年度"]:
        for key in ["reinvest", "delta_roc", "unit_roc", "unit_k"]:
            row.pop(key)
    for name, rows in tables.items():
        ws = book.create_sheet(name, 0 if name == "估值" else len(book.worksheets))
        keys = list(dict.fromkeys(k for r in rows for k in r))
        ws.append(keys)
        for r in rows:
            ws.append([r.get(k) for k in keys])
        ws.auto_filter.ref = ws.dimensions
        with (OUT / (name + ".csv")).open("w", encoding="utf-8-sig") as fp:
            writer = csv.DictWriter(fp, keys, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    ws = book["行业"]
    hdr = [cell.value for cell in ws[1]]
    for i, name in enumerate(["AL0", "2408", "8299", "2337"]):
        chart = LineChart()
        chart.title = name + " 分段去趋势、去季节对数偏离"
        chart.add_data(
            Reference(
                ws, min_col=hdr.index(name + "_split") + 1, min_row=2, max_row=157
            )
        )
        chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=157))
        chart.legend = None
        book["周期"].add_chart(chart, "G" + str(1 + 16 * i))
    for ws in book:
        ws.freeze_panes = "B2"
        for col in range(1, ws.max_column + 1):
            ws.column_dimensions[get_column_letter(col)].width = 21
        for row in ws:
            if row[0].row == 1 or row[0].value in ("base", "stress", "年", "每股值"):
                for cell in row:
                    cell.font = Font(color="FFFFFF", bold=True)
                    cell.fill = PatternFill("solid", fgColor="154462")
            for cell in row:
                if cell.data_type == "f" or isinstance(cell.value, float):
                    cell.number_format = "#,##0.0000"
    book.save(OUT / "forecast.xlsx")
    for folder in ["hosts", "runs"]:
        for stage in ["six", "delta"]:
            receipts[stage + "_" + folder] = [
                read(f) for f in (ROOT / stage / folder).glob("*.json")
            ]
    (OUT / "receipt.json").write_text(
        json.dumps(receipts, ensure_ascii=False, indent=2)
    )


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        export()
