"""2026H1 合并三表（pdftotext -layout）。按表头定期别，按同页数列定单边值。"""

import re
from collections import defaultdict
from decimal import Decimal
from statistics import median

BS, PL, CF = "合并资产负债表", "合并利润表", "合并现金流量表"
FIELDS = {
    BS: {
        "货币资金": "money_cap", "交易性金融资产": "trad_asset",
        "应收票据": "notes_receiv", "应收账款": "accounts_receiv",
        "应收款项融资": "receiv_financing", "应收票据及应收账款": "accounts_receiv_bill",
        "预付款项": "prepayment", "存货": "inventories", "合同资产": "contract_assets",
        "长期股权投资": "lt_eqt_invest", "其他权益工具投资": "oth_eq_invest",
        "其他非流动金融资产": "oth_non_cur_fin_assets", "使用权资产": "use_right_assets",
        "短期借款": "st_borr", "应付票据": "notes_payable", "应付账款": "acct_payable",
        "应付票据及应付账款": "accounts_pay", "合同负债": "contract_liab",
        "应付职工薪酬": "payroll_payable", "一年内到期的非流动负债": "non_cur_liab_due_1y",
        "长期借款": "lt_borr", "应付债券": "bond_payable", "租赁负债": "lease_liab",
        "少数股东权益": "minority_int", "实收资本": "capital", "股本": "capital",
        "库存股": "treasury_share", "应付短期债券": "st_bonds_payable",
        "长期待摊费用": "lt_amor_exp",
    },
    PL: {
        "营业收入": "revenue", "营业利润": "operate_profit", "利息费用": "fin_exp_int_exp",
        "利息收入": "fin_exp_int_inc", "其他收益": "oth_income", "投资收益": "invest_income",
        "公允价值变动收益": "fv_value_chg_gain", "资产处置收益": "asset_disp_income",
        "利润总额": "total_profit", "所得税费用": "income_tax", "净利润": "n_income",
        "归属于母公司股东的净利润": "n_income_attr_p",
        "少数股东损益": "minority_gain", "基本每股收益": "basic_eps", "稀释每股收益": "diluted_eps",
    },
    CF: {
        "经营活动产生的现金流量净额": "n_cashflow_act",
        "购建固定资产、无形资产和其他长期资产支付的现金": "c_pay_acq_const_fiolta",
        "期末现金及现金等价物余额": "c_cash_equ_end_period",
    },
}

# 只取一级分类行；应收股利、应付利息、数据资源等「其中」项不得重复入账。
GROUPS = {
    "流动资产合计": "货币资金 结算备付金 拆出资金 交易性金融资产 衍生金融资产 应收票据 应收账款 "
                "应收款项融资 预付款项 应收保费 应收分保账款 应收分保合同准备金 其他应收款 "
                "买入返售金融资产 存货 合同资产 持有待售资产 一年内到期的非流动资产 其他流动资产",
    "非流动资产合计": "发放贷款和垫款 债权投资 其他债权投资 长期应收款 长期股权投资 其他权益工具投资 "
                 "其他非流动金融资产 投资性房地产 固定资产 在建工程 生产性生物资产 油气资产 使用权资产 "
                 "无形资产 开发支出 商誉 长期待摊费用 递延所得税资产 其他非流动资产",
    "流动负债合计": "短期借款 向中央银行借款 拆入资金 交易性金融负债 衍生金融负债 应付票据 应付账款 "
                "预收款项 合同负债 卖出回购金融资产款 吸收存款及同业存放 代理买卖证券款 代理承销证券款 "
                "应付职工薪酬 应交税费 其他应付款 应付手续费及佣金 应付分保账款 持有待售负债 "
                "一年内到期的非流动负债 其他流动负债",
    "非流动负债合计": "保险合同准备金 长期借款 应付债券 租赁负债 长期应付款 长期应付职工薪酬 预计负债 "
                 "递延收益 递延所得税负债 其他非流动负债",
    "所有者权益合计": "归属于母公司所有者权益合计 少数股东权益",
    "净利润": "归属于母公司股东的净利润 少数股东损益",
    "营业利润": "营业总收入 营业总成本 其他收益 投资收益 汇兑收益 净敞口套期收益 公允价值变动收益 "
             "信用减值损失 资产减值损失 资产处置收益",
}
LABELS = {table: set(cols) for table, cols in FIELDS.items()}
for _total, _parts in GROUPS.items():
    LABELS[PL if _total in ("营业利润", "净利润") else BS].update([_total, *_parts.split()])
