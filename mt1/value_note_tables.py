"""合并项目注释，输入 pdftotext -layout 原文。表头定列，保留页序和原值。"""

import re
from decimal import Decimal
from typing import NamedTuple
from unicodedata import east_asian_width

SCALE = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000, "亿元": 100000000}
NUMBER = r"(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?"
# 仅匹配独立表格单元；不把 (1) 计提、1.期初余额等行号当数字。
AMOUNT = re.compile(rf"(?<!\S)(?:[－−+-]?{NUMBER}|\({NUMBER}\)|（{NUMBER}）)(?=\s|$)(?!\s*年)")
SECTION = re.compile(r"^[（(]?[一二三四五六七八九十]+[、.）)]")
TITLE = r"^(?:\d+[、.．]|[（(]\d+[）)])?"


class Row(NamedTuple):
    page: int
    line: int
    text: str
    label: str


def _rows(text):
    active = False
    for page, content in enumerate(text.split("\f"), 1):
        for line, original in enumerate(content.splitlines(), 1):
            s = "".join(original.split())
            if not s or re.fullmatch(r"\d+(?:/\d+)?", s) or s.endswith(("半年度报告", "半年度报告全文")):
                continue
            heading = SECTION.sub("", s)
            if s.startswith("财务报表及附注的单位为"):
                yield Row(page, line, original, s)
            if heading in ("合并财务报表项目注释", "合并财务报表项目附注", "合并财务报表主要项目注释"):
                active = True
            elif active:
                if heading.startswith(("母公司财务报表", "母公司主要财务报表", "合并范围的变更", "研发支出附注")):
                    return
                yield Row(page, line, original, s)


def _width(text):
    return sum(2 if east_asian_width(c) in "FW" else 1 for c in text)


def _value(raw, unit):
    n = raw.replace(",", "").replace("，", "").replace("－", "-").replace("−", "-")
    if n.startswith(("(", "（")):
        n = "-" + n[1:-1]
    return float(Decimal(n) * SCALE[unit])


def _cell(table, row, label, col, raw, unit, excluded=None):
    return dict(table=table, page=row.page, line=row.line, row=label, column=col, unit=unit,
                raw=raw, value=_value(raw, unit) if raw else None, excluded=excluded, evidence=row.text)


def _total(parts):
    return sum(Decimal(str(p["value"])) for p in parts)


def _combined(parts, label):
    return dict(parts[0], row=label, raw=" + ".join(p["raw"] for p in parts),
                value=float(_total(parts)), evidence="\n".join(p["evidence"] for p in parts),
                components=parts)


class Table:
    def __init__(self, name, head, unit, rows):
        self.name, self.head, self.unit, self.rows = name, head, unit, rows

    def pair(self, row, label):
        """只出现一个数字时按表头位置归列，不能把比较期搬作本期。"""
        cols = list(re.finditer(r"(?:期末|期初|本期|上期|上年同期|年初)(?:余额|金额|发生额)?|"
                                r"202[56]\s*年\s*(?:6\s*月\s*30|12\s*月\s*31)\s*日", self.head.text))
        values = list(AMOUNT.finditer(row.text))
        if len(cols) != 2 or not 1 <= len(values) <= 2:
            return {}
        if len(values) == 1:
            mid = (_width(self.head.text[:cols[0].end()]) + _width(self.head.text[:cols[1].start()])) / 2
            x = (_width(row.text[:values[0].start()]) + _width(row.text[:values[0].end()])) / 2
            cols = [cols[int(x > mid)]]
        return {
            ("opening." if col.group().startswith(("期初", "年初", "上期", "上年同期", "2025")) else ""):
            _cell(self.name, row, label, col.group(), num.group(), self.unit)
            for col, num in zip(cols, values, strict=True)
        }


