"""V2.11 合并中报：按物理页和文本行读双栏；不从空格推定金额。"""

from decimal import Decimal
import re

# 本批人工阅读索引，额外证据和未闭合原因。主表列、同列排除算式在原 cells。
READING = {
    "000030.SZ": (
        "24:66-67 89:12 120:33-38 121:40-49 122:6-13",
        "两期其他货币与差额一致；长期购买资产款未给本息，流动预计项未单列性质。",
    ),
    "001339.SZ": (
        "95:10-20 118:17-31 122:14-18 123:20-23 123:37-45 135:42-45",
        "到期预计负债单列剔出计息债，不按长期质量保证推定其明细，亦不作供应商应付。期初受限按p118跨行，非p135上期。",
    ),
    "600519.SH": (
        "27:10-15 53:17-32 69:41-44 71:16-18 82:12-41",
        "现等含财务公司存放同业、期初逆回购；法准不解释全部差额，存放同业非全额可动用，吸存非股东现金。须按金融子公司分拆存贷、应计息、监管留存及抵销。",
    ),
    "002468.SZ": (
        "68:41-42 97:42-44 111:31-42 114:22-26 116:13-19 124:5-13 125:4-10",
        "冻结两期可勾稽；长期应付款列筹资滚动，含一年内，未见合同计息与购买款性质拆分，保留全列融资条件。",
    ),
    "000688.SZ": (
        "151:43-51 153:52-61 154:4-10 169:40-48 186:18 186:42",
        "长期混有固定资产分期、售后回租、股东借款；到期未逐项配对，应计利息另列。",
    ),
    "000737.SZ": (
        "86:24-30 103:16-20 113:11-17",
        "期末保证金、复垦专户及其他勾平；期初现等差额另查存单，预计项和权益口径待核。",
    ),
    "000810.SZ": (
        "53:17-22 106:37-44 136:37-45 136:54-56 137:49-52 138:3-5 151:36-37 151:54-60",
        "质量保证不计息，不重列应付；保留负少数权益。财务公司应收息已在未到期利息中，不能二扣。",
    ),
    "000852.SZ": (
        "54:17-19 132:32-36 133:60-62 134:4-7 134:24-27 135:11-18 147:42-44",
        "另列融资租赁按总额减流动；现等与货币相等。到期预计项性质不明，非供应商款，保留剔出计息债条件。",
    ),
    "002531.SZ": (
        "43:16-19 90:38-45 115:9-18 118:17-21 118:51-54 119:16-20 128:13-19",
        "长期应付售后回租只加非流动净额；租赁另拆；冻结、复垦和ETC合计，期初按受限表拼栏。",
    ),
    "002999.SZ": (
        "40:17-19 138:26-29 139:7-11 139:23-62 152:21-33",
        "政府专项债本金列长期应付，流动是其应计息，只列一次；信用证和票据保证金非现等。",
    ),
    "300660.SZ": (
        "95:37-43 132:10-14 147:9-12 147:33-39",
        "期末定存本息加保证金比货币减现等多一分；上期金额不是年初。保留冲突。",
    ),
    "600630.SH": (
        "69:35-41 103:20-24 104:42-46 105:4-10 115:43-47",
        "专项拨款由关联财务公司委贷、拟转股；到期项可配对，当前利息和未来稀释未拆，暂留委贷全列条件。",
    ),
    "601798.SH": (
        "43:36-40 93:22-36 121:12-14 126:34-44 128:15-16 142:46-53 143:4-8",
        "跨页六项受限；到期合计与长期借款两期相同，租赁附注不适用且非流动合计已排除，不是空值报零。",
    ),
    "688183.SH": (
        "69:13-17 71:18-25 150:13-16 151:22-26 165:7-20 168:31-52 169:4-24",
        "合并归母与合计精确到分，三子公司100%，未列处置或其他变动；少数按差额推导。信用证仅期末，其他0.21仅期初。",
    ),
    "688472.SH": (
        "117:56-57 150:34-40 190:24-28 207:24-43",
        "期初可勾平；期末货币减现等较受限合计多一分。保留差异。",
    ),
    "688580.SH": (
        "111:12-16 113:21-27 155:48-53 182:35-37 183:48-51 194:11-24 198:18-61 199:4-50",
        "五家子公司100%，归母合计同精度取差；银行存款和其他资金均在现等，单列应收息未进现等，非受限实付。",
    ),
    "688818.SH": (
        "108:37-43 138:34-41 142:36-40 158:10-28",
        "期末受限总数勾平；期初另含应收息1,629.46；定存、保证金、冻结未分别披露，财务公司款不能叠加，保留缺项。",
    ),
}
# 投资性房地产累计折摊行；只取本期计提，不取含转入/其他的增加合计。
PROPERTY = {
    "000028.SZ": (108, 11),
    "000682.SZ": (108, 47),
    "000548.SZ": (77, 50),
    "002949.SZ": (98, 34),
    "600420.SH": (88, 28),
    "600866.SH": (113, 27),
    "600967.SH": (84, 22),
    "603116.SH": (101, 38),
    "603223.SH": (139, 29),
    "603607.SH": (109, 20),
    "603678.SH": (124, 35),
    "603861.SH": (140, 41),
    "605337.SH": (129, 38),
    "688330.SH": (137, 48),
}