LABELS[PL].add("财务费用")

TITLE = re.compile(r"(?:[一二三四五六七八九十\d]+[、.．]|[（(][一二三四五六七八九十]+[）)])?((?:合并|母公司|公司)?(?:资产负债|利润|现金流量|所有者权益变动|股东权益变动)表)")
UNIT = re.compile(r"(?<!编制)单位(?:为)?[:：](?:人民币)?([万千亿]?元)")
FACTOR = {"元": 1, "千元": 1000, "万元": 10000, "亿元": 100000000, "元/股": 1}
NUM = r"(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?"
AMOUNT = re.compile(rf"(?<!\S)(?:[（(]{NUM}[）)]|[-−－+]?{NUM}|[—-])(?!\S)")
PREFIX = re.compile(r"^(?:[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)]|\d+[.、])?(?:(?:其中|加|减)[:：])?")


def _number(raw):
    if raw in ("", "—", "-"):
        return None
    return Decimal(raw.translate(str.maketrans("−－（(", "----", ",，）)")))


def _label(line):
    # 附注号可能为「七、43」、单数字或独占一行。行标后括注不属于名称。
    name = re.split(r"\s{2,}|\t|\s+(?=[-−－+（(]?[\d—]|[一二三四五六七八九十]、)", line.strip())[0]
    name = PREFIX.sub("", name.replace(" ", ""))
    name = name.replace("（或股东权益）", "").replace("归属于母公司所有者的净利润", "归属于母公司股东的净利润")
    name = name.replace("投资(损失)/收益", "投资收益").removesuffix("/(损失)")
    return "" if re.match(r"[-−－+\d—]|^[一二三四五六七八九十]+$", name) else re.split(r"[（(]", name)[0]


def _columns(header, table):
    """只接受两个可辨别时段。年初余额与上年同期流量含义不同。"""
    if table == BS:
        current = r"2026年0?6月30日|期末余额|期末数"
        prior = r"2025年12月31日|期初余额|年初余额|期初数"
    else:
        current = r"2026年(?:半年度|上半年|1[-—至]6月)|本期(?:发生额|金额)"
        prior = r"2025年(?:半年度|上半年|1[-—至]6月)|(?:上期|上年同期)(?:发生额|金额)"
    if table != BS and re.search(r"截至2026年截至2025年6月30日止6月30日止附注[一二三四五六七八九十]*6个月期间6个月期间", header):
        return ((0, "截至2026年6月30日止6个月期间", ""),)
    row = header.rsplit("项目", 1)[-1]
    a, b = re.search(current, row), re.search(prior, row)
    target = r"2026年(?:0?6月30日|半年度报告)" if table == BS else r"2026年(?:半年度|上半年|1[-—至]6月|0?6月30日止半年度)"
    if not a or not b or not re.search(target, header):
        return ()
    if table != BS:
        return ((a.start() > b.start(), a[0], ""),)
    opening = b[0] + ("（重述）" if "重述" in row else "")
    return ((a.start() > b.start(), a[0], ""), (b.start() > a.start(), opening, "opening."))