def _table(rows, name, header, end):
    title = re.compile(TITLE + name + r"[:：]?$")
    unit_re = r"单位(?:为[:：]?|[:：])(?:人民币)?(百万元|千元|万元|亿元|元)"
    default = re.search(r"(?:如无特殊说明，金额|财务报表及附注的)" + unit_re, "".join(r.label for r in rows[:5]))
    for i, row in enumerate(rows):
        if not title.fullmatch(row.label):
            continue
        unit = default[1] if default else None
        for j in range(i+1, min(len(rows), i+10)):
            s = rows[j].label
            if re.match(r"^\d+、|^□适用[√☑]", s) or re.search("币种[：:](?!人民币)", s):
                break
            m = re.search(unit_re, s)
            if m:
                unit = m[1]
            elif "单位：" in s:
                break
            if unit and re.search(header, s):
                data = []
                for item in rows[j+1:]:
                    if re.match(r"^\d+、(?!将净利润|不涉及现金收支|期初|期末|本期)|^其他说明[:：]|^单位[:：]", item.label):
                        break
                    data.append(item)
                    if re.match(end, item.label):
                        break
                return Table(re.sub(TITLE, "", row.label), rows[j], unit, data)


def _label(row):
    # 编号与“金额”列分离；数字独占一行时由调用方联系上一行标题。
    if AMOUNT.match(row.text.lstrip()) and not re.match(r"^[（(]\d+[）)]\s*[\u4e00-\u9fff]", row.text.lstrip()):
        return ""
    s = re.sub(TITLE, "", row.text.lstrip())
    return "".join(AMOUNT.split(s)[0].split())


CF_HEADER = "本期.*(?:上期|上年同期)|截至2026年6月30日截至2025年6月30日"


def _supplement(rows, cells):
    table = _table(rows, "现金流量表补充资料", CF_HEADER, "经营活动产生的现金流量净额")
    if not table:
        return
    names = {
        "固定资产折旧": "depr_fa_coga_dpba",
        "使用权资产折旧": "use_right_asset_dep",
        "使用权资产摊销": "use_right_asset_dep",
        "无形资产摊销": "amort_intang_assets",
        "长期待摊费用摊销": "lt_amort_deferred_exp",
        "经营活动产生的现金流量净额": "supplement_cfo",
    }
    for j, row in enumerate(table.rows):
        label = _label(row).removeprefix("加：")
        key = next((k for name, k in names.items() if label.startswith(name)), None)
        if not key:
            continue
        source = row
        if not AMOUNT.search(row.text) and j + 1 < len(table.rows):
            nxt = table.rows[j+1]
            if AMOUNT.match(nxt.text.lstrip()):
                source = nxt
        value = table.pair(source, label).get("")
        # 有些公司把固定资产、投资性房地产及使用权资产折旧合列，不拆成两个数字。
        if key == "depr_fa_coga_dpba" and re.search("[、及和]使用权资产", "".join(r.label for r in table.rows[j:j+3])):
            key = "combined_depreciation"
        if value:
            if source is not row:
                value.update(evidence=row.text + "\n" + source.text, label_page=row.page)
            cells[key] = value
        else:
            cells[key] = _cell(table.name, row, label, "本期", "", table.unit)
    for i, row in enumerate(rows[:-1]):
        if re.match(r"^□适用[√☑]不适用$", rows[i+1].label):
            if re.fullmatch(TITLE+"长期待摊费用", row.label):
                keys = ["lt_amort_deferred_exp"]
            elif re.fullmatch(TITLE+"使用权资产情况", row.label):
                keys = ["use_right_asset_dep", "rou_net"]
            elif re.fullmatch(TITLE+"一年内到期的非流动负债", row.label):
                keys = ["current_lease", "current_total"]
            elif re.fullmatch(TITLE+"不属于现金及现金等价物的货币资金", row.label):
                keys = ["excluded_total"]
            else:
                continue
            for key in keys:
                if cells.get(key, {}).get("value") is None:
                    col = "期末" if key in ("current_lease", "current_total", "excluded_total") else "本期"
                    cells[key] = _cell(row.label, rows[i+1], row.label, col, "", table.unit,
                                       "合并项目注释明示不适用")


