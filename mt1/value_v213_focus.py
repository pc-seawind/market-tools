"""专题证据账。页行从登记版 pdftotext -layout 起算，不以公告时间代替首见。"""

from pathlib import Path
from .research_work import read
from .value_outlook_inputs import quarter
from .value_note_source import now

# 人工定位的补充证据，保留整行（含单位/列头及跨行续表）。
BLOCKS = {
    "1225489506": "14:18:40 16:31:63 40:37:39 77:51:59 78:11:18 79:6:64 80:4:15 85:26:33 86:19:27 87:3:12 92:26:32 94:19:22 97:24:29 99:15:34 100:6:12 107:47:55",
    "1225619568": "4:8:29 6:6:18 7:13:19 7:29:47 8:5:33 9:28:29 9:54:54 10:9:23",
    "1225590074": "1:16:33",
    "1225516247": "7:5:8 18:10:20 55:1:26 61:45:50 64:12:40 65:1:11 68:52:55 71:16:21 72:61:65 77:11:25 82:48:51",
    "1225628118": "2:59:70 4:56:56 5:15:17 6:15:32 7:8:21 7:54:55 8:36:45",
    "1225628128": "1:16:37 2:1:30",
    "1225628126": "1:25:36 4:18:29 5:13:20",
}


def paper(plan, c):
    ref = read(Path(plan["intake"]) / "references.json")
    docs = {}
    for r in ref["documents"]:
        if r["code"] != c:
            continue
        pages = Path(r["text"]).read_text().split("\f")
        lines = {}
        for spec in BLOCKS[r["doc"]].split():
            page, start, end = map(int, spec.split(":"))
            for n, line in enumerate(pages[page - 1].splitlines(), 1):
                if start <= n <= end and line.strip():
                    lines[f"{page}:{n}"] = line
        docs[r["doc"]] = dict(r, lines=lines)
        if "三季度报告" in r["title"]:
            q = quarter(Path(r["text"]).read_text())
    path = Path(plan["s"]).parents[1] / "value-6578/v27/notes" / f"{c}.json"
    h = read(path)
    book = q["cells"]["oth_eq_invest"]["value"]
    if "1225590074" in docs:
        # p79 余额；剩余持股与出售价格、9/30股数分别来自 p16 和分红公告。
        bank = {t["row"]["trade_date"]: float(t["row"]["close"]) for t in ref["bank"]}
        shares = 123321299
        left = 76000000 * 1.8877
        market = {d: price * shares for d, price in bank.items()}
        deferred = 217590007.89

        def tax(d):
            return deferred + (market[d] - market["20260630"]) * 0.25

        assets = {
            "剔除": 0,
            "九月账面": book,
            "九月税后": book - tax("20260930"),
            "仅银行税后": market["20260930"] - tax("20260930"),
            "十二月条件税后": market["20261225"] + left - tax("20261225"),
        }
        details = dict(
            bank=ref["bank"],
            shares=shares,
            market=market,
            remaining=left,
            dtl={d: tax(d) for d in market},
            sale_received=215197800,
            liquidation_approx=14732200,
            dividends=[28363898.77, 27130685.78],
            loan_release=150922014.77,
            operating_cash_ex_release=223872173.93 - 150922014.77,
            lease_revenue_h1=36046612.78,
            loan_interest_9m=101908582.94,
        )
    else:
        associates = q["cells"]["lt_eqt_invest"]["value"]
        assets = {
            "剔除": 0,
            "九月账面": book + associates,
            "仅长投": associates,
            "权益工具税后": book - 71640560.76,
            "含长投税后": book + associates - 71640560.76,
        }
        details = dict(
            unlisted={"紫竹": 249000000, "中航": 827700000, "紫都": 182000000},
            associates=associates,
            guarantee_h1=639500000,
            assistance_contract=9500000,
            project=h["cells"]["ap_project"]["value"],
            gross_margin_h1={
                k: 1 - cost / sales
                for k, sales, cost in [
                    ("饮料包装", 2791075062.53, 2029684974.08),
                    ("纸塑包装", 1567674935.09, 1283242970.55),
                    ("其他", 304103289.18, 248233266.93),
                ]
            },
        )
    # 归母已扣负债、少数和递延税，净资产穿透只替换股权，不再加经营资产、经营价值或现金。
    parent = q["cells"]["equity"]["value"] - q["cells"]["minority_int"]["value"]
    count = read(Path(plan["s"]) / "inputs" / f"{c}.json")["facts"]["x"]["shares"]
    return dict(
        code=c,
        at=now(),
        documents=docs,
        h1=str(path),
        cells=h["cells"],
        q3=q,
        history=h["history"],
        details=details,
        assets=assets,
        unit="人民币元，股，率为小数",
        parent=parent,
        asset_test=dict(
            book=parent / count,
            excluded=(parent - assets["九月账面"]) / count,
            basis="剔除：长投及其他权益全扣，递延税不释放，不重加经营资产或现金",
        ),
    )