def _rows(lines, table, notes):
    """同页双列的右端位置作为单值行的列锚，不能把只有期初的数前移到期末。"""
    anchors = defaultdict(list)
    tokens = []
    for page, line in lines:
        matches = list(AMOUNT.finditer(line))
        if notes and matches and matches[0][0].isdigit() and len(matches[0][0]) <= 3:
            # 沪市表中的裸附注号常出现在没有金额的行；整数 0 仍为实报值。
            if matches[0][0] != "0" and (len(matches) > 2 or any("." in m[0] for m in matches) or len(matches) == 1):
                matches.pop(0)
        if len(matches) == 2:
            anchors[page].append(tuple(m.end() for m in matches))
        tokens.append((page, line, _label(line), matches))
    ends = {p: tuple(map(median, zip(*pairs))) for p, pairs in anchors.items()}
    finance = False
    for i, (_, _, name, _) in enumerate(tokens):
        if not name:
            continue
        if name == "投资收益" and i and "联营企业" in tokens[i - 1][1]:
            continue
        # 长行常切成「前半标签 / 数值 / 后半标签」，也可能在换页后才出现数值。
        value_page = None
        values = []
        for j in range(i, min(i + 4, len(tokens))):
            page, line, suffix, numbers = tokens[j]
            if j > i:
                if name not in LABELS[table]:
                    name += suffix
                elif suffix and not re.match(r"^[“”\-—号填列）)]+$", suffix):
                    break  # 不得把下一行明细或另一科目的数字借给空列
            if numbers:
                if values:
                    if page != value_page or len(values) != 1 or len(numbers) != 1:
                        break
                    values = sorted(values + numbers, key=lambda m: m.end())
                else:
                    values, value_page = numbers, page
            if name == "一年内到期的非流动资" and values:
                name += "产"  # 横向双栏压缩导致标签末字截断
            if name in ("财务费用", "利息费用"):
                finance = True
            if name == "利息收入" and not finance:
                break
            if name not in LABELS[table]:
                if not any(key.startswith(name) for key in LABELS[table]):
                    break
                continue
            if not values:
                if j + 1 < len(tokens):
                    _, _, s, nums = tokens[j + 1]
                    if not s and nums:
                        continue
                if table == BS:
                    yield name, page, line, ("", "")
                    break
                continue
            if len(values) == 1 and j + 1 < len(tokens) and not tokens[j + 1][2] and tokens[j + 1][3]:
                continue  # 同行两列在 PDF 中纵向错开
            page = value_page
            if len(values) == 1 and page in ends:
                a, b = ends[page]
                x = values[0].end()
                if min(abs(x - a), abs(x - b)) > (b - a) * 0.4:
                    break
                pair = (values[0][0], "") if x < (a + b) / 2 else ("", values[0][0])
            elif len(values) == 2:
                pair = tuple(m[0] for m in values)
            else:
                break
            yield name, page, "\n".join(t[1] for t in tokens[i:j + 1]), pair
            break


def _exclude(table, found):
    """有同列精确分类加总才排除空列，保留原值缺失与实际 0 的区别。"""
    for total, names in GROUPS.items():
        if total not in found or found[total]["value"] is None:
            continue
        if any("alternatives" in found.get(n, {}) for n in names.split()):
            continue
        parts = {name: _number(found[name]["raw"]) for name in names.split()
                 if name in found and found[name]["value"] is not None}
        if total in ("所有者权益合计", "净利润") and names.split()[0] not in parts:
            continue
        if total == "营业利润":
            if not {"营业总收入", "营业总成本"} <= parts.keys():
                continue
            parts["营业总成本"] *= -1
        if not parts or sum(parts.values()) != _number(found[total]["raw"]):
            continue
        proof = f"p{found[total]['page']} {total}={found[total]['raw']}；" + " + ".join(
            f"{name}({v})" for name, v in parts.items())
        for name in names.split():
            if name in FIELDS[table] and name not in parts:
                cell = found.setdefault(name, dict(found[total], value=None, raw="", row=name))
                cell["excluded"] = "同列分类勾平排除，非实报零：" + proof


def _record(items, key, cell, conflicts):
    old = items.get(key)
    if old is None:
        items[key] = cell
    elif old["value"] != cell["value"]:
        conflicts.append(f"{cell['table']} {cell['column']} {cell['row']} 同名异值 p{old['page']}/p{cell['page']}")
        items[key] = dict(old, raw="", value=None, excluded=None, alternatives=old.get("alternatives", [old]) + [cell])