def locations(spec):
    for pair in spec.split():
        p, span = pair.split(":")
        ends = span.split("-")
        for k in range(int(ends[0]), int(ends[-1]) + 1):
            yield int(p), k


def numbers(line):
    return [
        Decimal(v.replace(",", ""))
        for v in re.findall(r"[-+]?\d[\d,]*\.\d{2}(?!\d)", line)
    ]


def amount(cell):
    if cell["value"] is not None:
        return Decimal(str(cell["value"]))
    if cell["excluded"]:
        return Decimal(0)  # 有同栏等式的排除项，仅作加法单位元
    raise ValueError("空栏无排除依据")


def equity_difference(parent, total, scope):
    if (
        scope != "合并"
        or len(parent) != 2
        or len(total) != 2
        or any(q.as_tuple().exponent != -2 for q in parent + total)
    ):
        raise ValueError("缺合并两期同精度依据")
    return [a - b for a, b in zip(total, parent, strict=True)]


def two_period(job):
    code = job["code"]
    raw = job["lines"]
    cells = job["cells"]

    def col(loc, i):
        return numbers(raw[loc])[i]

    derived = None
    if code in ("688183.SH", "688580.SH"):
        p, t = ("71:19", "71:23") if code == "688183.SH" else ("113:22", "113:26")
        derived = equity_difference(numbers(raw[p]), numbers(raw[t]), job["scope"])
    rows = {}
    for i, pre in enumerate(("", "opening.")):

        def v(k):
            return amount(cells[pre + k])

        def at(loc):
            return col(loc, i)

        def sum_at(*loc):
            return sum(at(k) for k in loc)

        money = v("money_cap")
        cash = (
            at({"688472.SH": "207:24", "002468.SZ": "125:5"}[code])
            if code in ("002468.SZ", "688472.SH")
            else v("note_cash")
        )
        due = v("non_cur_liab_due_1y")
        parts = {
            k: v(k)
            for k in (
                "current_lt",
                "current_interest",
                "current_lease",
                "current_other",
                "current_bond",
                "current_provision",
            )
            if pre + k in cells and cells[pre + k]["value"] is not None
        }
        extras = {}
        delta = money - cash
        reasons = []
        excluded = None
        finance = Decimal(0)
        if code == "000810.SZ":
            parts["warranty"] = at("136:43")
            excluded = sum_at("151:58", "151:59")
        elif code == "002531.SZ":
            excluded = (
                sum(numbers(raw["90:43"]))
                if not i
                else Decimal(
                    "".join(
                        [raw["115:13"].split()[-1], raw["115:15"].split()[-1]]
                    ).replace(",", "")
                )
            )
            finance = at("119:17") - at("119:18")
            if (
                finance != at("43:18")
                or at("119:18") != parts["current_other"]
                or at("118:52") != v("lease_liab") + parts["current_lease"]
            ):
                reasons.append("售后回租或租赁跨期不平")
        elif code == "002999.SZ":
            excluded = sum_at("152:31", "152:32")
            finance = at("139:62")
            if (
                at("139:60") != parts["current_other"]
                or at("139:60") + at("139:61") != 0
                or finance != at("40:18")
            ):
                reasons.append("专项债应计息不平")
        elif code == "001339.SZ":
            excluded = (
                at("135:44")
                if not i
                else Decimal(
                    (raw["118:24"].split()[1] + raw["118:26"].split()[1]).replace(
                        ",", ""
                    )
                )
            )
        elif code == "601798.SH":
            excluded = sum_at("142:51", "142:53", "143:4", "143:5", "143:6", "143:7")
            if "√不适用" not in raw["128:16"] or v("lease_liab") != 0:
                reasons.append("未能排除非流动租赁")
        elif code == "688183.SH":
            excluded = at("165:18") + col("165:19" if i else "165:17", 0)
        elif code == "688580.SH":
            excluded = at("155:53") - sum_at("155:50", "155:51")
            if sum_at("194:15", "194:16") != cash or (
                not i and excluded != at("155:52")
            ):
                reasons.append("应收息与现金未拆平")
        elif code == "600519.SH":
            cash_sum = sum_at("82:14", "82:16", "82:19", "82:22", "82:24") + (
                col("82:28", 0) if i else 0
            )
            extras = dict(
                cash_components=cash_sum,
                cash_residual=cash - cash_sum,
                interbank=at("82:24"),
                unavailable_interbank=at("53:29") - at("82:24"),
                customer_liability=at("27:13"),
                reserve=at("82:40"),
                money_residual=money
                - at("82:40")
                - sum_at("82:14", "82:16", "82:19", "82:22"),
            )
        elif code == "000030.SZ":
            excluded = at("89:12")
        elif code == "000737.SZ":
            excluded = sum_at("86:27", "86:28", "86:29")
        elif code == "300660.SZ" and not i:
            excluded = sum_at("147:35", "147:36", "147:37", "147:38")
        elif code == "688472.SH":
            excluded = at("150:40")
        elif code == "688818.SH":
            excluded = col("138:37", 2 * i) + (col("108:39", 0) if i else 0)
        elif code == "000688.SZ":
            parts["interest"] = at("151:49")
            if not i:
                excluded = sum_at("169:42", "169:44", "169:46")
        elif code == "600630.SH":
            excluded = at("69:41")
            finance = at("104:44") - at("104:45")
        elif code == "002468.SZ":
            excluded = col("111:41" if i else "111:32", 0)
            finance = at("116:16") - at("116:17")
        elif code == "000852.SZ":
            finance = at("134:25") + at("134:26")
            extras["same_balance"] = money == cash
            if money == cash:
                excluded = delta
        if code not in (
            "000810.SZ",
            "002531.SZ",
            "002999.SZ",
            "001339.SZ",
            "601798.SH",
            "688183.SH",
            "688580.SH",
        ):
            reasons.append(READING[code][1])
        if code != "600519.SH" and delta != excluded:
            reasons.append("现金差额未闭合")
        if not i and cash != v("c_cash_equ_end_period"):
            reasons.append("与现金流量表不符")
        if sum(parts.values()) != due or v("current_total") != due:
            reasons.append("到期合计差异")
        if code != "601798.SH" and v("lease_total") != v("lease_liab"):
            reasons.append("租赁负债不符")
        if code in ("688183.SH", "688580.SH") and at(
            "151:24" if code == "688183.SH" else "183:49"
        ) != parts["current_lease"] + v("lease_liab"):
            reasons.append("租赁流动拆分不符")
        claims = {k: v(k) for k in job["debt"]}
        provision = sum(
            parts[k] for k in ("warranty", "current_provision") if k in parts
        )
        debt = sum(claims.values()) - provision + finance
        nci = derived[i] if derived is not None else v("minority_int")
        nonop = sum(v(k) for k in job["nonop"])
        row = dict(
            money=money,
            cash=cash,
            difference=delta,
            identified=excluded,
            residual=None if excluded is None else delta - excluded,
            claims=claims,
            current_breakdown=parts,
            provision_out=provision,
            extra_long=finance,
            nci=nci,
            nci_derived=derived is not None,
            nonop=nonop,
            details=extras,
            reasons=reasons,
        )
        if not reasons or code in ("002468.SZ", "000852.SZ", "600630.SH"):
            row["book" if not reasons else "conditional"] = dict(
                debt=debt, net_debt=debt - cash, adjustment=cash + nonop - debt - nci
            )
        rows["20251231" if i else "20260630"] = row
    return rows


def calculate(job, flow, perpetuity):
    import json

    code = job["code"]
    z = dict(code=code)
    if code in READING:
        rows = two_period(job)
        z.update(
            periods=json.loads(json.dumps(rows, default=str)),
            closed=all("book" in r for r in rows.values()),
        )
    if code in PROPERTY:
        amounts = numbers(job["charge"])
        gap = amount(job["cells"]["depr_fa_coga_dpba"]) - amount(
            job["cells"]["fa_accrued"]
        )
        # 单取房屋时不把土地摊销补进固定折旧，也不推定土地已入无形。
        match = (
            "房屋"
            if amounts[0] == gap and amounts[-1] != gap
            else "合计"
            if amounts[-1] == gap
            else None
        )
        z.update(
            property_charge=dict(
                column=match,
                difference=str(gap),
                row=[str(v) for v in amounts],
                unallocated=str(gap - amounts[-1]),
            )
        )
    if "target" in job:
        z["matches"] = [
            dict(page=n, line=line_no, evidence=s)
            for n, page in job["target"].items()
            for line_no, s in enumerate(page.splitlines(), 1)
            if re.search(job["pattern"], "".join(s.split()))
        ]
    return z
