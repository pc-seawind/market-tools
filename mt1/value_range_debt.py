"""中报逐券票面、到期假设、9月存量及12月权利；不同日期的现金不串联。"""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from .research_work import read
from .value_recheck_tables import number
from .value_range_tables import record

OWNER = "万华化学集团股份有限公司"
ISSUE = re.compile(
    r"(?<!\d)(\d{9})\s+(\d{4}-\d\d-\d\d)\s+(\d{4}-\d\d-\d\d)\s+(\d{4}-\d\d-\d\d)\s+([\d,]+\.\d\d)\s+(\d+\.\d+)"
)
CUT = date(2026, 10, 1)


def quoted(doc, loc):
    pages = Path(doc["text"]).read_text().split("\f")
    return dict(
        document=doc,
        lines=[record(n, i, pages[n - 1].splitlines()[i - 1]) for n, i in loc],
    )


def coupon(face, rate, start, stop):
    return (face * rate * (stop - start).days / 36500).quantize(Decimal(".01"))


def terms(page, issuer):
    if issuer != OWNER or not "".join(page.split()).startswith(
        issuer + "2026年半年度报告"
    ):
        raise ValueError("非目标发行人")
    for i, line in enumerate(page.splitlines(), 1):
        m = ISSUE.search(line)
        if not m:
            continue
        code, issued, start, maturity, amount, rate = m.groups()
        start, end = map(date.fromisoformat, (start, maturity))
        face, rate = number(amount), number(rate)
        short = (end - start).days <= 365
        # 票息按实际天数/365、起息日起算，9/30日终计入；年度券按最近付息周年重置。
        since = start if short else start.replace(year=2026)
        pre = coupon(face, rate, since, min(end, CUT))
        due = face + pre if short and end < CUT else None
        year_payment = (
            face * rate / 100
            if not short and start.year < 2026 and since.month >= 7
            else None
        )
        yield dict(
            record(33, i, line),
            security=code,
            issue=issued,
            face=float(face),
            rate_pct=float(rate),
            start=str(start),
            expiry=str(end),
            accrual_start=str(since),
            days=(min(end, CUT) - since).days,
            calculated_interest=float(pre),
            q3_due=float(due or year_payment) if due or year_payment else None,
            short=short,
            settled=None,
            scope="发行人；非股东或集团其他公司",
            unit="元/%",
            status="到期未见实付" if due else "假定未提前赎回；周年付息不等于已付",
        )


def cp_notice(folder):
    # 扫描件人工双列点读：公告标题、印章、代码、余额、期限与应付额；非付款回执。
    return dict(
        issuer=OWNER,
        security="042680121",
        ann_date="20261211",
        source="https://www.shclearing.com.cn/xxpl/dfzx/cp_572/202612/t20261211_1920787.html",
        pdf_url="https://www.shclearing.com.cn/wcm/shch/pages/client/download/download.jsp?DownName=1.pdf&FileName=P020261211562527716518.pdf",
        pdf=str(folder / "notice.pdf"),
        first_seen_at="2026-12-27T05:57:46.058194+08:00",
        table="p1 基本情况，右列，行4–12；p2划付安排",
        raw=[
            "042680121",
            "70,000万元",
            "2026-03-25",
            "271天",
            "70,000万元",
            "本息兑付",
            "1.56%",
            "2026-12-21",
            "708,107,726.03元",
        ],
        balance=700000000,
        total_due=708107726.03,
        actual=None,
    )


def bond_book(doc, folder):
    notice = cp_notice(folder)
    pages = Path(doc["text"]).read_text().split("\f")
    issues = list(terms(pages[32], notice["issuer"]))
    (cp,) = [r for r in issues if r["security"] == notice["security"]]
    if cp["face"] != notice["balance"] or cp["expiry"] != notice["raw"][7]:
        raise ValueError("非同一债项或余额改变")
    coupon_q3 = cp["calculated_interest"]
    principal = notice["balance"]
    accrued = round(principal + coupon_q3, 2)
    incremental = round(notice["total_due"] - accrued, 2)
    cp["status"] = (
        "中报发行与12/11同券全额余额夹证9/30存续；以中间未注销重发为条件；12/21应付非已付"
    )
    bonds = [r for r in issues if not r["short"]]
    long_interest = round(sum(v["calculated_interest"] for v in bonds), 2)
    return dict(
        issues=issues,
        notice=notice,
        cp=accrued,
        cp_q4=incremental,
        cp_interest=coupon_q3,
        long_face=sum(v["face"] for v in bonds),
        long_accrual=long_interest,
        opening=quoted(
            doc,
            [(119, i) for i in (17, 23, 29, 33)]
            + [(120, i) for i in (12, 13, 14, 28, 32, 36, 40, 44, 48)]
            + [(121, i) for i in (6, 10, 14, 18, 21)],
        ),
        status="中票同面额只支持连续组合假设，年付券假设已按期付息。9月应计在一年内到期内分配，不叠加；SCP两笔无实付回执，不能以到期清零或将两笔都塞入其他流动负债。",
    )


