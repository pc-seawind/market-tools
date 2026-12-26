"""逐份中报登记；不跨期拼表、不把原公司的情景参数映射给新公司。"""

from .value_growth import PDF
from .value_intrinsic import history
from .value_intrinsic_data import B, CN, DATA, LABELS, SEEN, T

H = "600276.SH"
L = "000568.SZ"
PERIOD = "20260630"

# 列序沿用 V2.3。None 只出现在明确标注的不适用/勾稽排除位置。
# 资产、债务使用同一中报时点，禁止引用 DATA 中的九月桥。
CASES = {
    T: dict(
        file="2026-08-29/1225531148",
        seen=PDF[T]["1225531148.pdf"][1],
        pages="21,58–59,65–67,70–71,74,113,132,138,144–145,148–149,151,163,167–168",
        assets=[125283507.48, 115002913.98, None, None, None],
        claims=[90203851.17, 333697393.21, None, 90358175.06, 41391003.35, 53021723.25],
        na={"h1": [6], "assets": [2, 3, 4], "claims": [2]},
        excluded_cash={"ETC保证金": 250, "定存": 7330122.21, "在途": 2950221.29},
        current_lease=9633668.68,
        rou=dict(additions=25512937.81, new=20447427.00, change=5065510.81, accrued=4638133.85),
        capital=dict(shares=181090000, opening_shares=129350000, transfer=51740000,
                     basic_eps=0.28, diluted_eps=0.28),
        paid=("2025年年度", "20251231", "20260529", 0.164, 21213400.00, "pp21,58–59,151"),
        basis="处置收益、长投、其他权益、债券不适用；交易金融仅期初有，期末流动资产勾平。"
              "使用权摊销取p167，较p138多0.01元；租入加变更。转增0.4股非融资稀释。",
    ),
    B: dict(
        file="2026-08-20/1225482824",
        seen="2026-12-26T17:35:08+08:00",  # value-6c35/1225482824.seen
        pages="34–36,40–41,44,80,83–84,99,103,105–106,109–110,125–126",
        assets=[2281333028.46, 2274684678.74, 500068866.45, 99066713.12, 13689134.12],
        claims=[None, None, None, 41516812.22, 78502367.10, 1789623516.80],
        na={"da": [3], "opening": [1, 2, 3, 8], "june": [1, 2, 3, 8], "claims": [0, 1, 2]},
        excluded_cash={"应计利息": 4111508.34, "诉讼保证金": 2013909.20, "其他保证金": 522932.18},
        current_lease=41516812.22,
        rou=dict(additions=33560384.27, new=33560384.27, accrued=24172013.55),
        capital=dict(shares=483971198, opening_shares=483971198, basic_eps=1.64, diluted_eps=1.64),
        basis="附注明示两期应收票据、应收融资、合同资产、应付票据、长期待摊、短长借及债券不适用。"
              "一年到期均为租赁；少数权益按账面，不用集团现金推断母公司可分配额。",
    ),
    H: dict(
        file="2026-08-20/1225483600",
        seen="2026-12-26T20:52:23.597303639+08:00",
        pages="61,75–81,118,129,133,137,140–143,145,147,152–154",
        h1=[5087742489.21, 2998900.37, 701326009.94, 141209898.57, -63147682.14,
            843222978.34, 40624532.98, 4952417467.84, 487135047.96, 1577505322.86],
        da=[396210578.75, 15478417.37, 91168178.35, 32655550.32, 9600140.34],
        opening=[5146562124.00, 132124343.32, 630721780.54, None, 1056558368.54,
                 2878412496.88, 2270458529.86, 275632014.86, None, 1912553216.24, 6544072.74],
        june=[4920299209.76, 53360805.09, 1272661810.81, None, 1149850704.56,
              2993971049.37, 2028922752.42, 288089499.79, None, 949214435.81, 4185125.14],
        assets=[38734324278.37, 38031524933.81, 107459162.28, 800558074.60, None],
        claims=[None, None, None, 29754360.83, 38229341.06, 523310211.35],
        na={"opening": [3, 8], "june": [3, 8], "assets": [4], "claims": [0, 1, 2]},
        excluded_cash={"应收定存利息": 690108466.37, "保证金": 12690878.19},
        current_lease=29754360.83,
        rou=dict(additions=9600140.34, accrued=15478417.37),
        capital=dict(shares=6637199874, opening_shares=6637199874, a=6379002274, h=258197600,
                     dividend_base=6630303424, excluded_buyback=6896450, dividend_per_share=0.20,
                     basic_eps=0.68, diluted_eps=0.68),
        noncash_purchase=702703617.97,
        outside_bridge={"其他非流动金融资产": 2315392757.27},
        basis="合同资产、应付票据、其他权益、短长借及债券不适用。仅流动合同负债入周转。"
              "p153票据背书购置固定资产不在现金购建中；其他非流动金融资产另列，不计三项非经营资产。"
              "分红基数剔除回购专户，p61、145证实已实施但未列支付日。",
    ),
    L: dict(
        file="2026-08-26/1225501255",
        seen="2026-12-26T20:52:25.970238421+08:00",
        pages="28,30,36–38,41–42,45,56,76,78,92,96–98,100–102,110–112,130",
        h1=[5707377807.26, 62669133.88, 286465379.74, 25189572.47, 85943645.48,
            30598408.97, 337510.87, 5720831188.21, 1343880854.63, 713743846.14],
        da=[334333147.85, 4219324.52, 51861909.18, 156191.66, -958902.90 - (-958902.90)],
        opening=[6075570.66, None, 1466494973.96, None, 145596475.65, 15396031707.35,
                 1413421175.80, 742420293.37, None, 3367443727.83, 481722380.36],
        june=[22775760.83, None, 1259916564.02, None, 209001469.33, 15680512860.04,
              1280907734.39, 795177612.46, None, 2437295608.51, 393837011.30],
        assets=[26130007572.66, 25688909342.18, 1813215967.55, 2988392869.59, 383686395.18],
        claims=[3001758333.34, 1831359966.73, None, 1518137222.49, 14358113.80, 150056579.80],
        na={"opening": [1, 3, 8], "june": [1, 3, 8], "claims": [2]},
        excluded_cash={"定存利息": 429822094.48, "共管": 10006699.34, "电商保证金": 1059436.66,
                       "旅游保证金": 200000.00, "冻结": 10000.00},
        current_lease=7689071.11,
        rou=dict(additions=-958902.90, fx=-958902.90, accrued=4219324.52),
        capital=dict(shares=1471901463, opening_shares=1471941963, cancelled=40500,
                     declared_per_share=4.4171215, declared_payable=6501567650.57,
                     basic_eps=2.95, diluted_eps=2.95),
        paid=("2025年中期", None, "20260130", 1.358, 1998897185.75, "p28"),
        basis="应收票据、合同资产明示无；应付票据、债券经负债分类勾平排除。"
              "p92使用权原值增加−958,902.90元全为汇兑，新租0；折旧取计提，不取含汇兑的净变动。"
              "p30回购注销40,500股。p130宣告股利6,501,567,650.57元不作半年内已付，不计入利息债。",
    ),
}