def _assets(rows, cells, conflicts, rou):
    name = "使用权资产" if rou else "固定资产"
    table = _table(rows, name + "(?:情况)?", "(?:项目|房屋及建筑物).*合计", "三、减值准备|(?:四、)?账面价值")
    if not table:
        return
    phase = None
    groups = {}
    for i, row in enumerate(table.rows):
        label = _label(row)
        if label.startswith(("二、累计折", "累计折旧")):
            phase = "depr"
            continue
        if label.startswith("三、"):
            break
        data, detail = re.subn(r"^\s*[（(]\s*\d+\s*[）)]", "", row.text)
        if rou and phase != "depr" and not detail and label.startswith("本期减少"):
            phase = "decrease"
        if not AMOUNT.search(data):
            continue
        if not label and i:
            label = _label(table.rows[i-1])
        nums = list(AMOUNT.finditer(data))
        # 合计必须是最右列。数字被折断、合计列空置时不取最后一类资产。
        if nums[-1].end() < len(data.rstrip()):
            continue
        values = [Decimal(str(_value(x.group(), table.unit))) for x in nums]
        if len(nums) == 1 and table.head.label != "项目合计":
            continue
        if len(nums) > 1 and sum(values[:-1]) != values[-1]:
            continue
        item = _cell(table.name, row, label, "合计", nums[-1].group(), table.unit)
        if phase == "depr":
            if "计提" in label:
                cells["rou_accrued" if rou else "fa_accrued"] = item
                break
        elif rou:
            if label == "本期新增":
                cells["rou_additions"] = item
                groups.setdefault("rou_new", []).append(item)
            elif not detail and label.startswith("本期增加"):
                cells["rou_additions"] = item
                phase = "increase"
            elif not detail and label.startswith("本期减少"):
                cells["rou_reductions"] = item
                phase = "decrease"
            elif label.startswith(("期末余额", "期初余额")):
                phase = None
            elif (phase is None or re.match(r"^\d+[.．]", row.label)) and re.match("汇率|汇兑|外币", label):
                cells["rou_fx_separate"] = item
            elif phase in ("increase", "decrease"):
                if re.search("汇率|汇兑|外币|折算差异", label):
                    key = "rou_fx" if phase == "increase" else "rou_fx_reduction"
                elif "变更" in label and "终止" in label:
                    key = "rou_change_and_termination"
                elif re.search("变更|重估调整", label):
                    key = "rou_change" if phase == "increase" else "rou_change_reduction"
                elif phase == "increase" and "企业合并" in label:
                    key = "rou_merger"
                elif phase == "increase" and re.search("租入|新增|租赁增加|购置|^(?:本期)?增加$|租赁$", label):
                    key = "rou_new"
                elif phase == "decrease" and re.search("处置|终止|到期|停租", label):
                    key = "rou_termination"
                else:
                    continue
                groups.setdefault(key, []).append(item)
    if not rou or "rou_additions" not in cells:
        return
    for key, parts in groups.items():
        cells[key] = parts[0] if len(parts) == 1 else _combined(parts, "+".join(p["row"] for p in parts))
    # 只按原值增加栏中的新租与变更扣一次；到期终止并非新增投资的返还。
    gross = cells["rou_additions"]
    parts = [cells[k] for k in ("rou_new", "rou_change") if k in cells]
    fx = [cells["rou_fx"]] if "rou_fx" in cells else []
    if _total(parts + fx) == _total([gross]):
        sources = [gross] + fx
        cells["rou_net"] = dict(gross, row="原值增加减其中汇兑",
                                raw=" - ".join(p["raw"] for p in sources),
                                evidence="\n".join(p["evidence"] for p in sources),
                                value=float(_total(parts)), components=sources)
    elif parts or fx:
        conflicts.append("使用权资产原值增加与新租、变更、汇兑分项未勾平")


# 仅独立列示才有可分出的金额。“材料款及其他”等混合行不能整项当成其他。
AP_OTHER = ("其他", "其它")


def _subtotal(parts):
    return parts[0] if len(parts) == 1 else _combined(parts, "+".join(p["row"] for p in parts))


def payable_detail(prefix, operating, other):
    detail = {}
    if other:
        detail[prefix+"ap_other"] = _subtotal(other)
        if operating:
            detail[prefix+"ap_known_operating"] = _subtotal(operating)
    return detail