def obligations(x, limits, book=None):
    due, other, long = [
        limits[k]["value"]
        for k in ("一年内到期的非流动负债", "其他流动负债", "长期应付款")
    ]
    fixed = round(x["debt"] - due, 2)
    high = round(x["debt"] + other + long, 2)
    floor = fixed
    if book:
        # 先在其他流动负债内部圈出 CP，本息不能另加在整项上。
        if book["cp"] > other or book["long_accrual"] > due:
            raise ValueError("券息或短融与容器不相容")
        floor = round(floor + book["cp"] + book["long_accrual"], 2)
    return dict(
        fixed=fixed,
        due=due,
        other=other,
        long=long,
        unallocated_current=round(other - (book["cp"] if book else 0), 2),
        unallocated_due=round(due - (book["long_accrual"] if book else 0), 2),
        gross=[floor, high],
        net=[round(k - x["cash"], 2) for k in (floor, high)],
        without_continuity=[round(k - x["cash"], 2) for k in (fixed, high)],
        cash=x["cash"],
        difference=round(x["money"] - x["cash"], 2),
        nonop=x["nonop"],
        outside=x["outside"],
        claims=x["nci"],
        available_for_distribution=None,
        scope="仅列示债务及三个混合科目的分类包络；净额减报表现等，不等于超额现金。未明保证、其他非流动负债及表外项目不在范围内。",
    )


def payoff(book, settled):
    # 未证实付款的两条互斥路径，不含逾期罚息。兑付分支同时消现金和负债。
    due = book["notice"]["total_due"]
    return dict(
        assumed_settled=settled,
        closing_debt=0 if settled else due,
        cash_change=-due if settled else 0,
        opening=book["cp"],
        incremental_interest=book["cp_q4"],
    )


def focus(root, model, code):
    name = code + ".json"
    paths = {
        k: str(model / "conditional" / k / "results" / name)
        for k in ("narrow", "as_listed", "wide")
    }
    inp = model / "conditional/as_listed/inputs" / name
    old = read(inp)
    x = old["facts"]
    h = read(model / "notes" / name)
    wan = code == "600309.SH"
    book = bond_book(h["document"], root / "bank") if wan else None
    limits = obligations(x, old["debt_lines"], book)
    if book and book["long_face"] != old["q3"]["cells"]["bond_payable"]["value"]:
        raise ValueError("存量面值与9月非流动债券不平")
    if wan:
        add = quoted(read(root / "q3/1225545935.json"), [(1, 22), (1, 28), (1, 50)])
        review = "9/2结构存款本金20亿元、收益9,876,252.05元公告确认到账，9/4余额零，不加回9月现金。Q3 p7其他流动负债扣CP外仍待增值税/其他短债拆分。p11偿债和分配付息合计不证明逐券实付。售后租回、专项债、分期股权款、租赁未拆，不照搬6月比例。"
        loc = [(6, 12), (6, 13), (7, 23), (11, 39), (11, 40), (11, 44), (12, 6)]
    else:
        add = quoted(read(root / "q3/1225468251.json"), [(1, 19), (1, 23), (2, 34)])
        review = "8/19每10股5.50元属9月前分派安排，不另扣。Q3 p6预计负债是非流动余额，不等于到期内预计数；租赁尾款只计一次。电科往来、其他流动负债中税费/保证金、其他非流动负债需9月明细，不能按6月比例。"
        loc = [(5, 43), (5, 45), (6, 40), (6, 46), (9, 22), (9, 24), (9, 26), (9, 38)]
    return dict(
        code=code,
        inputs=str(inp),
        original=paths,
        bounds=limits,
        book=book,
        repayment=[payoff(book, k) for k in (False, True)] if book else [],
        supplement=add,
        q3=quoted(old["q3"]["document"], loc),
        h1=h["proof"]["bridges"][0],
        detail=old["debt_lines"],
        review=review,
        remaining="补9月底借款及租赁本息、应付分拆、银行受限清单及非经营资产可变现额；货币资金差额不是受限明细，现等尚须经营留存。",
    )