COLUMNS = {
    **{key: LABELS[key] for key in ("h1", "da", "opening", "june")},
    "assets": "六月末：货币/现金等价物口径/交易金融/长期股权/其他权益工具",
    "claims": "六月末：短借/长借/债券/一年内到期/非流动租赁/少数权益",
}


def notes_for(code):
    if code not in CASES:
        return []
    case = CASES[code]
    raw = {key: list(case[key] if key in case else DATA[code][key]) for key in COLUMNS}
    # 仅人工逐项确认为不适用或合计已勾平的列不参加加减；原表不标为实报 0。
    calc = {key: row.copy() for key, row in raw.items()}
    for key, indices in case["na"].items():
        for i in indices:
            raw[key][i] = None
            calc[key][i] = 0
    h = dict(history(calc, "h1"), period=PERIOD)
    basis = case["basis"]
    if "noncash_purchase" in case:
        bills = case["noncash_purchase"]
        h.update(noncash_purchase=bills, fcff_after_bills=h["fcff"] - bills)
        basis += f"另扣背书购建{bills:,.2f}元后为{h['fcff_after_bills']:,.2f}元。"
    money, cash, *assets = calc["assets"]
    *claims, nci = calc["claims"]
    debt = sum(claims)
    bridge = dict(period=PERIOD, debt=debt, current_lease_included=case["current_lease"],
                  money=money, cash=cash, excluded_cash=case["excluded_cash"],
                  net_debt=debt - cash, excess_cash=None, excess_cash_bounds=[0, cash],
                  nci=nci, nonop=sum(assets), shares=case["capital"]["shares"])
    if "outside_bridge" in case:
        bridge["outside_bridge"] = case["outside_bridge"]
    day, doc = case["file"].split("/")
    source = f"{CN}{day}/{doc}.PDF pp{case['pages']}"
    note = dict(code=code, period=PERIOD, opening_period="20251231", scope="合并",
                flow_basis="年初累计", currency="CNY", unit="元", share_unit="股",
                first_seen_at=case["seen"], ann_date=day.replace("-", ""), source=source,
                columns=COLUMNS, raw=raw, excluded_indices=case["na"], basis=basis,
                history=h, bridge=bridge, capital=case["capital"], rou=case["rou"])
    if "paid" in case:
        label, end, pay, dps, total, page = case["paid"]
        note["paid_dividends"] = [
            dict(ann_date=note["ann_date"], distribution_period=label, end_date=end,
                 pay_date=pay, cash_div_tax=dps, amount=total,
                 source=f"{CN}{day}/{doc}.PDF {page}", first_seen_at=case["seen"])
        ]
    same = dict(ann_date=note["ann_date"], first_seen_at=case["seen"], source=source)
    if code == T:
        note["capital_events"] = [
            dict(**same, kind="transfer", date="20260529", shares=51740000, ratio=0.4),
            dict(kind="planned_cancellation", ann_date="20261205", first_seen_at=SEEN["1225709627"],
                 source=CN + "2026-12-05/1225709627.PDF p1", approved="20261204",
                 shares=101700, expected_total=180988300),
        ]
    elif code == B:
        # 约定派发日，不因已过日历日期转为确认实付。
        note["capital_events"] = [
            dict(kind="dividend_schedule", ann_date=ann.replace("-", ""),
                 first_seen_at=f"2026-12-26T17:35:{sec}+08:00", source=f"{CN}{ann}/{pdf}.PDF p1",
                 distribution_period=label, scheduled_pay_date=pay, cash_div_tax=dps)
            for ann, pdf, sec, label, pay, dps in (
                ("2026-06-11", "1225362502", "08", "2025年年度", "20260618", 1.20),
                ("2026-12-11", "1225718384", "09", "2026年中期", "20261218", 1.30),
            )
        ]
    elif code == H:
        # p61 是截至回购届满日的累计数，不能从6月末登记股本扣除。
        note["capital_events"] = [
            dict(**same, kind="repurchase", date="20260819", shares_wan=1659.10, amount_wan=100391.94)
        ]
    elif code == L:
        note["capital_events"] = [dict(**same, kind="cancelled", date="20260603", shares=40500)]
    return [note]