def _payables(rows, cells, conflicts, main):
    table = _table(rows, "应付账款列示", r"项目.*(?:期末|期初).*余额", "合计")
    if not table:
        return
    grouped = {}
    purchases_only = True
    for r in table.rows:
        label = _label(r)
        if label == "合计":
            kind = "ap_total"
        elif re.search("工程|设备|固定资产|基建|长期资产购置", label):
            if re.search("原料|材料|货款", label.replace("工程材料", "")):
                return
            kind = "ap_project"
        elif label in AP_OTHER:
            kind = "ap_other"
        elif re.search(
            "材料|原料|货款|采购款|商品款|服务|劳务|加工|运输|运费|修理费|经营类|费用款|^应付费用$|广告费", label
        ):
            kind = "ap_operating"
        elif AMOUNT.search(r.text):
            return  # 账龄分段、性质不明等不能替代工程设备拆分
        else:
            continue
        pair = table.pair(r, label)
        if not pair and AMOUNT.search(r.text):
            return  # 有数字却无法按两期归列，不制造空格
        if kind != "ap_total" and not re.fullmatch(
            r"(?:应付)?(?:货款|材料款|原料款|采购款|商品款|服务费|劳务费)(?:及(?:服务费|劳务费))?", label
        ):
            purchases_only = False
        if len(pair) < 2:
            # 明列的空格留空，即使同列其余项目已勾平也不补数。
            purchases_only = False
            for prefix, col in (("", "期末余额"), ("opening.", "期初余额")):
                if prefix not in pair:
                    cells[prefix+"ap_blank."+label] = _cell(table.name, r, label, col, "", table.unit)
        for prefix, item in pair.items():
            grouped.setdefault(prefix+kind, []).append(item)

    for prefix in ("", "opening."):
        values = grouped.get(prefix+"ap_total")
        if not values:
            continue
        cells[prefix+"ap_total"] = values[0]
        project, operating, other = [grouped.get(prefix+k, []) for k in ("ap_project", "ap_operating", "ap_other")]
        cells.update(payable_detail(prefix, operating, other))
        if not operating or (not project and not purchases_only):
            continue
        if _total(project + operating + other) != _total(values):
            conflicts.append(prefix+"应付材料与工程设备分项未勾平")
            continue
        if project:
            cells[prefix+"ap_project"] = _subtotal(project)
        if other:
            cells[prefix+"ap_operating"] = _combined(operating + other, "剔除明列购建后余款（含其他，性质未明）")
        else:
            cells[prefix+"ap_operating"] = _subtotal(operating)

    # 只在两期逐项均为明确采购、服务款，且都能与合并表对上时排除未列的工程设备款。
    if not purchases_only or not main:
        return
    for prefix in ("", "opening."):
        if prefix+"ap_operating" not in cells or (
            main.get(prefix+"acct_payable", {}).get("value") != cells[prefix+"ap_total"]["value"]
        ):
            return
    for prefix in ("", "opening."):
        total = cells[prefix+"ap_total"]
        parts = grouped[prefix+"ap_operating"] + [total, main[prefix+"acct_payable"]]
        cells[prefix+"ap_project"] = dict(
            total, row="工程设备款（未另列）", value=None, raw="", components=parts,
            evidence="\n".join(p["evidence"] for p in parts),
            excluded="两期明列采购及服务款之和均与附注合计、合并报表一致，未另列工程设备款",
        )


def extract_payables(text, main):
    """复用同份中报已登记的合并表，仅补应付列示。"""
    cells, conflicts = {}, []
    _payables(list(_rows(text)), cells, conflicts, main)
    return dict(cells=cells, conflicts=conflicts)