def extract(text):
    cells, conflicts = {}, []
    lines = [(page, line) for page, content in enumerate(text.split("\f"), 1)
             for line in content.splitlines() if line.strip() and not re.fullmatch(r"\s*\d+(?:\s*/\s*\d+)?\s*", line)]
    titles = [(i, m[1]) for i, (_, line) in enumerate(lines)
              if (m := TITLE.fullmatch("".join(line.split())))]
    for idx, (start, table) in enumerate(titles):
        if table not in FIELDS:
            continue
        stop = titles[idx + 1][0] if idx + 1 < len(titles) else len(lines)
        part = lines[start + 1:stop]
        pos = next((i for i, (_, line) in enumerate(part[:10])
                    if re.search(r"项目|^资产附注|^附注[一二三四五六七八九十]+2026年|6个月期间6个月期间", "".join(line.split()))), None)
        if pos is None:
            continue
        header = "".join("".join(line.split()) for _, line in part[:pos + 1])
        if pos and "2026" in part[pos][1] and "2025" not in part[pos][1]:
            # 上年重述列标题上移，按水平位置还原列序。
            previous = part[pos - 1][1]
            if previous.find("2025") > part[pos][1].find("2026") and pos + 1 < len(part) and "重述" in part[pos + 1][1]:
                header += "".join(previous.split()) + "（重述）"
        if not re.search(r"20\d\d年", header):
            # 有些报表只有“期末余额/期初余额”，年份与期间只列于当页页眉。
            for page, line in reversed(lines[:start]):
                if page != lines[start][0]:
                    break
                above = "".join(line.split())
                if re.search(r"2026年(?:半年度报告|0?6月30日止半年度)", above):
                    header = above + header
                    break
        unit = UNIT.search(header)
        if not unit:
            unit = re.search(r"人民币([万千亿]?元)(?=附注|资产附注|项目|截至|注：)", header)
        if not unit and not re.search(r"(?<!编制)单位(?:为)?[:：]", header):
            # 中报统一声明覆盖财务报表及附注，不继承前一张表的本地单位。
            for _, line in reversed(lines[:start]):
                declaration = "".join(line.split())
                if declaration.startswith(("财务报表及附注的单位为", "财务附注中报表的单位为")):
                    unit = UNIT.search(declaration)
                    break
        columns = _columns(header, table)
        if not unit or not columns or re.search(r"币种[:：](?!人民币)", header):
            continue
        data = []
        for page, line in part[pos + 1:]:
            if re.search(r"公司负责人[:：]|法定代表人[:：]|会计机构负责人[:：]|^\s*附注[:：]", line):
                break
            local_unit = UNIT.search("".join(line.split()))
            if local_unit and local_unit[1] != unit[1]:
                conflicts.append(f"{table} p{page} 续表单位从{unit[1]}变为{local_unit[1]}")
                break
            if not re.search(r"半年度报告|项目\s+(?:附注|期末余额|2026)", line):
                data.append((page, line))
        if table == BS and header.count("项目") == 2:  # 左资产、右负债与权益
            cut = next((line.find("流动负债") for _, line in data
                        if "流动资产" in line and "流动负债" in line), None)
            if cut is None:
                continue
            rows = [row for side in (slice(None, cut), slice(cut, None))
                    for row in _rows([(page, line[side]) for page, line in data], table, "附注" in header)]
        else:
            rows = list(_rows(data, table, "附注" in header))
        for column, description, prefix in columns:
            found = {}
            for name, page, evidence, pair in rows:
                raw = pair[column]
                source_unit = "元/股" if "每股" in name else unit[1]
                value = _number(raw)
                amount = float(value * FACTOR[source_unit]) if value is not None else None
                item = dict(value=amount, raw=raw, unit=source_unit, page=page, table=table, row=name,
                            column=description, evidence=evidence, excluded=None)
                _record(found, name, item, conflicts)
            _exclude(table, found)
            for name, cell in found.items():
                if name in FIELDS[table]:
                    key = prefix + FIELDS[table][name]
                    _record(cells, key, cell, conflicts)
    return dict(cells=cells, conflicts=conflicts)