def _balances(rows, cells):
    for name, names in [
        ("一年内到期的非流动负债", {"一年内到期的租赁负债": "current_lease",
                                  "一年内到期的长期借款": "current_lt",
                                  "一年内到期的长期借款利息": "current_interest",
                                  "一年内到期的预计负债": "current_provision",
                                  "一年内到期的长期应付款": "current_other",
                                  "一年内到期的应付债券": "current_bond",
                                  "合计": "current_total"}),
        ("租赁负债", {"租赁付款额": "lease_payments", "未确认融资费用": "lease_unrecognized",
                      "合计": "lease_total"}),
        ("现金和现金等价物的构成", {"三、期末现金及现金等价物余额": "note_cash"}),
    ]:
        table = _table(rows, name, r"项目.*期末.*期初|2026年6月30日2025年12月31日", "合计|三、期末")
        if not table:
            continue
        for row in table.rows:
            label = _label(row)
            lookup = re.split("[（(]附注", re.sub("^[加减]：", "", label))[0]
            key = names.get(lookup.replace("1年内", "一年内").replace("未确认的", "未确认"))
            if key:
                for prefix, value in table.pair(row, label).items():
                    cells[prefix+key] = value


def _debt_purchase(rows, cells):
    # 本期披露可能与工程应付余额重叠，不作为背书购建或现金支出再扣。
    table = _table(rows, "现金流量表补充资料", CF_HEADER, TITLE + "现金及现金等价物净变动")
    if not table:
        return
    section = None
    for row in table.rows:
        label = _label(row)
        if label.startswith("不涉及现金收支"):
            section = row
        elif section and label == "以债务购建固定资产":
            item = table.pair(row, label).get("")
            if not item:
                return
            item.update(header_page=table.head.page, evidence="\n".join(
                r.text for r in (table.head, section, row)), note="非现金债务购建单列，不另扣")
            ap = cells.get("ap_project")
            if ap and item["value"] and ap["value"] == item["value"]:
                item.update(overlap_with="ap_project",
                            note=f"与 p{ap['page']} 期末{ap['row']}同额，可能重叠；非现金债务购建单列，不另扣")
            cells["noncash_debt_purchase"] = item
            return


def _cash(rows, cells):
    name = "不属于现金及现金等价物的货币资金"
    table = _table(rows, name, r"项目.*(?:本期|期末).*(?:上期|期初)", "合计")
    if table:
        for i, row in enumerate(table.rows):
            label = _label(row)
            value = table.pair(row, label).get("")
            if not label or not value or label.startswith("其中"):
                continue
            if label == "合计":
                cells["excluded_total"] = value
                break
            context = [row]
            if i and not AMOUNT.search(table.rows[i-1].text) and table.rows[i-1].label != "理由":
                context.insert(0, table.rows[i-1])
            if i+1 < len(table.rows) and (table.rows[i+1].label.startswith("其中") or
                                        not AMOUNT.search(table.rows[i+1].text)):
                context.append(table.rows[i+1])
            value["evidence"] = "\n".join(r.text for r in context)
            cells[f"excluded_cash.{i+1}.{label}"] = value
    # 非现金背书转让金额、付材料及固定资产三者不能相加。
    for i, row in enumerate(rows):
        if "背书" not in row.label or "本期" not in row.label:
            continue
        segment = rows[i:i+3]
        s = "".join(r.label for r in segment).split("。")[0]
        m = re.search(rf"背书.*?支付购置固定资产款项({NUMBER})(万元|元)", s)
        if m:
            cells["noncash_purchase"] = dict(
                _cell("非现金投资说明", row, "背书支付购置固定资产", "本期", m[1], m[2]),
                evidence="\n".join(r.text for r in segment))
            break


def extract_gap(text, kind, main):
    if kind == "payables":
        return extract_payables(text, main)
    if kind == "debt_purchase":
        cells = dict(main)
        _debt_purchase(list(_rows(text)), cells)
        return dict(cells={k: v for k, v in cells.items() if k not in main}, conflicts=[])
    raise ValueError(kind)


def extract(text, main=None):
    rows = list(_rows(text))
    cells, conflicts = {}, []
    _supplement(rows, cells)
    _assets(rows, cells, conflicts, rou=True)
    _assets(rows, cells, conflicts, rou=False)
    _payables(rows, cells, conflicts, main)
    _debt_purchase(rows, cells)
    _balances(rows, cells)
    _cash(rows, cells)
    return dict(cells=cells, conflicts=conflicts)
